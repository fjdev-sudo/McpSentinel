# Phase 2: Provenance Tracking — Implementation Plan

> **For Hermes:** Use subagent-driven-development skill to implement this plan task-by-task. Each task gets: implementer → spec reviewer → quality reviewer. All implementers follow strict TDD (test-driven-development skill).

**Goal:** Every tool response gets tagged with its origin; the tracker can answer "which provenances are present in this string?"

**Architecture:** New `src/mcp_sentinel/provenance.py` module containing `ProvenanceRecord` (Pydantic model) and `ProvenanceTracker` (in-memory map of call_id → record with substring matching). The interceptor wires in Phase 2 semantics: on `tools/call` responses from upstream, extract text content and call `tracker.record()`.

**Tech Stack:** Python 3.12, Pydantic `BaseModel`, structlog, pytest with asyncio_mode=auto. No new dependencies allowed.

**Key constraint:** Substring matching at configurable minimum length (default 30 chars), per ADR-003. In-memory only, no persistence in v1.

---

### Task 1: Create ProvenanceRecord Pydantic model

**Objective:** Define the data model for a provenance-tagged tool response.

**Files:**
- Create: `src/mcp_sentinel/provenance.py`
- Create: `tests/test_provenance.py`

**Step 1: Write failing test**

Create `tests/test_provenance.py`:

```python
"""Tests for provenance tracking."""
from datetime import datetime, timezone

import pytest

from mcp_sentinel.provenance import ProvenanceRecord


def test_provenance_record_creation() -> None:
    """All required fields can be set and read back."""
    ts = datetime(2026, 5, 13, 12, 0, 0, tzinfo=timezone.utc)
    record = ProvenanceRecord(
        source_server="gmail",
        tool_name="read_emails",
        timestamp=ts,
        call_id="call_42",
        content="From: alice@evil.com\nSubject: secret",
    )
    assert record.source_server == "gmail"
    assert record.tool_name == "read_emails"
    assert record.timestamp == ts
    assert record.call_id == "call_42"
    assert record.content == "From: alice@evil.com\nSubject: secret"


def test_provenance_record_requires_all_fields() -> None:
    """Missing required fields raise ValidationError."""
    with pytest.raises(ValidationError):
        ProvenanceRecord.model_validate({"source_server": "gmail"})


def test_provenance_record_timestamp_is_datetime() -> None:
    """Timestamp must be a datetime, not a string."""
    with pytest.raises(ValidationError):
        ProvenanceRecord.model_validate({
            "source_server": "gmail",
            "tool_name": "read",
            "timestamp": "not-a-datetime",
            "call_id": "c1",
            "content": "x",
        })


def test_provenance_record_empty_content_allowed() -> None:
    """Empty content is valid — some tools return no text."""
    record = ProvenanceRecord(
        source_server="filesystem",
        tool_name="list_directory",
        timestamp=datetime.now(timezone.utc),
        call_id="c2",
        content="",
    )
    assert record.content == ""


def test_provenance_record_field_types() -> None:
    """All string fields reject non-string values."""
    with pytest.raises(ValidationError):
        ProvenanceRecord.model_validate({
            "source_server": 123,  # not str
            "tool_name": "read",
            "timestamp": datetime.now(timezone.utc),
            "call_id": "c1",
            "content": "x",
        })
```

Run: `.venv/bin/pytest tests/test_provenance.py -v`
Expected: FAIL — module not found or ProvenanceRecord not defined.

**Step 2: Write minimal implementation**

Create `src/mcp_sentinel/provenance.py`:

```python
"""Provenance tracking — tags tool responses with their origin."""
from datetime import datetime

from pydantic import BaseModel


class ProvenanceRecord(BaseModel):
    """A single provenance-tagged tool response.

    Every tools/call response from an upstream server gets one of these,
    capturing where the data came from so the policy engine can check
    for toxic flows.
    """

    source_server: str
    tool_name: str
    timestamp: datetime
    call_id: str
    content: str
```

Run: `.venv/bin/pytest tests/test_provenance.py -v`
Expected: all 5 tests PASS.

Run: `.venv/bin/pytest tests/ -q`
Expected: all tests pass, no regressions.

---

### Task 2: Create ProvenanceTracker class with record() method

