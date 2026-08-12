"""Process-isolated restricted Python runner used by CodeWizard.

This module governs process lifetime and resources.  It deliberately does not
claim to be a hostile-code security boundary: the worker shares the host kernel
and filesystem namespace with the API process.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import sys
import tempfile
from pathlib import Path
from typing import Any, BinaryIO, Dict, Optional, Tuple


DEFAULT_TIMEOUT_SECONDS = 10.0
DEFAULT_MEMORY_MB = 2048
DEFAULT_CPU_SECONDS = 5
MAX_STDOUT_BYTES = 1024 * 1024
MAX_STDERR_BYTES = 1024 * 1024

_MAX_RESULT_BYTES = 64 * 1024
_READ_CHUNK_BYTES = 64 * 1024


class SandboxRunner:
    """Execute one code snippet in a short-lived restricted worker process."""

    def __init__(
        self,
        *,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        memory_mb: int = DEFAULT_MEMORY_MB,
        cpu_seconds: int = DEFAULT_CPU_SECONDS,
        max_stdout_bytes: int = MAX_STDOUT_BYTES,
        max_stderr_bytes: int = MAX_STDERR_BYTES,
        worker_path: Optional[Path] = None,
        temp_root: Optional[Path] = None,
    ) -> None:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if memory_mb <= 0:
            raise ValueError("memory_mb must be positive")
        if cpu_seconds <= 0:
            raise ValueError("cpu_seconds must be positive")
        if max_stdout_bytes < 0 or max_stderr_bytes < 0:
            raise ValueError("output limits must not be negative")

        self.timeout_seconds = float(timeout_seconds)
        self.memory_mb = int(memory_mb)
        self.cpu_seconds = int(cpu_seconds)
        self.max_stdout_bytes = int(max_stdout_bytes)
        self.max_stderr_bytes = int(max_stderr_bytes)
        self.worker_path = worker_path or Path(__file__).with_name("_worker.py")
        self.temp_root = temp_root
        self.logger = logging.getLogger(f"{__name__}.SandboxRunner")

    async def execute(
        self,
        code: str,
        *,
        timeout_seconds: Optional[float] = None,
        memory_mb: Optional[int] = None,
        cpu_seconds: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Run code and return a CodeWizard-compatible structured result."""
        effective_timeout = self._positive_value(
            timeout_seconds, self.timeout_seconds, "timeout_seconds"
        )
        effective_memory = int(
            self._positive_value(memory_mb, self.memory_mb, "memory_mb")
        )
        effective_cpu = int(
            self._positive_value(cpu_seconds, self.cpu_seconds, "cpu_seconds")
        )

        with tempfile.TemporaryDirectory(
            prefix="deep-research-sandbox-",
            dir=str(self.temp_root) if self.temp_root else None,
        ) as temp_dir:
            return await self._execute_in_directory(
                str(code),
                Path(temp_dir),
                effective_timeout,
                effective_memory,
                effective_cpu,
            )

    @staticmethod
    def _positive_value(
        value: Optional[float], default: float, field_name: str
    ) -> float:
        effective = default if value is None else value
        if effective <= 0:
            raise ValueError(f"{field_name} must be positive")
        return float(effective)

    async def _execute_in_directory(
        self,
        code: str,
        working_directory: Path,
        timeout_seconds: float,
        memory_mb: int,
        cpu_seconds: int,
    ) -> Dict[str, Any]:
        result_read_fd, result_write_fd = os.pipe()
        process: Optional[asyncio.subprocess.Process] = None
        stdout_task: Optional[asyncio.Task[Tuple[str, bool]]] = None
        stderr_task: Optional[asyncio.Task[Tuple[str, bool]]] = None
        result_task: Optional[asyncio.Task[bytes]] = None
        timed_out = False

        command = (
            sys.executable,
            "-I",
            "-B",
            str(self.worker_path),
            "--result-fd",
            str(result_write_fd),
            "--memory-mb",
            str(memory_mb),
            "--cpu-seconds",
            str(cpu_seconds),
        )

        try:
            process = await asyncio.create_subprocess_exec(
                *command,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=str(working_directory),
                env=self._build_worker_environment(working_directory),
                start_new_session=True,
                pass_fds=(result_write_fd,),
            )
            os.close(result_write_fd)
            result_write_fd = -1

            assert process.stdin is not None
            assert process.stdout is not None
            assert process.stderr is not None
            process.stdin.write(code.encode("utf-8"))
            await process.stdin.drain()
            process.stdin.close()
            stdout_task = asyncio.create_task(
                self._read_limited_stream(
                    process.stdout, self.max_stdout_bytes
                )
            )
            stderr_task = asyncio.create_task(
                self._read_limited_stream(
                    process.stderr, self.max_stderr_bytes
                )
            )
            result_file = os.fdopen(result_read_fd, "rb", buffering=0)
            result_read_fd = -1
            result_task = asyncio.create_task(
                asyncio.to_thread(self._read_result_pipe, result_file)
            )

            try:
                await asyncio.wait_for(
                    process.wait(), timeout=timeout_seconds
                )
            except asyncio.TimeoutError:
                timed_out = True
                self.logger.warning(
                    "Sandbox worker timed out after %.3f seconds (pid=%s)",
                    timeout_seconds,
                    process.pid,
                )
                await asyncio.shield(self._terminate_and_reap(process))
            except asyncio.CancelledError:
                self.logger.info(
                    "Sandbox execution cancelled; terminating worker pid=%s",
                    process.pid,
                )
                await asyncio.shield(self._terminate_and_reap(process))
                raise
            finally:
                if process.returncode is None:
                    await asyncio.shield(self._terminate_and_reap(process))

            stdout, output_truncated = await stdout_task
            stderr, stderr_truncated = await stderr_task
            result_payload = await result_task
            return self._build_result(
                process=process,
                result_payload=result_payload,
                stdout=stdout,
                stderr=stderr,
                timed_out=timed_out,
                timeout_seconds=timeout_seconds,
                output_truncated=output_truncated,
                stderr_truncated=stderr_truncated,
            )
        except asyncio.CancelledError:
            if process is not None and process.returncode is None:
                await asyncio.shield(self._terminate_and_reap(process))
            raise
        except Exception:
            self.logger.exception("Failed to start or manage sandbox worker")
            if process is not None and process.returncode is None:
                await asyncio.shield(self._terminate_and_reap(process))
            return self._failure_result(
                "Sandbox worker could not be started or managed"
            )
        finally:
            if result_write_fd >= 0:
                os.close(result_write_fd)
            if result_read_fd >= 0:
                os.close(result_read_fd)
            await self._settle_tasks(stdout_task, stderr_task, result_task)

    @staticmethod
    async def _settle_tasks(
        *tasks: Optional[asyncio.Task[Any]],
    ) -> None:
        active_tasks = [task for task in tasks if task is not None]
        if not active_tasks:
            return
        for task in active_tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*active_tasks, return_exceptions=True)

    @staticmethod
    async def _read_limited_stream(
        stream: asyncio.StreamReader, limit: int
    ) -> Tuple[str, bool]:
        kept = bytearray()
        truncated = False
        while True:
            chunk = await stream.read(_READ_CHUNK_BYTES)
            if not chunk:
                break
            remaining = limit - len(kept)
            if remaining > 0:
                kept.extend(chunk[:remaining])
            if len(chunk) > max(remaining, 0):
                truncated = True
        return kept.decode("utf-8", errors="replace"), truncated

    @staticmethod
    def _read_result_pipe(result_file: BinaryIO) -> bytes:
        try:
            payload = result_file.read(_MAX_RESULT_BYTES + 1)
            if len(payload) > _MAX_RESULT_BYTES:
                return b""
            return payload
        finally:
            result_file.close()

    @staticmethod
    async def _terminate_and_reap(
        process: asyncio.subprocess.Process,
    ) -> None:
        if process.returncode is None:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        await process.wait()

    @staticmethod
    def _build_worker_environment(working_directory: Path) -> Dict[str, str]:
        """Construct a minimal environment without inheriting backend secrets."""
        environment = {
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "HOME": str(working_directory),
            "TMPDIR": str(working_directory),
            "MPLCONFIGDIR": str(working_directory / ".matplotlib"),
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUNBUFFERED": "1",
            "OPENBLAS_NUM_THREADS": "1",
            "OMP_NUM_THREADS": "1",
            "MKL_NUM_THREADS": "1",
            "NUMEXPR_NUM_THREADS": "1",
            "VECLIB_MAXIMUM_THREADS": "1",
        }
        for locale_name in ("LANG", "LC_ALL", "LC_CTYPE", "TZ"):
            locale_value = os.environ.get(locale_name)
            if locale_value:
                environment[locale_name] = locale_value
        return environment

    def _build_result(
        self,
        *,
        process: asyncio.subprocess.Process,
        result_payload: bytes,
        stdout: str,
        stderr: str,
        timed_out: bool,
        timeout_seconds: float,
        output_truncated: bool,
        stderr_truncated: bool,
    ) -> Dict[str, Any]:
        common = {
            "output": stdout,
            "charts": [],
            "timed_out": timed_out,
            "output_truncated": output_truncated,
            "stderr_truncated": stderr_truncated,
        }
        if timed_out:
            return {
                "success": False,
                "error": (
                    f"Execution timed out after {timeout_seconds:g} seconds"
                ),
                **common,
            }

        worker_result: Optional[Dict[str, Any]] = None
        if result_payload:
            try:
                decoded = json.loads(result_payload.decode("utf-8"))
                if isinstance(decoded, dict):
                    worker_result = decoded
            except (UnicodeDecodeError, json.JSONDecodeError):
                self.logger.warning(
                    "Sandbox worker returned an invalid result payload"
                )

        if worker_result is None:
            error = self._unexpected_exit_message(process.returncode)
            self.logger.warning(
                "Sandbox worker failed without a result: %s", error
            )
            return {"success": False, "error": error, **common}

        success = bool(worker_result.get("success"))
        error = worker_result.get("error")
        if not success and not error:
            error = "Sandbox worker reported an unspecified execution failure"
        elif success and stderr:
            error = stderr

        if not success:
            self.logger.info("Sandbox worker runtime error: %s", error)
        return {
            "success": success,
            "error": error,
            **common,
        }

    @staticmethod
    def _unexpected_exit_message(returncode: Optional[int]) -> str:
        if returncode is None:
            return "Sandbox worker did not report a result"
        if returncode < 0:
            signal_number = -returncode
            try:
                signal_name = signal.Signals(signal_number).name
            except ValueError:
                signal_name = f"signal {signal_number}"
            return f"Sandbox worker terminated unexpectedly ({signal_name})"
        return f"Sandbox worker exited unexpectedly (exit code {returncode})"

    @staticmethod
    def _failure_result(error: str) -> Dict[str, Any]:
        return {
            "success": False,
            "output": "",
            "error": error,
            "charts": [],
            "timed_out": False,
            "output_truncated": False,
            "stderr_truncated": False,
        }
