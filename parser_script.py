#!/usr/bin/env python3
"""
parse.py - Extract research paper metadata from DBLP XML (directly from .gz)
Optimized for Lenovo IdeaPad Z500 (8GB RAM, dual-core i5)
Output: JSON Lines format for easy vector embedding later
"""

import gzip
import json
import re
from pathlib import Path
from typing import Dict, List, Optional
from lxml import etree

def _require_dtd(xml_path):
    """DBLP writes accented letters as named entities (&aacute; ...) defined in
    dblp.dtd. Without that file lxml (recover=True) silently DROPS them, so
    'Fl&aacute;via' becomes 'Flvia'. Get it from https://dblp.org/xml/dblp.dtd
    and keep it next to the XML file."""
    from pathlib import Path as _P
    dtd = _P(xml_path).resolve().parent / "dblp.dtd"
    if not dtd.exists():
        raise FileNotFoundError(
            f"{dtd} is missing. Download https://dblp.org/xml/dblp.dtd next to "
            f"the XML, otherwise accented characters are lost.")
from datetime import datetime
import logging
import sys

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Configuration
INPUT_FILE = "dblp.xml.gz"
OUTPUT_FILE = "dblp_papers.jsonl"
BATCH_SIZE = 5000  # Records per write batch
MAX_RECORDS = None  # Set to 10000 for testing

# Record types to extract
RECORD_TYPES = {
    "article", "inproceedings", "proceedings", "book",
    "incollection", "phdthesis", "mastersthesis", "www"
}

# Fields to extract per record
FIELDS = [
    "key", "title", "year", "booktitle", "journal", 
    "volume", "doi", "ee", "url",
    "publisher", "isbn", "series"
]


def clean_text(text: Optional[str]) -> str:
    """Clean and normalize text"""
    if not text:
        return ""
    # Remove extra whitespace and newlines
    text = re.sub(r'\s+', ' ', text.strip())
    # Unescape common XML entities
    text = text.replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>')
    text = text.replace('&quot;', '"').replace('&apos;', "'")
    return text


def extract_authors(elem) -> List[Dict[str, str]]:
    """Extract author information with full names and optional ORCID"""
    authors = []
    for author in elem.findall("author"):
        # Some authors have nested name parts
        name_parts = []
        for part in ["first", "last", "middle"]:
            part_elem = author.find(part)
            if part_elem is not None and part_elem.text:
                name_parts.append(part_elem.text.strip())
        
        if name_parts:
            full_name = " ".join(name_parts)
        else:
            full_name = clean_text(author.text)
        
        if full_name:
            # Try to extract ORCID if present (uncommon in older DBLP)
            orcid = ""
            orcid_elem = author.find("orcid")
            if orcid_elem is not None and orcid_elem.text:
                orcid = clean_text(orcid_elem.text)
            
            authors.append({
                "name": full_name,
                "orcid": orcid
            })
    
    return authors


def extract_ee_links(elem) -> List[str]:
    """Extract all electronic edition links"""
    links = []
    for ee in elem.findall("ee"):
        if ee.text and ee.text.strip():
            links.append(clean_text(ee.text))
    return links


def extract_keywords(elem) -> List[str]:
    """Extract keywords if available (rare in older DBLP)"""
    keywords = []
    kw_elem = elem.find("keywords")
    if kw_elem is not None and kw_elem.text:
        # Split by commas, semicolons, or pipes
        raw = clean_text(kw_elem.text)
        for kw in re.split(r'[,;|]\s*', raw):
            if kw:
                keywords.append(kw)
    return keywords


def extract_citations(elem) -> Dict[str, str]:
    """Extract citation/reference information"""
    citations = {}
    
    # CrossRef reference
    crossref = elem.find("crossref")
    if crossref is not None and crossref.text:
        citations["crossref"] = clean_text(crossref.text)
    
    # Cite info
    cite = elem.find("cite")
    if cite is not None and cite.text:
        citations["cite"] = clean_text(cite.text)
    
    return citations


