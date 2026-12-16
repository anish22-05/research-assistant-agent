"""
Build knowledge graph from dblp xml
"""
#!/usr/bin/env python3
"""
build_kg.py - Build Knowledge Graph from DBLP XML (Batch Processing)
"""
#!/usr/bin/env python3
"""
build_kg.py - Build Knowledge Graph from DBLP XML (Batch Processing)
"""
#!/usr/bin/env python3
"""
build_kg.py - Build Knowledge Graph from DBLP XML (Memory-Safe Batches)
"""

import sys
import os
import time
import gzip
import logging
from pathlib import Path

# ============================================================
# Set up paths
# ============================================================
PROJECT_ROOT = Path(__file__).parent
sys.path.insert(0, str(PROJECT_ROOT))

# ============================================================
# Imports
# ============================================================
from lxml import etree

from kg_pipeline.extractors.xml_parser import DBLPXMLParser, _require_dtd
from kg_pipeline.processor.node_processor import NodeProcessor
from kg_pipeline.relations.relation_extractor import RelationExtractor
from kg_pipeline.exporters.neo4j_exporter import Neo4jExporter

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# ============================================================
# CONFIGURATION - TUNED FOR 8GB RAM
# ============================================================
PARSE_BATCH_SIZE = 10000         # Records per parsing batch (lower = safer)
NEO4J_BATCH_SIZE = 500           # Records per Neo4j transaction
PAUSE_BETWEEN_BATCHES = 3        # Seconds to pause between batches
PAUSE_EVERY_N_BATCHES = 5        # Longer pause every N batches
LONG_PAUSE_DURATION = 15         # Seconds for the longer pause
MAX_RECORDS = None             # Set to None for all records


def process_batch(records, node_processor, relation_extractor, exporter):
    """Process a batch of records and export to Neo4j."""
    if not records:
        return
    
    logger.info(f"📦 Processing batch of {len(records)} records...")
    
    # Process nodes
    papers = []
    for record in records:
        paper = node_processor.create_paper_node(record)
        if paper:
            papers.append(paper)
    
    # Extract nodes
    authors = node_processor.extract_authors(records)
    concepts = node_processor.extract_concepts(records)
    venues = node_processor.extract_venues(records)
    keywords = node_processor.extract_keywords(records)
    publishers = node_processor.extract_publishers(records)
    series = node_processor.extract_series(records)
    
    # Extract relations
    all_relations = {
        'written_by': [],
        'published_in': [],
        'introduces': [],
        'cites': [],
        'has_keyword': [],
        'in_series': [],
        'published_by': []
    }
    
    for record in records:
        relations = relation_extractor.extract_all_relations(record)
        for rel_type, rel_list in relations.items():
            all_relations[rel_type].extend(rel_list)
    
    # Export to Neo4j in smaller transactions
    logger.info("📤 Exporting batch to Neo4j...")
    exporter.export_papers(papers)
    exporter.export_authors(authors)
    exporter.export_concepts(concepts)
    exporter.export_venues(venues)
    exporter.export_keywords(keywords)
    exporter.export_publishers(publishers)
    exporter.export_series(series)
    exporter.export_relations(all_relations)
    
    logger.info(f"✅ Batch complete. Total papers so far: {exporter.stats['papers']}")


