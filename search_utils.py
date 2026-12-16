import logging
from typing import List, Dict, Optional

logger = logging.getLogger(__name__)

class SimpleSearch:
    """Simple ChromaDB search with multi-query support."""
    
    def __init__(self, chroma_collection):
        self.collection = chroma_collection
    
    def search(self, query: str, n_results: int = 10, 
               filters: Optional[Dict] = None,
               search_queries: Optional[List[str]] = None) -> List[Dict]:
        """
        Search with optional multi-query support.
        
        Args:
            query: Main search query (fallback)
            n_results: Number of results
            filters: Metadata filters (year, type, etc.) - can be None or dict
            search_queries: Pre-generated query variants
        """
        if search_queries:
            queries = search_queries
            logger.info(f"Using {len(queries)} query variants")
        else:
            queries = [query]
        
        all_results = []
        seen_ids = set()
        
        for q in queries:
            try:
                # ⭐ FIX: Only include 'where' if filters is not None
                if filters:
                    results = self.collection.query(
                        query_texts=[q],
                        n_results=n_results,
                        where=filters
                    )
                else:
                    results = self.collection.query(
                        query_texts=[q],
                        n_results=n_results
                    )
                
                if results and results['ids']:
                    for i in range(len(results['ids'][0])):
                        doc_id = results['ids'][0][i]
                        if doc_id in seen_ids:
                            continue
                        seen_ids.add(doc_id)
                        all_results.append({
                            'id': doc_id,
                            'score': 1 - results['distances'][0][i],
                            'metadata': results['metadatas'][0][i] if results['metadatas'] else {},
                            'document': results['documents'][0][i] if results['documents'] else ''
                        })
            except Exception as e:
                logger.warning(f"Search failed for query '{q}': {e}")
        
        all_results.sort(key=lambda x: x.get('score', 0), reverse=True)
        return all_results[:n_results]
        