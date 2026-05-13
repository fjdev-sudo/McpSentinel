import pytest
import json
import os
from pathlib import Path
from datetime import datetime
from mcp_sentinel.audit import AuditEntry, write_entry
from mcp_sentinel.policy_engine import Decision

def test_write_entry_creates_file(tmp_path):
    log_path = tmp_path / "audit.jsonl"
    entry = AuditEntry(
        timestamp=datetime.now(),
        decision=Decision.ALLOW,
        rule=None,
        sink="gmail.send_email",
        sources=["filesystem.read_file"],
        call_id="call-1",
        tool_name="send_email"
    )
    
    write_entry(log_path, entry)
    
    assert log_path.exists()
    assert log_path.stat().st_size > 0

def test_write_entry_appends(tmp_path):
    log_path = tmp_path / "audit.jsonl"
    entry1 = AuditEntry(
        timestamp=datetime.now(),
        decision=Decision.ALLOW,
        rule=None,
        sink="sink1",
        sources=["src1"],
        call_id="id1",
        tool_name="tool1"
    )
    entry2 = AuditEntry(
        timestamp=datetime.now(),
        decision=Decision.DENY,
        rule="block-rule",
        sink="sink2",
        sources=["src2"],
        call_id="id2",
        tool_name="tool2"
    )
    
    write_entry(log_path, entry1)
    write_entry(log_path, entry2)
    
    with open(log_path, "r") as f:
        lines = f.readlines()
    
    assert len(lines) == 2
    assert "id1" in lines[0]
    assert "id2" in lines[1]

def test_entry_json_is_valid_with_all_fields(tmp_path):
    log_path = tmp_path / "audit.jsonl"
    ts = datetime(2026, 5, 13, 16, 58, 0)
    entry = AuditEntry(
        timestamp=ts,
        decision=Decision.DENY,
        rule="my-rule",
        sink="sink",
        sources=["src1", "src2"],
        call_id="id-123",
        tool_name="tool"
    )
    
    write_entry(log_path, entry)
    
    with open(log_path, "r") as f:
        data = json.loads(f.read())
    
    assert data["decision"] == "deny"
    assert data["rule"] == "my-rule"
    assert data["sink"] == "sink"
    assert data["sources"] == ["src1", "src2"]
    assert data["call_id"] == "id-123"
    assert data["tool_name"] == "tool"
    # Pydantic default datetime serialization usually includes 'Z' or offset if present
    # but we just want to ensure it's there and parses back
    assert "2026-05-13T16:58:00" in data["timestamp"]

def test_entry_with_rule_none_writes_null(tmp_path):
    log_path = tmp_path / "audit.jsonl"
    entry = AuditEntry(
        timestamp=datetime.now(),
        decision=Decision.ALLOW,
        rule=None,
        sink="sink",
        sources=[],
        call_id="id",
        tool_name="tool"
    )
    
    write_entry(log_path, entry)
    
    with open(log_path, "r") as f:
        data = json.loads(f.read())
    
    assert data["rule"] is None
