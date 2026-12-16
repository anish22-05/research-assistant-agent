"""
Export data to neo4j.
"""
"""
neo4j_exporter.py - Export data to Neo4j
"""

import logging
from typing import List, Dict
from tqdm import tqdm

# Import from kg_pipeline.storage (same package)
from ..storage.neo4j_client import Neo4jClient

logger = logging.getLogger(__name__)

class Neo4jExporter:
    """Export Knowledge Graph data to Neo4j."""
    
    def __init__(self, batch_size: int = 500):
        self.batch_size = batch_size
        self.neo4j = Neo4jClient()
        self.neo4j.connect()
        
        self.stats = {
            'papers': 0,
            'authors': 0,
            'concepts': 0,
            'venues': 0,
            'keywords': 0,
            'publishers': 0,
            'series': 0,
            'relations': 0
        }
    
    def create_indexes(self) -> None:
        """Create indexes for performance."""
        logger.info("Creating indexes...")
        indexes = [
            "CREATE INDEX IF NOT EXISTS FOR (p:Paper) ON (p.id)",
            "CREATE INDEX IF NOT EXISTS FOR (a:Author) ON (a.name)",
            "CREATE INDEX IF NOT EXISTS FOR (c:Concept) ON (c.name)",
            "CREATE INDEX IF NOT EXISTS FOR (v:Venue) ON (v.name)",
            "CREATE INDEX IF NOT EXISTS FOR (k:Keyword) ON (k.name)",
            "CREATE INDEX IF NOT EXISTS FOR (p:Paper) ON (p.year)"
        ]
        
        for idx in indexes:
            try:
                self.neo4j.run_query(idx)
            except Exception as e:
                logger.warning(f"Index creation failed: {e}")
        logger.info("Indexes created")
    
    def export_papers(self, papers: List[Dict]) -> int:
        """Export papers in batches."""
        if not papers:
            return 0
        
        total = 0
        for i in range(0, len(papers), self.batch_size):
            batch = papers[i:i + self.batch_size]
            count = self.neo4j.create_paper_nodes_batch(batch)
            total += count
            self.stats['papers'] += count
        return total
    
    def export_authors(self, authors: List[Dict]) -> int:
        """Export authors in batches."""
        if not authors:
            return 0
        
        total = 0
        for i in range(0, len(authors), self.batch_size):
            batch = [a['name'] for a in authors[i:i + self.batch_size]]
            count = self.neo4j.create_author_nodes_batch(batch)
            total += count
            self.stats['authors'] += count
        return total
    
    def export_concepts(self, concepts: List[Dict]) -> int:
        """Export concepts in batches."""
        if not concepts:
            return 0
        
        total = 0
        for i in range(0, len(concepts), self.batch_size):
            batch = concepts[i:i + self.batch_size]
            count = self.neo4j.create_concept_nodes_batch(batch)
            total += count
            self.stats['concepts'] += count
        return total
    
    def export_venues(self, venues: List[Dict]) -> int:
        """Export venues in batches."""
        if not venues:
            return 0
        
        total = 0
        for i in range(0, len(venues), self.batch_size):
            batch = [v['name'] for v in venues[i:i + self.batch_size]]
            count = self.neo4j.create_venue_nodes_batch(batch)
            total += count
            self.stats['venues'] += count
        return total
    
    def export_keywords(self, keywords: List[str]) -> int:
        """Export keywords as concept nodes."""
        if not keywords:
            return 0
        
        total = 0
        for i in range(0, len(keywords), self.batch_size):
            batch = [{'name': kw, 'category': 'Keyword'} for kw in keywords[i:i + self.batch_size]]
            count = self.neo4j.create_concept_nodes_batch(batch)
            total += count
            self.stats['keywords'] += count
        return total
    
    def export_publishers(self, publishers: List[str]) -> int:
        """Export publishers as nodes."""
        if not publishers:
            return 0
        
        total = 0
        for i in range(0, len(publishers), self.batch_size):
            batch = [{'name': p, 'category': 'Publisher'} for p in publishers[i:i + self.batch_size]]
            count = self.neo4j.create_concept_nodes_batch(batch)
            total += count
            self.stats['publishers'] += count
        return total
    
    def export_series(self, series_list: List[str]) -> int:
        """Export series as nodes."""
        if not series_list:
            return 0
        
        total = 0
        for i in range(0, len(series_list), self.batch_size):
            batch = [{'name': s, 'category': 'Series'} for s in series_list[i:i + self.batch_size]]
            count = self.neo4j.create_concept_nodes_batch(batch)
            total += count
            self.stats['series'] += count
        return total
    
    def export_relations(self, relations: Dict[str, List[Dict]]) -> int:
        """Export all relationships."""
        total = 0
        
        # WRITTEN_BY
        if relations.get('written_by'):
            for i in range(0, len(relations['written_by']), self.batch_size):
                batch = relations['written_by'][i:i + self.batch_size]
                total += self.neo4j.add_author_wrote_relationships(batch)
        
        # PUBLISHED_IN
        if relations.get('published_in'):
            for i in range(0, len(relations['published_in']), self.batch_size):
                batch = relations['published_in'][i:i + self.batch_size]
                total += self.neo4j.add_paper_published_in_relationships(batch)
        
        # INTRODUCES
        if relations.get('introduces'):
            for i in range(0, len(relations['introduces']), self.batch_size):
                batch = relations['introduces'][i:i + self.batch_size]
                total += self.neo4j.add_paper_introduces_concept_relationships(batch)
        
        # CITES
        if relations.get('cites'):
            for cite in relations['cites']:
                try:
                    self.neo4j.add_paper_cites_paper(cite['paper_id'], cite['cited_paper_id'])
                    total += 1
                except Exception:
                    pass
        
        # HAS_KEYWORD (using introduces relation)
        if relations.get('has_keyword'):
            for i in range(0, len(relations['has_keyword']), self.batch_size):
                batch = [{'paper_id': r['paper_id'], 'concept_name': r['keyword']} 
                        for r in relations['has_keyword'][i:i + self.batch_size]]
                total += self.neo4j.add_paper_introduces_concept_relationships(batch)
        
        self.stats['relations'] = total
        return total
    
    def get_stats(self) -> Dict:
        """Get export statistics."""
        return self.stats
    
    def close(self):
        """Close Neo4j connection."""
        self.neo4j.close()

