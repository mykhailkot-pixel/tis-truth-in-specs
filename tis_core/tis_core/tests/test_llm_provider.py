import json
import subprocess
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from tis_core.llm import (
    CopilotCLIEmptyResponseError,
    CopilotCLIExecutableNotFoundError,
    CopilotCLIProcessError,
    CopilotCLITimeoutError,
    CopilotCLIProvider,
    LLMProvider,
)


class CopilotCLIProviderTests(unittest.TestCase):
    @patch("tis_core.llm.copilot_cli.subprocess.run")
    def test_successful_response_returns_generated_text(self, run_process) -> None:
        run_process.return_value = subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout="Generated answer.\n",
            stderr="",
        )
        provider = CopilotCLIProvider()
        prompt = "  Write a short answer.\n"

        self.assertIsInstance(provider, LLMProvider)
        self.assertEqual(provider.generate(prompt), "Generated answer.")
        command = run_process.call_args.args[0]
        self.assertEqual(command[0], "copilot")
        self.assertEqual(command[-2:], ["--prompt", prompt])
        self.assertIn("--silent", command)
        self.assertIn("--no-auto-update", command)
        self.assertEqual(run_process.call_args.kwargs["stdin"], subprocess.DEVNULL)
        self.assertEqual(run_process.call_args.kwargs["timeout"], 120.0)

    @patch("tis_core.llm.copilot_cli.subprocess.run")
    def test_missing_executable_has_a_specific_error(self, run_process) -> None:
        run_process.side_effect = FileNotFoundError("copilot")
        provider = CopilotCLIProvider(executable_path="missing-copilot")

        with self.assertRaisesRegex(
            CopilotCLIExecutableNotFoundError, "missing-copilot"
        ):
            provider.generate("Prompt")

    @patch("tis_core.llm.copilot_cli.subprocess.run")
    def test_nonzero_exit_code_includes_stderr(self, run_process) -> None:
        run_process.return_value = subprocess.CompletedProcess(
            args=[],
            returncode=7,
            stdout="",
            stderr="authentication failed",
        )

        with self.assertRaises(CopilotCLIProcessError) as raised:
            CopilotCLIProvider().generate("Prompt")

        self.assertEqual(raised.exception.returncode, 7)
        self.assertIn("authentication failed", str(raised.exception))

    @patch("tis_core.llm.copilot_cli.subprocess.run")
    def test_execution_timeout_has_a_specific_error(self, run_process) -> None:
        run_process.side_effect = subprocess.TimeoutExpired(
            cmd="copilot", timeout=3, stderr="still working"
        )

        with self.assertRaisesRegex(CopilotCLITimeoutError, "3-second timeout"):
            CopilotCLIProvider(timeout=3).generate("Prompt")

    @patch("tis_core.llm.copilot_cli.subprocess.run")
    def test_empty_response_is_not_returned_as_success(self, run_process) -> None:
        run_process.return_value = subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout=" \n",
            stderr="",
        )

        with self.assertRaises(CopilotCLIEmptyResponseError):
            CopilotCLIProvider().generate("Prompt")

    @patch("tis_core.llm.copilot_cli.subprocess.run")
    def test_custom_executable_path_is_used(self, run_process) -> None:
        run_process.return_value = subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout="Answer",
            stderr="",
        )
        executable = Path("tools") / "copilot-custom.exe"

        CopilotCLIProvider(executable_path=executable).generate("Prompt")

        self.assertEqual(
            run_process.call_args.args[0][0],
            str(executable),
        )

    @patch("tis_core.llm.copilot_cli.subprocess.run")
    def test_model_selection_uses_supported_model_flag(self, run_process) -> None:
        run_process.return_value = subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout="Answer",
            stderr="",
        )

        CopilotCLIProvider(model="gpt-5.6-sol").generate("Prompt")

        command = run_process.call_args.args[0]
        model_index = command.index("--model")
        self.assertEqual(command[model_index + 1], "gpt-5.6-sol")

    def test_ai_credits_are_aggregated_from_usage_files(self) -> None:
        usage_values = [750_000_000, 1_250_000_000]

        def complete_call(command, **kwargs):
            self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
            usage_path = Path(
                command[command.index("--usage-output-file") + 1]
            )
            usage_path.write_text(
                json.dumps({"totalNanoAiu": usage_values.pop(0)}),
                encoding="utf-8",
            )
            return subprocess.CompletedProcess(
                args=command,
                returncode=0,
                stdout="Answer",
                stderr="",
            )

        with patch(
            "tis_core.llm.copilot_cli.subprocess.run",
            side_effect=complete_call,
        ):
            provider = CopilotCLIProvider()
            provider.generate("First prompt")
            provider.generate("Second prompt")

        self.assertEqual(provider.ai_credits_used, Decimal("2"))
        self.assertEqual(provider.usage_call_count, 2)
        self.assertEqual(provider.usage_unavailable_call_count, 0)
        self.assertTrue(provider.usage_complete)

    def test_missing_usage_report_is_marked_unavailable(self) -> None:
        with patch(
            "tis_core.llm.copilot_cli.subprocess.run",
            return_value=subprocess.CompletedProcess(
                args=[],
                returncode=0,
                stdout="Answer",
                stderr="",
            ),
        ):
            provider = CopilotCLIProvider()
            provider.generate("Prompt")

        self.assertEqual(provider.ai_credits_used, Decimal("0"))
        self.assertFalse(provider.usage_complete)
        self.assertEqual(provider.usage_unavailable_call_count, 1)


if __name__ == "__main__":
    unittest.main()
