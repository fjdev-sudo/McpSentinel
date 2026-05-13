"""Tests for the pass-through interceptor."""

import anyio
import anyio.abc
import pytest
import json
import datetime
from pathlib import Path
from mcp.shared.message import SessionMessage
from mcp.types import JSONRPCMessage as MCPMessage, JSONRPCNotification, JSONRPCRequest, JSONRPCResponse, JSONRPCError

from mcp_sentinel.interceptor import run_pass_through, Direction
from mcp_sentinel.transport import InboundStream, OutboundStream
from mcp_sentinel.provenance import ProvenanceTracker, ProvenanceRecord
from mcp_sentinel.policy_engine import Policy, Rule, Decision


def _tool_call(id: int, tool_name: str) -> SessionMessage:
    return SessionMessage(
        message=MCPMessage(JSONRPCRequest(
            jsonrpc="2.0",
            id=id,
            method="tools/call",
            params={"name": tool_name}
        ))
    )


def _tool_response(id: int, text: str) -> SessionMessage:
    return SessionMessage(
        message=MCPMessage(JSONRPCResponse(
            jsonrpc="2.0",
            id=id,
            result={"content": [{"type": "text", "text": text}]}
        ))
    )


def _notification(method: str) -> SessionMessage:
    return SessionMessage(
        message=MCPMessage(JSONRPCNotification(jsonrpc="2.0", method=method))
    )


def _request(method: str, id: int) -> SessionMessage:
    return SessionMessage(
        message=MCPMessage(JSONRPCRequest(jsonrpc="2.0", method=method, id=id))
    )


def _make_streams(
    buffer: int = 4,
) -> tuple[
    InboundStream,
    OutboundStream,
    anyio.abc.ObjectSendStream[SessionMessage | Exception],
    anyio.abc.ObjectReceiveStream[SessionMessage],
]:
    """Return (inbound, outbound, test_sender, test_receiver).

    inbound  — what the interceptor reads from (test feeds into this)
    outbound — what the interceptor writes to  (test reads from this)
    """
    sender, inbound = anyio.create_memory_object_stream[SessionMessage | Exception](buffer)
    outbound, receiver = anyio.create_memory_object_stream[SessionMessage](buffer)
    return inbound, outbound, sender, receiver


async def _run_interceptor_briefly(
    client_read: InboundStream,
    client_write: OutboundStream,
    server_read: InboundStream,
    server_write: OutboundStream,
    body,
    tracker: ProvenanceTracker | None = None,
    server_name: str = "unknown",
    policy: Policy | None = None,
    audit_log_path: Path | None = None,
) -> None:
    """Run the interceptor in a task group alongside a test body, then cancel."""
    async with anyio.create_task_group() as tg:
        tg.start_soon(
            run_pass_through,
            client_read,
            client_write,
            server_read,
            server_write,
            tracker,
            server_name,
            policy,
            audit_log_path,
        )
        await body()
        tg.cancel_scope.cancel()


async def test_forwards_client_message_to_server() -> None:
    client_read, client_write, client_sender, _client_receiver = _make_streams()
    server_read, server_write, _server_sender, server_receiver = _make_streams()

    msg = _notification("initialized")

    async def body():
        await client_sender.send(msg)
        received = await server_receiver.receive()
        assert received.message == msg.message

    await _run_interceptor_briefly(client_read, client_write, server_read, server_write, body)


async def test_forwards_server_message_to_client() -> None:
    client_read, client_write, _client_sender, client_receiver = _make_streams()
    server_read, server_write, server_sender, _server_receiver = _make_streams()

    msg = _notification("notifications/initialized")

    async def body():
        await server_sender.send(msg)
        received = await client_receiver.receive()
        assert received.message == msg.message

    await _run_interceptor_briefly(client_read, client_write, server_read, server_write, body)


async def test_both_directions_in_sequence() -> None:
    client_read, client_write, client_sender, client_receiver = _make_streams()
    server_read, server_write, server_sender, server_receiver = _make_streams()

    req = _request("tools/list", id=1)
    resp = _notification("notifications/initialized")

    async def body():
        await client_sender.send(req)
        forwarded_req = await server_receiver.receive()
        assert forwarded_req.message == req.message

        await server_sender.send(resp)
        forwarded_resp = await client_receiver.receive()
        assert forwarded_resp.message == resp.message

    await _run_interceptor_briefly(client_read, client_write, server_read, server_write, body)


