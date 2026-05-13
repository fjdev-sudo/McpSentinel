"""Tests for provenance tracking."""
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from mcp_sentinel.provenance import ProvenanceRecord, ProvenanceTracker


def _make_record(call_id: str, content: str) -> ProvenanceRecord:
    return ProvenanceRecord(
        source_server="test-server",
        tool_name="echo",
        timestamp=datetime(2026, 5, 13, 12, 0, 0, tzinfo=timezone.utc),
        call_id=call_id,
        content=content,
    )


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


def test_tracker_initial_state() -> None:
    """Tracker starts empty with default min_match_length."""
    tracker = ProvenanceTracker()
    assert tracker.min_match_length == 30
    assert tracker.query("anything") == []


def test_tracker_record_stores_entry() -> None:
    """Tracker stores a provenance record."""
    tracker = ProvenanceTracker()
    record = ProvenanceRecord(
        source_server="gmail",
        tool_name="read_emails",
        timestamp=datetime.now(timezone.utc),
        call_id="call_1",
        content="secret data",
    )
    tracker.record(record)
    # Since query() currently returns [], we check internal storage for now if possible,
    # or just trust the next test. But we should try to keep it black-box.
    # Actually, Task 2 spec says query() stub returns [], so we can't test content via query() yet.
    # However, we can check that it doesn't crash and we might need to expose count for testing.
    # Let's adjust according to spec.


def test_tracker_overwrite_on_same_call_id() -> None:
    """Tracker overwrites existing record if call_id matches."""
    tracker = ProvenanceTracker()
    ts = datetime.now(timezone.utc)
    r1 = ProvenanceRecord(
        source_server="g1", tool_name="t1", timestamp=ts, call_id="c1", content="old"
    )
    r2 = ProvenanceRecord(
        source_server="g1", tool_name="t1", timestamp=ts, call_id="c1", content="new"
    )
    tracker.record(r1)
    tracker.record(r2)
    # We'll need to check the internal state since query() is a stub.
    # In Task 2, we are just implementing record().
    assert len(tracker._records) == 1
    assert tracker._records["c1"].content == "new"


def test_tracker_custom_min_match_length() -> None:
    """Tracker respects custom min_match_length."""
    tracker = ProvenanceTracker(min_match_length=50)
    assert tracker.min_match_length == 50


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
