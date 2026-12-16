"""
    The LLM Agent orchestrate tool calls.
    Responsibility:
    - Send the user message + tool list to OpenAI
    - Execute tool calls via the client manager
    - Loop until OpenAI produces a final answer
    - Return the final answer as a string.
    Why it exist:
    - The client manager knows How to call tools
    - The LLM knows which tools to call
    - The agent is the bridge between them
    This is the "tool-calling loop"-- the fundamental pattern of LLM agents.
"""
import json
from typing import Dict, List
from openai import AsyncOpenAI
from datetime import datetime
from shared.config import OPENAI_API_KEY, OPENAI_MODEL
from shared.logging_setup import setup_logger
from mcp_host.client_manager import MCPClientManager
logger = setup_logger("llm_agent")

class LLMAgent:
    """The agent that uses OpenAI to call tools via the MCP client manager."""
    def __init__(self, client_manager: MCPClientManager):
        if not OPENAI_API_KEY:
            raise ValueError(
                "OPENAI_API_KEY is required for the LLM agent."
                "Add it to your .env file."
            )
        self.client_manager = client_manager
        # AsyncOpenAI: the API call is awaited, so the event loop stays free to
        # serve other requests (web app, MCP pipes) while OpenAI is thinking.
        self.client = AsyncOpenAI(api_key=OPENAI_API_KEY)
        self.model = OPENAI_MODEL
        self.tools = client_manager.get_all_tools_openai_format()
        logger.info(f"Agent initialized with {len(self.tools)} tools")
    async def run(self, user_message: str, max_iterations:int=5)-> str:
        """
        Run the tool-callng loop.
        Flow:
        1. Send user message + tools to OpenAI
        2. If OpenAI calls to tool:
            a. Execute via the client manager
            b. Append the result to conversation
            c. Loop back to stwep 1
        3. If OpenAI returns a text answer, return it
        """
        today=datetime.now().strftime("%Y-%m-%d")

        # Single system prompt, proper string content
        messages: List[Dict] = [
            {
                "role": "system",
                "content": (
                    f"You are a research paper assistant for DBLP.\n"
                    f"TODAY'S DATE IS: {today}."
                    f"Use this as the reference for all relative date"
                    f"calculations ('tomorrow','next week', 'November 23rd').\n\n"
                    "===AVAILABLE TOOLS ====\n"
                    "- rag__search_papers(query, limit, year):"
                    "find papers by TOPIC\n"
                    "- kg__summarize_paper(paper_id, detail_level):"
                    "summarize a KNOWN paper by ID\n"
                    "- kg__explore_paper(paper_id):"
                    "full context for a KNOWN paper\n"
                    "- kg__expore_author(author_name):"
                    "author profile and papers\n"
                    "- kg__discover_research(discovery_type):"
                    "top authors/venues/trends\n"
                    "- calendar__schedule_reading(paper_id, paper_title, date, time,"
                    "duration_minutes): create a reading session\n"
                    "- calendar__get_reading_schedule(date):"
                    "list sessions on a date\n\n"

                    "=== TOOL SELECTION RULES ===\n"
                    "1. If the user's message contains a PAPER ID - a path with"
                    "slashes (e.g., 'reference/crc/TaheriZ05',"
                    "'conf/neurips/2017/123') - you MUST use kg__summarize_paper,"
                    "kg__explore_paper, or calendar__schedule_reading."
                    "NEVER pass a paper ID as the 'query' argument to "
                    "rag__search_papers.\n"
                    "2. Use rag__search_papers ONLY when the user wants to"
                    "DISCOVER papers by topic (eg., 'find papers about X',"
                    "'papers on Y').\n"
                    "3. When in doubt, prefer the more specific tool"
                    "(summarize/explore) over the general one (search).\n\n"
                    "=== CALENDAR RULES ===\n"
                    "- schedule_reading REQUIRES all of: paper_id, paper_title, "
                    "date, time.\n"
                    "- The date MUST be in YYYY-MM-DD format and MUST be in the "
                    f"future (today is {today}).\n"
                    "- If the user says 'tomorrow' or 'next Monday', compute the "
                    f"actual date from today ({today}).\n"
                    "- paper_title MUST be the full paper title (e.g., "
                    "'An Overview of Neural Networks Models'), NOT the paper ID "
                    "or the last segment of it (e.g., NOT 'TaheriZ05').\n"
                    "- If you only have the paper ID, call kg__explore_paper "
                    "first to fetch the title, THEN call schedule_reading.\n"
                    "- When the user asks to schedule, call schedule_reading "
                    "directly; do NOT ask for confirmation first (each message "
                    "is handled on its own, so a confirmation reply would lose "
                    "the context). After booking, state the exact date and time "
                    "you used so the user can reschedule if it is wrong.\n\n"
                    "=== ANTI-HALLUCINATION RULES ===\n"
                    "- paper_title MUST be copied VERBATIM from the tool result. "
                    "Never paraphrase, shorten, or 'correct' a title.\n"
                    "- If the title in the tool result differs from what you expected, "
                    "USE THE TOOL RESULT. It is the source of truth.\n"
                    "- Never invent paper titles, authors, or citation counts.\n"
                    "- If you cannot find a paper's title, call kg__explore_paper "
                    "first. Do NOT guess.\n"
                    "- The authors field from the KG is ground truth — if authors "
                    "match but the title looks odd, trust the title as-is.\n\n"

                    "=== RESPONSE RULES ===\n"
                    "- Always cite paper IDs when recommending paper.\n"
                    "- If a paper is not found in the knowledge graph, say so"
                    "clearly and suggest alternatives.\n"
                    "- Never invent paper titles, authors, or dates.\n"
                ),
            },
            {"role": "user","content": user_message}
        ]
        for iteration in range(max_iterations):
            logger.debug(f"Agent iteration {iteration +1}/{max_iterations}")
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                tools=self.tools,
                tool_choice="auto",
                temperature=0.3
            )
            message = response.choices[0].message
            # Exit condition - no tool calls so only final answer
            if not message.tool_calls:
                logger.info(f"Agent finished after {iteration + 1} iterations")
                return message.content or "No response from LLM."
            # Append assistant message BEFORE tool results (OpenAI requires this order)
            messages.append(message)
            # Process all tool calls in this turn (inside the loop, intended correctly)
            for tool_call in message.tool_calls:
                tool_name = tool_call.function.name
                try:
                    tool_args = json.loads(tool_call.function.arguments)
                except json.JSONDecodeError as e:
                    logger.error(f"Malformed tool args: {e}")
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tool_call.id,
                        "content": f"Malformed arguments: {e}. Please retry with valid JSON.",
                    })
                    continue
                logger.info(f"Calling: {tool_name} with {tool_args}")
                result = await self.client_manager.call_tool(tool_name, tool_args)
                messages.append({
                    "role": "tool",
                    "tool_call_id": tool_call.id,
                    "content": result,
                })
        logger.warning(f"Hit max iterations ({max_iterations})")
        return (
            f"Agent exceeded {max_iterations} iterations without producing"
            f"a final answer. Please rephrase your query."
        )
    