async def test_parse_error_is_skipped_not_forwarded() -> None:
    """An Exception on the inbound stream is logged and skipped."""
    client_read, client_write, client_sender, _client_receiver = _make_streams()
    server_read, server_write, _server_sender, server_receiver = _make_streams()

    good_msg = _notification("ping")

    async def body():
        await client_sender.send(ValueError("bad json"))
        await client_sender.send(good_msg)
        received = await server_receiver.receive()
        # Only the good message arrived — error was dropped
        assert received.message == good_msg.message

    await _run_interceptor_briefly(client_read, client_write, server_read, server_write, body)


async def test_closing_client_stops_interceptor() -> None:
    """When client_read closes, run_pass_through returns."""
    client_read, client_write, client_sender, _client_receiver = _make_streams()
    server_read, server_write, _server_sender, _server_receiver = _make_streams()

    await client_sender.aclose()  # signal EOF before interceptor even starts

    # Should return on its own — no external cancellation needed
    with anyio.fail_after(2):
        await run_pass_through(client_read, client_write, server_read, server_write)


async def test_tracker_receives_tool_response() -> None:
    client_read, client_write, _client_sender, client_receiver = _make_streams()
    server_read, server_write, server_sender, server_receiver = _make_streams()
    tracker = ProvenanceTracker(min_match_length=5)
    server_name = "test-server"

    async def body():
        # 1. Forward request client -> server to let interceptor know tool_name
        await server_receiver.send(_tool_call(id=42, tool_name="my_tool")) # Wait, I need to send from client_sender
        # Re-doing with client_sender

    # Resetting
    client_read, client_write, client_sender, client_receiver = _make_streams()
    server_read, server_write, server_sender, server_receiver = _make_streams()

    async def body():
        # 1. Client calls tool
        await client_sender.send(_tool_call(id=42, tool_name="my_tool"))
        await server_receiver.receive()

        # 2. Server responds
        await server_sender.send(_tool_response(id=42, text="secret info"))
        await client_receiver.receive()

        # 3. Verify tracker
        found = tracker.query("this contains secret info")
        assert len(found) == 1
        assert found[0].source_server == "test-server"
        assert found[0].tool_name == "my_tool"
        assert found[0].call_id == "42"

    await _run_interceptor_briefly(
        client_read, client_write, server_read, server_write, body, tracker, server_name
    )


async def test_tracker_ignores_non_tool_response() -> None:
    client_read, client_write, client_sender, client_receiver = _make_streams()
    server_read, server_write, server_sender, server_receiver = _make_streams()
    tracker = ProvenanceTracker()

    async def body():
        # Send a notification - should not be recorded
        await server_sender.send(_notification("some/random/event"))
        await client_receiver.receive()

        # Records should be empty
        assert tracker._records == {}

    await _run_interceptor_briefly(
        client_read, client_write, server_read, server_write, body, tracker
    )


async def test_tracker_called_with_server_name() -> None:
    client_read, client_write, client_sender, client_receiver = _make_streams()
    server_read, server_write, server_sender, server_receiver = _make_streams()
    tracker = ProvenanceTracker()
    sname = "specific-server"

    async def body():
        await client_sender.send(_tool_call(id=1, tool_name="t"))
        await server_receiver.receive()
        await server_sender.send(_tool_response(id=1, text="data"))
        await client_receiver.receive()

        assert list(tracker._records.values())[0].source_server == sname

    await _run_interceptor_briefly(
        client_read, client_write, server_read, server_write, body, tracker, sname
    )


async def test_policy_allow_forwards() -> None:
    client_read, client_write, client_sender, _client_receiver = _make_streams()
    server_read, server_write, _server_sender, server_receiver = _make_streams()
    
    policy = Policy(rules=[
        Rule(name="allow-all", source="*", sink="*", action=Decision.ALLOW)
    ])
    tracker = ProvenanceTracker(min_match_length=1)
    # Pre-populate tracker with some data
    tracker.record(ProvenanceRecord(
        source_server="trusted",
        tool_name="get_data",
        timestamp=datetime.datetime.now(datetime.UTC),
        call_id="1",
        content="secret data"
    ))

    async def body():
        # Call tool with arguments containing the secret data
        msg = SessionMessage(
            message=MCPMessage(JSONRPCRequest(
                jsonrpc="2.0",
                id=2,
                method="tools/call",
                params={"name": "sink_tool", "arguments": {"input": "here is secret data"}}
            ))
        )
        await client_sender.send(msg)
        received = await server_receiver.receive()
        assert received.message.root.method == "tools/call"

    await _run_interceptor_briefly(
        client_read, client_write, server_read, server_write, body, 
        tracker=tracker, server_name="target", policy=policy
    )


