"""
Offline tests for the cut-off-reply path. No network, no API key, no cost.

These exist because of a specific, expensive failure. On document 0032 two
chunks of three came back cut off at the 4,000-token output ceiling. The
truncated JSON would not parse, the retry answered it with "return valid
JSON" -- which cannot help a reply that was already valid JSON and simply had
no room to close -- and both chunks were written off as having found nothing.
The run reported "done, 8 passages found". The model had found 79. The 71
that were discarded included the document's own summary table of knowledge
gaps, which is the single most on-target thing the tool could have found.

Every fixture here is synthetic. Real ISA text is deliberately not committed
to this repository, so the fixtures reproduce the SHAPE of a truncated reply
-- cut mid-string, braces and escaped quotes inside quoted passages -- without
carrying any document content. The real logged replies are checked too, but
only when they happen to be present on the machine running the tests.

Run with:  python tests/test_truncation.py
"""

import os
import sys
import tempfile
from pathlib import Path

# Redirected BEFORE config is imported, since config resolves the data
# directory at import time and creates it. Without this, running the tests
# would write stray malformed-reply logs into the real working data folder.
_TEMP_DATA = tempfile.mkdtemp(prefix="isa-test-")
os.environ["ISA_DATA_DIR"] = _TEMP_DATA

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config  # noqa: E402
from src.providers.base import (  # noqa: E402
    CompletionResult,
    MalformedResponse,
    Provider,
    Truncated,
    salvage_json,
)

# A model with a known, small output ceiling, chosen so the tests can reach it
# cheaply. Nothing here ever makes a request -- FakeProvider replaces _request
# entirely -- but Provider.__init__ does look the spec up, so it must be real.
TEST_PROVIDER, TEST_MODEL = "ollama", "qwen3:4b"
CEILING = config.PROVIDERS[TEST_PROVIDER]["models"][TEST_MODEL]["max_output"]


# --------------------------------------------------------------------------
# Fixtures -- the shape of a truncated reply, without any real document text
# --------------------------------------------------------------------------

def truncated_reply(complete_items: int) -> str:
    """
    A reply carrying `complete_items` whole objects, then one cut off midway.

    Cut inside a string value rather than between objects on purpose: that is
    where a real ceiling lands, and it is the case a naive "find the last
    closing brace" approach gets wrong.
    """
    items = "".join(
        '{"verbatim":"passage number %d as quoted","page":%d,'
        '"table":"research_needs","gap_type":"Explicit"},' % (i, i + 1)
        for i in range(complete_items)
    )
    return '{"passages":[' + items + '{"verbatim":"this one was cut off part way thr'


BRACES_INSIDE_STRING = (
    '{"passages":[{"verbatim":"the set {a, b} is described here","page":4},'
    '{"verbatim":"cut off'
)

ESCAPED_QUOTES_INSIDE_STRING = (
    '{"passages":[{"verbatim":"the report calls this \\"a knowledge gap\\" twice","page":9},'
    '{"verbatim":"cut'
)


# --------------------------------------------------------------------------
# A provider that returns whatever the test tells it to
# --------------------------------------------------------------------------

class FakeProvider(Provider):
    """Replaces the network entirely. Records what max_tokens each call asked for."""

    name = "fake"

    def __init__(self, replies):
        super().__init__(TEST_PROVIDER, TEST_MODEL)
        self._replies = list(replies)
        self.calls = []  # (max_tokens, user_prompt) per attempt

    def _request(self, system, user, schema, max_tokens):
        self.calls.append((max_tokens, user))
        reply = self._replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return CompletionResult(
            parsed=self.parse_reply(reply),
            raw_text=reply,
            input_tokens=100,
            output_tokens=200,
            cached_tokens=0,
            provider=self.name,
            model=self.model_id,
        )


def cut_off(raw: str) -> Truncated:
    return Truncated(raw, input_tokens=1000, output_tokens=2000, cached_tokens=50)