def main():
    """Main entry point with memory-safe batching."""
    logger.info("=" * 60)
    logger.info("🚀 Building Knowledge Graph from DBLP XML")
    logger.info("=" * 60)
    logger.info(f"⚙️ Configuration:")
    logger.info(f"   Parse batch size: {PARSE_BATCH_SIZE:,}")
    logger.info(f"   Neo4j batch size: {NEO4J_BATCH_SIZE:,}")
    logger.info(f"   Pause between batches: {PAUSE_BETWEEN_BATCHES}s")
    logger.info(f"   Long pause every {PAUSE_EVERY_N_BATCHES} batches: {LONG_PAUSE_DURATION}s")
    
    # Configuration
    XML_PATH = str(PROJECT_ROOT / "dblp.xml.gz")
    
    if not Path(XML_PATH).exists():
        logger.error(f"❌ XML file not found: {XML_PATH}")
        sys.exit(1)
    
    logger.info(f"📁 Using XML file: {XML_PATH}")
    logger.info(f"🔢 Max records: {MAX_RECORDS if MAX_RECORDS else 'All'}")
    
    # Initialize components
    parser = DBLPXMLParser()
    node_processor = NodeProcessor()
    relation_extractor = RelationExtractor()
    exporter = Neo4jExporter(batch_size=NEO4J_BATCH_SIZE)  # Use smaller batch
    
    # Create indexes once
    exporter.create_indexes()
    
    # Parse and process in batches
    total_processed = 0
    batch_number = 0
    
    logger.info("\n📁 Step 1: Parsing XML in batches...")
    
    _require_dtd(XML_PATH)
    with gzip.open(XML_PATH, 'rb') as f:
        context = etree.iterparse(
            f,
            events=("end",),
            tag=('article', 'inproceedings', 'proceedings', 'book',
                 'incollection', 'phdthesis', 'mastersthesis', 'www'),
            recover=True,
            huge_tree=True,
            load_dtd=True, no_network=True, resolve_entities=True,  # needs dblp.dtd next to the XML
        )
        
        records = []
        for event, elem in context:
            # Parse the record
            record = parser._parse_record(elem)
            if record:
                records.append(record)
                total_processed += 1
            
            # Clear memory immediately
            elem.clear()
            parent = elem.getparent()
            if parent is not None:
                parent.remove(elem)
            
            # When batch is full, process it
            if len(records) >= PARSE_BATCH_SIZE:
                batch_number += 1
                logger.info(f"\n📦 Batch {batch_number} collected ({len(records):,} records)")
                
                try:
                    process_batch(records, node_processor, relation_extractor, exporter)
                except Exception as e:
                    logger.error(f"❌ Error processing batch: {e}")
                    logger.info("⏳ Waiting 30 seconds before continuing...")
                    time.sleep(30)
                
                # Clear records to free memory
                records = []
                
                # ============================================================
                # PAUSE LOGIC - Give Neo4j time to process and free memory
                # ============================================================
                if batch_number % PAUSE_EVERY_N_BATCHES == 0:
                    logger.info(f"⏸️ Long pause ({LONG_PAUSE_DURATION}s) - letting Neo4j flush to disk...")
                    time.sleep(LONG_PAUSE_DURATION)
                else:
                    logger.info(f"⏸️ Short pause ({PAUSE_BETWEEN_BATCHES}s)...")
                    time.sleep(PAUSE_BETWEEN_BATCHES)
                
                # Log progress
                logger.info(f"📊 Total processed: {total_processed:,}")
                
                # Force garbage collection
                import gc
                gc.collect()
            
            # Check max records
            if MAX_RECORDS and total_processed >= MAX_RECORDS:
                logger.info(f"🛑 Reached MAX_RECORDS limit: {MAX_RECORDS:,}")
                break
    
    # Process final batch
    if records:
        batch_number += 1
        logger.info(f"\n📦 Final batch {batch_number} collected ({len(records):,} records)")
        try:
            process_batch(records, node_processor, relation_extractor, exporter)
        except Exception as e:
            logger.error(f"❌ Error in final batch: {e}")
    
    # Final statistics
    stats = exporter.get_stats()
    print("\n" + "=" * 60)
    print("✅ KNOWLEDGE GRAPH BUILD COMPLETE!")
    print("=" * 60)
    print(f"\n📊 Total processed: {total_processed:,}")
    print(f"📊 Nodes Created:")
    print(f"  Papers: {stats['papers']:,}")
    print(f"  Authors: {stats['authors']:,}")
    print(f"  Concepts: {stats['concepts']:,}")
    print(f"  Venues: {stats['venues']:,}")
    print(f"  Keywords: {stats['keywords']:,}")
    print(f"  Publishers: {stats['publishers']:,}")
    print(f"  Series: {stats['series']:,}")
    print(f"\n🔗 Relations Created: {stats['relations']:,}")
    
    exporter.close()
    
    print("\n🌐 Open Neo4j Browser at: http://localhost:7474")


if __name__ == "__main__":
    main()

#=============================================================================================================================
# import sys
# import os
# import logging
# from pathlib import Path

# # ============================================================
# # Set up paths
# # ============================================================
# PROJECT_ROOT = Path(__file__).parent
# sys.path.insert(0, str(PROJECT_ROOT))

# # ============================================================
# # Imports
# # ============================================================
# import gzip
# from lxml import etree

# from kg_pipeline.extractors.xml_parser import DBLPXMLParser
# from kg_pipeline.processor.node_processor import NodeProcessor
# from kg_pipeline.relations.relation_extractor import RelationExtractor
# from kg_pipeline.exporters.neo4j_exporter import Neo4jExporter

# logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
# logger = logging.getLogger(__name__)


# def process_batch(records, node_processor, relation_extractor, exporter):
#     """
#     Process a batch of records and export to Neo4j.
#     """
#     if not records:
#         return
    
#     logger.info(f"📦 Processing batch of {len(records)} records...")
#     # Valid records
#     valid_records = []
#     for r in records:
#         if r.get('key'):
#             valid_records.append(r)
#         else:
#             # Try to generate an ID
#             generated_id = node_processor.generate_paper_id(r)
#             if generated_id:
#                 r['key'] = generated_id
#                 valid_records.append(r)
#     if not valid_records:
#         logger.warning("No valid records in batch")
#         return 
#     # Process nodes
#     papers = []
#     for record in valid_records:
#         paper = node_processor.create_paper_node(record)
#         if paper and paper.get('id'):
#             papers.append(paper)
#         else:
#             logger.warning(f"Failedd to create paper node for: {record.get('title','Unknown')[:50]}")
#     if not papers:
#         logger.warning("No papers created from batch!") 
#         for i, record in enumerate(valid_records[:5]):
#             logger.warning(f" Sample {i}: key = {record.get('key')},title ={record.get('title','')[:30]}")
#         return
#     logger.info(f"Created {len(papers)} papers")

