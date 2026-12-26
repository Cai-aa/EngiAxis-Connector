#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Client for the non-blocking NX remoting bridge, with legacy TCP fallback."""

from __future__ import annotations

import atexit
import json
import os
import queue
import socket
import subprocess
import threading
import uuid
import weakref
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 48160
DEFAULT_REMOTING_PORT = 48161
DEFAULT_TIMEOUT = 120.0
DEFAULT_MAX_RESPONSE_BYTES = 4 * 1024 * 1024


class BridgeError(RuntimeError):
    """Base error raised by the NX bridge client."""


class BridgeConnectionError(BridgeError):
    """The local NX bridge could not be reached."""


class BridgeProtocolError(BridgeError):
    """The bridge returned an invalid protocol message."""


class BridgeRemoteError(BridgeError):
    """NX received the request but the NXOpen operation failed."""

    def __init__(self, message: str, remote_type: str | None = None) -> None:
        self.remote_type = remote_type
        prefix = f"{remote_type}: " if remote_type else ""
        super().__init__(prefix + message)


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a number, got {raw!r}") from exc
    if value <= 0:
        raise ValueError(f"{name} must be greater than zero")
    return value


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from exc


class NXBridgeClient:
    def __init__(
        self,
        host: str | None = None,
        port: int | None = None,
        timeout: float | None = None,
        token: str | None = None,
        max_response_bytes: int | None = None,
        transport: str | None = None,
        remoting_port: int | None = None,
        client_exe: str | os.PathLike[str] | None = None,
    ) -> None:
        self.transport = (
            transport or os.environ.get("NX_MCP_TRANSPORT", "remoting")
        ).strip().lower()
        if self.transport not in {"remoting", "tcp"}:
            raise ValueError("NX_MCP_TRANSPORT must be 'remoting' or 'tcp'")
        self.host = host or os.environ.get("NX_MCP_HOST", DEFAULT_HOST)
        self.port = port if port is not None else _env_int("NX_MCP_PORT", DEFAULT_PORT)
        self.remoting_port = (
            remoting_port
            if remoting_port is not None
            else _env_int("NX_MCP_REMOTING_PORT", DEFAULT_REMOTING_PORT)
        )
        self.timeout = timeout if timeout is not None else _env_float("NX_MCP_TIMEOUT", DEFAULT_TIMEOUT)
        self.token = token if token is not None else os.environ.get("NX_MCP_TOKEN", "")
        configured_client = client_exe or os.environ.get("NX_MCP_CLIENT_EXE")
        self.client_exe = Path(configured_client) if configured_client else (
            ROOT / "dotnet_bridge" / "bin" / "NXRemoteClient.exe"
        )
        self.operations_path = Path(
            os.environ.get("NX_MCP_REMOTE_OPS", str(ROOT / "nx_remote_ops.py"))
        )
        ugii_base = (
            os.environ.get("UGII_BASE_DIR", "").strip()
            or os.environ.get("NX_INSTALL_ROOT", "").strip()
        )
        explicit_nxopen = os.environ.get("NX_MCP_NXOPEN_DLL", "").strip()
        if explicit_nxopen:
            self.nxopen_path = Path(explicit_nxopen)
        elif ugii_base:
            nxbin_dll = Path(ugii_base) / "NXBIN" / "managed" / "NXOpen.dll"
            ugii_dll = Path(ugii_base) / "UGII" / "managed" / "NXOpen.dll"
            self.nxopen_path = nxbin_dll if nxbin_dll.is_file() or not ugii_dll.is_file() else ugii_dll
        else:
            self.nxopen_path = Path("")
        self.workspace_dir = os.environ.get("NX_MCP_WORKSPACE", "").strip()
        self.postprocess_authorized = os.environ.get(
            "NX_MCP_ENABLE_POSTPROCESS", "0"
        ).strip().lower() in {"1", "true", "yes", "on"}
        self.max_response_bytes = (
            max_response_bytes
            if max_response_bytes is not None
            else _env_int("NX_MCP_MAX_RESPONSE_BYTES", DEFAULT_MAX_RESPONSE_BYTES)
        )
        if not self.host.strip():
            raise ValueError("NX_MCP_HOST must not be empty")
        if not 1 <= self.port <= 65535:
            raise ValueError("NX_MCP_PORT must be between 1 and 65535")
        if not 1 <= self.remoting_port <= 65535:
            raise ValueError("NX_MCP_REMOTING_PORT must be between 1 and 65535")
        if self.timeout <= 0:
            raise ValueError("NX_MCP_TIMEOUT must be greater than zero")
        if self.max_response_bytes < 1024:
            raise ValueError("NX_MCP_MAX_RESPONSE_BYTES must be at least 1024")
        self._remoting_lock = threading.Lock()
        self._remoting_proc: subprocess.Popen[bytes] | None = None
        self._remoting_queue: queue.Queue[bytes | None] | None = None
        self._remoting_stderr: list[str] = []
        self._remoting_key: tuple[str, str, str, str, str] | None = None
        self._persistent_enabled = os.environ.get(
            "NX_MCP_PERSISTENT_CLIENT", "1"
        ).strip().lower() not in {"0", "false", "no", "off"}
        self._persistent_supported = True
        self_ref = weakref.ref(self)

        def _cleanup_on_exit() -> None:
            inst = self_ref()
            if inst is not None:
                inst.close()

        atexit.register(_cleanup_on_exit)

    def close(self) -> None:
        """Terminate any persistent NXRemoteClient.exe helper process."""
        with self._remoting_lock:
            self._reset_remoting_proc_locked()

    def _reset_remoting_proc_locked(self) -> None:
        proc = self._remoting_proc
        self._remoting_proc = None
        self._remoting_queue = None
        self._remoting_key = None
        if proc is None:
            return
        try:
            if proc.stdin and not proc.stdin.closed:
                proc.stdin.close()
        except Exception:
            pass
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2.0)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=2.0)
                except Exception:
                    pass
        for stream in (proc.stdout, proc.stderr):
            try:
                if stream and not stream.closed:
                    stream.close()
            except Exception:
                pass

    def _start_persistent_remoting_locked(
        self,
        command: list[str],
        key: tuple[str, str, str, str, str],
    ) -> tuple[subprocess.Popen[bytes], queue.Queue[bytes | None]]:
        if (
            self._remoting_proc is not None
            and self._remoting_proc.poll() is None
            and self._remoting_key == key
            and self._remoting_queue is not None
        ):
            return self._remoting_proc, self._remoting_queue

        self._reset_remoting_proc_locked()
        self._remoting_stderr = []
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            proc = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=creationflags,
            )
        except OSError as exc:
            raise BridgeConnectionError(
                f"failed to start NX remoting client {self.client_exe}: {exc}"
            ) from exc

        out_queue: queue.Queue[bytes | None] = queue.Queue()
        stderr_buf = self._remoting_stderr

        def _read_stdout() -> None:
            assert proc.stdout is not None
            try:
                while True:
                    line = proc.stdout.readline()
                    if not line:
                        break
                    out_queue.put(line)
            finally:
                out_queue.put(None)

        def _read_stderr() -> None:
            assert proc.stderr is not None
            try:
                while True:
                    chunk = proc.stderr.readline()
                    if not chunk:
                        break
                    text = chunk.decode("utf-8", errors="replace").strip()
                    if text and len(stderr_buf) < 64:
                        stderr_buf.append(text)
            except Exception:
                pass

        threading.Thread(target=_read_stdout, name="nx-remoting-stdout", daemon=True).start()
        threading.Thread(target=_read_stderr, name="nx-remoting-stderr", daemon=True).start()
        self._remoting_proc = proc
        self._remoting_queue = out_queue
        self._remoting_key = key
        return proc, out_queue

    def _request_remoting_oneshot(
        self,
        command: list[str],
        encoded: bytes,
        effective_timeout: float,
    ) -> dict[str, Any]:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        try:
            completed = subprocess.run(
                command,
                input=encoded,
                capture_output=True,
                timeout=effective_timeout,
                check=False,
                creationflags=creationflags,
            )
        except subprocess.TimeoutExpired as exc:
            raise BridgeConnectionError(
                f"timed out waiting for NX remoting at {self.endpoint}"
            ) from exc
        except OSError as exc:
            raise BridgeConnectionError(
                f"failed to start NX remoting client {self.client_exe}: {exc}"
            ) from exc
        if completed.returncode != 0:
            detail = completed.stderr.decode("utf-8", errors="replace").strip()
            raise BridgeConnectionError(
                f"cannot reach the non-blocking NX bridge at {self.endpoint}; "
                "load NXMcPRemotingServer.dll in NX with Ctrl+U"
                + (f" ({detail})" if detail else "")
            )
        return self._decode_response(completed.stdout.strip())

    def _request_remoting_persistent(
        self,
        base_command: list[str],
        key: tuple[str, str, str, str, str],
        encoded: bytes,
        effective_timeout: float,
    ) -> dict[str, Any]:
        serve_command = [*base_command, "--serve-stdio"]
        with self._remoting_lock:
            for attempt in range(2):
                proc, out_queue = self._start_persistent_remoting_locked(serve_command, key)
                assert proc.stdin is not None
                try:
                    proc.stdin.write(encoded)
                    proc.stdin.flush()
                except (BrokenPipeError, OSError):
                    # Stale daemon died before accepting this request; respawn once cleanly.
                    self._reset_remoting_proc_locked()
                    if attempt == 0:
                        continue
                    raise BridgeConnectionError(
                        f"NX remoting helper pipe closed before sending request to {self.endpoint}"
                    )

                try:
                    raw_line = out_queue.get(timeout=effective_timeout)
                except queue.Empty as exc:
                    self._reset_remoting_proc_locked()
                    raise BridgeConnectionError(
                        f"timed out waiting for NX remoting at {self.endpoint}"
                    ) from exc

                if raw_line is None:
                    detail = " | ".join(self._remoting_stderr[-4:]).strip()
                    self._reset_remoting_proc_locked()
                    # Graceful fallback if an older binary ignores/rejects --serve-stdio
                    if "serve-stdio" in detail.lower() or "stdin did not contain" in detail.lower():
                        self._persistent_supported = False
                        return self._request_remoting_oneshot(base_command, encoded, effective_timeout)
                    raise BridgeConnectionError(
                        f"cannot reach the non-blocking NX bridge at {self.endpoint}; "
                        "load NXMcPRemotingServer.dll in NX with Ctrl+U"
                        + (f" ({detail})" if detail else "")
                    )

                message = self._decode_response(raw_line.strip())
                if message.get("transport_error") is True:
                    err = message.get("error")
                    detail = (
                        str(err.get("message"))
                        if isinstance(err, dict) and err.get("message")
                        else str(err or "")
                    )
                    raise BridgeConnectionError(
                        f"cannot reach the non-blocking NX bridge at {self.endpoint}; "
                        "load NXMcPRemotingServer.dll in NX with Ctrl+U"
                        + (f" ({detail})" if detail else "")
                    )
                return message

            raise BridgeConnectionError(
                f"failed to communicate with persistent NX remoting helper at {self.endpoint}"
            )

    @property
    def endpoint(self) -> str:
        if self.transport == "remoting":
            return f"http://{self.host}:{self.remoting_port}/NXOpenSession"
        return f"{self.host}:{self.port}"

    def _decode_response(self, data: bytes) -> dict[str, Any]:
        if len(data) > self.max_response_bytes:
            raise BridgeProtocolError(
                f"bridge response exceeded {self.max_response_bytes} bytes"
            )
        try:
            message = json.loads(data.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BridgeProtocolError(f"bridge returned invalid UTF-8 JSON: {exc}") from exc
        if not isinstance(message, dict):
            raise BridgeProtocolError("bridge response must be a JSON object")
        return message

    def _read_response(self, sock: socket.socket) -> dict[str, Any]:
        data = bytearray()
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                raise BridgeProtocolError("socket closed before a complete response was received")
            newline = chunk.find(b"\n")
            data.extend(chunk if newline < 0 else chunk[:newline])
            if len(data) > self.max_response_bytes:
                raise BridgeProtocolError(
                    f"bridge response exceeded {self.max_response_bytes} bytes"
                )
            if newline >= 0:
                break
        return self._decode_response(bytes(data))

    def _request_remoting(
        self,
        encoded: bytes,
        effective_timeout: float,
        operations_path: Path | None = None,
        class_name: str | None = None,
        method_name: str = "handle",
    ) -> dict[str, Any]:
        if not self.client_exe.is_file():
            raise BridgeConnectionError(
                f"NX remoting client is not built: {self.client_exe}; run "
                "dotnet_bridge\\build_bridge.ps1"
            )
        target_path = operations_path or self.operations_path
        if not target_path.is_file():
            raise BridgeConnectionError(
                f"NX remoting operations file is missing: {target_path}"
            )
        if not self.nxopen_path.is_file():
            raise BridgeConnectionError(
                "NXOpen.dll was not found; set UGII_BASE_DIR or NX_MCP_NXOPEN_DLL"
            )
        command = [
            str(self.client_exe),
            "--url",
            self.endpoint,
            "--nxopen",
            str(self.nxopen_path),
            "--ops",
            str(target_path),
        ]
        if class_name:
            command.extend(["--class", class_name, "--method", method_name])
        if self._persistent_enabled and self._persistent_supported:
            key = (
                self.endpoint,
                str(self.nxopen_path),
                str(target_path),
                class_name or "",
                method_name,
            )
            return self._request_remoting_persistent(command, key, encoded, effective_timeout)
        return self._request_remoting_oneshot(command, encoded, effective_timeout)

    def request(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        if not isinstance(method, str) or not method.strip():
            raise ValueError("method must be a non-empty string")
        if params is not None and not isinstance(params, dict):
            raise ValueError("params must be an object")
        effective_timeout = self.timeout if timeout is None else float(timeout)
        if effective_timeout <= 0:
            raise ValueError("timeout must be greater than zero")

        forwarded_params: dict[str, Any] = {**(params or {}), "timeout": effective_timeout}
        if self.workspace_dir and "_workspace" not in forwarded_params:
            forwarded_params["_workspace"] = os.path.abspath(self.workspace_dir)
        if self.postprocess_authorized and "_postprocess_authorized" not in forwarded_params:
            forwarded_params["_postprocess_authorized"] = True

        request_id = str(uuid.uuid4())
        payload: dict[str, Any] = {
            "id": request_id,
            "method": method,
            "params": forwarded_params,
        }
        if self.token:
            payload["token"] = self.token
        encoded = json.dumps(
            payload, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8") + b"\n"

        if self.transport == "remoting":
            response = self._request_remoting(encoded, effective_timeout)
        else:
            try:
                with socket.create_connection(
                    (self.host, self.port), timeout=effective_timeout
                ) as sock:
                    sock.settimeout(effective_timeout)
                    sock.sendall(encoded)
                    response = self._read_response(sock)
            except (socket.timeout, TimeoutError) as exc:
                raise BridgeConnectionError(
                    f"timed out waiting for the NX bridge at {self.endpoint}; NX may be busy"
                ) from exc
            except OSError as exc:
                raise BridgeConnectionError(
                    f"cannot reach the legacy NX TCP bridge at {self.endpoint} ({exc})"
                ) from exc

        if response.get("id") != request_id:
            raise BridgeProtocolError("NX bridge returned a mismatched response id")
        if response.get("ok") is not True:
            error = response.get("error")
            if isinstance(error, dict):
                raise BridgeRemoteError(
                    str(error.get("message") or "NX operation failed"),
                    str(error.get("type")) if error.get("type") else None,
                )
            raise BridgeRemoteError(str(error or "NX operation failed"))
        result = response.get("result")
        if not isinstance(result, dict):
            raise BridgeProtocolError("NX bridge returned an invalid result envelope")
        return result