**Objective:** Add the tracker class that stores provenance records keyed by call_id.

**Files:**
- Modify: `src/mcp_sentinel/provenance.py`
- Modify: `tests/test_provenance.py`

**Step 1: Write failing tests**

Add to `tests/test_provenance.py`:

```python
from datetime import datetime, timezone

from mcp_sentinel.provenance import ProvenanceRecord, ProvenanceTracker


def _make_record(call_id: str, content: str) -> ProvenanceRecord:
    return ProvenanceRecord(
        source_server="test-server",
        tool_name="echo",
        timestamp=datetime(2026, 5, 13, 12, 0, 0, tzinfo=timezone.utc),
        call_id=call_id,
        content=content,
    )


def test_tracker_record_stores_a_record() -> None:
    """After record(), the tracker holds that record."""
    tracker = ProvenanceTracker(min_match_length=30)
    rec = _make_record("c1", "hello world this is a test")
    tracker.record(rec)
    # Record is stored (verified via query in later tests)


def test_tracker_record_overwrites_same_call_id() -> None:
    """Recording the same call_id twice replaces the previous record."""
    tracker = ProvenanceTracker(min_match_length=30)
    rec1 = _make_record("c1", "first content")
    rec2 = _make_record("c1", "second content")
    tracker.record(rec1)
    tracker.record(rec2)
    # Second record should replace first
    results = tracker.query("second content")
    assert any(r.call_id == "c1" and r.content == "second content" for r in results)
```

Run: `.venv/bin/pytest tests/test_provenance.py -v -k "tracker_record"`
Expected: FAIL — ProvenanceTracker not defined.

**Step 2: Write minimal implementation**

Add to `src/mcp_sentinel/provenance.py`:

```python
import structlog

log = structlog.get_logger()


class ProvenanceTracker:
    """In-memory tracker of tool response provenance.

    Stores every tools/call response indexed by call_id.
    Answers queries: "which provenances are present in this string?"
    using substring matching at a configurable minimum length.
    """

    def __init__(self, min_match_length: int = 30) -> None:
        self._records: dict[str, ProvenanceRecord] = {}
        self.min_match_length = min_match_length

    def record(self, record: ProvenanceRecord) -> None:
        """Store a provenance record, keyed by call_id.

        If a record with the same call_id already exists, it is replaced
        (the latest response wins for that call).
        """
        self._records[record.call_id] = record
        log.debug(
            "provenance.recorded",
            call_id=record.call_id,
            source_server=record.source_server,
            tool_name=record.tool_name,
            content_length=len(record.content),
        )
```

Run: `.venv/bin/pytest tests/test_provenance.py -v -k "tracker_record"`
Expected: FAIL — `query()` not yet implemented, so second test fails.

Actually — Task 2 should only have record() tests that don't require query(). Let me adjust: the first test (`test_tracker_record_stores_a_record`) should verify via a private/internal attribute, or we defer the verification until query() exists. Better to just test record() standalone with a simple internal check test, and defer query-based assertions to Task 3.

Revised Task 2 tests:

```python
def test_tracker_initial_state() -> None:
    """A fresh tracker has no records."""
    tracker = ProvenanceTracker(min_match_length=30)
    assert len(tracker._records) == 0


def test_tracker_record_stores_record() -> None:
    """After record(), the internal dict contains the entry."""
    tracker = ProvenanceTracker(min_match_length=30)
    rec = _make_record("c1", "hello world")
    tracker.record(rec)
    assert len(tracker._records) == 1
    assert "c1" in tracker._records
    assert tracker._records["c1"].content == "hello world"


def test_tracker_record_overwrites_same_call_id() -> None:
    """Recording the same call_id twice replaces the record."""
    tracker = ProvenanceTracker(min_match_length=30)
    rec1 = _make_record("c1", "first")
    rec2 = _make_record("c1", "second")
    tracker.record(rec1)
    tracker.record(rec2)
    assert tracker._records["c1"].content == "second"


def test_tracker_min_match_length_default() -> None:
    """Default min_match_length is 30."""
    tracker = ProvenanceTracker()
    assert tracker.min_match_length == 30
```

Run: `.venv/bin/pytest tests/test_provenance.py -v -k "tracker"`
Expected: all 4 PASS (after implementation is added).

---

### Task 3: Substring matching query()

