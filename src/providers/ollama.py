"""
Ollama, running on this laptop.

The only provider allowed to touch a confidential document — nothing sent
here leaves the machine. It is also the slowest by a wide margin on this
hardware, which is why the local lane runs one job at a time rather than
several: CPU inference is bound by memory bandwidth, not by how many requests
are in flight, so concurrency here would not speed anything up.

Qwen 3 is a "thinking" model by default and wraps its reasoning in <think>
tags even when a JSON schema is requested — the base module's extract_json
already strips those, so nothing special is needed here for it.
"""

import requests

import config
from src.providers.base import (
    CompletionResult,
    OllamaNotRunning,
    Provider,
    ProviderError,
    Truncated,
)

# Local generation on this hardware can genuinely take several minutes for one
# chunk, particularly on the 14B model. The timeout is generous rather than
# tight, because a timeout here means the whole chunk is repeated from
# scratch on retry — better to wait than to restart needlessly.
REQUEST_TIMEOUT_SECONDS = 20 * 60


class OllamaProvider(Provider):
    name = "ollama"

    def __init__(self, model_id: str):
        super().__init__("ollama", model_id)
        self._host = config.PROVIDERS["ollama"]["host"].rstrip("/")

    def _request(self, system: str, user: str, schema: dict, max_tokens: int) -> CompletionResult:
        payload = {
            "model": self.model_id,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "format": schema,
            "stream": False,
            "options": {
                "num_ctx": self.model_spec["context_window"],
                "num_predict": max_tokens,
            },
        }

        try:
            response = requests.post(
                f"{self._host}/api/chat", json=payload, timeout=REQUEST_TIMEOUT_SECONDS
            )
        except requests.exceptions.ConnectionError as exc:
            raise OllamaNotRunning(
                "Ollama is not running. Start Ollama in a separate terminal window and try again."
            ) from exc
        except requests.exceptions.Timeout as exc:
            raise ProviderError(
                f"Ollama did not respond within {REQUEST_TIMEOUT_SECONDS // 60} minutes."
            ) from exc

        if response.status_code == 404:
            raise ProviderError(
                f"Model '{self.model_id}' is not installed. Run: ollama pull {self.model_id}"
            )
        if response.status_code >= 400:
            raise ProviderError(f"Ollama returned {response.status_code}: {response.text[:500]}")

        body = response.json()
        text = body.get("message", {}).get("content", "")

        # Ollama's equivalent of the other two providers' finish reason: it
        # reports "length" when generation stopped because num_predict ran
        # out rather than because the model finished. The local models have
        # the smallest output ceiling of the three by a wide margin (8k
        # against 64k), so this is the provider most likely to hit it.
        if body.get("done_reason") == "length":
            raise Truncated(
                text,
                input_tokens=body.get("prompt_eval_count", 0) or 0,
                output_tokens=body.get("eval_count", 0) or 0,
            )

        parsed = self.parse_reply(text)

        return CompletionResult(
            parsed=parsed,
            raw_text=text,
            input_tokens=body.get("prompt_eval_count", 0) or 0,
            output_tokens=body.get("eval_count", 0) or 0,
            cached_tokens=0,  # Ollama has no prompt-caching concept to report
            provider=self.name,
            model=self.model_id,
        )


def is_running(host: str) -> bool:
    """
    Check whether Ollama's server can be reached at all.

    Used before a run starts, so "Ollama is not running" is caught by a quick
    check rather than by the first chunk's request timing out.
    """
    try:
        requests.get(f"{host.rstrip('/')}/api/tags", timeout=5)
        return True
    except requests.exceptions.RequestException:
        return False


def installed_models(host: str) -> list[str]:
    """Which model tags Ollama already has pulled, for a friendlier error message."""
    try:
        response = requests.get(f"{host.rstrip('/')}/api/tags", timeout=5)
        response.raise_for_status()
        return [m["name"] for m in response.json().get("models", [])]
    except requests.exceptions.RequestException:
        return []
