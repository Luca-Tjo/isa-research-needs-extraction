"""
The common interface every provider implements, and the retry policy shared
by all three.

Stage 2 and stage 3 talk to `Provider.complete()` and never touch a Gemini,
Claude or Ollama object directly, so switching the dropdown in the interface
is a matter of picking a different instance of this class — nothing about the
pipeline changes.

Rate-limit retries and ordinary-error retries are kept as separate budgets on
purpose. A rate limit is not a fault — the server has told us exactly how long
to wait — so it gets a more generous allowance than a genuine error, and the
two must never share a counter: a job that is only ever rate-limited, never
actually erroring, should not quietly exhaust the same budget an error would
and fall back silently.
"""

import json
import logging
import re
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import config

log = logging.getLogger(__name__)


class ProviderError(Exception):
    """An LLM call failed in a way that is not worth distinguishing further."""


class RateLimited(ProviderError):
    """The provider asked us to slow down. `retry_after` is in seconds, if known."""

    def __init__(self, message: str = "Rate limited", retry_after: Optional[float] = None):
        super().__init__(message)
        self.retry_after = retry_after


class AuthError(ProviderError):
    """The API key is missing, wrong, or lacks permission."""


class OllamaNotRunning(ProviderError):
    """Ollama's HTTP server could not be reached at all."""


class MalformedResponse(ProviderError):
    """
    The provider's reply could not be parsed as JSON.

    Carries the raw text so the retry loop in Provider.complete() can decide
    what to do with it — retry once with a corrective instruction, and only
    write it to disk if that second attempt fails too. Logging on the first
    failure would mean a normal, successfully-recovered retry still leaves a
    file behind, which defeats the point of the log: it should mean "this
    chunk genuinely produced nothing usable," not "this took two tries."
    """

    def __init__(self, raw_text: str, message: str = "Could not parse JSON from the response"):
        super().__init__(message)
        self.raw_text = raw_text


@dataclass
class CompletionResult:
    """What comes back from one call to a provider, already parsed."""

    parsed: object  # a dict or list — the JSON the model returned
    raw_text: str  # kept for the malformed-response log, and for debugging
    input_tokens: int
    output_tokens: int
    cached_tokens: int  # 0 for providers without prompt caching
    provider: str
    model: str


# Ollama, and occasionally a cloud model under pressure, wraps its JSON in
# reasoning tags or a markdown fence even when asked not to. Qwen 3 in
# particular is a "thinking" model by default and will emit a <think> block
# before the answer regardless of the format constraint. Stripping known
# wrappers here means every provider benefits without special-casing Ollama
# throughout the rest of the code.
_THINK_TAGS = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_CODE_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$")


def extract_json(text: str):
    """
    Pull a JSON value out of a model's reply, tolerating common wrapping.

    Tries a clean parse first. If that fails, strips <think> blocks and
    markdown fences and tries again. As a last resort, takes the widest
    {...} or [...] span in the text — a genuine JSON body preceded by a
    sentence of preamble is recovered this way; a reply that never contained
    JSON at all still raises, which is the correct outcome.
    """
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    cleaned = _THINK_TAGS.sub("", text).strip()
    cleaned = _CODE_FENCE.sub("", cleaned).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    for open_ch, close_ch in (("[", "]"), ("{", "}")):
        start = cleaned.find(open_ch)
        end = cleaned.rfind(close_ch)
        if start != -1 and end > start:
            try:
                return json.loads(cleaned[start : end + 1])
            except json.JSONDecodeError:
                continue

    raise ValueError("No JSON found in response")


def log_malformed(provider: str, model: str, raw_text: str) -> Path:
    """
    Save a response that could not be parsed, for later inspection.

    Called once, from Provider.complete(), only after the corrective retry has
    also failed — see MalformedResponse above for why logging is not done on
    every failed parse.
    """
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    path = config.MALFORMED_DIR / f"{stamp}-{provider}-{model.replace(':', '_')}.txt"
    path.write_text(raw_text, encoding="utf-8")
    return path