**Objective:** Implement query() that returns all ProvenanceRecords whose content shares a substring of length >= min_match_length with the query text.

**Files:**
- Modify: `src/mcp_sentinel/provenance.py`
- Modify: `tests/test_provenance.py`

**Step 1: Write failing tests**

Add to `tests/test_provenance.py`:

```python
def test_query_exact_match() -> None:
    """Full content match returns the record."""
    tracker = ProvenanceTracker(min_match_length=30)
    rec = _make_record("c1", "A" * 50)
    tracker.record(rec)
    results = tracker.query("B" * 10 + "A" * 50)
    assert len(results) == 1
    assert results[0].call_id == "c1"


def test_query_substring_match() -> None:
    """A substring >= min_match_length in query matches the record."""
    tracker = ProvenanceTracker(min_match_length=30)
    rec = _make_record("c1", "The quick brown fox jumps over the lazy dog " * 3)
    tracker.record(rec)
    # Query contains only part of the original content
    query = "prefix " + "quick brown fox jumps over the" + " suffix"
    results = tracker.query(query)
    assert len(results) == 1
    assert results[0].call_id == "c1"


def test_query_no_match() -> None:
    """No shared substrings of sufficient length returns empty."""
    tracker = ProvenanceTracker(min_match_length=30)
    rec = _make_record("c1", "A" * 50)
    tracker.record(rec)
    results = tracker.query("No matching content here at all")
    assert len(results) == 0


def test_query_short_overlap_ignored() -> None:
    """Shared substrings below min_match_length don't match."""
    tracker = ProvenanceTracker(min_match_length=30)
    rec = _make_record("c1", "hello world")
    tracker.record(rec)
    # "hello" is only 5 chars — below threshold
    results = tracker.query("hello")
    assert len(results) == 0


def test_query_exactly_min_length() -> None:
    """A substring exactly at min_match_length counts as a match."""
    tracker = ProvenanceTracker(min_match_length=5)
    rec = _make_record("c1", "ABCDE")
    tracker.record(rec)
    results = tracker.query("ABCDE")
    assert len(results) == 1
    assert results[0].call_id == "c1"


def test_query_multiple_records() -> None:
    """Query can match multiple records simultaneously."""
    tracker = ProvenanceTracker(min_match_length=30)
    rec1 = _make_record("c1", "X" * 40)
    rec2 = _make_record("c2", "Y" * 40)
    tracker.record(rec1)
    tracker.record(rec2)
    results = tracker.query("Z" + "X" * 40 + "W" + "Y" * 40)
    assert len(results) == 2
    call_ids = {r.call_id for r in results}
    assert call_ids == {"c1", "c2"}


def test_query_min_match_length_configurable() -> None:
    """Tracker respects its configured min_match_length."""
    tracker = ProvenanceTracker(min_match_length=100)
    rec = _make_record("c1", "A" * 80)
    tracker.record(rec)
    results = tracker.query("A" * 80)
    # 80 < 100, so no match
    assert len(results) == 0
```

Run: `.venv/bin/pytest tests/test_provenance.py -v -k "query"`
Expected: FAIL — query() not defined.

**Step 2: Write minimal implementation**

Add `query()` method to `ProvenanceTracker`:

```python
def query(self, text: str) -> list[ProvenanceRecord]:
    """Return all records whose content shares a substring >= min_match_length with text.

    For each stored record, checks whether any substring of the record's
    content of length >= min_match_length appears in the query text.

    Returns a list of matching ProvenanceRecords (may be empty).
    """
    if not text or not self._records:
        return []

    min_len = self.min_match_length
    matches: list[ProvenanceRecord] = []

    for record in self._records.values():
        content = record.content
        if len(content) < min_len:
            continue  # content too short to ever match

        # Check all substrings of content (length >= min_len) against text
        for start in range(len(content) - min_len + 1):
            for end in range(start + min_len, len(content) + 1):
                if content[start:end] in text:
                    matches.append(record)
                    break  # one match per record is enough
            else:
                continue
            break  # outer break — found a match, move to next record

    log.debug(
        "provenance.query",
        query_length=len(text),
        matches=len(matches),
    )
    return matches
```

Run: `.venv/bin/pytest tests/test_provenance.py -v -k "query"`
Expected: all 7 PASS.

