"""Smart Creo Parametric session detection, one-click auto-launch, and active-window state check."""

from __future__ import annotations

import json
import os
import subprocess
import time
from functools import partial
from pathlib import Path
from typing import Any

from .catalog import BOOLEAN, NUMBER, STRING, binding
from .creoson import CreosonClient, CreosonError
from .skeleton_tools import helper_protocol


def _parametric_from_common_files(common_dir: Path) -> Path | None:
    # <Creo Root>\Common Files -> <Creo Root>\Parametric\bin\parametric.exe
    candidates = [
        common_dir.parent / "Parametric" / "bin" / "parametric.exe",
        common_dir / ".." / "Parametric" / "bin" / "parametric.exe",
    ]
    for cand in candidates:
        try:
            resolved = cand.resolve()
            if resolved.is_file():
                return resolved
        except OSError:
            continue
    return None


def discover_creo_executable(
    explicit: str | None = None,
    *,
    runner: Path | None = None,
    env: dict[str, str] | None = None,
    home_dir: Path | None = None,
    scan_standard_roots: bool = True,
) -> Path | None:
    """Discover PTC Creo Parametric's parametric.exe in priority order."""
    env_map = env if env is not None else os.environ
    candidates: list[Path] = []

    if explicit and explicit.strip():
        p = Path(explicit.strip()).expanduser()
        if p.is_file():
            return p.resolve()
        if p.is_dir():
            for sub in (p / "Parametric" / "bin" / "parametric.exe", p / "bin" / "parametric.exe"):
                if sub.is_file():
                    return sub.resolve()

    for key in ("CREO_EXECUTABLE", "PTC_CREO_EXECUTABLE", "CREO_PARAMETRIC_EXE"):
        raw = env_map.get(key, "").strip()
        if raw:
            p = Path(raw).expanduser()
            if p.is_file():
                return p.resolve()
            if p.is_dir():
                sub = p / "Parametric" / "bin" / "parametric.exe"
                if sub.is_file():
                    return sub.resolve()

    # Check EngiAxis Connector managed CREOSON bridge-config.json
    cfg_home = home_dir if home_dir is not None else Path.home() / ".engiaxis-connector"
    bridge_cfg = cfg_home / "bridges" / "creoson" / "bridge-config.json"
    if bridge_cfg.is_file():
        try:
            data = json.loads(bridge_cfg.read_text(encoding="utf-8-sig"))
            cf = data.get("creoCommonDir")
            if cf:
                found = _parametric_from_common_files(Path(cf))
                if found:
                    candidates.append(found)
        except Exception:
            pass

    # Derive from compiled Pro/TOOLKIT helper profile (creo_skeleton.json)
    if runner is not None:
        profile = runner.with_suffix(".json")
        if profile.is_file():
            try:
                data = json.loads(profile.read_text(encoding="utf-8-sig"))
                pcm = Path(data.get("pro_comm_msg_exe", ""))
                if pcm.is_file() and len(pcm.parents) >= 3:
                    found = _parametric_from_common_files(pcm.parents[2])
                    if found:
                        candidates.append(found)
            except Exception:
                pass

    if scan_standard_roots and os.name == "nt":
        for drive in ("C:", "D:", "E:", "F:", "G:"):
            ptc_root = Path(f"{drive}\\Program Files\\PTC")
            if not ptc_root.is_dir():
                continue
            try:
                children = sorted(ptc_root.iterdir(), key=lambda x: x.name.lower(), reverse=True)
            except OSError:
                continue
            for child in children:
                exe = child / "Parametric" / "bin" / "parametric.exe"
                if exe.is_file():
                    candidates.append(exe.resolve())

    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def _is_creo_process_running() -> bool:
    if os.name != "nt":
        return False
    try:
        completed = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq xtop.exe", "/NH"],
            capture_output=True,
            text=False,
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return b"xtop.exe" in (completed.stdout or b"").lower()
    except Exception:
        return False


def _resolve_pro_comm_msg_exe(runner: Path | None = None, home_dir: Path | None = None) -> str | None:
    if os.environ.get("PRO_COMM_MSG_EXE"):
        return os.environ["PRO_COMM_MSG_EXE"]
    if runner is not None:
        profile = runner.with_suffix(".json")
        if profile.is_file():
            try:
                data = json.loads(profile.read_text(encoding="utf-8-sig"))
                pcm = data.get("pro_comm_msg_exe")
                if isinstance(pcm, str) and Path(pcm).is_file():
                    return pcm
            except Exception:
                pass
    cfg_home = home_dir if home_dir is not None else Path.home() / ".engiaxis-connector"
    bridge_cfg = cfg_home / "bridges" / "creoson" / "bridge-config.json"
    if bridge_cfg.is_file():
        try:
            data = json.loads(bridge_cfg.read_text(encoding="utf-8-sig"))
            pcm = data.get("proCommMsgExe")
            if isinstance(pcm, str) and Path(pcm).is_file():
                return pcm
        except Exception:
            pass
    return None


