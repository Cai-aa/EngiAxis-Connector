"""Access Creo's standard assembly skeleton through the local Toolkit helper."""

import atexit
import json
import os
import queue
import subprocess
import threading
from contextlib import suppress
from functools import partial
from pathlib import Path

from .catalog import binding
from .creoson import CreosonError

_ORIG_SUBPROCESS_RUN = subprocess.run
_DEFAULT_DAEMON_IDLE_SEC = 900.0


class _ServeUnsupportedError(RuntimeError):
    """Raised when an older creo_skeleton.exe does not implement persistent 'serve' mode."""


def _daemon_enabled() -> bool:
    raw = os.environ.get("CREO_TOOLKIT_DAEMON", "1").strip().lower()
    return raw not in {"0", "false", "no", "off"}


def _daemon_idle_timeout_sec() -> float:
    raw = os.environ.get("CREO_TOOLKIT_DAEMON_IDLE_SEC", "").strip()
    if not raw:
        return _DEFAULT_DAEMON_IDLE_SEC
    try:
        value = float(raw)
        return max(0.0, value)
    except ValueError:
        return _DEFAULT_DAEMON_IDLE_SEC


def _pump_stdout(stream, out_queue: "queue.Queue[bytes | None]") -> None:
    try:
        for raw_line in iter(stream.readline, b""):
            stripped = raw_line.strip()
            if stripped.startswith(b"{"):
                out_queue.put(stripped)
    except Exception:
        pass
    finally:
        out_queue.put(None)


def _drain_stderr(stream) -> None:
    try:
        while stream.read(4096):
            pass
    except Exception:
        pass