# --------------------------------------------------------------------------
# The salvage itself
# --------------------------------------------------------------------------

def test_salvage_recovers_every_complete_object():
    recovered = salvage_json(truncated_reply(12))
    assert isinstance(recovered, dict), recovered
    passages = recovered["passages"]
    assert len(passages) == 12, "expected 12 whole objects, got %d" % len(passages)
    assert passages[0]["verbatim"] == "passage number 0 as quoted"
    assert passages[-1]["page"] == 12
    # Every recovered object must be complete enough for extract.py to use.
    for item in passages:
        assert {"verbatim", "page", "table"} <= set(item), item


def test_a_brace_inside_a_quoted_passage_is_not_structure():
    recovered = salvage_json(BRACES_INSIDE_STRING)
    assert recovered == {"passages": [{"verbatim": "the set {a, b} is described here", "page": 4}]}


def test_an_escaped_quote_does_not_end_the_string_early():
    recovered = salvage_json(ESCAPED_QUOTES_INSIDE_STRING)
    assert recovered == {
        "passages": [{"verbatim": 'the report calls this "a knowledge gap" twice', "page": 9}]
    }


def test_a_properly_closed_array_is_returned_whole():
    recovered = salvage_json('{"results":[{"passage_id":1},{"passage_id":2}]}')
    assert recovered == {"results": [{"passage_id": 1}, {"passage_id": 2}]}


def test_a_bare_top_level_array_is_salvaged_as_a_list():
    assert salvage_json('[{"a":1},{"b":') == [{"a": 1}]


def test_nothing_recoverable_returns_nothing():
    # Half an object is not a partial win -- it is not data at all.
    assert salvage_json('{"passages":[{"verbatim":"cut before this object closed') is None
    assert salvage_json('{"passages":[]}') is None
    assert salvage_json("the model apologised instead of answering") is None


def test_the_real_logged_replies_if_they_are_on_this_machine():
    """
    The two replies that actually caused the loss, when they are present.

    Skipped rather than failed on a fresh checkout: these are working data,
    not committed fixtures. Where they do exist they are the strongest check
    available, because the expected counts were established by hand.
    """
    real_dir = Path(os.path.expanduser("~/.isa-extractor/logs/malformed"))
    files = sorted(real_dir.glob("*.txt")) if real_dir.is_dir() else []
    if not files:
        return "skipped -- no logged replies on this machine"

    total = 0
    for path in files:
        recovered = salvage_json(path.read_text(encoding="utf-8"))
        assert recovered is not None, "nothing salvaged from %s" % path.name
        passages = recovered["passages"]
        assert len(passages) > 0
        for item in passages:
            assert item.get("verbatim"), "a salvaged passage had no verbatim text in %s" % path.name
        total += len(passages)
    return "%d real replies, %d passages recovered" % (len(files), total)


# --------------------------------------------------------------------------
# What complete() does about it
# --------------------------------------------------------------------------

def test_a_cut_off_reply_is_retried_with_more_room():
    """
    The core fix. The old code retried a truncation by restating the JSON
    format instruction, which was answered by the identical truncated reply.
    """
    provider = FakeProvider([cut_off(truncated_reply(5)), '{"passages":[{"verbatim":"ok"}]}'])
    result = provider.complete(system="s", user="u", schema={}, max_tokens=2000)

    assert len(provider.calls) == 2, "should have retried exactly once"
    first_room, second_room = provider.calls[0][0], provider.calls[1][0]
    assert first_room == 2000
    assert second_room == min(2000 * 4, CEILING), "retried with %d, not more room" % second_room
    assert not result.truncated
    assert result.parsed == {"passages": [{"verbatim": "ok"}]}


