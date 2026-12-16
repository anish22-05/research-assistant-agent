"""
Manages MCP client connections to all servers.
RESPONSIBILITY: 
-spawn each MCP server as a subprocess
-Establish an MCP client session with each server
-Discover each server's tools
-Aggregate tools into one OpenAI-compatible list
-Route tool calls to the correct server.
WHY IT EXISTS:
-The LLM sees ONE unified tool list, not three separate servers
-The host routes each tool call to the right server automatically
-Adding a new server = one entry in SERVER_CONFIGS (no other changes)
This is the orchestration layer. It's what makes the mutli-server architecture work.
"""
import asyncio
import sys
from contextlib import AsyncExitStack
from typing import Dict, List, Any
# Clientsession: the mcp client that talks to a server, Stdioserverparameters: describes how to spawn a server subproces
# stdion_Client the transport that connects to a stdio server
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from shared.logging_setup import setup_logger
logger = setup_logger("client_manager")

class MCPClientManager:
    """
    Manages multiple MCP client connections.
    Each server gets:
    - Its own subprocess (spawned by StdioServerParameters)
    - Its own ClientSession for protocol communication
    - Its own tool list discovered at connect time.
    The manager aggregates all tools into one list for the LLM and routes calls based on the namespaced tool name.
    """
    def __init__(self):
        # We nee to look up sessions by server name when rooting calls. A dict gives O(1) lookup.
        self.sessions: Dict[str, ClientSession] = {}
        # we report which server provides which tools, Namespace them consistently.
        self.tools_by_server: Dict[str, List[Dict]] = {}
        # Each server connection needs its own async context manager, we need to keep them all alive for the lifetime of the host
        # and close them all cleanly at shutdown. so we use AsyncExitStack
        self.exit_stack = AsyncExitStack()
    async def connect_to_server(self,server_name: str, script_path: str):
        """
        Connect to ONE MCP server via stdio.
        Steps:
            1. Describe how to spawn the server (commands + args)
            2. Spawn the subprocess and establish stdion transport 
            3. Create an MCP clent session
            4. Initialize the session handshake
            5. Discover the server's tools
        ARGS: 
            server_name: Logical name "rag", "kg", "calendar"
            script_path: Path to the server script "mcp_servers/rag_server.py"
        """
        logger.info(f"Connecting to '{server_name}' at {script_path}...")
        #This tells the MCP client How to launch the server.
        # - Command = sys.executable: the SAME interpreter running the host.
        #   A bare "python3" resolves to the system Python unless the venv is
        #   activated, and that Python lacks the mcp package, so servers crash.
        # - args= [script_path]: the script to run
        # -env = None: inherit the current environment 
        # already loaded by the parent process
        server_params = StdioServerParameters(
            command = sys.executable,
            args = [script_path],
            env=None
        )
        try:
            # We want the connection to stay alive for the whole host lifetime, not just for this function.
            #AsyncExistStack keeps the context managers alive until we call close()
            stdio_transport = await self.exit_stack.enter_async_context(stdio_client(server_params))
            read_stream, write_stream = stdio_transport
            # The transport is the raw pipe the session is the MCP protocol layer on top: it sends tool/list, tools/call
            # and parses the response
            session = await self.exit_stack.enter_async_context(ClientSession(read_stream, write_stream))
            await session.initialize()
            #MCP requires a handshake. This exchanges protocol versions and capabilities. skipping it means subsequent call fail.
            self.sessions[server_name]= session
            #list_tools(): key feature to mcp is that host doesn't hardcode schemas if you add a tool to a server, the host
            # discovers it automatically
            response = await session.list_tools()
            # We normalize the tool schema so we can convert it to OpenAI format later. Keeping the raw MCP tool object would
            # tie us to MCP's structure.
            self.tools_by_server[server_name] = [
                {
                    "name": tool.name,
                    "description": tool.description,
                    "input_schema": tool.input_schema,
                }
                for tool in response.tools
            ]
            logger.info(
                f"'{server_name}':"
                f"{len(self.tools_by_server[server_name])} tools discovered"
            )
        except Exception as e:
            # we log it but don't crash the whole host. as calendar api is down but rag and kg still work. 
            # partial degradation beats total failure.
            logger.error(f"Failed to connect to '{server_name}':{e}")
            raise
    async def connect_all(self, server_configs: List[Dict]):
        """
        Connect to all servers sequentially.
        Args:
            server_configs: List of dicta like:
            [
            {"name":"rag", "script":"mcp_servers/rag_server.py"},
            {"name":""kg", "script": "mcp_servers/kg_server.py"},
            {"name": "calendar","script": "mcp_servers/calendar_server_mcp.py"},
            ]
        """
        logger.info(f"Connecting to {len(server_configs)} servers...")
        # server startup is fast and sequential startup gives cleaner logs.
        for config in server_configs:
            await self.connect_to_server(config["name"], config["script"])
        total_tools = sum(len(t) for t in self.tools_by_server.values())
        logger.info(f"All servers connected. Total tools: {total_tools}")
    def get_all_tools_openai_format(self)-> List[Dict]:
        """
        Aggregate all tools from all servers into OpenAI function-calling format.
        WHY namespace prefix:
        -If two servers both had a tool called 'search', they'd collide.
        -Namespacing makes them unique: 'rag_search' and 'kg_serach'.
        -The prefix also tells the LLM which server owns the tool, which can help it reason about capabilities.
        Returns:
            List of OpenAI function schema.
        """
        all_tools = []
        for server_name, tools in self.tools_by_server.items():
            for tool in tools:
                # common convention for namespacing, single underscore could appear in real tool names.
                namespaced_name = f"{server_name}__{tool['name']}"
                all_tools.append({
                    "type": "function",
                    "function": {
                        "name": namespaced_name,
                        # The LLM sees this an knows the tool's origin.
                        "description": f"[{server_name}]{tool['description']}",
                        "parameters": tool["input_schema"],
                    }
                })
        return all_tools
    async def call_tool(self,namespaced_name: str, args: Dict) -> str:
        """
        Route a tool call to the correct server.
        Args:
            namespaced_name: "rag__search_papers" or "calendar__schedule_reading"
            args: The arguments the LLM passed to the tool.
        Returns: 
            The tool's response as a string 
        """
        # validating format if llm hallucinates a tool name, so it should show clear error
        if "__" not in namespaced_name:
            return f"Invalid tool name: '{namespaced_name}' (expected 'server_tool')"
        # The tool name could itself contain underscore. We only want to split on the first '__'
        server_name, tool_name = namespaced_name.split("__",1)
        if server_name not in self.sessions:
            return f" Server not connected: '{server_name}'"
        session = self.sessions[server_name]
        try:
            # This is the mcp protocol call. The session handles sericalization, tranport and response parsing.
            result = await session.call_tool(tool_name, args)
            # MCP tool results are lists of content objects. Each has a '.text' attribute for text content. We join them into one
            # string so the LLM sees a coherent response.
            if result.content:
                return "\n".join(
                    c.text for c in result.content
                    if  hasattr(c,"text")
                )
            return "Tool returned no content."
        except Exception as e:
            # If a tool fails, the LLM should see the error and decide what to do raising would crash the host.
            logger.error(f"Tool call failed[{namespaced_name}]:{e}")
            return f"Error calling '{namespaced_name}':{str(e)}"
    async def close(self):
        """
        Close all MCP connections cleanly.
        WHY a close on the stack:
        AsyncExitStack closes context managers in REVERSE order(LIFO). This ensures sessions are closed
        before their transports, preventing "already closed" errors.
        """
        logger.info("Closing all MCP connections...")
        await self.exit_stack.aclose()
        logger.info("All connections closed")
        

