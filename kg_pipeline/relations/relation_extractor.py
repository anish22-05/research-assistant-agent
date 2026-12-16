"""
Extract relationships for knowledge Graph.
"""
import logging
from typing import Dict, List
logger = logging.getLogger(__name__)

class RelationExtractor:
    """
    Extract relationships between entities.
    Relation Types:
        1. Writter_By: Paper -> Author
        2. Published_In: Paper -> Venue
        3. Introduces: Paper -> Concept
        4. Cites: Paper -> Paper
        5. Has_keyword: paper -> keyword
        6. In_series: paper -> series
        7. Published_by: paper -> publisher

    """
    def __init__(self):
        self.relation_counts = {
            'written_by': 0,
            'published_in':0,
            'introduces':0,
            'cites':0,
            'has_keyword':0,
            'in_series':0,
            'published_by':0
            }
    def extract_all_relations(self, record: Dict) -> Dict[str,List[Dict]]:
        """
        Extract all relationships from a record.
        Args:
            record: Parsed record dictionary
        Returns:
            Dictionary of relation types to list of relations.
        """
        relations = {
            'written_by':[],
            'published_in': [],
            'introduces': [],
            'cites': [],
            'has_keyword': [],
            'in_series':[],
            'published_by':[]
        }
        paper_id = record.get('key')
        if not paper_id:
            return relations
        #1. Written by: paper -> Author
        for author in record.get('authors',[]):
            author_name = author.get('name')
            if author_name:
                relations['written_by'].append({
                    'paper_id':paper_id,
                    'author_name': author_name,
                    'orcid': author.get('orcid','')
                })
                self.relation_counts['written_by'] += 1
        #2. Published_in: paper-> Venue
        venue = record.get('booktitle') or record.get('journal')
        if venue:
            relations['published_in'].append({
                'paper_id': paper_id,
                'venue_name': venue,
                'venue_type': 'conference' if record.get('booktitle') else 'journal'
            })
            self.relation_counts['introduces'] +=1
        #3. Introduces: paper -> Concept
        for concept in record.get('keywords',[]):
            if concept:
                relations['introduces'].append({
                    'paper_id': paper_id,
                    'concept_name': concept.lower(),
                    'source': 'keyword'
                })
                self.relation_counts['introduces'] += 1
        #4. Cites: paper -> paper
        cited_papers = set()
        if record.get('crossref'):
            cited_papers.add(record['crossref'])
        for ref in record.get('references',[]):
            if ref:
                cited_papers.add(ref)
        for cited_id in cited_papers:
            relations['cites'].append({
                'paper_id': paper_id,
                'cited_paper_id': cited_id
            })
            self.relation_counts['cites'] += 1
        #Also check citations dict
        for cited_id in record.get('citations',{}).values():
            if cited_id and cited_id not in cited_papers:
                relations['cites'].append({
                    'paper_id': paper_id,
                    'cited_paper_id': cited_id
                })
                self.relation_counts['cites'] += 1
        #5 has_keyword: paper -> keyword
        for keyword in record.get('keywords',[]):
            if keyword:
                relations['has_keyword'].append({
                    'paper_id': paper_id,
                    'keyword': keyword.lower()
                })
                self.relation_counts['has_keyword'] += 1
        # 6. In_series: Paper -> series
        if record.get('series'):
            relations['in_series'].append({
                'paper_id': paper_id,
                'series_name': record['series']
            })
            self.relation_counts['in_series'] += 1
        #7. Published_by: paper -->publisher
        if record.get('publisher'):
            relations['published_by'].append({
                'paper_id': paper_id,
                'publisher_name': record['publisher']
            })
            self.relation_counts['published_by'] +=1
        return relations
    def get_stats(self) -> Dict:
        """Get relation statistics."""
        return self.relation_count
