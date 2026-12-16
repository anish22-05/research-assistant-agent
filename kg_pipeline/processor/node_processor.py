"""
Create nodes for knowledge Graph.
 """
#!/usr/bin/env python3
"""
node_processor.py - Create nodes for Knowledge Graph
"""

#!/usr/bin/env python3
"""
node_processor.py - Simplified node creation for Knowledge Graph
"""

import hashlib
import re
import logging
from typing import Dict, List, Set

from kg_pipeline.enrichment.abstract_fetcher import doi_from_links

logger = logging.getLogger(__name__)

class NodeProcessor:
    """Simplified processor that always creates valid nodes."""
    
    def __init__(self):
        self.node_counts = {
            'papers': 0,
            'authors': 0,
            'concepts': 0,
            'venues': 0,
            'keywords': 0,
            'publishers': 0,
            'series': 0
        }
        self.id_cache = set()
    
    def create_paper_id(self, record: Dict) -> str:
        """
        Create a simple, guaranteed unique ID for any paper.
        Uses: key if available, otherwise title+year+hash.
        """
        # Method 1: Use key
        key = record.get('key', '').strip()
        if key:
            return key
        
        # Method 2: Use title + year + first author (if available)
        title = record.get('title', '').strip()
        year = record.get('year', '').strip()
        
        if title:
            # Clean title
            clean_title = re.sub(r'[^a-zA-Z0-9]', '', title)[:30]
            
            # Build ID from available fields
            id_parts = [clean_title]
            if year:
                id_parts.append(year)
            
            # Add first author if available
            authors = record.get('authors', [])
            if authors and isinstance(authors, list):
                first_author = authors[0].get('name', '') if isinstance(authors[0], dict) else str(authors[0])
                if first_author:
                    clean_author = re.sub(r'[^a-zA-Z]', '', first_author)[:15]
                    id_parts.append(clean_author)
            
            # If we have at least title, create ID
            if id_parts:
                base_id = '_'.join(id_parts)
                # Add hash to ensure uniqueness
                hash_val = hashlib.md5(base_id.encode()).hexdigest()[:8]
                return f"paper_{base_id}_{hash_val}"
        
        # Method 3: Ultimate fallback - hash of all fields
        combined = f"{record.get('title', '')}|{record.get('year', '')}|{record.get('booktitle', '')}|{record.get('journal', '')}"
        hash_val = hashlib.md5(combined.encode()).hexdigest()[:16]
        return f"paper_hash_{hash_val}"
    
    def create_paper_node(self, record: Dict) -> Dict:
        """Create a Paper node with guaranteed ID."""
        paper_id = self.create_paper_id(record)
        
        # Ensure uniqueness
        if paper_id in self.id_cache:
            counter = 1
            while f"{paper_id}_{counter}" in self.id_cache:
                counter += 1
            paper_id = f"{paper_id}_{counter}"
        
        self.id_cache.add(paper_id)
        
        paper = {
            'id': paper_id,
            'title': record.get('title', ''),
            'year': record.get('year', ''),
            'type': record.get('type', ''),
            'abstract': record.get('abstract', '')[:500],
            # the parser keeps DOIs in ee_links (https://doi.org/...), not in 'doi'
            'doi': record.get('doi') or doi_from_links(record.get('ee_links', [])),
            'booktitle': record.get('booktitle', ''),
            'journal': record.get('journal', ''),
            'publisher': record.get('publisher', ''),
            'url': record.get('url', ''),
            'timestamp': record.get('timestamp', '')
        }
        
        self.node_counts['papers'] += 1
        return paper
    
    def extract_authors(self, records: List[Dict]) -> List[Dict]:
        """Extract all unique authors."""
        author_map = {}
        for record in records:
            for author in record.get('authors', []):
                name = author.get('name') if isinstance(author, dict) else str(author)
                if name:
                    author_map[name] = {
                        'name': name,
                        'orcid': author.get('orcid', '') if isinstance(author, dict) else ''
                    }
        self.node_counts['authors'] = len(author_map)
        return list(author_map.values())
    
    def extract_venues(self, records: List[Dict]) -> List[Dict]:
        """Extract all unique venues."""
        venue_map = {}
        for record in records:
            venue = record.get('booktitle') or record.get('journal')
            if venue:
                venue_type = 'conference' if record.get('booktitle') else 'journal'
                venue_map[venue] = {
                    'name': venue,
                    'type': venue_type
                }
        self.node_counts['venues'] = len(venue_map)
        return list(venue_map.values())
    
    def extract_keywords(self, records: List[Dict]) -> List[str]:
        """Extract all unique keywords."""
        keywords = set()
        for record in records:
            for kw in record.get('keywords', []):
                if kw:
                    keywords.add(kw.lower())
        self.node_counts['keywords'] = len(keywords)
        return list(keywords)
    
    def extract_publishers(self, records: List[Dict]) -> List[str]:
        """Extract all unique publishers."""
        publishers = set()
        for record in records:
            if record.get('publisher'):
                publishers.add(record['publisher'])
        self.node_counts['publishers'] = len(publishers)
        return list(publishers)
    def extract_concepts(self, records: List[Dict]) -> List[Dict]:
        """Extract all unique concepts from keywords (alias for extract_keywords)."""
        keywords = self.extract_keywords(records)
        return [{'name': kw, 'category': 'Research'} for kw in keywords]
    def extract_series(self, records:List[Dict]) -> List[str]:
        """Extract all unique series from records."""
        series_set = set()
        for record in records:
            if record.get('series'):
                series_set.add(record['series'])
        self.node_counts['series'] = len(series_set)
        return list(series_set)
    
    
    def get_stats(self) -> Dict:
        """Get node statistics."""
        return self.node_counts
