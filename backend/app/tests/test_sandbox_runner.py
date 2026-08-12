"""Tests for the process-isolated CodeWizard execution backend."""

import asyncio
import importlib.util
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1] / "service" / "deep_research_v2"
sys.path.insert(0, str(ROOT))

from execution import SandboxRunner  # noqa: E402
from execution import sandbox_runner as runner_module  # noqa: E402


class SandboxRunnerTests(unittest.IsolatedAsyncioTestCase):
    async def test_normal_code_and_charts_contract(self):
        result = await SandboxRunner(timeout_seconds=2).execute(
            "print('hello')"
        )

        self.assertTrue(result["success"], result)
        self.assertIn("hello", result["output"])
        self.assertEqual(result["charts"], [])
        self.assertFalse(result["timed_out"])

    async def test_math_import_and_output(self):
        result = await SandboxRunner(timeout_seconds=2).execute(
            "import math\nprint(math.sqrt(81))"
        )

        self.assertTrue(result["success"], result)
        self.assertEqual(result["output"].strip(), "9.0")

    @unittest.skipUnless(
        importlib.util.find_spec("pandas")
        and importlib.util.find_spec("numpy"),
        "pandas/numpy are not installed in this test interpreter",
    )
    async def test_pandas_and_numpy_are_available(self):
        result = await SandboxRunner(timeout_seconds=5).execute(
            "import pandas as pd\n"
            "import numpy as np\n"
            "series = pd.Series(np.array([1, 2, 3]))\n"
            "print(int(series.sum()))"
        )

        self.assertTrue(result["success"], result)
        self.assertEqual(result["output"].strip(), "6")

    async def test_non_whitelisted_import_is_rejected(self):
        result = await SandboxRunner(timeout_seconds=2).execute("import os")

        self.assertFalse(result["success"])
        self.assertIn("not allowed", result["error"])

    async def test_open_is_disabled(self):
        result = await SandboxRunner(timeout_seconds=2).execute(
            "open('sandbox-test.txt', 'w')"
        )

        self.assertFalse(result["success"])
        self.assertIn("open() is disabled", result["error"])

    async def test_runtime_exception_is_observable(self):
        result = await SandboxRunner(timeout_seconds=2).execute("1 / 0")

        self.assertFalse(result["success"])
        self.assertIn("ZeroDivisionError", result["error"])

    async def test_syntax_error_is_observable(self):
        result = await SandboxRunner(timeout_seconds=2).execute("if True print(1)")

        self.assertFalse(result["success"])
        self.assertIn("SyntaxError", result["error"])

    async def test_timeout_kills_and_reaps_worker(self):
        real_create_subprocess = asyncio.create_subprocess_exec
        captured = {}

        async def recording_create_subprocess(*args, **kwargs):
            process = await real_create_subprocess(*args, **kwargs)
            captured["process"] = process
            return process

        runner = SandboxRunner(
            timeout_seconds=0.4,
            cpu_seconds=3,
        )
        started = time.monotonic()
        with mock.patch.object(
            runner_module.asyncio,
            "create_subprocess_exec",
            side_effect=recording_create_subprocess,
        ):
            result = await runner.execute("while True:\n    pass")

        self.assertFalse(result["success"])
        self.assertTrue(result["timed_out"])
        self.assertIn("timed out", result["error"])
        self.assertLess(time.monotonic() - started, 3)
        self.assertIsNotNone(captured["process"].returncode)

    async def test_stdout_and_stderr_are_bounded_while_streaming(self):
        runner = SandboxRunner(
            timeout_seconds=2,
            max_stdout_bytes=1024,
            max_stderr_bytes=512,
        )
        result = await runner.execute(
            "print('x' * 4096)\n"
            "print('e' * 2048, file=collections._sys.stderr)"
        )

        self.assertTrue(result["success"], result)
        self.assertTrue(result["output_truncated"])
        self.assertTrue(result["stderr_truncated"])
        self.assertLessEqual(len(result["output"].encode()), 1024)
        self.assertLessEqual(len(result["error"].encode()), 512)

    async def test_worker_abnormal_exit_is_structured_failure(self):
        with tempfile.TemporaryDirectory() as temp_root:
            crash_worker = Path(temp_root) / "crash_worker.py"
            crash_worker.write_text(
                "import os\nos._exit(17)\n", encoding="utf-8"
            )
            runner = SandboxRunner(
                worker_path=crash_worker,
                temp_root=Path(temp_root),
                timeout_seconds=2,
            )
            result = await runner.execute("print('never runs')")

        self.assertFalse(result["success"])
        self.assertIn("exit code 17", result["error"])

    async def test_execution_directory_is_removed(self):
        with tempfile.TemporaryDirectory() as temp_root:
            root = Path(temp_root)
            result = await SandboxRunner(temp_root=root).execute(
                "print('done')"
            )
            remaining = list(root.iterdir())

        self.assertTrue(result["success"], result)
        self.assertEqual(remaining, [])

    async def test_parent_secret_is_not_inherited(self):
        secret_name = "SECRET_TEST_VALUE"
        with mock.patch.dict(os.environ, {secret_name: "fake-secret"}):
            result = await SandboxRunner(timeout_seconds=2).execute(
                "environment = collections._sys.modules['os'].environ\n"
                f"print(environment.get('{secret_name}', 'missing'))"
            )

        self.assertTrue(result["success"], result)
        self.assertEqual(result["output"].strip(), "missing")
        self.assertNotIn("fake-secret", result["output"])


if __name__ == "__main__":
    unittest.main()