def parse_record(elem) -> Dict:
    """Parse a single DBLP record into a dictionary"""
    record = {
        "key": elem.get("key", ""),
        "type": elem.tag,
        "title": "",
        "authors": [],
        "year": "",
        "booktitle": "",
        "journal": "",
        "volume": "",
        "doi": "",
        "ee_links": [],
        "url": "",
        "publisher": "",
        "isbn": "",
        "series": "",
        "chapter": "",
        "keywords": [],
        "citations": {},
        "abstract": "",  # Rare but included if available
        "timestamp": datetime.now().isoformat()
    }
    
    # Extract standard fields
    for field in FIELDS:
        if field in ["key", "type", "authors", "ee_links", "keywords", "citations"]:
            continue
        
        elem_field = elem.find(field)
        if elem_field is not None and elem_field.text:
            record[field] = clean_text(elem_field.text)
    
    # Extract complex fields
    record["authors"] = extract_authors(elem)
    record["ee_links"] = extract_ee_links(elem)
    record["keywords"] = extract_keywords(elem)
    record["citations"] = extract_citations(elem)
    
    # Extract abstract if available (usually missing)
    abstract = elem.find("abstract")
    if abstract is not None and abstract.text:
        record["abstract"] = clean_text(abstract.text)
    
    # Extract chapter if available
    chapter = elem.find("chapter")
    if chapter is not None and chapter.text:
        record["chapter"] = clean_text(chapter.text)
    
    # Clean up - remove empty fields to save space
    record = {k: v for k, v in record.items() if v not in ([], {}, "", None)}
    
    return record


def create_search_text(record: Dict) -> str:
    """Create a searchable text blob for the record"""
    parts = []
    
    # Title is most important
    if record.get("title"):
        parts.append(record["title"])
    
    # Author names
    if record.get("authors"):
        author_names = [a["name"] for a in record["authors"] if a.get("name")]
        if author_names:
            parts.append(" ".join(author_names))
    
    # Abstract
    if record.get("abstract"):
        parts.append(record["abstract"])
    
    # Keywords
    if record.get("keywords"):
        parts.append(" ".join(record["keywords"]))
    
    # Year
    if record.get("year"):
        parts.append(record["year"])
    
    return " ".join(parts)


def process_file():
    """Main processing function"""
    if not Path(INPUT_FILE).exists():
        logger.error(f"Input file '{INPUT_FILE}' not found!")
        logger.info("Please download DBLP XML from: https://dblp.org/xml/")
        return
    
    logger.info(f"Starting parsing of {INPUT_FILE}")
    logger.info(f"Output will be saved to {OUTPUT_FILE}")
    logger.info(f"Max records to process: {MAX_RECORDS if MAX_RECORDS else 'All'}")
    
    # Clear output file if it exists (start fresh)
    if Path(OUTPUT_FILE).exists():
        logger.info(f"Removing existing {OUTPUT_FILE} to start fresh")
        Path(OUTPUT_FILE).unlink()
    
    # Open the gzipped file and parse incrementally
    count = 0
    batch = []
    
    try:
        _require_dtd(INPUT_FILE)
        with gzip.open(INPUT_FILE, 'rb') as f:
            # Use iterative parsing with tag filter for efficiency
            context = etree.iterparse(
                f, 
                events=("end",), 
                tag=tuple(RECORD_TYPES),
                recover=True, 
                huge_tree=True,
                remove_blank_text=True,
                load_dtd=True, no_network=True, resolve_entities=True,  # needs dblp.dtd next to the XML
            )
            
            logger.info("Starting XML parsing...")
            
            for event, elem in context:
                try:
                    # Parse the record
                    record = parse_record(elem)
                    
                    # Add searchable text for later embedding
                    record["search_text"] = create_search_text(record)
                    
                    # Convert to JSON string and add to batch
                    batch.append(json.dumps(record, ensure_ascii=False))
                    count += 1
                    
                    # Flush batch to disk when it reaches BATCH_SIZE
                    if len(batch) >= BATCH_SIZE:
                        with open(OUTPUT_FILE, "a", encoding="utf-8") as out:
                            out.write("\n".join(batch) + "\n")
                        logger.info(f"Processed {count} records...")
                        batch = []  # Clear the batch list to free memory
                    
                    # Stop if max records reached
                    if MAX_RECORDS and count >= MAX_RECORDS:
                        logger.info(f"Reached MAX_RECORDS limit: {MAX_RECORDS}")
                        break
                    
                except Exception as e:
                    logger.error(f"Error parsing record at count {count}: {e}")
                    # Continue with next record
                
                finally:
                    # CRITICAL: Free memory immediately
                    elem.clear()
                    parent = elem.getparent()
                    if parent is not None:
                        try:
                            # Remove processed element to free memory
                            parent.remove(elem)
                            # Also clean up previous siblings periodically
                            if count % 100 == 0:
                                # Remove all previous siblings to free memory
                                while len(parent) > 0 and parent[0] is not elem:
                                    parent.remove(parent[0])
                        except (ValueError, AttributeError) as e:
                            # Element might already be removed
                            pass
    
    except KeyboardInterrupt:
        logger.warning("Process interrupted by user. Saving partial results...")
    except Exception as e:
        logger.error(f"Fatal error: {e}")
        import traceback
        traceback.print_exc()
    
    finally:
        # Flush remaining records
        if batch:
            logger.info(f"Flushing final {len(batch)} records to disk...")
            with open(OUTPUT_FILE, "a", encoding="utf-8") as out:
                out.write("\n".join(batch) + "\n")
            batch = []
        
        logger.info(f"✅ Completed! Processed {count} records")
        logger.info(f"Data saved to: {OUTPUT_FILE}")
        
        # Show sample statistics
        if count > 0 and Path(OUTPUT_FILE).exists():
            logger.info("\n📊 Sample Statistics (first record):")
            try:
                with open(OUTPUT_FILE, "r", encoding="utf-8") as f:
                    first_line = f.readline()
                    if first_line and first_line.strip():
                        sample = json.loads(first_line)
                        for key, value in sample.items():
                            if key != "search_text":  # Skip long text
                                if isinstance(value, str) and len(str(value)) > 100:
                                    logger.info(f"  {key}: {str(value)[:100]}...")
                                else:
                                    logger.info(f"  {key}: {value}")
            except Exception as e:
                logger.warning(f"Could not read sample: {e}")


