"""Focused process cleanup and resource-limit tests for SandboxRunner."""

import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1] / "service" / "deep_research_v2"
sys.path.insert(0, str(ROOT))

from execution import SandboxRunner  # noqa: E402
from execution import _worker  # noqa: E402
from execution import sandbox_runner as runner_module  # noqa: E402


class SandboxResourceLimitTests(unittest.TestCase):
    def test_worker_configures_memory_cpu_and_core_limits(self):
        with mock.patch.object(_worker.resource, "setrlimit") as setrlimit:
            _worker._apply_resource_limits(memory_mb=768, cpu_seconds=4)

        self.assertEqual(
            setrlimit.call_args_list,
            [
                mock.call(
                    _worker.resource.RLIMIT_AS,
                    (768 * 1024 * 1024, 768 * 1024 * 1024),
                ),
                mock.call(_worker.resource.RLIMIT_CPU, (4, 5)),
                mock.call(_worker.resource.RLIMIT_CORE, (0, 0)),
            ],
        )


class SandboxProcessCleanupTests(unittest.IsolatedAsyncioTestCase):
    async def test_cpu_limit_terminates_busy_worker_before_wall_timeout(self):
        result = await SandboxRunner(
            timeout_seconds=4,
            cpu_seconds=1,
        ).execute("while True:\n    pass")

        self.assertFalse(result["success"])
        self.assertFalse(result["timed_out"])
        self.assertIn("SIGXCPU", result["error"])

    async def test_cancellation_reaps_worker_and_removes_temp_directory(self):
        real_create_subprocess = asyncio.create_subprocess_exec
        captured = {}

        async def recording_create_subprocess(*args, **kwargs):
            process = await real_create_subprocess(*args, **kwargs)
            captured["process"] = process
            return process

        with tempfile.TemporaryDirectory() as temp_root:
            root = Path(temp_root)
            runner = SandboxRunner(
                temp_root=root,
                timeout_seconds=10,
                cpu_seconds=5,
            )
            with mock.patch.object(
                runner_module.asyncio,
                "create_subprocess_exec",
                side_effect=recording_create_subprocess,
            ):
                execution = asyncio.create_task(
                    runner.execute("while True:\n    pass")
                )
                while "process" not in captured:
                    await asyncio.sleep(0)
                execution.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await execution

            remaining = list(root.iterdir())

        self.assertIsNotNone(captured["process"].returncode)
        self.assertEqual(remaining, [])


if __name__ == "__main__":
    unittest.main()
