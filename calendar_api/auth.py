"""
Simple API key authentication
"""
import os
import secrets
from fastapi import HTTPException, Security
from fastapi.security import APIKeyHeader

class APIKeyManager:
    """Manage API keys for the calendar service."""
    def __init__(self):
        self.api_keys = {}
        self._load_keys()
    def _load_keys(self):
        default_key = 'research-assistant-key-2024'
        self.api_keys['default'] = os.environ.get('CALENDAR_API_KEY',default_key)
        if os.environ.get('ADDITIONAL_API_KEYS'):
            for key in os.environ.get('ADDITIONAL_API_KEYS','').split(','):
                if key.strip():
                    self.api_keys[f'user_{len(self.api_keys)}'] = key.strip()
    def validate_key(self, api_key: str) -> bool:
        return api_key in self.api_keys.values()
    def generate_key(self) -> str:
        return secrets.token_urlsafe(32)
api_key_header = APIKeyHeader(name='X-API-Key',auto_error=False)
async def validate_api_key(api_key: str = Security(api_key_header)):
    if not api_key:
        raise HTTPException(status_code=401, detail="API key required")
    if not APIKeyManager().validate_key(api_key):
        raise HTTPException(status_code=401, detail="Invalid API key")
    return api_key