# import hashlib
# import re
# import logging
# from typing import Dict, List, Set,Optional
# logger = logging.getLogger(__name__)

# class NodeProcessor:
#     """Process records into node structures for Neo4j"""
#     def __init__(self):
#         self.node_counts = {
#             'papers': 0,
#             'authors':0,
#             'concepts':0,
#             'venues': 0,
#             'keywords': 0,
#             'publishers':0,
#             'series':0
#         }
#         self.id_cache = set() # Track generated Is to avoid duplicates
#     def generate_paper_id(self,record:Dict) -> Optional[str]:
#         """
#         Generate a unique ID for a paper using multiple strategies.
#         Priority:
#             1. Use 'key' if available
#             2. Use 'dot' if available
#             3. Generate from title + year + first author
#             4. Generate a hash form concatenated fields
#             5. Fallback: timestamp-based ID
#         """
#         # Use key
#         key = record.get('key','').strip()
#         if key:
#             return key
#         # Use doi
#         doi = record.get('doi','').strip()
#         if doi:
#             # Clean DOI to make it a validd Neo4j ID
#             clean_doi = re.sub(r'[^a-zA-Z0-9\-\._]','_',doi)
#             return f"doi_{clean_doi}"
#         # Generate from title + year + first author
#         title =record.get('title','').strip()
#         year = record.get('year','').strip()
#         if title:
#             # Clean title: remove special chars, limit length
#             clean_title  = re.sub(r'[^a-zA-Z0-9]','',title)[:50]
#             if year:
#                 clean_title = f"{clean_title}_{year}"
#             # Add first author if available
#             authors = record.get('authors',[])
#             if authors and isinstance(authors,list):
#                 first_author = authors[0].get('name','') if isinstance(authors[0],dict) else str(authors[0])
#                 if first_author:
#                     clean_author = re.sub(r'[^a-zA-Z]','',first_author)[:20]
#                     clean_title = f"{clean_title}_{clean_author}"
#             if clean_title and len(clean_title) > 3:
#                 return f"generate_{clean_title}"
#         #Use hash of combined fields
#         title = record.get('title','') or ''
#         abstract = record.get('abstract','') or ''
#         authors_str = ''
#         for author in record.get('authors',[]):
#             if isinstance(author,dict):
#                 authors_str += author.get('name','')
#             else:
#                 author_str += str(author)
#         combined = f"{title}|{authors_str}|{year}|{record.get('booktitle','')}"
#         if combined:
#             hash_obj = hashlib.md5(combined.encode('utf-8'))
#             hash_id = hash_obj.hexdigest()[:16]
#             return f"hash_{hash_id}"
#         # If all else fails, generate a timestamp-based ID
#         import time
#         return f"unknown_{int(time.time())}_{hash(combined) % 1000000}"

