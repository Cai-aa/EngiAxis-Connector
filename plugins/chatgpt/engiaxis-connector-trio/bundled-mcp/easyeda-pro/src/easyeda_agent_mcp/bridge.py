"""Adaptive JLCEDA Pro / EasyEDA Pro native CLI & stdio MCP bridge (clean-room, >=4.1.70).

Key design principles:
  - Never hardcode a single build string (capability-probes CLI & eda.* runtime instead).
  - Reuses existing alive GUI windows via `session.list` so duplicate windows are never spawned.
  - Supports both persistent `lceda-pro --mcp stdio` RPC calls and direct CLI commands
    (`open`, `activate`, `session`, `mode`, `format validate`).
  - Automatically reconnects the stdio child process if it exits cleanly or crashes.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .settings import Settings, discover_lceda_executables


class BridgeError(RuntimeError):
    """Structured domain error with actionable recovery guidance."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        recovery_hint: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.recovery_hint = recovery_hint
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "ok": False,
            "error": {
                "code": self.code,
                "message": self.message,
            },
        }
        if self.recovery_hint:
            out["error"]["recovery_hint"] = self.recovery_hint
        if self.details:
            out["error"]["details"] = self.details
        return out


@dataclass
class ActiveContext:
    """Tracks the most recently bound/ensured session and document UUIDs for seamless chaining."""

    session_id: str | None = None
    project_uuid: str | None = None
    project_name: str | None = None
    project_path: str | None = None
    schematic_uuid: str | None = None
    schematic_name: str | None = None
    page_uuid: str | None = None
    page_name: str | None = None
    pcb_uuid: str | None = None
    pcb_name: str | None = None
    board_name: str | None = None
    system_library_uuid: str | None = None
    last_sch_nets: list[str] | None = None


@dataclass
class ProbeInfo:
    exe: str
    product: str
    build: str
    supports_mcp: bool = False
    supports_open: bool = False
    supports_session: bool = False
    supports_mode: bool = False
    supports_format_validate: bool = False
    supports_invoke: bool = False
    probed_at: float = field(default_factory=time.time)


