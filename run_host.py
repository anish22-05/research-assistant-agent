"""
Entry point for the Research Assistant host.
RESPONSIBILITY:
    - Define the list of MCP servers to connect to
    - Initialize the client manager
    - Connect to all servers
    - Create the LLM agent
    - Run the interactive query loop 
    - Cleanly shut down on exit.
WHY a SEPARATE FILE:
    -The client manager is a library.
    -This is the applications entry point 
    -Separating them means you can test the manager without starting a cli

"""
import asyncio
import sys
from mcp_host.client_manager import MCPClientManager
from mcp_host.llm_agent import LLMAgent
from shared.logging_setup import setup_logger

logger = setup_logger("host")
# Server Configurations
# Adding a new server = one dict entry
# Easy to enable/disable servers for testing
# Paths are relative to the project root the client manager passes them as subprocess args
SERVER_CONFIGS = [
    {"name": "rag","script": "mcp_servers/rag_server.py"},
    {"name": "kg","script": "mcp_servers/kg_server.py"},
    {"name": "calendar","script": "mcp_servers/calendar_server_mcp.py"}
]
async def main():
    """Main entry point for the host."""
    print("=" * 60)
    print("Researsch Assistant Host")
    print("=" * 60)
    # The agent needs the manager to discover tools. so the manager must be connected before the agent is created.
    manager = MCPClientManager()
    try:
        # Connect to all servers
        print("\n Connecting to MCP servers...")
        await manager.connect_all(SERVER_CONFIGS)
        # Print discovered tools
        #Printing tools for transparency. As user should see exactly what the LLM has access to. If a tool is missing 
        # it immedaitely obvious
        print("\n Available tools:")
        for server_name, tools in manager.tools_by_server.items():
            for tool in tools:
                print(f" [{server_name}] {tool['name']}")
        # Create LLM agent
        # The agent fetches tools from the manager at init. If the manager isn't connected, the agent gets an empty tool list.
        agent = LLMAgent(manager)
        # Interactive loop 
        print("\n" + "=" * 60)
        print("Type your query and press Enter. Type 'quit' to exit.")
        print("=" * 60 + "\n")
        while True:
            try:
                # This is a blocking call. It's fine because the user can't type while the agent is thinking.
                user_input = input("Query: ").strip()
            except EOFError:
                break
            if not user_input:
                continue
            if user_input.lower() in ("quit","q","exit"):
                print("\n Goodbye!")
                break
            # The agent is async we block here until the agent returns a final answer
            print("\n Thinking...\n")
            try:
                response = await agent.run(user_input)
                print(f"Assistant: {response}\n")
            except Exception as e:
                # If the agent crashes mid-query, we don't want to kill the whole interactive session.
                logger.error(f"Agent error: {e}")
                print(f"Error: {e}\n")
    
    except KeyboardInterrupt:
        # for exit swiftly 
        print("\n\nInterupted. Shutting down...")
    finally:
        # Ensures to close the server subprocesses cleanly
        print("\n Shutting down MCP connection....")
        await manager.close()
        print("Shutdown complete.")
if __name__ =="__main__":
    # MCP is async end-to-end. This starts the event loop and runs main() to completion
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)
        