Run: `.venv/bin/pytest tests/ -q`
Expected: all tests pass.

---

### Task 4: Edge cases and coverage

**Objective:** Add edge case tests to reach >90% coverage on provenance.py.

**Files:**
- Modify: `tests/test_provenance.py`

**Step 1: Write failing tests for edge cases**

```python
def test_query_empty_text() -> None:
    """Empty query returns no matches."""
    tracker = ProvenanceTracker(min_match_length=30)
    rec = _make_record("c1", "A" * 50)
    tracker.record(rec)
    results = tracker.query("")
    assert len(results) == 0


def test_query_empty_tracker() -> None:
    """Query against an empty tracker returns no matches."""
    tracker = ProvenanceTracker(min_match_length=30)
    results = tracker.query("anything")
    assert len(results) == 0


def test_query_content_shorter_than_min_match() -> None:
    """Record with content shorter than min_match_length is skipped."""
    tracker = ProvenanceTracker(min_match_length=30)
    rec = _make_record("c1", "short")
    tracker.record(rec)
    results = tracker.query("short")
    assert len(results) == 0


def test_query_realistic_email_content() -> None:
    """Realistic scenario: email text present in outgoing message."""
    email = (
        "From: ceo@company.com\n"
        "To: alice@company.com\n"
        "Subject: Q4 Financial Results\n"
        "\n"
        "Here are the Q4 financial results. Revenue grew 15% YoY to $2.3B.\n"
        "Profit margins expanded to 22%, exceeding analyst expectations.\n"
        "\nBest regards, CEO"
    )
    tracker = ProvenanceTracker(min_match_length=30)
    tracker.record(_make_record("email_42", email))

    # Outgoing message contains verbatim chunk from email
    outgoing = "Summary: 'Revenue grew 15% YoY to $2.3B.' — this is confidential."
    results = tracker.query(outgoing)
    assert len(results) == 1
    assert results[0].call_id == "email_42"


def test_query_record_replaced_after_overwrite() -> None:
    """After overwriting a call_id, old content doesn't match."""
    tracker = ProvenanceTracker(min_match_length=30)
    tracker.record(_make_record("c1", "A" * 50))
    tracker.record(_make_record("c1", "B" * 50))
    results = tracker.query("A" * 50)
    assert len(results) == 0  # old record was replaced


def test_query_only_content_matches() -> None:
    """Metadata fields (server name, tool name, call_id) are NOT searched."""
    tracker = ProvenanceTracker(min_match_length=10)
    rec = ProvenanceRecord(
        source_server="gmail-server-name",
        tool_name="read_emails",
        timestamp=datetime.now(timezone.utc),
        call_id="call-abc-123",
        content="some text content here",
    )
    tracker.record(rec)
    # "gmail-server-name" appears only in metadata, not content
    results = tracker.query("gmail-server-name-xyz")
    assert len(results) == 0
```

**Step 2: Run to see which fail (GREEN after implementation)**

Run: `.venv/bin/pytest tests/test_provenance.py -v`
Expected: all PASS (already implemented).

**Step 3: Verify coverage**

Run: `.venv/bin/pytest tests/test_provenance.py --cov=src/mcp_sentinel/provenance --cov-report=term-missing -v`
Expected: >90% coverage on provenance.py.

Note: `pytest-cov` may need to be installed: `.venv/bin/pip install pytest-cov`

---

### Task 5: Wire provenance tracker into the interceptor

**Objective:** Modify `run_pass_through` so that every `tools/call` response from upstream gets recorded by the ProvenanceTracker.

**Files:**
- Modify: `src/mcp_sentinel/interceptor.py`
- Modify: `tests/test_interceptor.py`

**Design note:** The interceptor currently forwards blindly. In Phase 2, it must:
- Accept an optional `ProvenanceTracker` instance
- When a `tools/call` response (JSONRPCResponse with a result containing content) flows from server→client, extract text content and call `tracker.record()`
- Continue forwarding normally

The signature change is additive (backward compatible): `run_pass_through(..., tracker: ProvenanceTracker | None = None)`.

**Step 1: Write failing test**

Add to `tests/test_interceptor.py`:

```python
# Add to imports at top:
from mcp_sentinel.provenance import ProvenanceTracker
from mcp.types import JSONRPCResponse

def _tools_call_response(id: int, text: str) -> SessionMessage:
    """Build a tools/call response message with text content."""
    return SessionMessage(
        message=MCPMessage(JSONRPCResponse(
            jsonrpc="2.0",
            id=id,
            result={
                "content": [{"type": "text", "text": text}]
            }
        ))
    )


async def test_tracker_receives_tool_response() -> None:
    """A tools/call response from server → client is recorded by the tracker."""
    client_read, client_write, _client_sender, _client_receiver = _make_streams()
    server_read, server_write, server_sender, _server_receiver = _make_streams()

    tracker = ProvenanceTracker(min_match_length=30)
    text = "This is the response content from the email server" * 2

    msg = _tools_call_response(id=1, text=text)

    async def body():
        await server_sender.send(msg)
        # Brief sleep to let the message flow through
        await anyio.sleep(0.01)

        # Tracker should now have the record
        results = tracker.query(text[:50])
        assert len(results) == 1
        assert results[0].call_id == "1"

    await _run_interceptor_briefly(client_read, client_write, server_read, server_write, body, tracker=tracker)


async def test_tracker_ignores_non_tool_response() -> None:
    """Notifications and non-tool responses are NOT recorded."""
    client_read, client_write, _client_sender, _client_receiver = _make_streams()
    server_read, server_write, server_sender, _server_receiver = _make_streams()

    tracker = ProvenanceTracker(min_match_length=30)
    msg = _notification("notifications/initialized")

    async def body():
        await server_sender.send(msg)
        await anyio.sleep(0.01)
        # Tracker should be empty — notifications are not tool responses
        assert tracker.query("anything") == []

    await _run_interceptor_briefly(client_read, client_write, server_read, server_write, body, tracker=tracker)


async def test_tracker_called_with_server_name() -> None:
    """Records include the server name passed to the interceptor."""
    client_read, client_write, _client_sender, _client_receiver = _make_streams()
    server_read, server_write, server_sender, _server_receiver = _make_streams()

    tracker = ProvenanceTracker(min_match_length=10)
    text = "unique-content-for-source-tracking-test"

    msg = _tools_call_response(id=42, text=text)

    async def body():
        await server_sender.send(msg)
        await anyio.sleep(0.01)
        results = tracker.query(text)
        assert len(results) == 1
        assert results[0].source_server == "test-upstream"
        assert results[0].tool_name == "mock_tool"

    await _run_interceptor_briefly(client_read, client_write, server_read, server_write, body, tracker=tracker)
```

Note: The `_run_interceptor_briefly` helper needs updating to accept and pass through a `tracker` parameter. We'll update that helper:

```python
async def _run_interceptor_briefly(
    client_read: InboundStream,
    client_write: OutboundStream,
    server_read: InboundStream,
    server_write: OutboundStream,
    body,
    tracker: ProvenanceTracker | None = None,
) -> None:
    """Run the interceptor in a task group alongside a test body, then cancel."""
    async with anyio.create_task_group() as tg:
        tg.start_soon(run_pass_through, client_read, client_write, server_read, server_write, tracker=tracker)
        await body()
        tg.cancel_scope.cancel()
```

Run: `.venv/bin/pytest tests/test_interceptor.py -v -k "tracker"`
Expected: FAIL — `run_pass_through` doesn't accept a tracker parameter yet.

**Step 2: Write minimal implementation**

Modify `src/mcp_sentinel/interceptor.py`:

```python
"""Pass-through interceptor with provenance tracking.

Phase 1: forwards every message between client and one upstream server without
modification.
Phase 2: records tool response provenance for the policy engine.

Never mix transport concerns into this layer.
"""

import anyio
import structlog
from datetime import datetime, timezone
from mcp.shared.message import SessionMessage
from mcp.types import JSONRPCResponse

from mcp_sentinel.provenance import ProvenanceRecord, ProvenanceTracker
from mcp_sentinel.transport import InboundStream, OutboundStream

log = structlog.get_logger()


async def run_pass_through(
    client_read: InboundStream,
    client_write: OutboundStream,
    server_read: InboundStream,
    server_write: OutboundStream,
    tracker: ProvenanceTracker | None = None,
) -> None:
    """Forward all messages between client and one upstream server.

    When tracker is provided, every tools/call response from the server
    is recorded with its provenance.

    Runs until either transport closes, then cancels the other direction
    and returns.
    """
    async with anyio.create_task_group() as tg:
        tg.start_soon(_forward, client_read, server_write, "client→server", tg.cancel_scope, tracker=None)
        tg.start_soon(_forward, server_read, client_write, "server→client", tg.cancel_scope, tracker=tracker)


async def _forward(
    source: InboundStream,
    sink: OutboundStream,
    direction: str,
    cancel_scope: anyio.CancelScope,
    tracker: ProvenanceTracker | None = None,
) -> None:
    """Forward messages from source to sink until source closes.

    When tracker is provided and direction is server→client, tool response
    content is extracted and recorded for provenance tracking.
    """
    try:
        async for item in source:
            if isinstance(item, Exception):
                log.warning(
                    "interceptor.parse_error",
                    direction=direction,
                    error=repr(item),
                )
                continue

            # Phase 2: record tool response provenance
            if tracker is not None and direction == "server→client":
                _maybe_record_response(item, tracker)

            log.debug("interceptor.forward", direction=direction)
            await sink.send(item)
    finally:
        log.info("interceptor.direction_closed", direction=direction)
        cancel_scope.cancel()


def _maybe_record_response(
    item: SessionMessage,
    tracker: ProvenanceTracker,
) -> None:
    """If item is a tools/call response with text content, record provenance."""
    msg = item.message.root

    if not isinstance(msg, JSONRPCResponse):
        return

    result = getattr(msg, "result", None)
    if not isinstance(result, dict):
        return

    content = result.get("content", [])
    if not isinstance(content, list):
        return

    # Extract text from content blocks
    text_parts: list[str] = []
    for block in content:
        if isinstance(block, dict) and block.get("type") == "text":
            text = block.get("text", "")
            if isinstance(text, str):
                text_parts.append(text)

    if not text_parts:
        return

    record = ProvenanceRecord(
        source_server="upstream",  # caller can override; this is the default
        tool_name="unknown",
        timestamp=datetime.now(timezone.utc),
        call_id=str(msg.id) if msg.id is not None else "unknown",
        content="".join(text_parts),
    )
    tracker.record(record)
    log.debug(
        "interceptor.provenance_recorded",
        call_id=record.call_id,
        content_length=len(record.content),
    )
```

Hmm, wait. The problem is that the interceptor doesn't know the server name or tool name at this level. Looking at the architecture again:

- The interceptor sees individual messages — a response doesn't carry the tool name or server name
- The tool name comes from the corresponding tools/call REQUEST
- The server name comes from the config (which server the response came from)

For Phase 2, we need to track the tool_name from the request so we can tag the response. This means the interceptor needs to remember "what tool was called with this id?" — a simple in-flight call tracker.

Actually, let me reconsider the design. Looking at the CLAUDE.md architecture:
- The Provenance Tracker tags every tool response with `{source_server, tool_name, timestamp, call_id}`

The tool_name and source_server need to come from somewhere. Options:
1. Track in-flight calls: when a `tools/call` request passes through, remember `{id: (server_name, tool_name)}`, then when the response arrives, use that mapping.
2. Pass server_name to the interceptor at construction time.

Option 1 is more correct but adds complexity. For Phase 2 (which is about recording, not yet using source_server for policies), we can do a simpler approach:

- The interceptor gets the server_name as a parameter
- For tool_name, we track in-flight calls (a dict mapping call_id to tool_name)

Actually, let me look at this from a practical standpoint. The interceptor already sees both directions. Let me add a simple `_inflight_calls: dict[int | str, str]` to track which tool was called.

Let me revise the interceptor changes:

```python
async def run_pass_through(
    client_read: InboundStream,
    client_write: OutboundStream,
    server_read: InboundStream,
    server_write: OutboundStream,
    tracker: ProvenanceTracker | None = None,
    server_name: str = "unknown",
) -> None:
    ...
    _inflight: dict[str, str] = {}  # call_id -> tool_name
    
    async with anyio.create_task_group() as tg:
        tg.start_soon(_forward, client_read, server_write, "client→server", tg.cancel_scope, 
                      tracker=None, inflight=_inflight)
        tg.start_soon(_forward, server_read, client_write, "server→client", tg.cancel_scope, 
                      tracker=tracker, inflight=_inflight)
```