# Appended to the prompt on the one retry a malformed reply gets. Short and
# specific, mirroring the framework's own closing instruction so it does not
# read as a contradiction of it.
JSON_CORRECTION_NOTE = (
    "\n\nYour previous reply could not be parsed as JSON. Return ONLY valid "
    "JSON matching the required schema — no preamble, no markdown fencing, "
    "no explanation before or after it."
)


class Provider(ABC):
    """
    Base class for a language model backend.

    A subclass implements only `_request`, which makes one call and returns a
    CompletionResult or raises one of the exceptions above. Retrying,
    including the separate rate-limit budget, is handled once here so it
    cannot drift between providers.
    """

    name: str

    def __init__(self, provider_key: str, model_id: str):
        self.provider_key = provider_key
        self.model_id = model_id
        self.model_spec = config.PROVIDERS[provider_key]["models"][model_id]

    @abstractmethod
    def _request(self, system: str, user: str, schema: dict, max_tokens: int) -> CompletionResult:
        """Make exactly one call to the provider. Subclasses implement this."""

    def complete(self, system: str, user: str, schema: dict, max_tokens: int) -> CompletionResult:
        """
        Make a call, with rate limits and errors retried on separate budgets.

        A rate limit is retried up to config.MAX_RETRIES + 2 times, sleeping
        for whatever the server said to wait (capped, so a very long
        retry-after does not stall a whole lane) — the generous end, because
        the server has told us the wait is temporary and worth honouring. A
        genuine error gets the smaller config.MAX_RETRIES: "call failed once,
        try again once" is the brief's own rule, and repeating it more than
        that is a sign something is actually broken, not just unlucky.

        Unparseable JSON gets its own budget too, and its retry is not a bare
        repeat: a corrective instruction is appended to the prompt first, per
        the brief. Only if that second attempt also fails to parse is the raw
        reply written to disk.
        """
        rate_limit_attempts = 0
        error_attempts = 0
        malformed_attempts = 0
        current_user = user

        while True:
            try:
                return self._request(system, current_user, schema, max_tokens)
            except RateLimited as exc:
                rate_limit_attempts += 1
                if rate_limit_attempts > config.MAX_RETRIES + 2:
                    raise
                wait = min(exc.retry_after or 5.0, 60.0)
                log.info(
                    "%s rate-limited; waiting %.0fs (attempt %d)",
                    self.name, wait, rate_limit_attempts,
                )
                time.sleep(wait)
            except MalformedResponse as exc:
                malformed_attempts += 1
                if malformed_attempts > config.MAX_RETRIES:
                    path = log_malformed(self.name, self.model_id, exc.raw_text)
                    raise MalformedResponse(
                        exc.raw_text,
                        f"{self.name} did not return valid JSON, even after one retry. Logged to {path}",
                    ) from exc
                log.warning("%s returned unparseable JSON; retrying with a stricter instruction", self.name)
                current_user = user + JSON_CORRECTION_NOTE
            except (AuthError, OllamaNotRunning):
                # Not transient — retrying a missing key or a stopped local
                # server just wastes time and produces the same failure.
                raise
            except ProviderError:
                error_attempts += 1
                if error_attempts > config.MAX_RETRIES:
                    raise
                log.warning("%s call failed; retrying once (attempt %d)", self.name, error_attempts)
                time.sleep(2.0)

    def parse_reply(self, raw_text: str) -> object:
        """
        Parse a reply into JSON, without logging.

        Called by every provider's `_request`. Failure raises MalformedResponse
        carrying the raw text unlogged — see that class for why writing to
        disk is deferred to the retry loop in `complete()` rather than done
        here, on the first attempt.
        """
        try:
            return extract_json(raw_text)
        except ValueError:
            raise MalformedResponse(raw_text)
