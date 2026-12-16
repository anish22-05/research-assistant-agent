"""
Calendar- Run the custom calendar API Server.
"""
import sys
from pathlib import Path

# Add current directory to path so Python finds calendar_api
sys.path.insert(0, str(Path(__file__).parent))
from calendar_api.app import run_server
if __name__ == "__main__":
    print("=" * 60)
    print("Custom Calendar API Server")
    print("=" * 60)
    print("Server: http://localhost:8000")
    print("API Docs: http://localhost:8000/docs")
    print("API key: research-assistant-key-2024")
    print("=" * 60)
    run_server()
    