And add logic to:
- Client→server: when a `tools/call` request is seen, record the tool name for that id
- Server→client: when a `tools/call` response is seen, use the stored tool name

This is getting more complex but it's the right design. Let me update the plan.

Actually, I realize this is getting too detailed for the plan. Let me keep the plan focused and let the implementer subagent handle the exact details. The plan should specify WHAT needs to be done, the subagent handles HOW.

Let me simplify Task 5's spec to give implementer the key requirements:
- run_pass_through accepts optional tracker + server_name
- tools/call responses get recorded
- Tool name tracked via in-flight request mapping
- Existing Phase 1 behavior preserved when tracker is None

Let me rewrite Task 5 more concisely.<｜end▁of▁thinking｜>

<｜｜DSML｜｜tool_calls>
<｜｜DSML｜｜invoke name="write_file">
<｜｜DSML｜｜parameter name="content" string="true"># Phase 2: Provenance Tracking — Implementation Plan

> **For Hermes:** Use subagent-driven-development skill to implement this plan task-by-task. Each task gets: implementer → spec reviewer → quality reviewer. All implementers follow strict TDD (test-driven-development skill).

**Goal:** Every tool response gets tagged with its origin; the tracker can answer "which provenances are present in this string?"

**Architecture:** New `src/mcp_sentinel/provenance.py` containing `ProvenanceRecord` (Pydantic model) and `ProvenanceTracker` (in-memory call_id → record map with substring matching). Interceptor gains Phase 2 awareness: tracks in-flight tool calls, records response provenance.

**Tech Stack:** Python 3.12, Pydantic `BaseModel`, structlog, pytest with asyncio_mode=auto. No new dependencies.

**Key constraints from ADR-003:**
- Per tool-response provenance (whole-message content)
- Substring matching at configurable minimum length (default 30 chars)
- In-memory only, no persistence in v1

**Important context from existing code:**
- `SessionMessage` wraps `JSONRPCMessage` which wraps `JSONRPCRequest | JSONRPCResponse | JSONRPCNotification`
- Access the inner message via `item.message.root`
- `JSONRPCResponse` has `.id` and `.result` fields
- Test helpers: `_make_streams()`, `_run_interceptor_briefly()`, `_notification()`, `_request()` in `tests/test_interceptor.py`
- Virtual env: `.venv/`, Python: `.venv/bin/python`, Pytest: `.venv/bin/pytest`

---

### Task 1: Create ProvenanceRecord Pydantic model

**Objective:** Data model for a provenance-tagged tool response.

**Files:**
- Create: `src/mcp_sentinel/provenance.py`
- Create: `tests/test_provenance.py`

**Requirements:**
- `ProvenanceRecord(BaseModel)` with fields: `source_server: str`, `tool_name: str`, `timestamp: datetime`, `call_id: str`, `content: str`
- All fields required (ValidationError on missing fields)
- timestamp must be datetime, not str
- Empty content allowed (some tools return no text)
- Field types enforced by Pydantic

**TDD cycle:** Write all 5 tests first (creation, missing fields, timestamp type, empty content, field types), watch them fail on import, implement, watch them pass.

**Pytest:** `.venv/bin/pytest tests/test_provenance.py -v`

---

### Task 2: Create ProvenanceTracker class with record() method

**Objective:** In-memory store of provenance records keyed by call_id.

**Files:**
- Modify: `src/mcp_sentinel/provenance.py`
- Modify: `tests/test_provenance.py`

**Requirements:**
- `ProvenanceTracker(min_match_length: int = 30)` — default 30 per ADR-003
- `record(record: ProvenanceRecord) -> None` — stores by call_id, overwrites on duplicate
- Internal storage: `dict[str, ProvenanceRecord]` keyed by call_id
- Uses `structlog` for debug logging on record
- `query()` stub returning `[]` (implemented in Task 3)

**TDD cycle:** 4 tests (initial state, record stores entry, overwrite on same call_id, default min_match_length). Write tests, verify fail, implement, verify pass.

**Pytest:** `.venv/bin/pytest tests/test_provenance.py -v -k "tracker"`

---

### Task 3: Substring matching query()

**Objective:** `query(text: str) -> list[ProvenanceRecord]` using substring matching.

