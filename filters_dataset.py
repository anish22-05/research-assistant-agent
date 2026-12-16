#!/usr/bin/env python3
"""
filter_dataset.py - Filter DBLP papers from 2015 onwards
Creates a smaller JSONL file for local Ollama embedding
"""

import json
import logging
from pathlib import Path
from datetime import datetime

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Configuration
INPUT_FILE = "dblp_papers.jsonl"
OUTPUT_FILE = "dblp_papers_2017.jsonl"
FILTER_YEAR = 2017  # Papers from this year onwards
MAX_RECORDS = None  # Set to limit, e.g., 100000

def filter_papers():
    """Filter papers from FILTER_YEAR onwards"""
    if not Path(INPUT_FILE).exists():
        logger.error(f"❌ Input file '{INPUT_FILE}' not found!")
        return
    
    logger.info(f"📁 Input: {INPUT_FILE}")
    logger.info(f"📁 Output: {OUTPUT_FILE}")
    logger.info(f"📅 Year filter: >= {FILTER_YEAR}")
    
    total = 0
    kept = 0
    years = {}
    
    with open(INPUT_FILE, 'r', encoding='utf-8') as infile, \
         open(OUTPUT_FILE, 'w', encoding='utf-8') as outfile:
        
        for line in infile:
            if not line.strip():
                continue
            
            total += 1
            
            try:
                record = json.loads(line)
                year = record.get('year', '')
                
                # Track years for statistics
                years[year] = years.get(year, 0) + 1
                
                # Filter by year
                if year and year.isdigit() and int(year) >= FILTER_YEAR:
                    outfile.write(line)
                    kept += 1
                    
                    if MAX_RECORDS and kept >= MAX_RECORDS:
                        logger.info(f"🛑 Reached MAX_RECORDS limit: {MAX_RECORDS}")
                        break
                
                if total % 100000 == 0:
                    logger.info(f"📊 Processed: {total:,} records | Kept: {kept:,}")
                    
            except json.JSONDecodeError:
                logger.warning(f"⚠️ Skipping invalid JSON at line {total}")
                continue
    
    # Print statistics
    logger.info("\n" + "=" * 60)
    logger.info("✅ COMPLETE!")
    logger.info("=" * 60)
    logger.info(f"📊 Total processed: {total:,}")
    logger.info(f"📊 Records kept: {kept:,}")
    logger.info(f"📊 Records removed: {total - kept:,}")
    
    if kept > 0:
        output_size = Path(OUTPUT_FILE).stat().st_size / (1024**3)
        logger.info(f"📦 Output size: {output_size:.2f} GB")
    
    # Show year distribution (top 10)
    logger.info("\n📅 Year Distribution (top 10):")
    sorted_years = sorted(years.items(), key=lambda x: x[1], reverse=True)[:10]
    for year, count in sorted_years:
        if year:
            logger.info(f"   {year}: {count:,} records")
    
    logger.info(f"\n📝 Next: Run python embed.py (with updated INPUT_FILE)")

if __name__ == "__main__":
    filter_papers()