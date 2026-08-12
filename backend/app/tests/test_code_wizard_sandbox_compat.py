"""Compatibility tests between CodeWizard repair logic and SandboxRunner."""

import logging
import unittest

from app.tests.test_code_wizard import STATE, WIZARD


class _SequencedRunner:
    def __init__(self):
        self.codes = []

    async def execute(self, code):
        self.codes.append(code)
        if len(self.codes) == 1:
            return {
                "success": False,
                "output": "partial output",
                "error": "ZeroDivisionError: division by zero",
                "charts": [],
            }
        return {
            "success": True,
            "output": "fixed output",
            "error": None,
            "charts": [],
        }


class CodeWizardSandboxCompatibilityTests(unittest.IsolatedAsyncioTestCase):
    async def test_runner_failure_still_enters_self_correction(self):
        wizard = WIZARD.CodeWizard.__new__(WIZARD.CodeWizard)
        wizard.logger = logging.getLogger("test.CodeWizard.sandbox")
        wizard.name = "CodeWizard"
        wizard.sandbox_runner = _SequencedRunner()
        wizard.add_message = lambda _state, _event, _content: None
        wizard._save_debug_log = lambda _step, _content: None
        wizard._clean_code = lambda code: code

        repairs = []

        async def fake_fix(code, error, stdout):
            repairs.append((code, error, stdout))
            return {
                "fixed_code": "print('fixed')",
                "fix_description": "avoid division by zero",
            }

        wizard._fix_code = fake_fix
        state = STATE.create_initial_state("query", "session")

        result = await wizard._execute_with_self_correction(
            "print(1 / 0)", state, max_retries=1
        )

        self.assertTrue(result["success"])
        self.assertEqual(result["output"], "fixed output")
        self.assertEqual(result["charts"], [])
        self.assertEqual(result["retries"], 1)
        self.assertEqual(
            wizard.sandbox_runner.codes,
            ["print(1 / 0)", "print('fixed')"],
        )
        self.assertEqual(repairs[0][2], "partial output")
        self.assertIn("ZeroDivisionError", repairs[0][1])


if __name__ == "__main__":
    unittest.main()
