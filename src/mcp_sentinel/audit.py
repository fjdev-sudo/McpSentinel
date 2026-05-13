from datetime import datetime
from pathlib import Path
from pydantic import BaseModel
from mcp_sentinel.policy_engine import Decision

class AuditEntry(BaseModel):
    """An entry in the audit log representing a decision made by the policy engine."""
    timestamp: datetime
    decision: Decision
    rule: str | None
    sink: str
    sources: list[str]
    call_id: str
    tool_name: str

def write_entry(path: Path, entry: AuditEntry) -> None:
    """Appends one AuditEntry to the specified path in JSONL format.
    
    The file is opened in append mode and flushed after writing.
    """
    line = entry.model_dump_json() + "\n"
    with open(path, "a", encoding="utf-8") as f:
        f.write(line)
        f.flush()