#     def _sanatize_id(self,paper_id:str) -> str:
#         """Sanatize ID to be Neo4j-safe."""
#         if not paper_id:
#             paper_id = f"unknown_{int(time.time())}"

#         if paper_id and not paper_id[0].isalpha() and paper_id[0] != '_':
#             paper_id = f"p_{paper_id}"
#         # Remove invalid characters
#         paper_id = re.sub('r[^a-zA-Z0-9\-_\.]','_',paper_id)
#         return paper_id


    
#     def create_paper_node(self,record:Dict) -> Dict:
#         """Create a paper node from a record."""
#         #Generate ID using multiple strategies
#         paper_id = self.generate_paper_id(record)
#         paper_id = self._sanatize_id(paper_id)

#         if paper_id in self.id_cache:
#             counter = 1
#             while f"{paper_id}_{counter}" in self.id_cache:
#                 counter += 1
#             paper_id = f"{paper_id}_{counter}"

#         self.id_cache.add(paper_id)
#         paper = {
#             'id': paper_id,
#             'title': record.get('title',''),
#             'year': record.get('year',''),
#             'type': record.get('type',''),
#             'abstract': record.get('abstract','')[:2000],
#             'volume': record.get('volume',''),
#             'number': record.get('number',''),
#             'pages': record.get('pages',''),
#             'doi': record.get('doi',''),
#             'isbn': record.get('isbn',''),
#             'issn': record.get('issn',''),
#             'month': record.get('month'),
#             'url': record.get('url',''),
#             'timestamp': record.get('timestamp',''),
#         }
#         self.node_counts['papers'] += 1
#         return paper



#     def extract_authors(self,records:List[Dict]) -> List[Dict]:
#         """Extract all uniquer authors from reocrds."""
#         author_map = {}
#         for record in records:
#             for author in record.get('authors',[]):
#                 name = author.get('name')
#                 if name:
#                     author_map[name] = {
#                         'name': name,
#                         'orcid': author.get('orcid','')
#                     }
#         self.node_counts['authors'] = len(author_map)
#         return list(author_map.values())
#     def extract_concepts(self,records: List[Dict]) -> List[Dict]:
#         """Extract all unique concepts from keywords."""
#         concept_map = {}
#         for record in records:
#             for keyword in record.get('keywords',[]):
#                 if keyword:
#                     concept_map[keyword.lower()] = {
#                         'name': keyword.lower(),
#                         'category': 'Research'
#                     }
#         self.node_counts['concepts'] = len(concept_map)
#         return list(concept_map.values())
#     def extract_venues(self,records:List[Dict])->List[Dict]:
#         """Extract all unique venues."""
#         venue_map = {}
#         for record in records:
#             venue = record.get('booktitle') or record.get('journal')
#             if venue:
#                 venue_type = 'conference' if record.get('booktitle') else 'journal'
#                 venue_map[venue] = {
#                     'name': venue,
#                     'type': venue_type,
#                     'booktitle': record.get('booktitle',''),
#                     'journal': record.get('journal','')
#                 }
#         self.node_counts['venues'] = len(venue_map)
#         return list(venue_map.values())
#     def extract_publishers(self, records: List[Dict]) -> List[Dict]:
#         """Extract all unique publishers."""
#         publishers = set()
#         for record in records:
#             if record.get('publisher'):
#                 publishers.add(record['publisher'])
#         self.node_counts['publisher'] = len(publishers)
#         return list(publishers)
#     def extract_series(self,records: List[Dict]) -> List[str]:
#         """Extract all unique series."""
#         series_set = set()
#         for record in records:
#             if record.get('series'):
#                 series_set.add(record['series'])
#         self.node_counts['series'] = len(series_set)
#         return list(series_set)
#     def extract_keywords(self,records:List[Dict]) -> List[str]:
#         """Extract all unique keywords from records."""
#         keywords = set()
#         for record in records:
#             for kw in record.get('keywords',[]):
#                 if kw:
#                     keywords.add(kw.lower())
#         self.node_counts['keywords'] = len(keywords)
#         return list(keywords)
    
#     def get_stats(self) -> Dict:
#         """Get node statistics."""
#         return self.node_counts
    