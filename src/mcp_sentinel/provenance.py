"""Provenance tracking — tags tool responses with their origin."""
from datetime import datetime

from pydantic import BaseModel
import structlog

logger = structlog.get_logger(__name__)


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


class ProvenanceTracker:
    """Tracks tool response provenance and matches against them.

    This class maintains a stateful record of all tool responses received
    during a session and provides methods to search for their presence
    in new strings (e.g., outgoing tool calls).
    """

    def __init__(self, min_match_length: int = 30) -> None:
        """Initialize the tracker.

        :param min_match_length: Minimum substring length for a match.
        """
        self.min_match_length = min_match_length
        self._records: dict[str, ProvenanceRecord] = {}

    def record(self, record: ProvenanceRecord) -> None:
        """Store a provenance record, overwriting if call_id exists.

        :param record: The provenance record to store.
        """
        if record.call_id in self._records:
            logger.warning("provenance_overwrite", call_id=record.call_id)

        logger.debug("recording_provenance", call_id=record.call_id, server=record.source_server)
        self._records[record.call_id] = record

    def query(self, text: str) -> list[ProvenanceRecord]:
        """Return all records whose content shares a substring >= min_match_length with text.

        For each stored record, checks whether any substring of the record's
        content of length >= min_match_length appears in the query text.

        Strategy: Sliding window on stored content.
        Complexity: O(NumRecords * ContentLength * TextLength).
        Chosen for thesis-simplicity over Aho-Corasick or Suffix Trees.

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
            # Optimization: One match per record is sufficient.
            found = False
            for start in range(len(content) - min_len + 1):
                # We only need to check substrings of EXACTLY min_len. 
                # If a longer substring is in text, then its first min_len chars 
                # are also in text.
                if content[start : start + min_len] in text:
                    found = True
                    break
            
            if found:
                matches.append(record)

        logger.debug(
            "provenance.query",
            query_length=len(text),
            matches=len(matches),
        )
        return matches
