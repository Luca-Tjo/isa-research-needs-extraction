"""
Turns a provider name and model id into a ready-to-use Provider instance.

This is the one place that knows all three provider classes exist. Stage 2
and stage 3 call `get_provider(...)` and never import claude.py, gemini.py or
ollama.py directly, so adding a fourth provider later is a change in this
file plus one new module, not a change everywhere a provider is used.
"""

import config
from src.providers.base import AuthError, OllamaNotRunning, Provider
from src.providers.claude import ClaudeProvider
from src.providers.gemini import GeminiProvider
from src.providers.ollama import OllamaProvider, is_running

_CLASSES: dict[str, type[Provider]] = {
    "gemini": GeminiProvider,
    "claude": ClaudeProvider,
    "ollama": OllamaProvider,
}


def get_provider(provider_key: str, model_id: str | None = None, confidential: bool = False) -> Provider:
    """
    Build a Provider for the given name, using its default model if none is given.

    Raises AuthError or OllamaNotRunning with a message meant to be shown
    directly in the status bar — these are exactly the two setup problems the
    brief calls out by name, so the wording here is deliberate rather than
    generic.
    """
    if provider_key not in config.PROVIDERS:
        raise ValueError(f"Unknown provider: {provider_key}")

    spec = config.PROVIDERS[provider_key]

    if confidential and not spec["local"]:
        raise ValueError(
            f"This document is confidential and cannot be sent to {spec['label']}. "
            f"Choose a local provider: {', '.join(config.CONFIDENTIAL_PROVIDERS)}."
        )

    model_id = model_id or spec["default_model"]
    if model_id not in spec["models"]:
        raise ValueError(f"{spec['label']} has no model called '{model_id}'")

    if provider_key == "ollama":
        host = spec["host"]
        if not is_running(host):
            raise OllamaNotRunning(
                "Ollama is not running. Start Ollama in a separate terminal window and try again."
            )

    return _CLASSES[provider_key](model_id)


def check_configured(provider_key: str) -> tuple[bool, str]:
    """
    Whether a provider is ready to use, without actually making a call.

    Used to grey out a provider in the interface before the user picks it,
    rather than letting them discover a missing key only after uploading a
    document.
    """
    spec = config.PROVIDERS[provider_key]

    if provider_key == "ollama":
        if is_running(spec["host"]):
            return True, ""
        return False, "Ollama is not running. Start Ollama in a separate terminal window and try again."

    import os

    if os.getenv(spec["env_key"], "").strip():
        return True, ""
    return False, f"API key not found. Add your {spec['label']} key to the .env file."
