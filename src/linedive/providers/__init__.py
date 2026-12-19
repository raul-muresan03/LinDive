"""Model providers. Every provider returns the same PlannedAction contract."""

from linedive.providers.base import Provider
from linedive.providers.cloud import OpenAICompatibleProvider
from linedive.providers.fake import FakeProvider
from linedive.providers.ollama import OllamaProvider

__all__ = ["FakeProvider", "OllamaProvider", "OpenAICompatibleProvider", "Provider"]
