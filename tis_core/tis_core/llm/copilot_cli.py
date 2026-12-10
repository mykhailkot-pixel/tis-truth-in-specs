import json
import math
import subprocess
import tempfile
from decimal import Decimal, InvalidOperation
from os import PathLike
from pathlib import Path
from typing import Optional, Union

from tis_core.llm.provider import LLMProvider, LLMProviderError


class CopilotCLIError(LLMProviderError):
    """Base exception for Copilot CLI failures."""


class CopilotCLIExecutableNotFoundError(CopilotCLIError):
    """The configured Copilot CLI executable could not be found."""


class CopilotCLITimeoutError(CopilotCLIError):
    """The Copilot CLI did not finish before its configured timeout."""


class CopilotCLIProcessError(CopilotCLIError):
    """The Copilot CLI exited unsuccessfully."""

    def __init__(self, message: str, returncode: int, stderr: str) -> None:
        super().__init__(message)
        self.returncode = returncode
        self.stderr = stderr


class CopilotCLIEmptyResponseError(CopilotCLIError):
    """The Copilot CLI completed without generating a response."""


class CopilotCLIProvider(LLMProvider):
    def __init__(
        self,
        executable_path: Union[str, PathLike[str]] = "copilot",
        model: Optional[str] = None,
        timeout: float = 120.0,
    ) -> None:
        if not str(executable_path):
            raise ValueError("executable_path must not be empty")
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be a positive finite number")
        if model is not None and not model.strip():
            raise ValueError("model must not be empty")

        self.executable_path = str(executable_path)
        self.model = model
        self.timeout = timeout
        self._total_nano_aiu = 0
        self._usage_call_count = 0
        self._usage_unavailable_call_count = 0
        self._usage_error: Optional[str] = None

    @property
    def ai_credits_used(self) -> Decimal:
        return Decimal(self._total_nano_aiu) / Decimal(1_000_000_000)

    @property
    def usage_call_count(self) -> int:
        return self._usage_call_count

    @property
    def usage_unavailable_call_count(self) -> int:
        return self._usage_unavailable_call_count

    @property
    def usage_complete(self) -> bool:
        return self._usage_unavailable_call_count == 0

    @property
    def usage_error(self) -> Optional[str]:
        return self._usage_error

    def generate(self, prompt: str) -> str:
        command = [
            self.executable_path,
            "--no-auto-update",
            "--no-color",
            "--output-format",
            "text",
            "--silent",
        ]
        if self.model is not None:
            command.extend(["--model", self.model])
        with tempfile.TemporaryDirectory(prefix="soti-copilot-usage-") as temp_dir:
            usage_path = Path(temp_dir) / "usage.json"
            command.extend(["--usage-output-file", str(usage_path)])
            command.extend(["--prompt", prompt])

            try:
                result = subprocess.run(
                    command,
                    capture_output=True,
                    check=False,
                    encoding="utf-8",
                    errors="replace",
                    stdin=subprocess.DEVNULL,
                    text=True,
                    timeout=self.timeout,
                )
            except FileNotFoundError as error:
                raise CopilotCLIExecutableNotFoundError(
                    f"Copilot CLI executable was not found: {self.executable_path}"
                ) from error
            except subprocess.TimeoutExpired as error:
                self._record_usage(usage_path)
                details = _error_output(error.stderr)
                message = (
                    f"Copilot CLI exceeded the {self.timeout:g}-second timeout."
                )
                if details:
                    message += f" stderr: {details}"
                raise CopilotCLITimeoutError(message) from error
            except OSError as error:
                raise CopilotCLIProcessError(
                    f"Could not start Copilot CLI: {error}",
                    returncode=-1,
                    stderr="",
                ) from error

            self._record_usage(usage_path)

        if result.returncode != 0:
            stderr = (result.stderr or "").strip()
            message = f"Copilot CLI exited with status {result.returncode}."
            if stderr:
                message += f" stderr: {stderr}"
            raise CopilotCLIProcessError(message, result.returncode, stderr)

        response = result.stdout or ""
        if not response.strip():
            raise CopilotCLIEmptyResponseError(
                "Copilot CLI completed successfully but returned an empty response."
            )
        return response.rstrip("\r\n")

    def _record_usage(self, path: Path) -> None:
        self._usage_call_count += 1
        try:
            usage = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            self._mark_usage_unavailable(
                "Copilot CLI did not write its usage report."
            )
            return
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            self._mark_usage_unavailable(f"Could not read Copilot CLI usage: {error}")
            return

        if not isinstance(usage, dict):
            self._mark_usage_unavailable("Copilot CLI usage report is not an object.")
            return
        total_nano_aiu = usage.get("totalNanoAiu")
        if total_nano_aiu is None:
            reason = (
                "Copilot CLI usage report contains premium-request usage, "
                "not AI Credits."
                if "totalPremiumRequestCost" in usage
                else "Copilot CLI usage report has no totalNanoAiu field."
            )
            self._mark_usage_unavailable(reason)
            return
        if isinstance(total_nano_aiu, bool):
            self._mark_usage_unavailable("Copilot CLI totalNanoAiu is invalid.")
            return
        try:
            nano_aiu = Decimal(str(total_nano_aiu))
        except (InvalidOperation, ValueError):
            self._mark_usage_unavailable("Copilot CLI totalNanoAiu is invalid.")
            return
        if (
            not nano_aiu.is_finite()
            or nano_aiu < 0
            or nano_aiu != nano_aiu.to_integral_value()
        ):
            self._mark_usage_unavailable("Copilot CLI totalNanoAiu is invalid.")
            return
        self._total_nano_aiu += int(nano_aiu)

    def _mark_usage_unavailable(self, reason: str) -> None:
        self._usage_unavailable_call_count += 1
        self._usage_error = reason


def _error_output(output: Optional[Union[str, bytes]]) -> str:
    if isinstance(output, bytes):
        output = output.decode("utf-8", errors="replace")
    return output.strip() if output else ""