def _probe_session_state(client: CreosonClient) -> dict[str, Any] | None:
    """Return active window & loaded models if Creo + CREOSON respond; None if not ready."""
    try:
        pwd_res = client.call("creo", "pwd")
    except Exception:
        return None

    active_model: str | None = None
    try:
        active_res = client.call("file", "get_active")
        raw_active = active_res.get("file") if isinstance(active_res, dict) else None
        if isinstance(raw_active, str) and raw_active.strip():
            active_model = raw_active.strip()
    except Exception:
        active_model = None

    loaded_models: list[str] = []
    try:
        files_res = client.call("file", "list")
        raw_files = files_res.get("files") if isinstance(files_res, dict) else []
        if isinstance(raw_files, list):
            loaded_models = [str(f) for f in raw_files if isinstance(f, str) and f.strip()]
    except Exception:
        loaded_models = []

    has_active = bool(active_model)
    return {
        "working_directory": pwd_res.get("dirname") if isinstance(pwd_res, dict) else None,
        "has_active_model": has_active,
        "active_model": active_model,
        "loaded_models": loaded_models,
        "window_action": "open_new_window" if has_active else "use_current_empty_window",
        "guidance": (
            f"Creo is already running with active model '{active_model}'. "
            "Create or open the new part in a separate new window (new_window=true) so the current model stays intact."
            if has_active
            else "Creo is running with an empty workspace window. Create and model directly in the current window."
        ),
    }


def ensure_session_ready(
    client: CreosonClient,
    args: dict,
    *,
    runner: Path | None = None,
    process_probe=_is_creo_process_running,
    launcher=None,
) -> dict[str, Any]:
    """Check if Creo is running; if not, launch parametric.exe automatically and wait until ready; inspect active window."""
    auto_launch = bool(args.get("auto_launch", True))
    wait_timeout = float(args.get("wait_timeout_sec", 60.0))
    if wait_timeout < 5.0:
        wait_timeout = 5.0
    if wait_timeout > 180.0:
        wait_timeout = 180.0

    work_dir_raw = args.get("working_directory")
    work_dir: Path | None = None
    if work_dir_raw:
        work_dir = Path(work_dir_raw).expanduser().resolve()
        work_dir.mkdir(parents=True, exist_ok=True)

    protocol = helper_protocol(runner)
    health_summary = {
        "native_modeling_available": protocol >= 3,
        "toolkit_protocol": protocol,
        "feature_graph_available": protocol >= 5,
    }

    # 1. Fast path: Creo already running & CREOSON responding
    state = _probe_session_state(client)
    if state is not None:
        if work_dir is not None:
            try:
                client.call("creo", "cd", {"dirname": str(work_dir)}, write=True)
                state["working_directory"] = str(work_dir)
            except Exception:
                pass
        return {
            "ready": True,
            "already_running": True,
            "launched": False,
            **health_summary,
            **state,
        }

    # 2. If xtop.exe is already running (still starting up), wait briefly instead of launching a duplicate instance
    launched = False
    exe_used: Path | None = None
    if not process_probe():
        exe_used = discover_creo_executable(args.get("executable"), runner=runner)
        if not auto_launch:
            return {
                "ready": False,
                "already_running": False,
                "launched": False,
                "executable": str(exe_used) if exe_used else None,
                "working_directory": str(work_dir) if work_dir is not None else None,
                "has_active_model": False,
                "active_model": None,
                "loaded_models": [],
                **health_summary,
                "window_action": "launch_creo_first",
                "guidance": "Creo Parametric is not running and auto_launch=false. Re-run with auto_launch=true or start Creo manually.",
            }
        if exe_used is None:
            raise CreosonError(
                "Creo Parametric is not running and parametric.exe could not be located automatically. "
                "Pass 'executable' or configure Creo's install path in EngiAxis Connector."
            )
        if launcher is not None:
            launcher(exe_used, work_dir)
        else:
            child_env = dict(os.environ)
            pcm = _resolve_pro_comm_msg_exe(runner=runner)
            if pcm:
                child_env["PRO_COMM_MSG_EXE"] = pcm
            flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            subprocess.Popen(
                [str(exe_used)],
                cwd=str(work_dir) if work_dir is not None else None,
                env=child_env,
                creationflags=flags,
                close_fds=True,
            )
        launched = True

    # 3. Wait until xtop.exe appears and Creo + CREOSON complete handshake
    # Avoid hammering CREOSON J-Link before real xtop.exe boots (prevents rtlcoremtz.dll crash on Windows).
    deadline = time.monotonic() + wait_timeout
    use_real_launch_guard = launched and launcher is None
    saw_xtop_at: float | None = time.monotonic() if (not use_real_launch_guard or process_probe()) else None
    while time.monotonic() < deadline:
        time.sleep(2.0)
        if use_real_launch_guard:
            if saw_xtop_at is None:
                if not process_probe():
                    continue
                saw_xtop_at = time.monotonic()
            if (time.monotonic() - saw_xtop_at) < 8.0:
                continue
        state = _probe_session_state(client)
        if state is not None:
            if work_dir is not None:
                try:
                    client.call("creo", "cd", {"dirname": str(work_dir)}, write=True)
                    state["working_directory"] = str(work_dir)
                except Exception:
                    pass
            return {
                "ready": True,
                "already_running": not launched,
                "launched": launched,
                "executable": str(exe_used) if exe_used else None,
                **health_summary,
                **state,
            }

    raise CreosonError(
        f"Creo Parametric was {'launched' if launched else 'detected'} but did not become ready within {int(wait_timeout)}s. "
        "Check if Creo is waiting on a startup/license dialog.",
        launched=launched,
        executable=str(exe_used) if exe_used else None,
    )


def tools(runner: Path | None) -> dict:
    entry = binding(
        "session_ensure_ready",
        "Ensure Creo is running (auto-launch if needed) and return toolkit protocol, active model, working dir, and window_action.",
        partial(ensure_session_ready, runner=runner),
        {
            "auto_launch": BOOLEAN,
            "executable": STRING,
            "working_directory": STRING,
            "wait_timeout_sec": NUMBER,
        },
        required=(),
        writes=True,
    )
    return {entry.tool.name: entry}
