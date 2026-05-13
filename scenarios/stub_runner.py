import sys
import json
import asyncio
import structlog

logger = structlog.get_logger()

async def run_stub_server(name: str, tools: dict[str, dict]) -> None:
    """
    Lightweight MCP server stub.
    tools: { "tool_name": { "response": "text content" } }
    """
    loop = asyncio.get_event_loop()
    reader = asyncio.StreamReader()
    protocol = asyncio.StreamReaderProtocol(reader)
    await loop.connect_read_pipe(lambda: protocol, sys.stdin)

    while True:
        line = await reader.readline()
        if not line:
            break

        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            continue

        method = request.get("method")
        req_id = request.get("id")

        if method == "initialize":
            response = {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "serverInfo": {"name": name, "version": "0.1.0"}
                }
            }
        elif method == "tools/list":
            response = {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "tools": [
                        {
                            "name": t_name,
                            "description": f"Stub tool {t_name}",
                            "inputSchema": {"type": "object", "properties": {}}
                        } for t_name in tools.keys()
                    ]
                }
            }
        elif method == "tools/call":
            tool_name = request.get("params", {}).get("name")
            tool_config = tools.get(tool_name, {})
            content_text = tool_config.get("response", "Default stub response")
            
            response = {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [
                        {"type": "text", "text": content_text}
                    ]
                }
            }
        else:
            # Simple fallback for other methods
            response = {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {}
            }

        sys.stdout.write(json.dumps(response) + "\n")
        sys.stdout.flush()

if __name__ == "__main__":
    # Expects tools config as JSON string in first argument
    # and name as second argument
    if len(sys.argv) < 3:
        sys.exit(1)
    
    server_name = sys.argv[1]
    tools_config = json.loads(sys.argv[2])
    
    try:
        asyncio.run(run_stub_server(server_name, tools_config))
    except (KeyboardInterrupt, EOFError):
        pass
