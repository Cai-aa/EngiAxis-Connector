"""Local, serialized CREOSON JSON API client."""

from __future__ import annotations

import json
import time
from contextlib import suppress
from http.client import BadStatusLine, CannotSendRequest, HTTPConnection, HTTPException, RemoteDisconnected
from threading import RLock
from urllib.parse import urlsplit

_KEEPALIVE_MAX_IDLE_SEC = 30.0


def _is_stale_session_error(message: str) -> bool:
    lower = message.casefold()
    if "not connected" in lower or "no session" in lower:
        return True
    if "session" in lower and any(
        token in lower for token in ("invalid", "expired", "closed", "not found", "missing", "terminated")
    ):
        return True
    return False


class CreosonError(RuntimeError):
    """A CREOSON transport, protocol, or application error."""

    def __init__(self, message: str, **details):
        super().__init__(message)
        self.details = details


class CreosonTransportError(CreosonError):
    """The response did not establish whether CREOSON completed a request."""


class CreosonClient:
    def __init__(self, url: str, timeout: float = 60, creo_version: int | None = None):
        endpoint = urlsplit(url)
        if (
            endpoint.scheme != "http"
            or endpoint.hostname not in {"127.0.0.1", "::1"}
            or endpoint.username is not None
            or endpoint.query
            or endpoint.fragment
            or not endpoint.path
        ):
            raise ValueError("Use a local CREOSON HTTP URL, e.g. http://127.0.0.1:9056/creoson.")
        self.host = endpoint.hostname
        self.port = endpoint.port or 80
        self.path = endpoint.path
        self.timeout = timeout
        self.creo_version = creo_version
        self._session_id = ""
        self._version_configured = False
        self._conn: HTTPConnection | None = None
        self._conn_last_used = 0.0
        self.transaction = RLock()

    def _close_connection(self) -> None:
        if self._conn is not None:
            with suppress(Exception):
                self._conn.close()
            self._conn = None
            self._conn_last_used = 0.0

    def _get_connection(self, effective_timeout: float) -> tuple[HTTPConnection, bool]:
        now = time.monotonic()
        if self._conn is not None and (now - self._conn_last_used) > _KEEPALIVE_MAX_IDLE_SEC:
            self._close_connection()
        if self._conn is not None:
            self._conn.timeout = effective_timeout
            if self._conn.sock is not None:
                with suppress(OSError):
                    self._conn.sock.settimeout(effective_timeout)
            return self._conn, True
        self._conn = HTTPConnection(self.host, self.port, timeout=effective_timeout)
        return self._conn, False

    def _request(
        self,
        command: str,
        function: str,
        data: dict | None = None,
        *,
        timeout: float | None = None,
        allow_reconnect_retry: bool = True,
    ) -> dict:
        request = {
            "sessionId": self._session_id,
            "command": command,
            "function": function,
            "data": data,
        }
        body = json.dumps(request, allow_nan=False, separators=(",", ":"))
        effective_timeout = timeout or self.timeout
        headers = {"Content-Type": "application/json", "Connection": "keep-alive"}

        for attempt in range(2):
            connection, reused = self._get_connection(effective_timeout)
            try:
                connection.request("POST", self.path, body, headers)
                response = connection.getresponse()
                raw = response.read()
                self._conn_last_used = time.monotonic()
                if response.will_close:
                    self._close_connection()
                if response.status != 200:
                    raise CreosonTransportError(
                        f"CREOSON {command}:{function} returned HTTP {response.status}."
                    )
                result = json.loads(raw)
                break
            except (RemoteDisconnected, BadStatusLine, CannotSendRequest, BrokenPipeError, ConnectionResetError) as error:
                self._close_connection()
                if reused and attempt == 0 and allow_reconnect_retry:
                    continue
                raise CreosonTransportError(
                    f"CREOSON transport error for {command}:{function} at {self.host}:{self.port}: {error}"
                ) from error
            except (OSError, HTTPException) as error:
                self._close_connection()
                raise CreosonTransportError(
                    f"CREOSON transport error for {command}:{function} at {self.host}:{self.port}: {error}"
                ) from error
            except ValueError as error:
                self._close_connection()
                raise CreosonTransportError(f"Invalid JSON from CREOSON {command}:{function}.") from error

        status = result.get("status") if isinstance(result, dict) else None
        if not isinstance(status, dict) or not isinstance(status.get("error"), bool):
            raise CreosonTransportError(f"Invalid status from CREOSON {command}:{function}.")
        if status["error"]:
            raise CreosonError(f"CREOSON {command}:{function}: {status.get('message', 'failed')}")
        return result

    def _ensure_session(self) -> None:
        if not self._session_id:
            session_id = self._request("connection", "connect").get("sessionId")
            if not isinstance(session_id, str) or not session_id:
                raise CreosonError("CREOSON did not return a session ID.")
            self._session_id = session_id
            self._version_configured = False

    def _configure_version_if_needed(self, version_sensitive: bool) -> None:
        if version_sensitive and self.creo_version is not None and self.creo_version >= 7 and not self._version_configured:
            self._request("creo", "set_creo_version", {"version": self.creo_version})
            self._version_configured = True

    def call(
        self, command: str, function: str, data: dict | None = None,
        *, write: bool = False, version_sensitive: bool = False, redact_error: bool = False,
    ) -> dict:
        with self.transaction:
            if version_sensitive and self.creo_version is None:
                raise CreosonError(
                    "This operation needs the connected Creo major version. "
                    "Start the MCP with --creo-version, for example --creo-version 13."
                )
            had_session = bool(self._session_id)
            self._ensure_session()
            self._configure_version_if_needed(version_sensitive)

            try:
                result = self._request(
                    command, function, data, allow_reconnect_retry=not write
                ).get("data")
            except CreosonTransportError as error:
                if write:
                    raise CreosonError(str(error), write_outcome="unknown") from error
                raise
            except CreosonError as error:
                if had_session and _is_stale_session_error(str(error)):
                    self._session_id = ""
                    self._version_configured = False
                    self._ensure_session()
                    self._configure_version_if_needed(version_sensitive)
                    try:
                        result = self._request(
                            command, function, data, allow_reconnect_retry=not write
                        ).get("data")
                    except CreosonTransportError as retry_error:
                        if write:
                            raise CreosonError(str(retry_error), write_outcome="unknown") from retry_error
                        raise
                    except CreosonError:
                        if redact_error:
                            raise CreosonError(f"CREOSON {command}:{function} rejected the request.") from None
                        raise
                else:
                    if redact_error:
                        raise CreosonError(f"CREOSON {command}:{function} rejected the request.") from None
                    raise
            if result is None and write:
                return {"write_accepted": True}
            if not isinstance(result, dict):
                details = {"write_accepted": True} if write else {}
                raise CreosonError(f"No data object from CREOSON {command}:{function}.", **details)
            if write:
                return {**result, "write_accepted": True}
            return result

    def is_creo_running(self) -> bool:
        with self.transaction:
            result = self._request("connection", "is_creo_running", timeout=min(5, self.timeout)).get("data")
            if not isinstance(result, dict) or not isinstance(result.get("running"), bool):
                raise CreosonError("CREOSON did not report its Creo connection state.")
            return result["running"]

    def close(self) -> None:
        with self.transaction:
            try:
                if self._session_id:
                    try:
                        with suppress(CreosonError):
                            self._request("connection", "disconnect", timeout=min(5, self.timeout))
                    finally:
                        self._session_id = ""
                        self._version_configured = False
            finally:
                self._close_connection()