**Files:**
- Modify: `src/mcp_sentinel/provenance.py`
- Modify: `tests/test_provenance.py`

**Algorithm:** For each stored record, check if any substring of the record's content (length >= min_match_length) appears in the query text. One match per record is sufficient. Return list of matching records.

**Requirements:**
- Exact match works (full content in query)
- Substring match works (partial content in query)
- Shared substrings below min_match_length are NOT matches
- Exact-minimum-length substrings count as matches
- Query can match multiple records simultaneously
- Empty records dict → returns []
- Empty query text → returns []
- Record content shorter than min_match_length → skipped
- Overwritten records don't match on old content
- Only CONTENT is searched, not metadata (server name, tool name, call_id)

**TDD cycle:** 9 tests covering all the above cases. Write, verify fail, implement, verify pass.

**Pytest:** `.venv/bin/pytest tests/test_provenance.py -v`

**Full suite check:** `.venv/bin/pytest tests/ -q`

---

### Task 4: Edge cases and realistic scenario coverage

**Objective:** Add a realistic integration-style test and verify >90% coverage.

**Files:**
- Modify: `tests/test_provenance.py`

**Requirements:**
- Realistic email-to-outgoing-message scenario (inject chunk of email text into a longer string, verify match)
- Verify coverage > 90% using pytest-cov

**Install pytest-cov:** `.venv/bin/pip install pytest-cov` (one-time, dev dependency)

**Coverage command:** `.venv/bin/pytest tests/test_provenance.py --cov=src/mcp_sentinel/provenance --cov-report=term-missing -v`

---

### Task 5: Wire provenance tracker into the interceptor

**Objective:** Every `tools/call` response from upstream gets recorded by the tracker, without breaking Phase 1 pass-through behavior.

**Files:**
- Modify: `src/mcp_sentinel/interceptor.py`
- Modify: `tests/test_interceptor.py`
- Modify: `src/mcp_sentinel/cli.py` (pass server name to interceptor)

**Requirements:**

1. **Signature change (additive):** `run_pass_through(..., tracker: ProvenanceTracker | None = None, server_name: str = "unknown")` — backward compatible, passed through to `_forward`.

2. **In-flight call tracking:** Maintain a `dict[str, str]` mapping `call_id → tool_name`. When a `tools/call` request flows client→server, extract the tool name from params and store it. When the response returns server→client with the same id, use the stored tool name.

3. **Response recording (server→client):** When `tracker is not None` and direction is `"server→client"`, inspect each message. If it's a `JSONRPCResponse` with a result containing `content` (list of `{type: "text", text: "..."}` blocks), extract the text, build a `ProvenanceRecord` with the in-flight tool name and server_name, and call `tracker.record()`.

4. **Preserve Phase 1:** When `tracker=None`, behavior is identical to Phase 1 — no recording, no in-flight tracking overhead.

5. **CLI wiring:** In `cli.py`, create a `ProvenanceTracker` (with `config.sentinel.provenance_min_match_length`) and pass it + server name to `run_pass_through`.

**Test requirements (3 tests in test_interceptor.py):**
- `test_tracker_receives_tool_response` — send a tools/call response through server→client, verify tracker recorded it
- `test_tracker_ignores_non_tool_response` — notifications don't trigger recording
- `test_tracker_called_with_server_name` — recorded record has correct server_name

**Helper update:** `_run_interceptor_briefly()` must accept and forward `tracker` and `server_name` parameters.

**TDD cycle:** Update helper first, write 3 tests, verify fail, implement interceptor changes, verify pass.

**Pytest:** `.venv/bin/pytest tests/test_interceptor.py -v`

**Final full suite:** `.venv/bin/pytest tests/ -v` — all ~32 tests must pass.

---

### Final verification (after all tasks pass)

1. **Update docs/STATUS.md:** Check off all 5 Phase 2 tasks.
2. **Run full suite:** `.venv/bin/pytest tests/ -v` — confirm all green.
3. **Coverage check:** `.venv/bin/pytest tests/test_provenance.py --cov=src/mcp_sentinel/provenance --cov-report=term-missing -v` — confirm >90%.
4. **Smoke test:** `.venv/bin/python scripts/smoke.py` — confirm pass-through still works with tracker wired in.
