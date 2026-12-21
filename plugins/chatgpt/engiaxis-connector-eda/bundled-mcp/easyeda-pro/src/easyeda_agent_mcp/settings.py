"""Runtime configuration and passive JLCEDA Pro / EasyEDA Pro executable discovery."""

from __future__ import annotations

import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

DEFAULT_TIMEOUT_SEC = 45.0
MAX_RESULT_BYTES = 1_500_000


def _default_workspace() -> Path:
    return Path.home() / ".engiaxis-connector" / "workspaces" / "easyeda-pro"


def discover_lceda_executables(explicit_cli: str | None = None) -> list[dict[str, str]]:
    """Passively discover installed JLCEDA Pro / EasyEDA Pro desktop executables without launching them."""
    candidates: list[Path] = []
    if explicit_cli:
        p = Path(explicit_cli.strip().strip('"'))
        if p.is_dir():
            for name in ("lceda-pro.exe", "easyeda-pro.exe", "lceda-pro", "easyeda-pro"):
                if (p / name).is_file():
                    candidates.append(p / name)
        elif p.is_file():
            candidates.append(p)

    for exe_name in ("lceda-pro", "easyeda-pro", "lceda-pro.exe", "easyeda-pro.exe"):
        found = shutil.which(exe_name)
        if found:
            candidates.append(Path(found))

    if sys.platform == "win32":
        roots: list[Path] = []
        for env_key in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            val = os.getenv(env_key)
            if val:
                roots.append(Path(val))
                if env_key == "LOCALAPPDATA":
                    roots.append(Path(val) / "Programs")
        for drive in ("C:", "D:", "E:", "F:", "G:"):
            for sub in ("Program Files", "Program Files (x86)", "Software", "EDA", ""):
                base = Path(f"{drive}/{sub}") if sub else Path(f"{drive}/")
                if base.exists():
                    roots.append(base)
        folder_names = ("lceda-pro", "JLCEDA Pro", "EasyEDA Pro", "easyeda-pro", "JLCEDA-Pro")
        exe_names = ("lceda-pro.exe", "easyeda-pro.exe")
        seen_roots: set[str] = set()
        for root in roots:
            rkey = str(root).lower()
            if rkey in seen_roots:
                continue
            seen_roots.add(rkey)
            for folder in folder_names:
                for ename in exe_names:
                    cand = root / folder / ename
                    if cand.is_file():
                        candidates.append(cand)
    elif sys.platform == "darwin":
        for app_path in (
            Path("/Applications/JLCEDA Pro.app/Contents/MacOS/lceda-pro"),
            Path("/Applications/EasyEDA Pro.app/Contents/MacOS/easyeda-pro"),
        ):
            if app_path.is_file():
                candidates.append(app_path)

    unique: list[dict[str, str]] = []
    seen: set[str] = set()
    for cand in candidates:
        try:
            resolved = cand.resolve()
        except OSError:
            resolved = cand
        key = str(resolved).lower()
        if key in seen or not resolved.is_file():
            continue
        seen.add(key)
        product = "EasyEDA Pro" if "easyeda" in resolved.name.lower() else "JLCEDA Pro"
        build = _read_passive_build(resolved)
        unique.append({
            "exe": str(resolved),
            "product": product,
            "build": build,
        })
    return unique


def _read_passive_build(exe_path: Path) -> str:
    """Inspect neighboring package.json / version metadata without spawning a process."""
    for rel in (
        exe_path.parent / "resources" / "app" / "package.json",
        exe_path.parent / "package.json",
    ):
        if rel.is_file():
            try:
                text = rel.read_text(encoding="utf-8", errors="ignore")
                m = re.search(r'"version"\s*:\s*"([^"]+)"', text)
                if m:
                    return m.group(1)
            except OSError:
                pass
    return "detected"


def discover_freerouting_jar(explicit_jar: str | None = None) -> str | None:
    """Locate an optional local FreeRouting JAR or CLI binary for Specctra DSN/SES routing."""
    if explicit_jar:
        p = Path(explicit_jar.strip().strip('"'))
        if p.is_file():
            return str(p)
    for env_key in ("FREEROUTING_JAR", "EASYEDA_FREEROUTING_JAR"):
        val = os.getenv(env_key)
        if val and Path(val).is_file():
            return str(Path(val))
    for bin_name in ("freerouting", "freerouting.exe"):
        found = shutil.which(bin_name)
        if found:
            return found
    for folder in (
        Path.home() / ".engiaxis-connector" / "tools" / "freerouting",
        Path.home() / "freerouting",
    ):
        if folder.is_dir():
            for jar in sorted(folder.glob("freerouting*.jar"), reverse=True):
                if jar.is_file():
                    return str(jar)
    return None


@dataclass(frozen=True)
class Settings:
    workspace: Path
    artifact_root: Path
    cli: str | None = None
    mode: str = "autonomous"
    timeout_sec: float = DEFAULT_TIMEOUT_SEC
    max_result_bytes: int = MAX_RESULT_BYTES
    freerouting_jar: str | None = None
    headless: bool = False

    @classmethod
    def from_environment(cls) -> Settings:
        raw_ws = os.getenv("EASYEDA_MCP_WORKSPACE")
        workspace = Path(raw_ws).expanduser().resolve() if raw_ws else _default_workspace()
        raw_art = os.getenv("EASYEDA_MCP_ARTIFACT_ROOT")
        artifact_root = Path(raw_art).expanduser().resolve() if raw_art else (workspace / "artifacts")
        mode = os.getenv("EASYEDA_MCP_MODE", "autonomous").strip().lower()
        if mode not in {"autonomous", "controlled_write", "read_only"}:
            mode = "autonomous"
        raw_timeout = os.getenv("EASYEDA_MCP_TIMEOUT_SEC")
        timeout_sec = DEFAULT_TIMEOUT_SEC
        if raw_timeout:
            try:
                timeout_sec = max(5.0, min(600.0, float(raw_timeout)))
            except ValueError:
                pass
        headless = os.getenv("EASYEDA_MCP_HEADLESS", "0").strip().lower() in {"1", "true", "yes"}
        return cls(
            workspace=workspace,
            artifact_root=artifact_root,
            cli=os.getenv("EASYEDA_MCP_CLI") or None,
            mode=mode,
            timeout_sec=timeout_sec,
            freerouting_jar=discover_freerouting_jar(os.getenv("EASYEDA_FREEROUTING_JAR")),
            headless=headless,
        )