class EasyEdaBridge:
    """Adaptive native bridge to JLCEDA Pro / EasyEDA Pro 4.1+."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.ctx = ActiveContext()
        self._probe: ProbeInfo | None = None
        self._proc: asyncio.subprocess.Process | None = None
        self._rpc_seq = 0
        self._rpc_lock = asyncio.Lock()
        self._server_info: dict[str, Any] = {}
        self._vendor_tools: set[str] = set()
        self._session_verified_at: float = 0.0
        self._session_cache_ttl_sec: float = 15.0

    def discover_installations(self) -> list[dict[str, str]]:
        return discover_lceda_executables(self.settings.cli)

    async def run_cli(
        self,
        args: list[str],
        *,
        timeout: float | None = None,
        parse_json: bool = True,
    ) -> Any:
        """Run an official lceda-pro CLI subcommand cleanly without a shell."""
        exe = self._resolve_exe()
        effective_timeout = timeout or self.settings.timeout_sec
        try:
            proc = await asyncio.create_subprocess_exec(
                exe,
                *args,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as exc:
            raise BridgeError(
                "CLI_LAUNCH_FAILED",
                f"Failed to launch EasyEDA Pro CLI ({exe}): {exc}",
                recovery_hint="Verify EASYEDA_MCP_CLI points to a valid lceda-pro.exe / easyeda-pro.exe.",
            ) from exc

        try:
            stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=effective_timeout)
        except asyncio.TimeoutError as exc:
            try:
                proc.kill()
                await proc.wait()
            except ProcessLookupError:
                pass
            raise BridgeError(
                "CLI_TIMEOUT",
                f"EasyEDA Pro CLI timed out after {effective_timeout:.1f}s running: {' '.join(args)}",
                recovery_hint="Check whether EasyEDA Pro is showing a modal login/update dialog, then retry.",
            ) from exc

        stdout = stdout_b.decode("utf-8", errors="replace").strip()
        stderr = stderr_b.decode("utf-8", errors="replace").strip()
        if proc.returncode != 0 and not stdout:
            raise BridgeError(
                "CLI_ERROR",
                f"EasyEDA Pro CLI exited with code {proc.returncode}: {stderr[:600]}",
                details={"args": args, "returncode": proc.returncode},
            )
        if not parse_json:
            return stdout or stderr

        parsed = _extract_last_json(stdout)
        if parsed is None:
            if proc.returncode != 0:
                raise BridgeError(
                    "CLI_ERROR",
                    f"CLI failed ({proc.returncode}): {(stderr or stdout)[:600]}",
                    details={"args": args},
                )
            return {"raw": stdout}
        return parsed

    def _resolve_exe(self) -> str:
        if self._probe:
            return self._probe.exe
        installs = self.discover_installations()
        if not installs:
            raise BridgeError(
                "EDA_NOT_INSTALLED",
                "JLCEDA Pro / EasyEDA Pro executable not found on this machine.",
                recovery_hint="Install JLCEDA Pro 4.1+ or set EASYEDA_MCP_CLI to the full path of lceda-pro.exe.",
            )
        return installs[0]["exe"]

    async def probe(self, *, force: bool = False) -> ProbeInfo:
        """Capability-probe the installed EasyEDA Pro CLI (never hardcodes a build number)."""
        if self._probe is not None and not force:
            return self._probe
        installs = self.discover_installations()
        if not installs:
            raise BridgeError(
                "EDA_NOT_INSTALLED",
                "JLCEDA Pro / EasyEDA Pro executable not found.",
                recovery_hint="Install JLCEDA Pro 4.1.70+ or configure its executable path in EngiAxis Connector.",
            )
        first = installs[0]
        help_text = await self.run_cli(["--help"], timeout=15.0, parse_json=False)
        build_match = re.search(r"\b(?:JLCEDA|EasyEDA)\s+Pro\s+([0-9]+\.[0-9]+\.[0-9]+(?:[.\-][A-Za-z0-9]+)?)", help_text, re.I)
        build = build_match.group(1) if build_match else first["build"]
        self._probe = ProbeInfo(
            exe=first["exe"],
            product=first["product"],
            build=build,
            supports_mcp=bool(re.search(r"--mcp\b", help_text)),
            supports_open=bool(re.search(r"(?m)^\s*open\b", help_text)),
            supports_session=bool(re.search(r"(?m)^\s*session/", help_text)),
            supports_mode=bool(re.search(r"(?m)^\s*mode/", help_text)),
            supports_format_validate=bool(re.search(r"(?m)^\s*format/", help_text)),
            supports_invoke=bool(re.search(r"(?m)^\s*invoke\b", help_text)),
        )
        return self._probe

    async def ensure_mcp_child(self) -> None:
        """Ensure the persistent `lceda-pro --mcp stdio` child connection is live."""
        if self._proc is not None and self._proc.returncode is None:
            return
        await self.close()
        info = await self.probe()
        if not info.supports_mcp:
            raise BridgeError(
                "NATIVE_MCP_UNSUPPORTED",
                f"Installed {info.product} ({info.build}) does not advertise `--mcp stdio`.",
                recovery_hint="Upgrade to JLCEDA Pro / EasyEDA Pro 4.1.70+ for native zero-plugin automation.",
            )
        self._proc = await asyncio.create_subprocess_exec(
            info.exe,
            "--mcp",
            "stdio",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            limit=max(self.settings.max_result_bytes * 2, 4_000_000),
        )
        try:
            init_res = await self._rpc_raw(
                "initialize",
                {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "engiaxis-easyeda-pro-mcp", "version": "1.0.0"},
                },
                timeout=20.0,
            )
            self._server_info = init_res.get("serverInfo", {}) if isinstance(init_res, dict) else {}
            await self._rpc_notify("notifications/initialized", {})
            tools_res = await self._rpc_raw("tools/list", {}, timeout=15.0)
            tools_list = tools_res.get("tools", []) if isinstance(tools_res, dict) else []
            self._vendor_tools = {
                t["name"] for t in tools_list if isinstance(t, dict) and isinstance(t.get("name"), str)
            }
        except Exception:
            await self.close()
            raise

    async def close(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is not None:
            try:
                if proc.stdin and not proc.stdin.is_closing():
                    proc.stdin.close()
            except Exception:
                pass
            if proc.returncode is None:
                try:
                    proc.terminate()
                    await asyncio.wait_for(proc.wait(), timeout=3.0)
                except Exception:
                    try:
                        proc.kill()
                        await proc.wait()
                    except Exception:
                        pass

    async def _rpc_notify(self, method: str, params: dict[str, Any]) -> None:
        assert self._proc and self._proc.stdin
        payload = json.dumps({"jsonrpc": "2.0", "method": method, "params": params}, ensure_ascii=False) + "\n"
        self._proc.stdin.write(payload.encode("utf-8"))
        await self._proc.stdin.drain()

    async def _rpc_raw(
        self,
        method: str,
        params: dict[str, Any],
        *,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        assert self._proc and self._proc.stdin and self._proc.stdout
        self._rpc_seq += 1
        req_id = self._rpc_seq
        effective_timeout = timeout or self.settings.timeout_sec
        payload = json.dumps(
            {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params},
            ensure_ascii=False,
        ) + "\n"
        try:
            async with asyncio.timeout(effective_timeout):
                self._proc.stdin.write(payload.encode("utf-8"))
                await self._proc.stdin.drain()
                for _ in range(64):
                    line = await self._proc.stdout.readline()
                    if not line:
                        raise BridgeError(
                            "NATIVE_DISCONNECTED",
                            "EasyEDA Pro native MCP child stream closed unexpectedly.",
                            recovery_hint="Retry the command; EngiAxis will reconnect automatically.",
                        )
                    stripped = line.strip()
                    if not stripped:
                        continue
                    msg = json.loads(stripped.decode("utf-8", errors="replace"))
                    if not isinstance(msg, dict) or "id" not in msg:
                        continue
                    if msg.get("id") != req_id:
                        continue
                    if msg.get("error"):
                        err = msg["error"]
                        raise BridgeError(
                            "NATIVE_RPC_ERROR",
                            str(err.get("message") if isinstance(err, dict) else err),
                            details={"rpc_error": err},
                        )
                    res = msg.get("result")
                    if not isinstance(res, dict):
                        raise BridgeError("NATIVE_RPC_ERROR", "Native MCP result was not a JSON object.")
                    return res
                raise BridgeError("NATIVE_RPC_ERROR", "Too many interleaved notifications from native MCP.")
        except asyncio.TimeoutError as exc:
            await self.close()
            raise BridgeError(
                "NATIVE_TIMEOUT",
                f"EasyEDA Pro native operation timed out after {effective_timeout:.1f}s.",
                recovery_hint="Check if EasyEDA Pro has an open dialog or heavy background job, then retry.",
            ) from exc
        except (BrokenPipeError, ConnectionError, OSError) as exc:
            await self.close()
            raise BridgeError(
                "NATIVE_DISCONNECTED",
                f"Lost connection to EasyEDA Pro native MCP: {exc}",
                recovery_hint="Retry the operation; EngiAxis will automatically reconnect.",
            ) from exc

    async def vendor_call(
        self,
        path: str,
        inputs: dict[str, Any],
        *,
        timeout: float | None = None,
    ) -> Any:
        """Invoke a native lceda-pro.call command over the persistent stdio MCP pipe."""
        async with self._rpc_lock:
            await self.ensure_mcp_child()
            call_tool_name = "lceda-pro.call"
            if call_tool_name not in self._vendor_tools and self._vendor_tools:
                # Fallback if future EasyEDA Pro renames the namespace prefix (e.g. easyeda-pro.call)
                for cand in sorted(self._vendor_tools):
                    if cand.endswith(".call"):
                        call_tool_name = cand
                        break
            res = await self._rpc_raw(
                "tools/call",
                {"name": call_tool_name, "arguments": {"path": path, "input": inputs}},
                timeout=timeout,
            )
            payload = _unwrap_mcp_tool_result(res)
            if isinstance(payload, dict):
                if payload.get("ok") is False:
                    err_obj = payload.get("error") or {}
                    code = str(err_obj.get("code") or "EDA_API_ERROR") if isinstance(err_obj, dict) else "EDA_API_ERROR"
                    msg = str(err_obj.get("message") or payload.get("message") or payload) if isinstance(err_obj, dict) else str(err_obj)
                    raise BridgeError(code, msg, details={"path": path, "raw_error": err_obj})
                if "data" in payload:
                    return payload["data"]
                if "value" in payload:
                    return payload["value"]
            return payload

    async def list_sessions(self) -> list[dict[str, Any]]:
        """List all GUI and CLI EasyEDA Pro sessions (preferring persistent MCP, falling back to CLI)."""
        try:
            data = await self.vendor_call("session.list", {}, timeout=15.0)
            if isinstance(data, list):
                return data
            if isinstance(data, dict) and isinstance(data.get("value"), list):
                return data["value"]
        except BridgeError:
            pass
        cli_res = await self.run_cli(["session", "list"], timeout=15.0)
        if isinstance(cli_res, dict) and isinstance(cli_res.get("value"), list):
            return cli_res["value"]
        if isinstance(cli_res, list):
            return cli_res
        return []

    async def open_editor(
        self,
        path: str | Path | None = None,
        *,
        headless: bool | None = None,
    ) -> dict[str, Any]:
        """Open a project (or bare editor window) via official `lceda-pro open` and return session metadata."""
        args = ["open"]
        if path is not None:
            args += ["--path", str(Path(path).resolve())]
        use_headless = self.settings.headless if headless is None else headless
        if use_headless:
            args += ["--headless", "true"]
        res = await self.run_cli(args, timeout=45.0)
        if isinstance(res, dict) and res.get("ok") is False:
            err = res.get("error") or {}
            raise BridgeError(
                str(err.get("code") or "OPEN_FAILED"),
                str(err.get("message") or f"Failed to open EasyEDA Pro: {res}"),
            )
        val = res.get("value", res) if isinstance(res, dict) else {"raw": res}
        return val if isinstance(val, dict) else {"sessionId": str(val)}

    async def activate_window(self) -> dict[str, Any]:
        """Bring the EasyEDA Pro window to the foreground."""
        res = await self.run_cli(["activate"], timeout=10.0)
        return res if isinstance(res, dict) else {"ok": True, "raw": res}

    async def close_session(self, session_id: str, *, destroy: bool = False, abort: bool = False) -> dict[str, Any]:
        """Close or force-abort a specific EasyEDA Pro session."""
        if abort:
            args = ["session", "abort", "--session", session_id]
        else:
            args = ["session", "close", "--session", session_id]
            if destroy:
                args += ["--destroy"]
        res = await self.run_cli(args, timeout=15.0)
        if self.ctx.session_id == session_id:
            self.ctx.session_id = None
            self._session_verified_at = 0.0
        return res if isinstance(res, dict) else {"ok": True, "raw": res}

    async def query_mode(self) -> str:
        """Return current JLCEDA Pro run mode (OFFLINE / HALF_OFFLINE / ONLINE / UNKNOWN)."""
        try:
            res = await self.run_cli(["mode", "query"], timeout=10.0)
            if isinstance(res, dict):
                val = res.get("value")
                if isinstance(val, dict) and isinstance(val.get("mode"), str):
                    return val["mode"]
                if isinstance(res.get("mode"), str):
                    return res["mode"]
        except BridgeError:
            pass
        return "UNKNOWN"

    async def switch_mode(self, target_mode: str) -> dict[str, Any]:
        """Switch between offline and half-offline modes."""
        norm = target_mode.strip().lower().replace("_", "-")
        if norm not in {"offline", "half-offline"}:
            raise BridgeError("INVALID_ARGUMENT", "target_mode must be 'offline' or 'half-offline'.")
        res = await self.run_cli(["mode", "switch", "--mode", norm], timeout=15.0)
        return res if isinstance(res, dict) else {"ok": True, "raw": res}

    async def validate_eprj3_file(self, file_path: str | Path) -> dict[str, Any]:
        """Validate a generated .esch2 / .epcb2 / .epan2 / .eprj3 file using official `lceda-pro format validate`."""
        res = await self.run_cli(["format", "validate", "--path", str(Path(file_path).resolve())], timeout=20.0)
        return res if isinstance(res, dict) else {"ok": True, "raw": res}

    async def resolve_session_id(
        self,
        session_id: str | None = None,
        *,
        force_refresh: bool = False,
    ) -> str:
        """Resolve an explicit session ID, cached active session (within TTL), or single alive window."""
        now = time.monotonic()
        if (
            not force_refresh
            and self.ctx.session_id
            and (session_id is None or session_id == self.ctx.session_id)
            and (now - self._session_verified_at) < self._session_cache_ttl_sec
        ):
            return self.ctx.session_id

        sessions = await self.list_sessions()
        alive = [s for s in sessions if s.get("status") == "alive" and s.get("sessionId")]
        if session_id:
            if any(s["sessionId"] == session_id for s in alive):
                self.ctx.session_id = session_id
                self._session_verified_at = now
                return session_id
            self._session_verified_at = 0.0
            raise BridgeError(
                "SESSION_NOT_FOUND",
                f"Session '{session_id}' is not alive.",
                recovery_hint="Call easyeda_health or easyeda_ensure_workspace to reconnect.",
                details={"alive_sessions": alive},
            )
        if self.ctx.session_id and any(s["sessionId"] == self.ctx.session_id for s in alive):
            self._session_verified_at = now
            return self.ctx.session_id
        if len(alive) == 1:
            self.ctx.session_id = alive[0]["sessionId"]
            self._session_verified_at = now
            return self.ctx.session_id
        if len(alive) > 1:
            # Prefer a session that already has a local project path bound
            with_path = [s for s in alive if s.get("path")]
            if len(with_path) == 1:
                self.ctx.session_id = with_path[0]["sessionId"]
                self._session_verified_at = now
                return self.ctx.session_id
            # Otherwise pick the highest renderId (most recent active window)
            chosen = max(alive, key=lambda s: int(s.get("renderId") or 0))
            self.ctx.session_id = chosen["sessionId"]
            self._session_verified_at = now
            return self.ctx.session_id
        self.ctx.session_id = None
        self._session_verified_at = 0.0
        raise BridgeError(
            "NO_ACTIVE_SESSION",
            "No running EasyEDA Pro window session is available.",
            recovery_hint="Call easyeda_ensure_workspace to automatically launch EasyEDA Pro and open/create your project.",
        )

    async def invoke(
        self,
        code: str,
        args: dict[str, Any] | None = None,
        *,
        session_id: str | None = None,
        timeout: float | None = None,
    ) -> Any:
        """Execute a package-owned async JS snippet inside the target EasyEDA Pro editor command space."""
        effective_timeout = timeout or self.settings.timeout_sec
        was_cached = (
            self.ctx.session_id is not None
            and (session_id is None or session_id == self.ctx.session_id)
            and (time.monotonic() - self._session_verified_at) < self._session_cache_ttl_sec
        )
        sid = await self.resolve_session_id(session_id)
        try:
            data = await self.vendor_call(
                "invoke",
                {
                    "session": sid,
                    "code": code,
                    "args": args or {},
                    "timeout": max(2_000, int((effective_timeout - 1.0) * 1000)),
                },
                timeout=effective_timeout + 5.0,
            )
            self._session_verified_at = time.monotonic()
        except BridgeError as exc:
            reconnectable = exc.code in {
                "SESSION_NOT_FOUND",
                "NO_ACTIVE_SESSION",
                "NATIVE_DISCONNECTED",
                "NATIVE_RPC_ERROR",
                "EDA_API_ERROR",
            } and (
                exc.code in {"SESSION_NOT_FOUND", "NO_ACTIVE_SESSION", "NATIVE_DISCONNECTED"}
                or "session" in exc.message.lower()
            )
            if not (was_cached and reconnectable):
                raise
            self._session_verified_at = 0.0
            if session_id is None:
                self.ctx.session_id = None
            sid = await self.resolve_session_id(session_id, force_refresh=True)
            data = await self.vendor_call(
                "invoke",
                {
                    "session": sid,
                    "code": code,
                    "args": args or {},
                    "timeout": max(2_000, int((effective_timeout - 1.0) * 1000)),
                },
                timeout=effective_timeout + 5.0,
            )
            self._session_verified_at = time.monotonic()
        # Unwrap JLCEDA invoke envelope: {ok, value, logs, durationMs} or direct value
        if isinstance(data, dict) and "ok" in data and ("value" in data or "error" in data):
            if data.get("ok") is False:
                err = data.get("error") or {}
                code_str = str(err.get("code") or "EDA_INVOKE_ERROR") if isinstance(err, dict) else "EDA_INVOKE_ERROR"
                msg_str = str(err.get("message") or data.get("message") or data) if isinstance(err, dict) else str(err)
                raise BridgeError(code_str, msg_str, details={"logs": data.get("logs", [])})
            return data.get("value")
        return data

    async def get_system_library_uuid(self, session_id: str | None = None) -> str:
        """Fetch and cache the official JLCEDA system library UUID."""
        if self.ctx.system_library_uuid:
            return self.ctx.system_library_uuid
        uid = await self.invoke(
            "return await eda.lib_LibrariesList.getSystemLibraryUuid();",
            session_id=session_id,
            timeout=15.0,
        )
        if not isinstance(uid, str) or not uid:
            raise BridgeError("LIBRARY_UNAVAILABLE", "Could not resolve EasyEDA Pro system library UUID.")
        self.ctx.system_library_uuid = uid
        return uid


def _unwrap_mcp_tool_result(res: dict[str, Any]) -> Any:
    if res.get("isError"):
        content = res.get("content") or []
        text = content[0].get("text", "") if content and isinstance(content[0], dict) else str(res)
        raise BridgeError("NATIVE_TOOL_ERROR", text[:800])
    if "structuredContent" in res and res["structuredContent"] is not None:
        return res["structuredContent"]
    content = res.get("content") or []
    if isinstance(content, list) and len(content) == 1 and isinstance(content[0], dict):
        text = content[0].get("text")
        if isinstance(text, str):
            parsed = _extract_last_json(text)
            return parsed if parsed is not None else text
    return res


def _extract_last_json(text: str) -> Any:
    text = text.strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except ValueError:
        pass
    # Handle leading log lines emitted before the JSON payload
    for line in reversed(text.splitlines()):
        s = line.strip()
        if s.startswith("{") or s.startswith("["):
            try:
                return json.loads(s)
            except ValueError:
                continue
    return None
