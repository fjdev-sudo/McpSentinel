"""Pass-through interceptor.

Phase 1: forwards every message between client and one upstream server without
modification. Later phases add provenance tracking and policy enforcement here.

Never mix transport concerns into this layer.
"""

import anyio
import datetime
import json
from pathlib import Path
import typing
import structlog
from mcp.types import JSONRPCRequest, JSONRPCResponse, JSONRPCError
from mcp.shared.message import SessionMessage
from mcp.types import JSONRPCMessage as MCPMessage

from mcp_sentinel.transport import InboundStream, OutboundStream
from mcp_sentinel.provenance import ProvenanceTracker, ProvenanceRecord
from mcp_sentinel.policy_engine import Policy, Decision, evaluate
from mcp_sentinel.audit import AuditEntry, write_entry

log = structlog.get_logger()

Direction = typing.Literal["client→server", "server→client"]


async def run_pass_through(
    client_read: InboundStream,
    client_write: OutboundStream,
    server_read: InboundStream,
    server_write: OutboundStream,
    tracker: ProvenanceTracker | None = None,
    server_name: str = "unknown",
    policy: Policy | None = None,
    audit_log_path: Path | None = None,
) -> None:
    """Forward all messages between client and one upstream server.

    Runs until either transport closes, then cancels the other direction
    and returns.
    """
    # Mapping call_id -> tool_name to associate responses with tool name
    inflight: dict[str, str] = {}

    async with anyio.create_task_group() as tg:
        tg.start_soon(
            _forward,
            client_read,
            server_write,
            "client→server",
            tg.cancel_scope,
            tracker,
            server_name,
            inflight,
            policy,
            audit_log_path,
            client_write,
        )
        tg.start_soon(
            _forward,
            server_read,
            client_write,
            "server→client",
            tg.cancel_scope,
            tracker,
            server_name,
            inflight,
            None,
            None,
            None,
        )


async def _forward(
    source: InboundStream,
    sink: OutboundStream,
    direction: Direction,
    cancel_scope: anyio.CancelScope,
    tracker: ProvenanceTracker | None,
    server_name: str,
    inflight: dict[str, str],
    policy: Policy | None,
    audit_log_path: Path | None,
    error_write: OutboundStream | None,
) -> None:
    """Forward messages from source to sink until source closes.

    Exceptions (parse errors from the transport layer) are logged and skipped
    — they are never forwarded. When source closes, the shared cancel_scope is
    cancelled so the sibling task stops too.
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

            if policy is not None and direction == "client→server":
                if await _check_policy_and_audit(item, server_name, tracker, policy, audit_log_path, error_write):
                    # If it was a tools/call that got denied, we don't forward it
                    continue

            if tracker is not None:
                _track_message(item, direction, tracker, server_name, inflight)

            log.debug("interceptor.forward", direction=direction)
            await sink.send(item)
    finally:
        log.info("interceptor.direction_closed", direction=direction)
        cancel_scope.cancel()


def _track_message(
    item: SessionMessage,
    direction: Direction,
    tracker: ProvenanceTracker,
    server_name: str,
    inflight: dict[str, str],
) -> None:
    """Extract tool calls and record tool responses for provenance.

    Fail-closed: any exception during tracking is logged and swallowed
    so tracking bugs never break the message forwarding pipeline.
    """
    try:
        _track_message_unchecked(item, direction, tracker, server_name, inflight)
    except Exception:
        log.exception(
            "interceptor.tracking_error",
            direction=direction,
        )


def _track_message_unchecked(
    item: SessionMessage,
    direction: Direction,
    tracker: ProvenanceTracker,
    server_name: str,
    inflight: dict[str, str],
) -> None:
    msg = item.message.root
    if direction == "client→server" and isinstance(msg, JSONRPCRequest):
        if msg.method == "tools/call" and msg.params:
            tool_name = msg.params.get("name")
            if tool_name and isinstance(tool_name, str):
                inflight[str(msg.id)] = tool_name

    elif direction == "server→client" and isinstance(msg, JSONRPCResponse):
        call_id = str(msg.id)
        tool_name = inflight.pop(call_id, "unknown")

        if isinstance(msg.result, dict) and "content" in msg.result:
            content = msg.result["content"]
            if isinstance(content, list):
                texts = []
                for block in content:
                    if (
                        isinstance(block, dict)
                        and block.get("type") == "text"
                        and isinstance(block.get("text"), str)
                    ):
                        texts.append(block["text"])

                if texts:
                    record = ProvenanceRecord(
                        source_server=server_name,
                        tool_name=tool_name,
                        timestamp=datetime.datetime.now(datetime.UTC),
                        call_id=call_id,
                        content="\n".join(texts),
                    )
                    tracker.record(record)


async def _check_policy_and_audit(
    item: SessionMessage,
    server_name: str,
    tracker: ProvenanceTracker | None,
    policy: Policy,
    audit_log_path: Path | None,
    error_write: OutboundStream | None,
) -> bool:
    """Evaluate policy and write audit log. Returns True if denied."""
    msg = item.message.root
    if not (isinstance(msg, JSONRPCRequest) and msg.method == "tools/call"):
        return False

    tool_name = "unknown"
    if msg.params:
        tool_name = str(msg.params.get("name", "unknown"))

    sink = f"{server_name}.{tool_name}"
    sources: set[str] = set()
    
    try:
        args_text = ""
        if msg.params and "arguments" in msg.params:
            args_text = json.dumps(msg.params["arguments"])
        
        if tracker is not None:
            records = tracker.query(args_text)
            sources = {r.source_server for r in records}
        
        decision, rule_name = evaluate(policy, sink, sources)
    except Exception:
        log.exception("interceptor.policy_evaluation_error", sink=sink)
        decision = Decision.DENY
        rule_name = "internal_error"

    if audit_log_path:
        entry = AuditEntry(
            timestamp=datetime.datetime.now(datetime.UTC),
            decision=decision,
            rule=rule_name,
            sink=sink,
            sources=sorted(list(sources)),
            call_id=str(msg.id),
            tool_name=tool_name,
        )
        try:
            write_entry(audit_log_path, entry)
        except Exception:
            log.exception("interceptor.audit_log_error", path=audit_log_path)

    if decision == Decision.DENY:
        log.warning("interceptor.policy_denied", sink=sink, rule=rule_name)
        if error_write:
            err_msg = SessionMessage(
                message=MCPMessage(JSONRPCError(
                    jsonrpc="2.0",
                    id=msg.id,
                    error={"code": -32000, "message": f"Policy denied: {rule_name or 'default'}"}
                ))
            )
            await error_write.send(err_msg)
        return True

    return False
