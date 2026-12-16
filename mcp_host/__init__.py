"""
Orchestration layer for the Research Assistant.
The host is fundamentally different from the servers:
SERVERS (MCP_SERVERS/):
-Provide capabilities via @mcp.tool() decorators
-Run as subprocesses
-Don't know about each other.
HOST (mcp_host/):
-Consumes capabilities from all servers
-Runs as the main process
-Knows about all servers
-Uses ClientSession to call tools
Files:
-client_manager.py: Manages connections to all MCP servers
-llm_agent.py: OpenAI tool-calling loop
"""
