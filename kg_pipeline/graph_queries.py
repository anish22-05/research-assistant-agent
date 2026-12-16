"""
Graph-based context enrichment queries
These queries provide rich context about papers, authors, and venues
Without using any LLM. All data comes directly from Neo4j.
"""
import logging
from typing import Dict, List, Optional
from .storage.neo4j_client import Neo4jClient

logger = logging.getLogger(__name__)

class GraphQueries:
    """Context enrichment queries for the research paper KG."""
    def __init__(self,neo4j_client: Optional[Neo4jClient]=None):
        """Initialize with a Neo4j client."""
        self.neo4j = neo4j_client if neo4j_client is not None else Neo4jClient()
        self.neo4j.connect()
    def close(self):
        """Close the Neo4j connection."""
        self.neo4j.close()
    # 1. Paper Context.
    def get_paper_details(self,paper_id:str) -> Optional[Dict]:
        """Get full details for a paper."""
        query = """
        MATCH (p:Paper {id: $paper_id})
        OPTIONAL MATCH (p)-[:WRITTEN_BY]-> (a:Author)
        OPTIONAL MATCH (p)-[:PUBLISHED_IN]-> (v:Venue)
        RETURN p.id AS id,
               p.title AS title,
               p.year AS year,
               p.type AS type,
               p.abstract AS abstract,
               p.doi AS doi,
               p.booktitle AS booktitle,
               p.journal AS journal,
               COLLECT(DISTINCT a.name) AS authors,
               COLLECT(DISTINCT v.name)[0] AS venue
        """
        result = self.neo4j.run_query(query, {'paper_id':paper_id})
        return result[0] if result else None
    def get_citation_neighborhood(self,paper_id: str, limit: int = 10) -> Dict:
        """
        Get papers that cite this paper and papers this paper cites.
        """
        # Papers that cite this paper (forward citations)
        citing_query = """
        MATCH (p:Paper {id: $paper_id})<- [:CITES]-(citing:Paper)
        RETURN citing.id AS id, citing.title AS title, citing.year AS year
        ORDER BY  citing.year DESC
        LIMIT $limit
        """
        cited_by = self.neo4j.run_query(citing_query, {'paper_id': paper_id, 'limit': limit})

        # Papers this paper cites (backward citations)
        cites_query = """
        MATCH (p:Paper{id: $paper_id})-[:CITES]->(cited:Paper)
        RETURN cited.id AS id, cited.title AS title, cited.year AS year
        ORDER BY cited.year DESC
        LIMIT $limit
        """
        cites = self.neo4j.run_query(cites_query,{'paper_id': paper_id,'limit':limit})
        return {
            'paper_id': paper_id,
            'cited_by': cited_by,   # Papers citing this paper
            'cites': cites,         #papers this paper cites
            'cited_by_count': len(cited_by),
            'cites_count': len(cites)
        }
    def get_venue_context(self,paper_id:str, limit:int=10) -> Optional[Dict]:
        """Get venue info and other papers published there."""
        query = """
        MATCH (p:Paper {id: $paper_id})-[:PUBLISHED_IN]->(v:Venue)
        MATCH (v)<-[:PUBLISHED_IN]-(other:Paper)
        WHERE other.id <> $paper_id
        WITH v, other
        ORDER BY other.year DESC
        RETURN v.name AS venue,
            COUNT(other) AS total_papers,
            COLLECT({id: other.id, title: other.title, year: other.year})[0..$limit] AS recent_papers

        """
        result = self.neo4j.run_query(query,{
            'paper_id': paper_id,
            'limit': limit
        })
        return result[0] if result else None
    # Author Context
    def get_author_profile(self, author_name: str) -> Optional[Dict]:
        """
        Get comprehensive profile for an author:
        - Paper count
        - Citation count
        - Top venues
        - Active years
        """
        query ="""
        MATCH (a:Author {name: $author_name})<-[:WRITTEN_BY]-(p:Paper)
        OPTIONAL MATCH (p)-[:PUBLISHED_IN]->(v:Venue)
        OPTIONAL MATCH (p)<-[:CITES]-(citing:Paper)
        WITH a, p, v, citing
        RETURN a.name AS author,
               COUNT(DISTINCT p) AS paper_count,
               COUNT(DISTINCT citing) AS citations_received,
               COLLECT(DISTINCT v.name)[0..5] AS top_venues,
               // year is stored as a string and is '' for some papers;
               // ignore those and compare numerically.
               MIN(toIntegerOrNull(p.year)) AS first_year,
               MAX(toIntegerOrNull(p.year)) AS latest_year
        """
        result = self.neo4j.run_query(query,{'author_name': author_name})
        return result[0] if result else None
    def get_author_papers(self,author_name: str, limit: int = 20)-> List[Dict]:
        """Get papers written by an author, sorted by year."""
        query = """
        MATCH (a:Author {name: $author_name})<-[:WRITTEN_BY]-(p:Paper)
        RETURN p.id AS id, p.title AS title, p.year AS year
        ORDER BY p.year DESC
        LIMIT $limit
        """
        return self.neo4j.run_query(query,{
            'author_name': author_name,
            'limit': limit
        })
    def get_coauthors(self,author_name:str, limit:int=10)-> List[Dict]:
        """
        Find authors who have co-authored papers with the given author.
        """
        query = """
        MATCH (a:Author {name: $author_name})<-[:WRITTEN_BY]-(p:Paper)
              -[:WRITTEN_BY]->(coauthor:Author)
        WHERE coauthor.name <> $author_name
        RETURN coauthor.name AS collaborator,
               COUNT(DISTINCT p) AS shared_papers,
               COLLECT(DISTINCT p.year)[0..3] AS recent_years
        ORDER BY shared_papers DESC
        LIMIT $limit
        """
        return self.neo4j.run_query(query,{
            'author_name': author_name,
            'limit': limit
        })
    def get_venue_stats(self,venue_name: str)-> Optional[Dict]:
        """Get statistics for a venue (conference/journal)."""
        query = """
        MATCH (p:Paper)-[:PUBLISHED_IN]->(v:Venue {name: $venue_name})
        RETURN v.name AS venue,
               COUNT(p) AS paper_count,
               MIN(toIntegerOrNull(p.year)) AS first_year,
               MAX(toIntegerOrNull(p.year)) AS latest_year
        """
        result = self.neo4j.run_query(query,{'venue_name': venue_name})
        return result[0] if result else None
    def get_top_venues(self,limit: int = 10) -> List[Dict]:
        """Get top venues by paper count."""
        query = """
        MATCH (p:Paper)-[:PUBLISHED_IN]->(v:Venue)
        RETURN v.name AS venue, COUNT(p) AS paper_count
        ORDER BY paper_count DESC
        LIMIT $limit
        """
        return self.neo4j.run_query(query, {'limit': limit})
    # DISCOVERY & RECOMMENDATION
    def get_top_authors(self,limit:int=10)-> List[Dict]:
        """Get most prolific authors."""
        query = """
        MATCH (a:Author)<-[:WRITTEN_BY]-(p:Paper)
        RETURN a.name AS author, COUNT(p) AS paper_count
        ORDER BY paper_count DESC
        LIMIT $limit
        """
        return self.neo4j.run_query(query, {'limit': limit})
    def find_related_authors(self,paper_id: str,limit: int=10)-> List[Dict]:
        """
        Find authors who publish in the same venue (s) as this paper.
        Useful for collaboration discovery.
        """
        query = """
        MATCH (p:Paper {id: $paper_id})-[:PUBLISHED_IN]->(v:Venue)
        MATCH (v)<-[:PUBLISHED_IN]-(other:Paper)-[:WRITTEN_BY]->(related:Author)
        WHERE NOT (other)-[:WRITTEN_BY]->(:Author)<-[:WRITTEN_BY]-(p)
        RETURN DISTINCT related.name AS author,
               COUNT(DISTINCT other) AS shared_venue_papers
        ORDER BY shared_venue_papers DESC
        LIMIT $limit
        """
        return self.neo4j.run_query(query,{
            'paper_id': paper_id,
            'limit': limit
        })
    def find_papers_by_year_range(self,start_year: str, end_year: str, limit: int = 20)-> List[Dict]:
        """Find papers within a year range."""
        query = """
        MATCH (p:Paper)
        WHERE p.year >= $start_year AND p.year <= $end_year
        RETURN p.id AS id, p.title AS title, p.year AS year
        ORDER BY p.year DESC
        LIMIT $limit
        """
        return self.neo4j.run_query(query,{
            'start_year': start_year,
            'end_year': end_year,
            'limit': limit
        })
    def get_research_trends(self,years:int=5) -> List[Dict]:
        """Get paper counts by year for trend analysis."""
        query = """
        MATCH (p:Paper)
        WHERE p.year <> '' AND p.year IS NOT NULL
        RETURN p.year AS year, COUNT(p) AS paper_count
        ORDER BY year DESC
        LIMIT $years
        """
        return self.neo4j.run_query(query, {'years': years})
    # 5. COMPOSITE CONTEXT (FOR MCP TOOLS)
    def get_full_paper_context(self, paper_id: str)-> Dict:
        """
        Get all context for a paper in one call.
        Perfect for a "Paper_detail" view in the UI.
        """
        context = {
            'paper': None,
            'authors': [],
            'citations': None,
            'venue': None,
            'coauthors': [],
            'related_authors': []
        }
        #1. Paper detao;s 
        paper = self.get_paper_details(paper_id)
        if not paper:
            return context
        context['paper'] = paper
        # 2. Author profiles
        for author_name in paper.get('authors',[]):
            profile = self.get_author_profile(author_name)
            if profile:
                context['authors'].append(profile)
        #3. Citation neighbourhood
        context['citations'] = self.get_citation_neighborhood(paper_id)
        #4. Venue context
        context['venue'] = self.get_venue_context(paper_id)
        #5. Co-authors of the first author
        if paper.get('authors'):
            first_author = paper['authors'][0]
            context['coauthors'] = self.get_coauthors(first_author, limit=5)
        #6. Related authors 
        context['related_authors'] = self.find_related_authors(paper_id, limit = 5)
        return context
    def get_full_author_context(self, author_name: str)-> Dict:
        """
        Get all context for an author in one call.
        Perfect for an author detail view.
        """
        return {
            'profile': self.get_author_profile(author_name),
            'papers': self.get_author_papers(author_name,limit=10),
            'coauthors': self.get_coauthors(author_name, limit=10)
        }
    #7.Neighbour context - used by summarize_paper's fallback branch
    def get_neighbour_context(self, paper_id: str, limit: int=5) -> list:
        """
        Return nearby papers (same author OR same venue) that DO have
        abstracts, so the summarizer can infer the research area when
        the target paper's abstract is missing.
        Returns a list of dicts:
            {id,title, abstract, year, venue, shared_authors, reason}
        Ordered so that papers sharing authors rank above papers
        sharing only the venue.
        """
        # Primary pass: papers sharing at least one author
        coauthor_query = """
        MATCH (p:Paper {id: $id})-[:WRITTEN_BY]->(a:Author)<-[:WRITTEN_BY]-(other:Paper)
        WHERE other.id <> $id
            AND other.abstract IS NOT NULL
            AND size(trim(other.abstract))> 0
        WITH other, collect(DISTINCT a.name) AS shared_authors
        RETURN other.id       AS id,
               other.title    AS title,
               other.abstract AS abstract,
               other.year     AS year,
               other.venue    AS venue,
               shared_authors AS shared_authors,
               'co-authors'   AS reason
        ORDER BY size(shared_authors) DESC, other.year DESC
        LIMIT $limit
        """
        # Secondary pass: papers from the same venue 
        venue_query = """
        MATCH (p:Paper {id: $id})-[:PUBLISHED_IN]->(v:Venue)<-[:PUBLISHED_IN]-(other:Paper)
        WHERE other.id <> $id
            AND other.abstract IS NOT NULL
            AND size(trim(other.abstract))>0
        RETURN other.id       AS id,
               other.title    AS title,
               other.abstract AS abstract,
               other.year     AS year,
               other.venue    AS venue,
               []             AS shared_authors,
               'same_venue'   AS reason
        ORDER BY other.year DESC
        LIMIT $limit
        """
        results = []
        seen_ids = set()
        try:
            # with self.driver.session() as s:
            for row in self.neo4j.run_query(coauthor_query, {'id':paper_id, 'limit':limit}) or []:
                if row["id"] not in seen_ids:
                    seen_ids.add(row["id"])
                    results.append(row)
            if len(results) < limit:
                remaning = limit - len(results)
                for row in self.neo4j.run_query(venue_query, {'id':paper_id, 'limit':remaning})or []:
                    if row["id"] not in seen_ids:
                        seen_ids.add(row["id"])
                        results.append(row)
        except Exception as e:
            # Neighbour lookup is best-effort never let it break summarize_paper
            logger.warning(f"get_neighbour_context failed for {paper_id}: {e}")
            return []
        return results[:limit]

    # ABSTRACT ENRICHMENT (feedback loop, see kg_pipeline/enrichment/)
    def get_enrichment_state(self, paper_id: str) -> Optional[Dict]:
        """What we already know about a paper's abstract, and when we last looked."""
        query = """
        MATCH (p:Paper {id: $id})
        RETURN p.id AS id, p.title AS title, p.year AS year,
               coalesce(p.doi, '')             AS doi,
               coalesce(p.abstract, '')        AS abstract,
               coalesce(p.tldr, '')            AS tldr,
               coalesce(p.abstract_source, '') AS source,
               p.enrich_status AS status,
               p.enriched_at   AS enriched_at
        """
        result = self.neo4j.run_query(query, {'id': paper_id})
        return result[0] if result else None

    def save_enrichment(self, paper_id: str, abstract: str, tldr: str,
                        doi: str, source: str, status: Optional[str]) -> None:
        """Store a lookup result. Only fills values, never blanks them out.
        status None = temporary failure: keep enrich_status/enriched_at as they are."""
        query = """
        MATCH (p:Paper {id: $id})
        SET p.abstract = CASE WHEN $abstract <> '' THEN $abstract ELSE p.abstract END,
            p.tldr     = CASE WHEN $tldr <> '' THEN $tldr ELSE p.tldr END,
            p.doi      = CASE WHEN $doi <> '' AND coalesce(p.doi, '') = ''
                              THEN $doi ELSE p.doi END,
            p.abstract_source = CASE WHEN $source <> '' THEN $source
                                     ELSE p.abstract_source END,
            p.enrich_status = coalesce($status, p.enrich_status),
            p.enriched_at   = CASE WHEN $status IS NULL THEN p.enriched_at
                                   ELSE timestamp() END
        """
        self.neo4j.run_query(query, {'id': paper_id, 'abstract': abstract or '',
                                     'tldr': tldr or '', 'doi': doi or '',
                                     'source': source or '', 'status': status})
    