class _SkeletonDaemon:
    """Persistent JSON-Lines process wrapper around `creo_skeleton.exe serve`."""

    def __init__(self, runner: Path, env: dict):
        self.runner = runner
        self.env = dict(env)
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._queue: queue.Queue[bytes | None] | None = None
        self._idle_timer: threading.Timer | None = None
        self._handled_requests = 0

    def _cancel_idle_timer_locked(self) -> None:
        if self._idle_timer is not None:
            self._idle_timer.cancel()
            self._idle_timer = None

    def _schedule_idle_timer_locked(self) -> None:
        self._cancel_idle_timer_locked()
        idle_sec = _daemon_idle_timeout_sec()
        if idle_sec > 0:
            timer = threading.Timer(idle_sec, self.close)
            timer.daemon = True
            timer.start()
            self._idle_timer = timer

    def _kill_locked(self) -> None:
        self._cancel_idle_timer_locked()
        proc = self._proc
        self._proc = None
        self._queue = None
        self._handled_requests = 0
        if proc is None:
            return
        with suppress(Exception):
            if proc.stdin is not None:
                proc.stdin.close()
        with suppress(Exception):
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2.0)
        with suppress(Exception):
            if proc.stdout is not None:
                proc.stdout.close()
        with suppress(Exception):
            if proc.stderr is not None:
                proc.stderr.close()

    def _start_locked(self, *, timeout: float) -> None:
        self._kill_locked()
        try:
            proc = subprocess.Popen(
                [str(self.runner), "serve"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=self.env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as error:
            raise CreosonError("The local Creo Toolkit helper could not be started.") from error

        out_queue: queue.Queue[bytes | None] = queue.Queue()
        threading.Thread(target=_pump_stdout, args=(proc.stdout, out_queue), daemon=True).start()
        threading.Thread(target=_drain_stderr, args=(proc.stderr,), daemon=True).start()

        self._proc = proc
        self._queue = out_queue
        self._handled_requests = 0

        try:
            ready_line = out_queue.get(timeout=min(float(timeout), 25.0))
        except queue.Empty as error:
            self._kill_locked()
            raise CreosonError("Timed out waiting for the local Creo Toolkit helper to connect.") from error

        if ready_line is None:
            self._kill_locked()
            raise CreosonError("The local Creo Toolkit helper exited before signaling readiness.")

        try:
            ready = json.loads(ready_line)
        except ValueError as error:
            self._kill_locked()
            raise CreosonError("The local Creo Toolkit helper returned an invalid startup banner.") from error

        if isinstance(ready, dict) and ready.get("ok") is True and ready.get("ready") is True:
            return

        self._kill_locked()
        if isinstance(ready, dict) and ready.get("ok") is False and ready.get("stage") == "input":
            raise _ServeUnsupportedError("Toolkit helper does not support persistent 'serve' mode.")
        _parse_helper_reply(ready_line, writes=False)
        raise CreosonError("The local Creo Toolkit helper did not signal readiness.")

    def request(
        self,
        encoded: bytes,
        *,
        env: dict,
        writes: bool,
        timeout: int = 60,
        unknown_stages: tuple[str, ...] = (),
    ) -> dict:
        unknown = {"write_outcome": "unknown"} if writes else {}
        with self._lock:
            self.env = dict(env)
            self._cancel_idle_timer_locked()

            for attempt in range(2):
                was_reused = self._proc is not None and self._proc.poll() is None and self._handled_requests > 0
                if self._proc is None or self._proc.poll() is not None:
                    self._start_locked(timeout=timeout)

                proc = self._proc
                out_queue = self._queue
                assert proc is not None and proc.stdin is not None and out_queue is not None

                try:
                    proc.stdin.write(encoded + b"\n")
                    proc.stdin.flush()
                except (OSError, ValueError) as error:
                    self._kill_locked()
                    if attempt == 0 and was_reused:
                        continue
                    raise CreosonError(
                        "The local Creo Toolkit helper could not accept the request.", **unknown
                    ) from error

                try:
                    reply_line = out_queue.get(timeout=float(timeout))
                except queue.Empty as error:
                    self._kill_locked()
                    raise CreosonError(
                        "The local Creo Toolkit helper timed out waiting for a reply.", **unknown
                    ) from error

                if reply_line is None:
                    self._kill_locked()
                    if attempt == 0 and was_reused and not writes:
                        continue
                    raise CreosonError(
                        "The local Creo Toolkit helper did not return a usable result.", **unknown
                    )

                self._handled_requests += 1
                self._schedule_idle_timer_locked()
                return _parse_helper_reply(reply_line, writes=writes, unknown_stages=unknown_stages)

            raise CreosonError("The local Creo Toolkit helper did not return a usable result.", **unknown)

    def close(self) -> None:
        with self._lock:
            self._cancel_idle_timer_locked()
            proc = self._proc
            if proc is not None and proc.poll() is None:
                with suppress(Exception):
                    if proc.stdin is not None:
                        proc.stdin.write(b'{"op":"shutdown"}\n')
                        proc.stdin.flush()
                        proc.stdin.close()
                with suppress(Exception):
                    proc.wait(timeout=2.5)
            self._kill_locked()


_DAEMON_REGISTRY_LOCK = threading.Lock()
_DAEMONS: dict[str, _SkeletonDaemon] = {}
_LEGACY_RUNNERS: set[str] = set()


def _get_daemon(runner: Path, env: dict) -> _SkeletonDaemon:
    key = str(runner.resolve())
    with _DAEMON_REGISTRY_LOCK:
        daemon = _DAEMONS.get(key)
        if daemon is None:
            daemon = _SkeletonDaemon(runner, env)
            _DAEMONS[key] = daemon
        return daemon


def shutdown_daemons() -> None:
    with _DAEMON_REGISTRY_LOCK:
        daemons = list(_DAEMONS.values())
        _DAEMONS.clear()
    for daemon in daemons:
        with suppress(Exception):
            daemon.close()


atexit.register(shutdown_daemons)

ASSEMBLY = {"type": "string"}
TEMPLATE = {"type": "string"}
NAME = {"type": "string"}
ERRORS = {
    "connect": "Creo Toolkit could not attach to one existing session.",
    "assembly": "The named assembly is not available in the attached session.",
    "template": "The named template part is not available in the attached session.",
    "existing_skeleton": "The assembly already contains a different standard skeleton.",
    "preflight": "Creo Toolkit could not determine the assembly skeleton before creating it.",
    "create": "Creo Toolkit did not create the skeleton. Check the assembly state and Toolkit license.",
    "readback": "Creo Toolkit could not verify the native skeleton in the assembly.",
    "input": "The Toolkit helper rejected the requested model names.",
    "model": "The named model is not available in the attached session.",
    "create_body": "Creo Toolkit could not create the solid body.",
    "partition_body": "Creo could not split or trim the body with the supplied reference.",
    "shrinkwrap": "Creo could not create and verify a shrinkwrap part.",
    "shrinkwrap_readback": "Creo did not return any qualifying shrinkwrap geometry.",
    "reference": "Creo Toolkit could not resolve the requested model reference.",
    "section": "The 2D sketch section failed closure or solver validation.",
    "datum_plane_offset": "Creo Toolkit could not create the offset datum plane.",
    "extrude_init": "Creo Toolkit could not initialize the extrude sketch plane.",
    "extrude_extract": "Creo Toolkit could not extract the extrude element tree.",
    "extrude_create": "Creo Toolkit could not complete the extrude feature.",
    "pattern_create": "Creo Toolkit could not create the requested feature pattern.",
    "edge_round": "Creo Toolkit could not create the requested edge round.",
    "edge_chamfer": "Creo Toolkit could not create the requested edge chamfer.",
    "revolve_init": "Creo Toolkit could not initialize the revolve sketch plane.",
    "revolve_extract": "Creo Toolkit could not extract the revolve element tree.",
    "revolve_create": "Creo Toolkit could not complete the revolve feature.",
    "helical_sweep_param": "Creo Toolkit could not create or update the parametric helix driving parameters.",
    "helical_sweep_curve": "Creo Toolkit could not create the native helical datum curve trajectory.",
    "helical_sweep_init": "Creo Toolkit could not initialize the helical sweep feature.",
    "helical_sweep_extract": "Creo Toolkit could not extract the helical sweep element tree.",
    "helical_sweep_create": "Creo Toolkit could not complete the helical sweep feature.",
    "hole_create": "Creo Toolkit could not create the requested hole feature.",
    "assembly_cutout_init": "Creo Toolkit could not initialize the assembly cutout sketch plane.",
    "assembly_cutout_extract": "Creo Toolkit could not extract the assembly cutout element tree.",
    "assembly_cutout_create": "Creo Toolkit could not complete the assembly cutout feature.",
    "regenerate": "Creo regeneration failed after creating the feature.",
    "feature_failed": "The created feature is not active or failed regeneration.",
    "part_create": "Creo Toolkit could not create the new part.",
    "save": "Creo Toolkit could not save the model.",
    "drawing": "The requested Creo drawing is not loaded in the attached session.",
    "drawing_options": "Creo Toolkit rejected one of the drawing setup (.dtl) options.",
    "parent_view": "The requested parent drawing view was not found.",
    "datum_plane": "The requested cross-section datum plane was not found in the 3D model.",
    "xsec_create": "Creo Toolkit could not create the 3D planar cross-section.",
    "section_view_create": "Creo Toolkit could not create the projected section view.",
    "section_attach": "Creo Toolkit could not attach the 2D cross-section to the view.",
    "detail_view_create": "Creo Toolkit could not create the detail drawing view.",
    "note_create": "Creo Toolkit could not create the drawing detail note.",
    "gtol_create": "Creo Toolkit could not create the GD&T feature control frame.",
    "bom_create": "Creo Toolkit could not create the BOM drawing table.",
    "bom_template": "Creo Toolkit could not retrieve the BOM .tbl template.",
    "export_pdf": "Creo Toolkit PDF export failed.",
    "export_2d": "Creo Toolkit 2D DXF/DWG export failed.",
    "preview_sketch_frame": "Creo Toolkit could not evaluate the sketch plane coordinate frame.",
    "batch_step_failed": "A step inside the native Creo batch execution failed.",
}


def default_runner() -> Path | None:
    path = Path(__file__).resolve().parents[2] / "build" / "native" / "creo_skeleton.exe"
    if os.name == "nt" and path.is_file() and path.with_suffix(".json").is_file():
        return path
    return None


def _environment(runner: Path) -> dict:
    env = os.environ.copy()
    profile = runner.with_suffix(".json")
    if profile.is_file():
        try:
            message_exe = Path(json.loads(profile.read_text(encoding="utf-8-sig"))["pro_comm_msg_exe"])
            if not message_exe.is_absolute() or not message_exe.is_file():
                raise ValueError("Invalid Creo communication executable.")
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise CreosonError("The local Toolkit helper profile has an invalid Creo runtime path.") from error
        env["PRO_COMM_MSG_EXE"] = str(message_exe)
        env["PATH"] = os.pathsep.join((str(message_exe.parent), env.get("PATH", "")))
    return env


def helper_protocol(runner: Path | None) -> int:
    if runner is None:
        return 0
    try:
        profile = json.loads(runner.with_suffix(".json").read_text(encoding="utf-8-sig"))
        protocol = profile.get("protocol", 1)
        return protocol if type(protocol) is int else 0
    except (OSError, ValueError, AttributeError):
        return 0


def _parse_helper_reply(stdout: bytes, *, writes: bool, unknown_stages: tuple[str, ...] = ()) -> dict:
    try:
        reply = next(json.loads(line) for line in reversed(stdout.splitlines()) if line.startswith(b'{'))
    except (ValueError, StopIteration) as error:
        unknown = {"write_outcome": "unknown"} if writes else {}
        raise CreosonError("The local Creo Toolkit helper did not return a usable result.", **unknown) from error
    unknown = {"write_outcome": "unknown"} if writes else {}
    if not isinstance(reply, dict) or type(reply.get("ok")) is not bool:
        raise CreosonError("The local Creo Toolkit helper returned an invalid result.", **unknown)
    if not reply["ok"]:
        stage = reply.get("stage")
        stage = stage if isinstance(stage, str) else None
        details = {"stage": stage, "toolkit_code": reply.get("toolkit_code")}
        for extra in (
            "feature_id", "feature_status", "status_flags", "error_items",
            "failed_step_index", "failed_op", "completed_count", "completed_steps", "error",
        ):
            if extra in reply:
                details[extra] = reply[extra]
        if reply.get("created") is True:
            details["write_accepted"] = True
        elif writes and stage in unknown_stages:
            details["write_outcome"] = "unknown"
        message = reply.get("message")
        if not isinstance(message, str) or not message:
            message = ERRORS.get(stage, "Creo Toolkit could not complete the operation.")
        raise CreosonError(message, **details)
    return reply


def request(client, runner, arguments, *, writes):
    unknown = {"write_outcome": "unknown"} if writes else {}
    env = _environment(runner)
    try:
        with client.transaction:
            completed = subprocess.run([str(runner), *arguments], env=env, check=True, capture_output=True, timeout=25,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as error:
        raise CreosonError("The local Creo Toolkit helper did not return a usable result.", **unknown) from error
    return _parse_helper_reply(completed.stdout, writes=writes, unknown_stages=("partition_body",))


def _request_json_oneshot(
    client,
    runner,
    encoded: bytes,
    *,
    env: dict,
    writes: bool,
    timeout: int,
    unknown_stages: tuple[str, ...] = (),
) -> dict:
    unknown = {"write_outcome": "unknown"} if writes else {}
    try:
        if client is not None:
            with client.transaction:
                completed = subprocess.run(
                    [str(runner), "json"], input=encoded, env=env, check=True, capture_output=True,
                    timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
        else:
            completed = subprocess.run(
                [str(runner), "json"], input=encoded, env=env, check=True, capture_output=True,
                timeout=timeout, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
    except (OSError, subprocess.SubprocessError) as error:
        raise CreosonError("The local Creo Toolkit helper did not return a usable result.", **unknown) from error
    return _parse_helper_reply(completed.stdout, writes=writes, unknown_stages=unknown_stages)


def request_json(
    client,
    runner,
    payload: dict,
    *,
    writes: bool,
    timeout: int = 60,
    unknown_stages: tuple[str, ...] = (),
) -> dict:
    env = _environment(runner)
    try:
        encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError) as error:
        raise CreosonError("The modeling request contains non-serializable or non-finite values.") from error

    runner_key = str(Path(runner).resolve())
    use_daemon = (
        subprocess.run is _ORIG_SUBPROCESS_RUN
        and _daemon_enabled()
        and runner_key not in _LEGACY_RUNNERS
    )
    if use_daemon:
        daemon = _get_daemon(Path(runner), env)
        try:
            if client is not None:
                with client.transaction:
                    return daemon.request(
                        encoded, env=env, writes=writes, timeout=timeout, unknown_stages=unknown_stages,
                    )
            return daemon.request(
                encoded, env=env, writes=writes, timeout=timeout, unknown_stages=unknown_stages,
            )
        except _ServeUnsupportedError:
            with _DAEMON_REGISTRY_LOCK:
                _LEGACY_RUNNERS.add(runner_key)
                _DAEMONS.pop(runner_key, None)

    return _request_json_oneshot(
        client, runner, encoded, env=env, writes=writes, timeout=timeout, unknown_stages=unknown_stages,
    )


def _invoke(client, args, *, runner: Path, create: bool) -> dict:
    assembly = args["assembly"]
    payload: dict = {
        "op": "skeleton_create" if create else "skeleton_inspect",
        "assembly": Path(assembly).stem,
    }
    if create:
        payload["name"] = args["name"]
        if "template" in args:
            payload["template"] = Path(args["template"]).stem
    reply = request_json(client, runner, payload, writes=create)
    unknown = {"write_outcome": "unknown"} if create else {}
    present, created = reply.get("present"), reply.get("created")
    if type(present) is not bool or type(created) is not bool or (create and not present):
        raise CreosonError("The Toolkit helper did not confirm the skeleton state.", **unknown)
    result = {"assembly": assembly, "present": present, "created": created, "verified": True}
    if present:
        name = reply.get("skeleton")
        if not isinstance(name, str) or not name or (create and name.casefold() != args["name"].casefold()):
            raise CreosonError("The Toolkit readback did not identify the requested skeleton.", **unknown)
        result["skeleton"] = f"{name}.prt"
    return result


def tools(runner: Path | None) -> dict:
    if runner is None:
        return {}
    return {entry.tool.name: entry for entry in (
        binding("assembly_inspect_skeleton", "Read assembly standard skeleton.",
                partial(_invoke, runner=runner, create=False), {"assembly": ASSEMBLY}),
        binding("assembly_create_skeleton", "Create a standard skeleton in a loaded assembly.",
                partial(_invoke, runner=runner, create=True), {"assembly": ASSEMBLY, "name": NAME, "template": TEMPLATE},
                required=("assembly", "name"), writes=True),
    )}
