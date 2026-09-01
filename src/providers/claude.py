"""
Claude, via the Anthropic API.

Best suited to the boundary cases — P1/P4, P4/P8 — where a fuller model
tends to reason more carefully about which side of the line a passage falls
on. Structured output (`output_config.format`) guarantees the reply is valid
JSON matching the schema, so unlike Ollama there is no fenced-markdown or
reasoning-preamble problem to work around here.

The framework and boundary rules are the same on every call within a run, so
the system prompt carries an ephemeral cache breakpoint — the first chunk of
a document pays full price for those ~2,200 tokens, and every chunk after it
reads them at a fraction of the cost.
"""

import os

import anthropic

from src.providers.base import (
    AuthError,
    CompletionResult,
    Provider,
    ProviderError,
    RateLimited,
    Truncated,
)


class ClaudeProvider(Provider):
    name = "claude"

    def __init__(self, model_id: str):
        super().__init__("claude", model_id)
        api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
        if not api_key:
            raise AuthError("API key not found. Add your Claude key to the .env file.")
        self._client = anthropic.Anthropic(api_key=api_key)
        self._workspace_id = os.getenv("ANTHROPIC_WORKSPACE_ID", "").strip() or None

    def _request(self, system: str, user: str, schema: dict, max_tokens: int) -> CompletionResult:
        extra_headers = {}
        if self._workspace_id:
            extra_headers["anthropic-workspace-id"] = self._workspace_id

        try:
            response = self._client.messages.create(
                model=self.model_id,
                max_tokens=max_tokens,
                system=[
                    {
                        "type": "text",
                        "text": system,
                        "cache_control": {"type": "ephemeral"},
                    }
                ],
                messages=[{"role": "user", "content": user}],
                output_config={
                    "format": {"type": "json_schema", "schema": schema},
                },
                extra_headers=extra_headers,
            )
        except anthropic.RateLimitError as exc:
            retry_after = None
            header = getattr(exc, "response", None)
            if header is not None:
                try:
                    retry_after = float(header.headers.get("retry-after", ""))
                except (TypeError, ValueError):
                    retry_after = None
            raise RateLimited("Claude rate limit reached", retry_after=retry_after) from exc
        except anthropic.AuthenticationError as exc:
            raise AuthError("Claude rejected the API key. Check the value in .env.") from exc
        except anthropic.PermissionDeniedError as exc:
            raise AuthError("This Claude API key does not have permission for this model.") from exc
        except anthropic.APIStatusError as exc:
            if exc.status_code == 400 and "anthropic-workspace-id" in (exc.message or ""):
                # A real, specific case, not a generic 400: this API key is
                # "identity-linked" to more than one workspace, so Anthropic
                # will not guess which one to act in. Told directly rather
                # than left as raw API text — see docs/SETUP.md for where to
                # find the workspace id (starts with wrkspc_) and which .env
                # line it goes in.
                raise AuthError(
                    "This Claude API key needs a workspace ID. Add ANTHROPIC_WORKSPACE_ID to "
                    ".env — see docs/SETUP.md for where to find it."
                ) from exc
            if exc.status_code >= 500:
                # Anthropic's own infrastructure being briefly overloaded,
                # not a problem with the request. Same reasoning as Gemini's
                # equivalent branch: the rate-limit retry budget is the more
                # patient of the two, and fits a transient 5xx better than
                # the thin budget an actual client error gets.
                raise RateLimited(
                    f"Claude is temporarily unavailable ({exc.status_code})", retry_after=10.0
                ) from exc
            # Log the body, not just the bare status code — a 400 with an
            # empty-looking message has hidden real problems before now.
            raise ProviderError(f"Claude returned {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            raise ProviderError(f"Could not reach Claude: {exc}") from exc

        text = next((b.text for b in response.content if b.type == "text"), "")
        usage = response.usage

        # Checked BEFORE parsing, not after. A reply cut off at max_tokens is
        # invalid JSON, so parse_reply would raise MalformedResponse first and
        # the retry loop would answer a truncation with a "return valid JSON"
        # instruction — which cannot help, because the JSON was already valid
        # and simply had no room to close. Reading stop_reason is the only way
        # to tell the two apart; structured output guarantees well-formed JSON
        # but guarantees nothing about it fitting.
        if response.stop_reason == "max_tokens":
            raise Truncated(
                text,
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                cached_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
            )

        parsed = self.parse_reply(text)
        return CompletionResult(
            parsed=parsed,
            raw_text=text,
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cached_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
            provider=self.name,
            model=self.model_id,
        )