#     authors = node_processor.extract_authors(records)
#     concepts = node_processor.extract_concepts(records)
#     venues = node_processor.extract_venues(records)
#     keywords = node_processor.extract_keywords(records)
#     publishers = node_processor.extract_publishers(records)
#     series = node_processor.extract_series(records)
    
#     # Extract relations
#     all_relations = {
#         'written_by': [],
#         'published_in': [],
#         'introduces': [],
#         'cites': [],
#         'has_keyword': [],
#         'in_series': [],
#         'published_by': []
#     }
    
#     for record in records:
#         relations = relation_extractor.extract_all_relations(record)
#         for rel_type, rel_list in relations.items():
#             all_relations[rel_type].extend(rel_list)
    
#     # Export to Neo4j
#     logger.info("📤 Exporting batch to Neo4j...")
#     exporter.export_papers(papers)
#     exporter.export_authors(authors)
#     exporter.export_concepts(concepts)
#     exporter.export_venues(venues)
#     exporter.export_keywords(keywords)
#     exporter.export_relations(all_relations)
    
#     logger.info(f"✅ Batch complete. Total records so far: {exporter.stats['papers']}")


# def main():
#     """Main entry point with batch processing."""
#     logger.info("=" * 60)
#     logger.info("🚀 Building Knowledge Graph from DBLP XML (Batch Mode)")
#     logger.info("=" * 60)
    
#     # Configuration
#     XML_PATH = str(PROJECT_ROOT / "dblp.xml.gz")
#     BATCH_SIZE = 50000  # Process 50,000 records per batch
#     MAX_RECORDS = None  # Set to 100000 for testing, None for all
    
#     if not Path(XML_PATH).exists():
#         logger.error(f"❌ XML file not found: {XML_PATH}")
#         sys.exit(1)
    
#     logger.info(f"📁 Using XML file: {XML_PATH}")
#     logger.info(f"📦 Batch size: {BATCH_SIZE:,} records")
#     logger.info(f"🔢 Max records: {MAX_RECORDS if MAX_RECORDS else 'All'}")
    
#     # Initialize components
#     parser = DBLPXMLParser()
#     node_processor = NodeProcessor()
#     relation_extractor = RelationExtractor()
#     exporter = Neo4jExporter(batch_size=5000)
    
#     # Create indexes once
#     exporter.create_indexes()
    
#     # Parse and process in batches
#     total_processed = 0
#     batch_number = 0
    
#     logger.info("\n📁 Step 1: Parsing XML in batches...")
    
#     # Use streaming parser that yields batches
#     with gzip.open(XML_PATH, 'rb') as f:
#         context = etree.iterparse(
#             f,
#             events=("end",),
#             tag=('article', 'inproceedings', 'proceedings', 'book',
#                  'incollection', 'phdthesis', 'mastersthesis', 'www'),
#             recover=True,
#             huge_tree=True
#         )
        
#         records = []
#         for event, elem in context:
#             # Parse the record
#             record = parser._parse_record(elem)
#             if record:
#                 records.append(record)
#                 total_processed += 1
            
#             # Clear memory
#             elem.clear()
#             parent = elem.getparent()
#             if parent is not None:
#                 parent.remove(elem)
            
#             # When batch is full, process it
#             if len(records) >= BATCH_SIZE:
#                 batch_number += 1
#                 logger.info(f"\n📦 Batch {batch_number} collected ({len(records):,} records)")
#                 process_batch(records, node_processor, relation_extractor, exporter)
                
#                 # Clear records to free memory
#                 records = []
                
#                 # Log progress
#                 logger.info(f"📊 Total processed: {total_processed:,}")
            
#             # Check max records
#             if MAX_RECORDS and total_processed >= MAX_RECORDS:
#                 break
    
#     # Process final batch
#     if records:
#         batch_number += 1
#         logger.info(f"\n📦 Final batch {batch_number} collected ({len(records):,} records)")
#         process_batch(records, node_processor, relation_extractor, exporter)
    
#     # Final statistics
#     stats = exporter.get_stats()
#     print("\n" + "=" * 60)
#     print("✅ KNOWLEDGE GRAPH BUILD COMPLETE!")
#     print("=" * 60)
#     print(f"\n📊 Total processed: {total_processed:,}")
#     print(f"\n📊 Nodes Created:")
#     print(f"  Papers: {stats['papers']:,}")
#     print(f"  Authors: {stats['authors']:,}")
#     print(f"  Concepts: {stats['concepts']:,}")
#     print(f"  Venues: {stats['venues']:,}")
#     print(f"  Keywords: {stats['keywords']:,}")
#     print(f"  Publishers: {stats['publishers']:,}")
#     print(f"  Series: {stats['series']:,}")
#     print(f"\n🔗 Relations Created: {stats['relations']:,}")
    
#     exporter.close()
    
#     print("\n🌐 Open Neo4j Browser at: http://localhost:7474")
#     print("   Login: neo4j / your-password")
#     print("   Run: MATCH (n) RETURN labels(n), COUNT(n)")


# if __name__ == "__main__":
#     main()

