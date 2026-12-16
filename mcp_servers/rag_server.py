"""
MCP server for vector RAG
Responsibility:
    -Semantic search over research papers using vector embeddings
    - Expose ONE TOOL: search_papers
WHY IT'S SEPAERATE:
    -If ChromaDB needs to be reloaded, only this server restarts
    - Can be scaled or replaced independently of KG/Calendar
    -The host doesn't need to know how ChromaDB works
TRANSPORT: stdio (MCP default for local servers)
USAGE: The host's client manager spawns this as a subprocess.
"""
import asyncio
import sys
from pathlib import Path
# Here since we are currently in mcp_servers folders here since we need to use shared.config imports they will fail as python wont
# be able to find shared folder because it's a sibling, not a child
# Hence we use insert the project root into sys.path so import work. to handle any pitfalls when running mcp servers as subprocessed
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
#-------Third party imports
import chromadb
from mcp.server import MCPServer
# from mcp.server.stdio import stdio_server
from mcp.types import TextContent
# Local imports 
from shared.config import CHROMA_PORT,CHROMA_HOST, CHROMA_COLLECTION, ENABLE_LLM_QUERY_PROCESSING
from shared.logging_setup import setup_logger
from search_utils import SimpleSearch
from query_processor import QueryProcessor
#Logger
logger = setup_logger("rag_server")
# Initialize RAG components ONCE at module laod
#-ChromaDB client setup is expensive (reas index from disk)
#- QueryProcessor loads spaCy models
#- Doing this once per server startup is far faster than per tool call,
#- The tool then just calls the pre-initialized objects.
logger.info(f"Connecting to ChromaDB at {CHROMA_HOST}:{CHROMA_PORT}")




chroma_client = chromadb.HttpClient(host=CHROMA_HOST,port=CHROMA_PORT)
collection = chroma_client.get_collection(CHROMA_COLLECTION)
searcher = SimpleSearch(collection)
query_processor = QueryProcessor(use_llm=ENABLE_LLM_QUERY_PROCESSING)
logger.info(f"ChromaDB ready: {collection.count():,} papers")
# Create the MCP server instance
# MCPServer is the object that MCP clients connect to.
# It handles to protocol, tool discovery, and request routhing.
mcp = MCPServer("rag-server")
# Defining the tool
# we must use @mcp.tool() decorator and docstring to explain function as it will generate json schema and registers it with server.
# The host will discover this tool via a tools/list request, the functin's body is what runs when the LLM calls this tool.
@mcp.tool()
def search_papers(query: str, limit: int=5, year: int=None) -> list:
    """
    Semantic search for research papers by topic.
    Use this when the user wants to find papers about a concept,
    method, or research area ("Papers about AI safety" or "work on transformers in computer vision".)
    Do not use this for finding specific author or paper ID.
    ARGS:
        query: The search query 
        limit: Number of results to retrun 
        year: Optional year filter
    Returns:
        List of matching paper with title, year, venue, and score.
    """
    # Every tool call is logger. this becomes invaluable for debugging to check "why did the LLM call that tool?"
    logger.info(f"search_papers called: query='{query}' limit = {limit} year = {year}")
    try:
        # query_processor cleans the query remove stop words, extracts filters like year.
        processed = query_processor.process(query)
        # Only pass where to ChromaDB if a year filter exists.
        #ChromaDB rejects empty dicts 
        filters = {'year': str(year)} if year else None
        # The actual vector search, chromaDB converts the query into an embedding and finds nearest neighbour
        results = searcher.search(
            query = processed['cleaned'],
            n_results = limit,
            filters = filters
        )
        # Build a human-readable string, not raw json. The LLM reads this a context. Formatted text is easier
        # for the model to reason about than nested dcits.
        output = []
        output.append(f"Serach Results for: '{query}'")
        output.append(f"Found {len(results)} papers")
        output.append("=" * 50)
        for i, paper in enumerate(results, 1):
            meta = paper['metadata']
            output.append(f"\n{i}.**{meta.get('title','Untitled')}**")
            output.append(f"Year: {meta.get('year','N/A')}")
            if meta.get('booktitle'):
                output.append(f" Conference: {meta['booktitle']}")
            elif meta.get('journal'):
                output.append(f" Journal: {meta['journal']}")
            output.append(f" Relevance: {paper['score']:.3f}")
            # The LLM needs this to call downstream tools like explore paper 
            output.append(f"ID: {paper['id']}")
        # Mcp requires results wrapped in TextContent, the type='text' tells the client that this is palin text
        return [TextContent(type="text",text="\n".join(output))]
    except Exception as e:
        # If too crashes the LLM should get an error message it can reason about, broken connection as this error is the 'error as data' patterns
        logger.error(f"search_papers failed: {e}")
        return [TextContent(type="text", text=f"Search error: {str(e)}")]
#------------------------------------
#Server entry point
def main():
    """
    Start the MCP server on stdio transport.
    stdio: For local servers, stdion is simpler than HTTP.
        -No port conflicts
        -No network configuration
        -The host spawns the server as a subprocess and pipes stdin/stdout between them.
    """
    logger.info("=" * 60)
    logger.info(f"RAG Server starting (stdio transport)")
    logger.info("=" * 60)
    # stdio_server() is an async context manager.
    # It yields two streams (read, write) that the MCP server uses.
    
    mcp.run()
if __name__ == "__main__":
    # MCP servers are async they need an event loop to handle concurrent requests from the host.
    main()

                

                