"""
Neo4j client for knowledge Graph
"""
import os
from neo4j import GraphDatabase
from typing import Dict, List, Any, Optional
import logging
from dotenv import load_dotenv

load_dotenv()
logger = logging.getLogger(__name__)

class Neo4jClient:
    """Neo4j client with connection pooling for knowledge Graph."""
    def __init__(self,uri:Optional[str] = None, user: Optional[str]=None, password: Optional[str]=None,database: str = "neo4j"):
        self.uri = uri or os.getenv("NEO4J_URI","bolt://localhost:76887")
        self.user = user or os.getenv("NEO4J_USER","neo4j")
        self.password = password or os.getenv("NEO4J_PASSWORD","neo4j")
        self.database = database
        self.driver = None
    def connect(self) -> None:
        """Establish connection to Neo4j"""
        try:
            self.driver = GraphDatabase.driver(
                self.uri,
                auth = (self.user,self.password)
            )
            self.driver.verify_connectivity()
            logger.info("Connected to Neo4j at %s",self.uri)
        except Exception as e:
            logger.error("Failed to connect to Neo4j: %s", e)
            raise
    def close(self) -> None:
        """Close the connection."""
        if self.driver:
            self.driver.close()
            logger.info("Neo4j connection closed")
    def run_query(self,query:str, parameters:Optional[Dict] = None) -> List[Dict]:
        """Run a cypher query and return results."""
        if not self.driver:
            self.connect()
        try:
            with self.driver.session(database = self.database) as session:
                result = session.run(query, parameters or {})
                return [record.data() for record in result]
        except Exception as e:
            logger.error("Query failed: %s",e)
            return []
    # Node creation methods
    def create_paper_nodes_batch(self, papers: List[Dict]) -> int:
        """Create Paper nodes in batch."""
        if not papers:
            return 0
        
        # Filter out papers with invalid IDs
        valid_papers = []
        for p in papers:
            pid = p.get('id')
            if pid and str(pid).strip() and str(pid) != 'None':
                valid_papers.append(p)
        
        if not valid_papers:
            logger.warning("No valid papers to create")
            return 0
        
        logger.info(f"Creating {len(valid_papers)} paper nodes")
        
        query = """
        UNWIND $papers AS paper
        MERGE (p:Paper {id: paper.id})
        SET p.title = paper.title,
            p.year = paper.year,
            p.type = paper.type,
            p.abstract = paper.abstract,
            p.doi = paper.doi,
            p.booktitle = paper.booktitle,
            p.journal = paper.journal
        """
        
        try:
            self.run_query(query, {'papers': valid_papers})
            return len(valid_papers)
        except Exception as e:
            logger.error(f"Batch failed: {e}")
            # Try individual inserts
            success = 0
            for p in valid_papers[:100]:
                try:
                    query = """
                    MERGE (p:Paper {id: $id})
                    SET p.title = $title, p.year = $year
                    """
                    self.run_query(query, {'id': p['id'], 'title': p.get('title', ''), 'year': p.get('year', '')})
                    success += 1
                except:
                    pass
            return success
          
    def create_author_nodes_batch(self,authors: List[str]) -> int:
        """Create Author nodes in batch."""
        if not authors:
            return 0
        query = """
        UNWIND $authors AS author_name
        MERGE (a:Author {name: author_name})
        RETURN COUNT(a) as created
        """
        result = self.run_query(query,{'authors': authors})
        return result[0]['created'] if result else 0
    def create_concept_nodes_batch(self,concepts:List[Dict]) -> int:
        """Create concept nodes in batch."""
        if not concepts:
            return 0
        query = """
        UNWIND $concepts AS concept
        MERGE (c:Concept {name: concept.name})
        SET c.category = concept.category
        RETURN COUNT(c) as created
        """
        result = self.run_query(query, {'concepts': concepts})
        return result[0]['created'] if result else 0
    def create_venue_nodes_batch(self,venues:List[str]) -> int:
        """Create Venue nodes in batch."""
        if not venues:
            return 0
        query = """
        UNWIND $venues AS venue_name
        MERGE (v:Venue {name: venue_name})
        RETURN COUNT(v) as created
        """
        result = self.run_query(query,{'venues': venues})
        return result[0]['created'] if result else 0
    # Relationship methods
    def add_author_wrote_relationships(self,relationships:List[Dict]) -> int:
        """Add Written_by relationships in batch."""
        if not relationships:
            return 0
        query ="""
        UNWIND $rels AS rel
        MATCH (p:Paper {id: rel.paper_id})
        MATCH (a: Author {name: rel.author_name})
        MERGE (p)-[:WRITTEN_BY]->(a)
        RETURN COUNT(rel) as created
        """
        result = self.run_query(query,{'rels':relationships})
        return result[0]['created'] if result else 0
    def add_paper_published_in_relationships(self,relationships:List[Dict])-> int:
        """Add Published_in relationships in batch."""
        if not relationships:
            return 0
        query = """
        UNWIND $rels AS rel
        MATCH (p:Paper {id: rel.paper_id})
        MATCH (v:Venue {name: rel.venue_name})
        MERGE (p)-[:PUBLISHED_IN]->(v)
        RETURN COUNT(rel) as created
        """
        result = self.run_query(query, {'rels':relationships})
        return result[0]['created'] if result else 0
    def add_paper_introduces_concept_relationships(self,relationships: List[Dict]) -> int:
        """Add Introduces relationships in batch."""
        if not relationships:
            return 0
        query = """
        UNWIND $rels AS rel
        MATCH (p:Paper {id: rel.paper_id})
        MATCH (c:concept {name: rel.concept_name})
        MERGE (p)-[:INTRODUCES]->(c)
        RETURN COUNT(rel) as created
        """
        result = self.run_query(query, {'rels': relationships})
        return result[0]['created'] if result else 0
    def add_paper_cites_paper(self,citing_id:str, cited_id: str) -> int:
        """Add cites relationship between two papers."""
        query = """
        MATCH (citing: Paper {id: $citing_id})
        MATCH (cited:Paper {id:$cited_id})
        MERGE (citing)-[:CITES]->(cited)
        RETURN COUNT(citing) as created
        """
        result = self.run_query(query, {'citing_id':citing_id,'cited_id': cited_id})
        return result[0]['created'] if result else 0
    
