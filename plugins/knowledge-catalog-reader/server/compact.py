"""Register JSON-returning MCP tools with a compact fallback for text-only clients."""

from functools import wraps
import json

from mcp.types import CallToolResult, TextContent


def json_tool(server, **options):
    def register(handler):
        @wraps(handler)
        async def invoke(*args, **kwargs):
            payload = await handler(*args, **kwargs)
            text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            return CallToolResult(content=[TextContent(type="text", text=text)], structuredContent=payload)

        # FastMCP inspects the wrapped handler's original signature and validates structuredContent
        # against its declared output model. Direct callers (including mention completion) still get the dict.
        server.tool(structured_output=True, **options)(invoke)
        return handler
    return register
