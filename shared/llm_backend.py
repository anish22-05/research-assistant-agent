"""
Unified LLM caller for summarization (BYOK)

RESPONSIBILITY:
    - Provide a single function 'generate_summary(prompt)` that works with either Ollama (local) or OpenAI (cloud).
    - Read the backend choice form config.
    - Handle errors gracefully, returning text (not raisisng).
WHY THIS EXISTS:
    - The KG server shouldn't know about Ollama vs OpenAI.
    - Swapping backends is a config change, not a code change.
    -Centeralizes timeout, retry, and error handling.
USAGE:
    from shared.llm_backend import generate_summary
    summary = generate_summary(prompt)

"""
import asyncio
import requests 
from openai import OpenAI
from shared.config import (
    SUMMERIZATION_BACKEND,
    OLLAMA_URL,
    OLLAMA_SUMMARY_MODEL,
    OPENAI_API_KEY,
    OPENAI_SUMMARY_MODEL,
)
from shared.logging_setup import setup_logger

logger = setup_logger("llm_backend")
# Since ollama uses 100% of cpu/gpu per request so concurrent requests can cause context-switching thrashing, 
# making 3-5x slower and freezing the host machine. Allowing more than 1 concurrent request doesn't improve throughput
# it reduces per-request speed and doubles memory. we need a global semaphore if it were created inside _summarize_wtih_ollama, 
# each call would get its own semaphore and the limit would be useless

_ollama_semaphore = asyncio.Semaphore(1)

#-------------------------------------------
# Ollama backend 
#-------------------------------------------------
async def _summarize_with_ollama(prompt: str, timeout: int = 60) -> str:
    """
    Call OLLAMA's /api/chat endpoint, serialized via semaphore.
    - Semaphores are asyncio-based making the function async lets concurrent callers await the semaphore without blocking event loop.
    - Ollama has no official python sdk.
    - The HTTP API is simple and stable.HTTP call itself is blocking,  but ollama requests are typically 10-60 seconds.
    - Blocking the event loop for that long would freeze other async tasks
    - Using requests keeps dependencies minimal.
    - The correct fix is to run the blocking call in a thread pool via asyncio.to_thread().This keeps the event loop responsive
    - while the HTTP call runs.
    """
    async with _ollama_semaphore:
        logger.info("Ollama semaphore acquirede - starting summarization")
        try:
            # Runs the blocking requests.post() in a separate thread, so the event loop stays responsive. Other async tasks
            # health checks, other users waiting on other backends can still run.
            response = await asyncio.to_thread(
                requests.post,
                f"{OLLAMA_URL}/api/chat",
                json = {
                    "model": OLLAMA_SUMMARY_MODEL,
                    "messages": [{"role": "user","content": prompt}],
                    "stream": False,
                    "options": {"temperature":0.3},
                },
                timeout = timeout,
            )
            response.raise_for_status()
            data = response.json()
            return data["message"]["content"]
        except requests.exceptions.ConnectionError:
            return(
                "Error: Ollama is not running.\n\n"
                "Tip: Start it with `ollama serve`, or switch to OpenAI "
                "by setting SUMMARIZATION_BACKEND=openai in .env."
            )
        except requests.exceptions.Timeout:
            return (
                "Error: Ollama timed out.\n\n"
                "Tip: The model may be too large for your hardware."
                "so use basic model to be safe `qwen2.5:1.5b`."
            )
        except Exception as e:
            logger.error(f"Ollama call failed: {e}")
            return f"Error calling Ollama: {str(e)}"
        finally:
            # The semaphore must be released even if the request errors. one failure would lock out all future requests.
            logger.info("Ollama semaphore released")


#-----------------------------------------------
# OpenAI backend
#-------------------------------------------
async def _summarize_with_openai(prompt: str, timeout: int = 60) -> str:
    """
    Call OpenAI's chat completions endpoint.
    -OpenAI's client is cheap to instantiate.
    -Avoids stateful global clients that might hold stale keys.
    -Makes BYOK  easier: the key comes from config at call time.
    -Keeps the interface consistent with _summarize_with_ollama
    -Uses asyncio.to_thread to avoid blocking the event loop.
    """

    if not OPENAI_API_KEY:
        return (
            "Error: OPENAI_API_KEY not set.\n\n"
            "Tip: Add your key to .env, or switch to Ollama by setting "
            "SUMMARIZATION_BACKEND=ollama"
        )
    try:
        client = OpenAI(api_key=OPENAI_API_KEY)
        # we keep asyncio.to_thread same as ollama it keeps the event loop responsive during the blocking API call.
        response = await asyncio.to_thread(
            client.chat.completions.create,
            model = OPENAI_SUMMARY_MODEL,
            messages = [{"role":"user","content":prompt}],
            temperature = 0.3,
            timeout = timeout,
        )
        return response.choices[0].message.content
    except Exception as e:
        logger.error(f"OpenAI call failed: {e}")
        return f"Error calling OpenAI: {str(e)}"
#-----------------------------------------------
# Public API
#-----------------------------------------------
async def generate_summary(prompt: str, timeout: int= 60) -> str:
    """
    Generate a summary using the configured backend.
    - Callers don't need to know about backends.
    - swap backends by changing .env.
    - A single place to add retries, caching, or fallbacks later.
    Args:
        prompt: The full prompt to send to the LLM.
        timeout: Max seconds to wait.
    Returns:
        The model's response text, or an error message.
    """
    backend = SUMMERIZATION_BACKEND
    logger.info(f"Generating summary with backend: {backend}")
    if backend == "openai":
        return await _summarize_with_openai(prompt, timeout)
    elif backend == "ollama":
        return await _summarize_with_ollama(prompt, timeout)
    else:
        return (
            f"Unknown backend: `{backend}`\n\n"
            f"Valid options: 'ollama', 'openai'. Check your .env"
        )



