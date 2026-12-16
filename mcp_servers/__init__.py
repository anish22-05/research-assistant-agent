"""
Mcp servers exposing capabilities as tools.
Each server is a standalone process that:
    - Runs an MCP server on stdion transport
    - Exposes tools via @mcp.tool() decorators
    - Is discovered by the host's client manager.
Servers:
    -rag_server.py: Vector search (ChromaDB)
    -kg_server.py: Knowledge Graph (Neo4j)
    -calendar_server_mcp.py: Calendar operations (local HTTP API)
"""