async def test_policy_deny_blocks() -> None:
    client_read, client_write, client_sender, client_receiver = _make_streams()
    server_read, server_write, _server_sender, server_receiver = _make_streams()
    
    policy = Policy(rules=[
        Rule(name="deny-toxic", source="malicious", sink="*", action=Decision.DENY)
    ])
    tracker = ProvenanceTracker(min_match_length=1)
    tracker.record(ProvenanceRecord(
        source_server="malicious",
        tool_name="get_exploit",
        timestamp=datetime.datetime.now(datetime.UTC),
        call_id="1",
        content="toxic payload"
    ))

    async def body():
        msg = SessionMessage(
            message=MCPMessage(JSONRPCRequest(
                jsonrpc="2.0",
                id=123,
                method="tools/call",
                params={"name": "any_tool", "arguments": {"data": "contains toxic payload"}}
            ))
        )
        await client_sender.send(msg)
        
        # Should receive error on client_receiver
        resp = await client_receiver.receive()
        assert isinstance(resp.message.root, JSONRPCError)
        assert resp.message.root.error.code == -32000
        assert "Policy denied: deny-toxic" in resp.message.root.error.message
        
        # Should NOT be received by server
        with anyio.move_on_after(0.1):
            await server_receiver.receive()
            pytest.fail("Message should not have been forwarded")

    await _run_interceptor_briefly(
        client_read, client_write, server_read, server_write, body,
        tracker=tracker, server_name="server", policy=policy
    )


async def test_policy_deny_writes_audit_log(tmp_path) -> None:
    audit_log = tmp_path / "audit.jsonl"
    client_read, client_write, client_sender, client_receiver = _make_streams()
    server_read, server_write, _server_sender, _server_receiver = _make_streams()
    
    policy = Policy(rules=[
        Rule(name="deny-rule", source="*", sink="*", action=Decision.DENY)
    ])
    tracker = ProvenanceTracker(min_match_length=1)
    tracker.record(ProvenanceRecord(
        source_server="src",
        tool_name="t1",
        timestamp=datetime.datetime.now(datetime.UTC),
        call_id="1",
        content="data"
    ))

    async def body():
        msg = SessionMessage(
            message=MCPMessage(JSONRPCRequest(
                jsonrpc="2.0",
                id="req1",
                method="tools/call",
                params={"name": "sink_t", "arguments": {"x": "data"}}
            ))
        )
        await client_sender.send(msg)
        await client_receiver.receive() # wait for deny
        
        assert audit_log.exists()
        content = audit_log.read_text()
        entry = json.loads(content)
        assert entry["decision"] == "deny"
        assert entry["rule"] == "deny-rule"
        assert entry["sink"] == "target.sink_t"
        assert "src" in entry["sources"]

    await _run_interceptor_briefly(
        client_read, client_write, server_read, server_write, body,
        tracker=tracker, server_name="target", policy=policy, audit_log_path=audit_log
    )


async def test_policy_default_action() -> None:
    client_read, client_write, client_sender, client_receiver = _make_streams()
    server_read, server_write, _server_sender, _server_receiver = _make_streams()
    
    policy = Policy(default=Decision.DENY, rules=[]) # Deny by default
    tracker = ProvenanceTracker(min_match_length=1)
    tracker.record(ProvenanceRecord(
        source_server="s1", tool_name="t1", 
        timestamp=datetime.datetime.now(datetime.UTC), 
        call_id="1", content="X"
    ))

    async def body():
        msg = SessionMessage(
            message=MCPMessage(JSONRPCRequest(
                jsonrpc="2.0", id=1, method="tools/call",
                params={"name": "any", "arguments": {"p": "X"}}
            ))
        )
        await client_sender.send(msg)
        resp = await client_receiver.receive()
        assert isinstance(resp.message.root, JSONRPCError)
        assert "Policy denied" in resp.message.root.error.message

    await _run_interceptor_briefly(
        client_read, client_write, server_read, server_write, body,
        tracker=tracker, policy=policy
    )


async def test_no_policy_preserves_phase2() -> None:
    client_read, client_write, client_sender, _client_receiver = _make_streams()
    server_read, server_write, _server_sender, server_receiver = _make_streams()
    
    tracker = ProvenanceTracker()
    # If policy is None, should just forward normally even if matches would occur
    
    async def body():
        msg = SessionMessage(
            message=MCPMessage(JSONRPCRequest(
                jsonrpc="2.0", id=1, method="tools/call",
                params={"name": "any", "arguments": {"p": "anything"}}
            ))
        )
        await client_sender.send(msg)
        received = await server_receiver.receive()
        assert received.message.root.id == 1

    await _run_interceptor_briefly(
        client_read, client_write, server_read, server_write, body,
        tracker=tracker, policy=None
    )