#=======================================================
# Test - Run this file directly to test queries
#=======================================================
if __name__ == "__main__":
    import sys
    logging.basicConfig(
        level = logging.INFO,
        format = '%(asctime)s - %(levelname)s - %(message)s'
    )
    print("=" * 60)
    print(" Testing Graph Queries")
    print("=" * 60)
    gq = GraphQueries()
    try:
        # Test1 : Top venues
        print("\n Top 5 Venues:")
        venues = gq.get_top_venues(limit=5)
        for v in venues:
            print(f" {v['venue']}: {v['paper_count']:,} papers")
        # Test 2: Top authors
        print("\n Top 5 Authors")
        authors = gq.get_top_authors(limit=5)
        for a in authors:
            print(f" {a['author']}: {a['paper_count']:,} papers")
        # Test 3: Research trends
        print("\n Research Trends (last 5 years):")
        trends = gq.get_research_trends(years= 5)
        for t in trends:
            print(f" {t['year']}: {t['paper_count']:,} papers")
        # Test 4: Find a simple paper
        print("\n Sample Papers:")
        sample_papers = gq.find_papers_by_year_range('2024','2024',limit=3)
        for p in sample_papers:
            print(f" {p['title'][:60]} ({p['year']})")
        # Test 5: Full context of a paper
        if sample_papers:
            paper_id = sample_papers[0]['id']
            print(f"\n FUll Context for Paper: {paper_id}")
            context = gq.get_full_paper_context(paper_id)

            if context['paper']:
                print(f" Title: {context['paper']['title'][:60]}")
                print(f" Authors: {context['paper']['authors']}")
                print(f" Venues: {context['paper']['authors']}")
                print(f" Cited by: {context['citations']['cited_by_count']} papers")
                print(f" Cites: {context['citations']['cites_count']} papers")
                print(f" Co-authors: {[c['collaborator'] for c in context['coauthors']]}")
    finally:
        gq.close()
    print("\n" + "=" * 60)
    print("All test complete")
    print("=" * 60)



    
    