def test_the_retry_asks_for_room_not_for_better_json():
    """A truncation must not be sent down the malformed-JSON path."""
    provider = FakeProvider([cut_off(truncated_reply(3)), '{"passages":[]}'])
    provider.complete(system="s", user="original prompt", schema={}, max_tokens=1000)

    _, retried_prompt = provider.calls[1]
    assert retried_prompt == "original prompt", (
        "the corrective JSON instruction was appended to a truncation, which cannot help it"
    )


def test_at_the_ceiling_the_partial_reply_is_salvaged():
    provider = FakeProvider([cut_off(truncated_reply(9))])
    result = provider.complete(system="s", user="u", schema={}, max_tokens=CEILING)

    assert len(provider.calls) == 1, "already at the ceiling -- there was no more room to ask for"
    assert result.truncated is True
    assert len(result.parsed["passages"]) == 9


def test_a_salvaged_result_still_reports_what_it_cost():
    """
    A cut-off call is billed for every token it generated. Dropping its usage
    is how the run on document 0032 reported a third of what it really spent.
    """
    provider = FakeProvider([cut_off(truncated_reply(4))])
    result = provider.complete(system="s", user="u", schema={}, max_tokens=CEILING)

    assert result.input_tokens == 1000
    assert result.output_tokens == 2000
    assert result.cached_tokens == 50


def test_an_unsalvageable_truncation_raises_and_is_logged():
    before = set(config.MALFORMED_DIR.glob("*.txt"))
    provider = FakeProvider([cut_off('{"passages":[{"verbatim":"cut before it closed')])

    try:
        provider.complete(system="s", user="u", schema={}, max_tokens=CEILING)
    except Truncated as exc:
        assert "output limit" in str(exc)
    else:
        assert False, "an unsalvageable truncation should still raise"

    written = set(config.MALFORMED_DIR.glob("*.txt")) - before
    assert len(written) == 1, "the raw reply should still reach the malformed log"


def test_genuinely_malformed_json_still_gets_the_corrective_retry():
    """The old behaviour must survive for the case it was actually built for."""
    provider = FakeProvider(["I could not answer that.", '{"passages":[]}'])
    provider.complete(system="s", user="original prompt", schema={}, max_tokens=1000)

    assert len(provider.calls) == 2
    assert "could not be parsed as JSON" in provider.calls[1][1]


def test_a_malformed_reply_that_never_recovers_still_raises():
    provider = FakeProvider(["not json", "still not json", "nor this"])
    try:
        provider.complete(system="s", user="u", schema={}, max_tokens=1000)
    except MalformedResponse:
        pass
    else:
        assert False, "a reply that never parses should raise"


# --------------------------------------------------------------------------
# The visible consequence -- a lossy run must not read as a clean one
# --------------------------------------------------------------------------

def test_a_run_that_lost_a_chunk_says_so():
    from src.pipeline import _loss_warning

    warning = _loss_warning({"failed_chunks": [0, 2], "truncated_chunks": [], "chunks_total": 3})
    assert "2 of 3" in warning
    assert "0, 2" in warning
    assert "missing" in warning


def test_a_run_that_hit_the_output_limit_says_so_differently():
    from src.pipeline import _loss_warning

    warning = _loss_warning({"failed_chunks": [], "truncated_chunks": [1], "chunks_total": 3})
    assert "output limit" in warning
    assert "recovered" in warning, "salvaged work should not be described as lost"


def test_a_clean_run_carries_no_warning():
    from src.pipeline import _loss_warning

    assert _loss_warning({"failed_chunks": [], "truncated_chunks": [], "chunks_total": 3}) == ""


# --------------------------------------------------------------------------

def main() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failures = []
    for test in tests:
        try:
            note = test()
        except Exception as exc:
            failures.append((test.__name__, exc))
            print("FAIL  %s\n        %s: %s" % (test.__name__, type(exc).__name__, exc))
        else:
            print("ok    %s%s" % (test.__name__, "  (%s)" % note if note else ""))

    print("\n%d passed, %d failed" % (len(tests) - len(failures), len(failures)))
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