def verify_output():
    """Verify the output file integrity"""
    logger.info("\n🔍 Verifying output file...")
    
    if not Path(OUTPUT_FILE).exists():
        logger.warning(f"Output file {OUTPUT_FILE} not found!")
        return
    
    count = 0
    error_lines = []
    try:
        with open(OUTPUT_FILE, "r", encoding="utf-8") as f:
            for line_num, line in enumerate(f, 1):
                if line.strip():
                    try:
                        json.loads(line)
                        count += 1
                    except json.JSONDecodeError as e:
                        error_lines.append(line_num)
                        if len(error_lines) <= 5:  # Only show first 5 errors
                            logger.error(f"Invalid JSON at line {line_num}: {e}")
        
        if error_lines:
            logger.warning(f"Found {len(error_lines)} invalid JSON lines")
        else:
            logger.info(f"✅ Verified {count} valid JSON records in {OUTPUT_FILE}")
    except Exception as e:
        logger.error(f"Error verifying file: {e}")


def main():
    """Main entry point"""
    logger.info("=" * 60)
    logger.info("DBLP XML Parser (optimized for your laptop)")
    logger.info("=" * 60)
    
    # Check if input file exists
    if not Path(INPUT_FILE).exists():
        logger.error(f"❌ Input file '{INPUT_FILE}' not found!")
        logger.info("Please ensure the file exists in the current directory")
        logger.info("You can download it from: https://dblp.org/xml/")
        sys.exit(1)
    
    # Process the file
    start_time = datetime.now()
    process_file()
    end_time = datetime.now()
    
    logger.info(f"⏱️ Total time: {end_time - start_time}")
    
    # Verify output
    if Path(OUTPUT_FILE).exists():
        verify_output()
        
        # Show file size
        file_size = Path(OUTPUT_FILE).stat().st_size
        if file_size > 1024**2:
            size_str = f"{file_size / 1024**2:.2f} MB"
        elif file_size > 1024:
            size_str = f"{file_size / 1024:.2f} KB"
        else:
            size_str = f"{file_size} bytes"
        logger.info(f"📁 Output file size: {size_str}")
    
    logger.info("\n📝 Next Steps:")
    logger.info("1. Run: python embed.py (to create vector embeddings)")
    logger.info("2. Run: python search.py 'your query' (to search papers)")

if __name__ == "__main__":
    main()