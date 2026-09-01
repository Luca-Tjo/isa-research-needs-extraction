"""
Gemini, via Google's AI Studio API.

The default provider: fast, and the classification task here is well
specified and heavily exemplified, which is exactly where a Flash-class
model does well.

Important, and stated in the setup guide rather than buried here: Google's
FREE tier uses submitted content to improve their products, and must not be
used for ISA material. The paid tier does not. This module does not enforce
that distinction — it cannot tell which tier a key belongs to — so the
setup guide is where that warning has to live.
"""

import os

from google import genai
from google.genai import errors, types

from src.providers.base import (
    AuthError,
    CompletionResult,
    Provider,
    ProviderError,
    RateLimited,
    Truncated,
)


class GeminiProvider(Provider):
    name = "gemini"

    def __init__(self, model_id: str):
        super().__init__("gemini", model_id)
        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        if not api_key:
            raise AuthError("API key not found. Add your Gemini key to the .env file.")
        self._client = genai.Client(api_key=api_key)

    def _request(self, system: str, user: str, schema: dict, max_tokens: int) -> CompletionResult:
        try:
            response = self._client.models.generate_content(
                model=self.model_id,
                contents=user,
                config=types.GenerateContentConfig(
                    system_instruction=system,
                    response_mime_type="application/json",
                    response_json_schema=schema,
                    max_output_tokens=max_tokens,
                ),
            )
        except errors.APIError as exc:
            code = getattr(exc, "code", None)
            if code == 429:
                raise RateLimited("Gemini rate limit reached") from exc
            if code in (401, 403):
                raise AuthError(f"Gemini rejected the API key: {exc}") from exc
            if code in (500, 502, 503, 504):
                # "This model is currently experiencing high demand" and
                # similar — Google's own infrastructure being briefly
                # overloaded, not a request problem. Routed through the
                # rate-limit path deliberately: it is the more patient of the
                # two retry budgets, which fits a transient server overload
                # far better than the thin one-extra-try budget an actual
                # request error gets.
                raise RateLimited(f"Gemini is temporarily overloaded ({code})", retry_after=10.0) from exc
            raise ProviderError(f"Gemini returned {code}: {exc}") from exc

        text = response.text or ""
        usage = response.usage_metadata

        # Same reasoning as the Claude adapter: a cut-off reply has to be
        # recognised from the finish reason, before the JSON parse fails and
        # sends it down the wrong retry path. Gemini reports this per
        # candidate, and as an enum whose name is compared rather than the
        # enum itself, so the check does not break if the SDK moves it.
        candidates = getattr(response, "candidates", None) or []
        finish_reason = getattr(candidates[0], "finish_reason", None) if candidates else None
        if finish_reason is not None and getattr(finish_reason, "name", str(finish_reason)) == "MAX_TOKENS":
            raise Truncated(
                text,
                input_tokens=getattr(usage, "prompt_token_count", 0) or 0,
                output_tokens=getattr(usage, "candidates_token_count", 0) or 0,
                cached_tokens=getattr(usage, "cached_content_input_token_count", 0) or 0,
            )

        parsed = self.parse_reply(text)
        return CompletionResult(
            parsed=parsed,
            raw_text=text,
            input_tokens=getattr(usage, "prompt_token_count", 0) or 0,
            output_tokens=getattr(usage, "candidates_token_count", 0) or 0,
            cached_tokens=getattr(usage, "cached_content_input_token_count", 0) or 0,
            provider=self.name,
            model=self.model_id,
        )
