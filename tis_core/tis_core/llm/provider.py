from abc import ABC, abstractmethod


class LLMProviderError(RuntimeError):
    """Base exception for provider failures."""


class LLMProvider(ABC):
    @abstractmethod
    def generate(self, prompt: str) -> str:
        """Generate text from a prompt."""
        raise NotImplementedError
