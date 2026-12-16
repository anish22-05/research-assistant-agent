"""
Config - Centeralized configuration for the Research Assistant
Purpose:
    -Every server needs to kno where's ChromaDB, What's the Neo4j passwd?
    -Instead of reading os.getenv() in 10 different files, we read it once here.
    -All modules import from this file. Change once = propagates everywhere
Use:
    from shared.config import OPENAI_API_KEY, CHROMA_PATH
"""
import os
from pathlib import Path
from dotenv import load_dotenv
# Load environment variables from .env file
#.env file is gitifnored. load_dotenv() reads it into os.environ
load_dotenv()
#Project root path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
# OpenAI Configuration 
# Calls them via OpenAI's function-calling API
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
# if not OPENAI_API_KEY:
    # if key fails then handle crash with raise
    # raise ValueError("OPENAI_API_KEY not found in .env file")
OPENAI_MODEL = os.getenv("OPENAI_MODEL","gpt-4o-mini")

#----------------------------------
# ChromaDB configuration (Docker migration)
#---------------------------------------
# CHROMA_HOST/PORT: used by rag_server.py with HttpClient
# CHROMA_PATH: kept for any code that still references it.
CHROMA_HOST = os.getenv("CHROMA_HOST","localhost")
CHROMA_PORT = int(os.getenv("CHROMA_PORT","8001"))
CHROMA_PATH = os.getenv("CHROMA_PATH","./chroma_db")
CHROMA_COLLECTION = os.getenv("COLLECTION_NAME","dblp_papers")
#---------Old setup not related to docker file but for native setup of chromadb-----------
# # ChromaDB Configuration (used by RAG server)
# CHROMA_PATH = os.getenv("CHROMA_PATH", str(PROJECT_ROOT / "chroma_db"))
# CHROMA_COLLECTION = os.getenv("CHROMA_COLLECTION","dblp_papers")
# Neo4j Configuration 
NEO4J_URI = os.getenv("NEO4J_URI","bolt://localhost:7687")
NEO4J_USER = os.getenv("NEO4J_USER","neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD","")
# Calendar API Configuration 
CALENDAR_API_URL = os.getenv("CALENDAR_API_URL","http://localhost:8000/api/v1")
CALENDAR_API_KEY = os.getenv("CALENDAR_API_KEY","research-assistant-key-2024")
# Query rewriting for RAG search
# When true, rag_server asks the local Ollama model to rewrite each search
# query first. On CPU that adds 15-30s per search (and can time out), while
# the OpenAI agent already sends a clean query, so it is off by default.
ENABLE_LLM_QUERY_PROCESSING = os.getenv("ENABLE_LLM_QUERY_PROCESSING", "false").strip().lower() in ("1", "true", "yes")

# ---- Abstract enrichment (free APIs; all optional) ----
ENABLE_ABSTRACT_ENRICHMENT = os.getenv("ENABLE_ABSTRACT_ENRICHMENT", "true").strip().lower() in ("1", "true", "yes")
ENRICH_MAILTO = os.getenv("ENRICH_MAILTO", "").strip()                          # OpenAlex/Crossref "polite pool"
SEMANTIC_SCHOLAR_API_KEY = os.getenv("SEMANTIC_SCHOLAR_API_KEY", "").strip().strip('"')
OPENALEX_API_KEY = os.getenv("OPENALEX_API_KEY", "").strip().strip('"')
ENRICH_TIMEOUT_SECONDS = float(os.getenv("ENRICH_TIMEOUT_SECONDS", "12"))
# Logging
LOG_LEVEL = os.getenv("LOG_LEVEL","INFO")

#Summerization LLM Backend (BYOK)
#----------------------------------------
# Summarization can use either ollama (local, free) or OpenAI
# cloud, paid, Users choose via .env. This makes the app flexible:
# - Privacy-conscious users = ollama
# - Quality-focused users = OpenAI
# - Cost-conscious users = Ollama
# Reads the correctly spelled SUMMARIZATION_BACKEND (as used in .env); the old
# misspelled SUMMERIZATION_BACKEND is still accepted for backward compatibility.
SUMMERIZATION_BACKEND = (
    os.getenv("SUMMARIZATION_BACKEND")
    or os.getenv("SUMMERIZATION_BACKEND")
    or "ollama"
).strip().lower()

# Ollama configuration 
OLLAMA_URL = os.getenv("OLLAMA_URL","http://localhost:11434")
OLLAMA_SUMMARY_MODEL = os.getenv("OLLAMA_SUMMARY_MODEL", "qwen2.5:1.5b")

# OpenAI configuration for summaries
OPENAI_SUMMARY_MODEL = os.getenv("OPENAI_SUMMARY_MODEL", "gpt-4o-mini")
