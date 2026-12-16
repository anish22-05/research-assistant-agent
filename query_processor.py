import re
import json
import logging
from typing import Dict, List, Optional
logger = logging.getLogger(__name__)

class QueryProcessor:
    """LLM-Based query processor using Ollama"""
    def __init__(self, model: str="qwen2.5:1.5b", use_llm:bool = True):
        """
        Initialize query processor
        Args:
            model: Ollama model name
            use_llm: whether to use LLM (fallback to simple if False)
            self.model = model
            self.use_llm = use_llm
            self.ollama_available = self._check_ollama()
        """
        self.model = model
        self.use_llm = use_llm
        self.ollama_available = self._check_ollama()

        if not self.ollama_available and use_llm:
            logger.warning("Ollama not available. Falling back to simple processing")
            self.use_llm = False
    def _check_ollama(self) -> bool:
        """Check is ollama is available."""
        try:
            import requests
            response = requests.get("http://localhost:11434/api/tags", timeout=2)
            return response.status_code == 200
        except:
            return False
    def _call_ollama(self, prompt: str) -> Optional[str]:
        """Call ollama with a prompt"""
        try:
            import requests
            response = requests.post(
                "http://localhost:11434/api/chat",
                json={
                    "model": self.model,
                    "messages": [{"role": "user","content": prompt}],
                    "stream": False,
                    "options": {"temperature": 0.3} 
                },
                timeout = 30
            )
            if response.status_code == 200:
                return response.json()['message']['content']
            else:
                logger.error(f"Ollama error: {response.status_code}")
                return None
        except Exception as e:
            logger.error(f"Ollama call failed: {e}")
            return None
    def process_with_llm(self, query: str) -> Dict:
        """Use LLM to process query intelligently."""
        prompt = f"""
        You are a research paper search assistant. Process this search query:
    
        Query: "{query}"
    
        Return a JSON with these fields:
        1. "cleaned": A cleaned version of the query (remove filler words)
        2. "filters": Extract year, venue, type if mentioned 
        (e.g., {{"year": "2023", "venue": "NeurIPS"}})
        3. "variants": 2-3 similar queries that capture different ways to ask this
    
        Return ONLY valid JSON. No other text.
        Example:
        {{
            "cleaned": "transformers attention mechanisms",
            "filters": {{"year": "2023"}},
            "variants": ["attention mechanisms 2023", "transformer models"]
        }}
        """
    
        response = self._call_ollama(prompt)
    
        if response:
            try:
                # Try to extract JSON from response
                json_match = re.search(r'\{.*\}', response, re.DOTALL)
                if json_match:
                    # Clean up common JSON issues
                    json_str = json_match.group()
                    # Remove trailing commas (common LLM error)
                    json_str = re.sub(r',\s*}', '}', json_str)
                    json_str = re.sub(r',\s*]', ']', json_str)
                
                    result = json.loads(json_str)
                
                    #  FIX: Ensure filters is None if empty
                    filters = result.get("filters", {})
                    if not filters:
                        filters = None
                
                    return {
                        "original": query,
                        "cleaned": result.get("cleaned", query),
                        "filters": filters,  # ← None instead of {}
                        "variants": result.get("variants", [query]),
                       "search_queries": [result.get("cleaned", query)] + result.get("variants", [])
                    }
            except json.JSONDecodeError as e:
                logger.warning(f"Failed to parse LLM response: {e}")
                logger.debug(f"Response was: {response}")
    
        # Fallback to simple processing
        return self.process_simple(query)
    def process_simple(self, query: str) -> Dict:
        """Simple fallback processing without LLM."""
        cleaned = " ".join(query.split())
        cleaned = re.sub(r'[^a-zA-Z0-9\s\-\.\?\!\(\)]', '', cleaned)
    
        filters = {}
        year_match = re.search(r'\b(19[7-9]\d|20[0-2]\d)\b', cleaned)
        if year_match:
            filters['year'] = year_match.group()
            cleaned = re.sub(r'\b' + year_match.group() + r'\b', '', cleaned)
    
        query_lower = cleaned.lower()
        if any(kw in query_lower for kw in ['journal', 'article']):
            filters['type'] = 'article'
        elif any(kw in query_lower for kw in ['conference', 'proceedings', 'workshop']):
            filters['type'] = 'inproceedings'
        elif 'book' in query_lower:
            filters['type'] = 'book'
        elif 'phd' in query_lower or 'thesis' in query_lower:
            filters['type'] = 'phdthesis'
    
        cleaned = " ".join(cleaned.split())
    
        return {
            "original": query,
            "cleaned": cleaned,
            "filters": filters if filters else None,  # ⭐ FIX: Return None instead of {}
            "variants": [cleaned],
            "search_queries": [cleaned]
        }
    def process(self, query: str) -> Dict:
        """
        Main processig pipeline
        Uses LLM if availabel, otherwise falls back to simple"""
        if self.use_llm and self.ollama_available:
            return self.process_with_llm(query)
        else:
            return self.process_simple(query)

    