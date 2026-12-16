#--------------Since the dataset set is pretty big so i am filtering dataset from 2015 onwards and running it--------
#!/usr/bin/env python3
"""
embed.py - Main embedding script for DBLP papers
Uses Ollama for embeddings with proper error handling
Updated to work with filtered dataset (2015 onwards)
"""

import json
import logging
from pathlib import Path
from typing import Dict, List, Optional
import time
import sys
import subprocess

# Import from embedding_utils
from embedding_utils import get_document_text, prepare_metadata

# Import ChromaDB
import chromadb
from chromadb.utils import embedding_functions

from shared.config import CHROMA_PORT

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# ============================================================
# CONFIGURATION
# ============================================================

# ⭐ Use the FILTERED dataset (2015 onwards)
INPUT_FILE = "dblp_papers_2015.jsonl"  # ← Changed from original
CHROMA_PATH = "./chroma_db"
COLLECTION_NAME = "dblp_papers"
BATCH_SIZE = 100  # Ollama works better with smaller batches
EMBEDDING_MODEL = "nomic-embed-text"  # Dedicated embedding model
CHECKPOINT_FILE = "embed_checkpoint.txt"
MAX_RECORDS = None  # Set to number for testing, e.g., 10000

# ============================================================
# FUNCTIONS
# ============================================================

def get_checkpoint() -> Optional[int]:
    """Get the last processed record number from checkpoint file"""
    if Path(CHECKPOINT_FILE).exists():
        with open(CHECKPOINT_FILE, 'r') as f:
            return int(f.read().strip())
    return None

def save_checkpoint(count: int):
    """Save the number of records processed so far."""
    with open(CHECKPOINT_FILE, 'w') as f:
        f.write(str(count))

def count_records_in_file() -> int:
    """Count total records in JSONL file."""
    count = 0
    with open(INPUT_FILE, 'r', encoding='utf-8') as f:
        for line in f:
            if line.strip():
                count += 1
    return count

def stream_records(start_from: int = 0):
    """Stream records from JSONL file to save memory."""
    with open(INPUT_FILE, 'r', encoding='utf-8') as f:
        for idx, line in enumerate(f):
            if idx < start_from:
                continue
            if line.strip():
                try:
                    yield json.loads(line)
                except json.JSONDecodeError:
                    logger.warning(f"Skipping invalid JSON at line {idx}")
                    continue

def check_ollama_connection():
    """Check if Ollama is running and has the model"""
    try:
        import requests
        
        # Check if Ollama is running
        response = requests.get("http://localhost:11434/api/tags", timeout=2)
        if response.status_code != 200:
            logger.error("❌ Ollama not responding. Please start Ollama.")
            logger.info("Run: ollama serve")
            return False
        
        models = response.json().get('models', [])
        model_names = [m['name'] for m in models]
        logger.info(f"✅ Ollama running. Available models: {', '.join(model_names)}")
        
        # Check if the embedding model is available
        if not any(EMBEDDING_MODEL in name for name in model_names):
            logger.warning(f"⚠️ '{EMBEDDING_MODEL}' not found!")
            logger.info(f"Pull it with: ollama pull {EMBEDDING_MODEL}")
            return False
        
        # Test embeddings endpoint
        try:
            test_response = requests.post(
                "http://localhost:11434/api/embed",
                json={"model": EMBEDDING_MODEL, "input": "test"},
                timeout=10
            )
            if test_response.status_code == 501:
                logger.error("❌ Embeddings not enabled! Start Ollama with: ollama serve --embeddings")
                return False
            elif test_response.status_code != 200:
                logger.error(f"❌ Embeddings endpoint error: {test_response.status_code}")
                return False
            else:
                logger.info(f"✅ Embeddings endpoint working for {EMBEDDING_MODEL}")
                return True
        except Exception as e:
            logger.error(f"❌ Embeddings endpoint test failed: {e}")
            return False
            
    except Exception as e:
        logger.error(f"❌ Cannot connect to Ollama: {e}")
        logger.info("Please make sure Ollama is running: 'ollama serve'")
        return False

def setup_chromadb():
    """Initialize ChromaDB with Ollama embeddings"""
    import sys
    from pathlib import Path
    sys.path.insert(0,str(Path(__file__).parent))
    from shared.config import CHROMA_HOST, CHROMA_PORT
    from chromadb.utils import embedding_functions
    # Path(CHROMA_PATH).mkdir(parents=True, exist_ok=True)
    
    # Check Ollama connection
    if not check_ollama_connection():
        logger.error(" Ollama setup failed! Please fix the issues above.")
        sys.exit(1)
    # The docker container owns the sqlite file. Opening it directly from python would cause a "database is locked" error
    # HTTP is the safe, concurrent.access path.
    
    client = chromadb.HttpClient(
        host=CHROMA_HOST,
        port=CHROMA_PORT,
    )

    # Use Ollama embedding function
    embedding_fn = embedding_functions.OllamaEmbeddingFunction(
        model_name=EMBEDDING_MODEL,
        url="http://localhost:11434/api/embeddings"
    )
    
    # Create or get collection
    try:
        collection = client.get_collection(name=COLLECTION_NAME)
        logger.info(f" Using existing collection '{COLLECTION_NAME}'")
    except:
        collection = client.create_collection(
            name=COLLECTION_NAME,
            embedding_function=embedding_fn,
            metadata={"hnsw:space": "cosine"}
        )
        logger.info(f" Created new collection '{COLLECTION_NAME}'")
    
    logger.info(f" Ollama embedding: {EMBEDDING_MODEL}")
    return client, collection

def format_time(seconds: float) -> str:
    """Format time in human readable format"""
    if seconds < 60:
        return f"{seconds:.1f} seconds"
    minutes = int(seconds // 60)
    seconds = seconds % 60
    if minutes < 60:
        return f"{minutes}m {seconds:.0f}s"
    hours = minutes // 60
    minutes = minutes % 60
    return f"{hours}h {minutes}m {seconds:.0f}s"

# ============================================================
# MAIN EMBEDDING FUNCTION
# ============================================================

def main():
    """Main embedding function"""
    logger.info("=" * 60)
    logger.info("🚀 DBLP Paper Vector Embedding (Ollama)")
    logger.info("=" * 60)
    
    # Check input file
    if not Path(INPUT_FILE).exists():
        logger.error(f"❌ Input file '{INPUT_FILE}' not found!")
        logger.info(f"Please run: python filter_dataset.py first")
        sys.exit(1)
    
    # Get checkpoint
    checkpoint = get_checkpoint()
    start_idx = checkpoint if checkpoint is not None else 0
    
    if start_idx > 0:
        logger.info(f"🔄 Resuming from checkpoint: record {start_idx + 1}")
    else:
        logger.info("🔄 Starting from beginning")
    
    # Show configuration
    total_records = count_records_in_file()
    logger.info(f"📁 Input file: {INPUT_FILE} ({total_records:,} records)")
    logger.info(f"💾 ChromaDB path: {CHROMA_PORT}")
    logger.info(f"📚 Collection: {COLLECTION_NAME}")
    logger.info(f"🧠 Embedding model: {EMBEDDING_MODEL} (via Ollama)")
    if MAX_RECORDS:
        logger.info(f"🔢 Max records: {MAX_RECORDS:,}")
    
    # Setup ChromaDB with Ollama
    logger.info("\n📦 Initializing ChromaDB with Ollama...")
    client, collection = setup_chromadb()
    
    # Check existing records to avoid duplicates
    existing_ids = set()
    try:
        results = collection.get(limit=1000000)
        if results and results['ids']:
            existing_ids = set(results['ids'])
        logger.info(f"Found {len(existing_ids)} existing records in ChromaDB")
    except:
        logger.info("No existing records found")
    
    # Process records
    processed = 0
    skipped = 0
    failed = 0
    batch_docs = []
    batch_metas = []
    batch_ids = []
    
    start_time = time.time()
    last_log_time = start_time
    
    logger.info("\n⚡ Starting embedding process...")
    logger.info(f"📦 Batch size: {BATCH_SIZE} (adjust if you see timeouts)")
    
    try:
        for idx, record in enumerate(stream_records(start_idx), start=start_idx):
            # Check max records limit
            if MAX_RECORDS and processed >= MAX_RECORDS:
                logger.info(f"Reached MAX_RECORDS limit: {MAX_RECORDS}")
                break
            
            # Generate document ID
            doc_id = record.get("key", f"doc_{idx}")
            
            # Skip if already exists
            if doc_id in existing_ids:
                skipped += 1
                continue
            
            # Prepare document and metadata
            try:
                document = get_document_text(record)
                if not document:
                    logger.warning(f"Empty document for {doc_id}, skipping")
                    skipped += 1
                    continue
            except Exception as e:
                logger.error(f"Error preparing text for {doc_id}: {e}")
                failed += 1
                continue
            
            metadata = prepare_metadata(record)
            
            # Add to batch
            batch_docs.append(document)
            batch_metas.append(metadata)
            batch_ids.append(doc_id)
            
            # Process batch when full
            if len(batch_docs) >= BATCH_SIZE:
                try:
                    collection.add(
                        documents=batch_docs,
                        metadatas=batch_metas,
                        ids=batch_ids
                    )
                    processed += len(batch_docs)
                    
                    # Update existing IDs
                    for doc_id in batch_ids:
                        existing_ids.add(doc_id)
                    
                    # Clear batch
                    batch_docs = []
                    batch_metas = []
                    batch_ids = []
                    
                    # Save checkpoint
                    save_checkpoint(idx + 1)
                    
                    # Log progress
                    current_time = time.time()
                    if current_time - last_log_time >= 5:
                        elapsed = current_time - start_time
                        rate = processed / elapsed if elapsed > 0 else 0
                        progress = ((idx + 1) / total_records) * 100
                        logger.info(f"📊 Progress: {progress:.1f}% | "
                                   f"Added: {processed:,} | "
                                   f"Skipped: {skipped:,} | "
                                   f"Rate: {rate:.0f} rec/sec")
                        last_log_time = current_time
                    
                except Exception as e:
                    logger.error(f"❌ Failed to add batch: {e}")
                    failed += len(batch_docs)
                    batch_docs = []
                    batch_metas = []
                    batch_ids = []
        
        # Process final batch
        if batch_docs:
            logger.info(f"Processing final batch of {len(batch_docs)} records...")
            try:
                collection.add(
                    documents=batch_docs,
                    metadatas=batch_metas,
                    ids=batch_ids
                )
                processed += len(batch_docs)
                save_checkpoint(total_records)
            except Exception as e:
                logger.error(f"❌ Failed to add final batch: {e}")
                failed += len(batch_docs)
    
    except KeyboardInterrupt:
        logger.warning("\n⚠️ Process interrupted by user!")
        save_checkpoint(start_idx + processed)
        logger.info(f"Saved checkpoint at {start_idx + processed}")
    
    except Exception as e:
        logger.error(f"Fatal error: {e}")
        import traceback
        traceback.print_exc()
        save_checkpoint(start_idx + processed)
    
    finally:
        # Final statistics
        elapsed = time.time() - start_time
        if elapsed > 0:
            rate = processed / elapsed
        else:
            rate = 0
            
        logger.info("=" * 60)
        logger.info(f"✅ COMPLETED!")
        logger.info(f"📊 Records added: {processed:,}")
        logger.info(f"⏭️ Records skipped (duplicates): {skipped:,}")
        logger.info(f"❌ Records failed: {failed:,}")
        logger.info(f"⏱️ Total time: {format_time(elapsed)}")
        logger.info(f"📊 Average rate: {rate:.0f} records/second")
        
        # Collection stats
        collection_count = collection.count()
        logger.info(f"📁 Total records in ChromaDB: {collection_count:,}")
    
    logger.info("\n📝 Next Steps:")
    logger.info("1. Run: python search.py 'your query' (to search papers)")

if __name__ == "__main__":
    main()

#----------------The Code below is for full dataset -------------------------------------
#!/usr/bin/env python3
# """
# embed.py - Main embedding script for DBLP papers
# Uses Ollama for embeddings with proper error handling
# """

# import json
# import logging
# from pathlib import Path
# from typing import Dict, List, Optional
# import time
# import sys
# import subprocess

# # Import from embedding_utils
# from embedding_utils import get_document_text, prepare_metadata

# # Import ChromaDB
# import chromadb
# from chromadb.utils import embedding_functions

# # Configure logging
# logging.basicConfig(
#     level=logging.INFO,
#     format='%(asctime)s - %(levelname)s - %(message)s'
# )
# logger = logging.getLogger(__name__)

# # Configuration
# INPUT_FILE = "dblp_papers.jsonl"
# CHROMA_PATH = "./chroma_db"
# COLLECTION_NAME = "dblp_papers"
# BATCH_SIZE = 100
# EMBEDDING_MODEL = "nomic-embed-text"  # Use dedicated embedding model
# # EMBEDDING_MODEL = "qwen2.5:1.5b"  # Uncomment if you want to use qwen
# CHECKPOINT_FILE = "embed_checkpoint.txt"
# MAX_RECORDS = None # Set to number for testing


# def get_checkpoint() -> Optional[int]:
#     """Get the last processed record number from checkpoint file"""
#     if Path(CHECKPOINT_FILE).exists():
#         with open(CHECKPOINT_FILE, 'r') as f:
#             return int(f.read().strip())
#     return None


# def save_checkpoint(count: int):
#     """Save the number of records processed so far."""
#     with open(CHECKPOINT_FILE, 'w') as f:
#         f.write(str(count))


# def count_records_in_file() -> int:
#     """Count total records in JSONL file."""
#     count = 0
#     with open(INPUT_FILE, 'r', encoding='utf-8') as f:
#         for line in f:
#             if line.strip():
#                 count += 1
#     return count


# def stream_records(start_from: int = 0):
#     """Stream records from JSONL file to save memory."""
#     with open(INPUT_FILE, 'r', encoding='utf-8') as f:
#         for idx, line in enumerate(f):
#             if idx < start_from:
#                 continue
#             if line.strip():
#                 try:
#                     yield json.loads(line)
#                 except json.JSONDecodeError:
#                     logger.warning(f"Skipping invalid JSON at line {idx}")
#                     continue


# def check_ollama_connection():
#     """Check if Ollama is running and has the model"""
#     try:
#         import requests
        
#         # Check if Ollama is running
#         response = requests.get("http://localhost:11434/api/tags", timeout=2)
#         if response.status_code != 200:
#             logger.error("❌ Ollama not responding. Please start Ollama.")
#             logger.info("Run: ollama serve --embeddings")
#             return False
        
#         models = response.json().get('models', [])
#         model_names = [m['name'] for m in models]
#         logger.info(f"✅ Ollama running. Available models: {', '.join(model_names)}")
        
#         # Check if the embedding model is available
#         if not any(EMBEDDING_MODEL in name for name in model_names):
#             logger.warning(f"⚠️ '{EMBEDDING_MODEL}' not found!")
#             logger.info(f"Pull it with: ollama pull {EMBEDDING_MODEL}")
#             return False
        
#         # Test embeddings endpoint
#         try:
#             test_response = requests.post(
#                 "http://localhost:11434/api/embed",
#                 json={"model": EMBEDDING_MODEL, "input": "test"},
#                 timeout=5
#             )
#             if test_response.status_code == 501:
#                 logger.error("❌ Embeddings not enabled! Start Ollama with: ollama serve --embeddings")
#                 return False
#             elif test_response.status_code != 200:
#                 logger.error(f"❌ Embeddings endpoint error: {test_response.status_code}")
#                 return False
#             else:
#                 logger.info(f"✅ Embeddings endpoint working for {EMBEDDING_MODEL}")
#                 return True
#         except Exception as e:
#             logger.error(f"❌ Embeddings endpoint test failed: {e}")
#             return False
            
#     except Exception as e:
#         logger.error(f"❌ Cannot connect to Ollama: {e}")
#         logger.info("Please make sure Ollama is running: 'ollama serve --embeddings'")
#         return False


# def setup_chromadb():
#     """Initialize ChromaDB with Ollama embeddings"""
#     Path(CHROMA_PATH).mkdir(parents=True, exist_ok=True)
    
#     # Check Ollama connection
#     if not check_ollama_connection():
#         logger.error("❌ Ollama setup failed! Please fix the issues above.")
#         sys.exit(1)
    
#     # Create client with persistence
#     client = chromadb.PersistentClient(path=CHROMA_PATH)
    
#     # Use Ollama embedding function
#     embedding_fn = embedding_functions.OllamaEmbeddingFunction(
#         model_name=EMBEDDING_MODEL,
#         url="http://localhost:11434/api/embeddings"
#     )
    
#     # Create or get collection
#     try:
#         collection = client.get_collection(name=COLLECTION_NAME)
#         logger.info(f"✅ Using existing collection '{COLLECTION_NAME}'")
#     except:
#         collection = client.create_collection(
#             name=COLLECTION_NAME,
#             embedding_function=embedding_fn,
#             metadata={"hnsw:space": "cosine"}
#         )
#         logger.info(f"✅ Created new collection '{COLLECTION_NAME}'")
    
#     logger.info(f"🔗 Ollama embedding: {EMBEDDING_MODEL}")
#     return client, collection


# def main():
#     """Main embedding function"""
#     logger.info("=" * 60)
#     logger.info("🚀 DBLP Paper Vector Embedding (Ollama)")
#     logger.info("=" * 60)
    
#     # Check input file
#     if not Path(INPUT_FILE).exists():
#         logger.error(f"❌ Input file '{INPUT_FILE}' not found!")
#         logger.info("Please run parse.py first to generate the file")
#         sys.exit(1)
    
#     # Get checkpoint
#     checkpoint = get_checkpoint()
#     start_idx = checkpoint if checkpoint is not None else 0
    
#     if start_idx > 0:
#         logger.info(f"🔄 Resuming from checkpoint: record {start_idx + 1}")
#     else:
#         logger.info("🔄 Starting from beginning")
    
#     # Show configuration
#     total_records = count_records_in_file()
#     logger.info(f"📁 Input file: {INPUT_FILE} ({total_records:,} records)")
#     logger.info(f"💾 ChromaDB path: {CHROMA_PATH}")
#     logger.info(f"📚 Collection: {COLLECTION_NAME}")
#     logger.info(f"🧠 Embedding model: {EMBEDDING_MODEL} (via Ollama)")
#     if MAX_RECORDS:
#         logger.info(f"🔢 Max records: {MAX_RECORDS:,}")
    
#     # Setup ChromaDB with Ollama
#     logger.info("\n📦 Initializing ChromaDB with Ollama...")
#     client, collection = setup_chromadb()
    
#     # Check existing records to avoid duplicates
#     existing_ids = set()
#     try:
#         results = collection.get(limit=1000000)
#         if results and results['ids']:
#             existing_ids = set(results['ids'])
#         logger.info(f"Found {len(existing_ids)} existing records in ChromaDB")
#     except:
#         logger.info("No existing records found")
    
#     # Process records
#     processed = 0
#     skipped = 0
#     failed = 0
#     batch_docs = []
#     batch_metas = []
#     batch_ids = []
    
#     start_time = time.time()
#     last_log_time = start_time
    
#     logger.info("\n⚡ Starting embedding process...")
#     logger.info(f"📦 Batch size: {BATCH_SIZE} (adjust if you see timeouts)")
    
#     try:
#         for idx, record in enumerate(stream_records(start_idx), start=start_idx):
#             # Check max records limit
#             if MAX_RECORDS and processed >= MAX_RECORDS:
#                 logger.info(f"Reached MAX_RECORDS limit: {MAX_RECORDS}")
#                 break
            
#             # Generate document ID
#             doc_id = record.get("key", f"doc_{idx}")
            
#             # Skip if already exists
#             if doc_id in existing_ids:
#                 skipped += 1
#                 continue
            
#             # Prepare document and metadata
#             try:
#                 document = get_document_text(record)
#                 if not document:
#                     logger.warning(f"Empty document for {doc_id}, skipping")
#                     skipped += 1
#                     continue
#             except Exception as e:
#                 logger.error(f"Error preparing text for {doc_id}: {e}")
#                 failed += 1
#                 continue
            
#             metadata = prepare_metadata(record)
            
#             # Add to batch
#             batch_docs.append(document)
#             batch_metas.append(metadata)
#             batch_ids.append(doc_id)
            
#             # Process batch when full
#             if len(batch_docs) >= BATCH_SIZE:
#                 try:
#                     collection.add(
#                         documents=batch_docs,
#                         metadatas=batch_metas,
#                         ids=batch_ids
#                     )
#                     processed += len(batch_docs)
                    
#                     # Update existing IDs
#                     for doc_id in batch_ids:
#                         existing_ids.add(doc_id)
                    
#                     # Clear batch
#                     batch_docs = []
#                     batch_metas = []
#                     batch_ids = []
                    
#                     # Save checkpoint
#                     save_checkpoint(idx + 1)
                    
#                     # Log progress
#                     current_time = time.time()
#                     if current_time - last_log_time >= 5:
#                         elapsed = current_time - start_time
#                         rate = processed / elapsed if elapsed > 0 else 0
#                         progress = ((idx + 1) / total_records) * 100
#                         logger.info(f"📊 Progress: {progress:.1f}% | "
#                                    f"Added: {processed:,} | "
#                                    f"Skipped: {skipped:,} | "
#                                    f"Rate: {rate:.0f} rec/sec")
#                         last_log_time = current_time
                    
#                 except Exception as e:
#                     logger.error(f"❌ Failed to add batch: {e}")
#                     failed += len(batch_docs)
#                     batch_docs = []
#                     batch_metas = []
#                     batch_ids = []
        
#         # Process final batch
#         if batch_docs:
#             logger.info(f"Processing final batch of {len(batch_docs)} records...")
#             try:
#                 collection.add(
#                     documents=batch_docs,
#                     metadatas=batch_metas,
#                     ids=batch_ids
#                 )
#                 processed += len(batch_docs)
#                 save_checkpoint(total_records)
#             except Exception as e:
#                 logger.error(f"❌ Failed to add final batch: {e}")
#                 failed += len(batch_docs)
    
#     except KeyboardInterrupt:
#         logger.warning("\n⚠️ Process interrupted by user!")
#         save_checkpoint(start_idx + processed)
#         logger.info(f"Saved checkpoint at {start_idx + processed}")
    
#     except Exception as e:
#         logger.error(f"Fatal error: {e}")
#         import traceback
#         traceback.print_exc()
#         save_checkpoint(start_idx + processed)
    
#     finally:
#         # Final statistics
#         elapsed = time.time() - start_time
#         if elapsed > 0:
#             rate = processed / elapsed
#         else:
#             rate = 0
            
#         logger.info("=" * 60)
#         logger.info(f"✅ COMPLETED!")
#         logger.info(f"📊 Records added: {processed:,}")
#         logger.info(f"⏭️ Records skipped (duplicates): {skipped:,}")
#         logger.info(f"❌ Records failed: {failed:,}")
#         logger.info(f"⏱️ Total time: {format_time(elapsed)}")
#         logger.info(f"📊 Average rate: {rate:.0f} records/second")
        
#         # Collection stats
#         collection_count = collection.count()
#         logger.info(f"📁 Total records in ChromaDB: {collection_count:,}")
    
#     logger.info("\n📝 Next Steps:")
#     logger.info("1. Run: python search.py 'your query' (to search papers)")


# def format_time(seconds: float) -> str:
#     """Format time in human readable format"""
#     if seconds < 60:
#         return f"{seconds:.1f} seconds"
#     minutes = int(seconds // 60)
#     seconds = seconds % 60
#     if minutes < 60:
#         return f"{minutes}m {seconds:.0f}s"
#     hours = minutes // 60
#     minutes = minutes % 60
#     return f"{hours}h {minutes}m {seconds:.0f}s"


# if __name__ == "__main__":
#     main()      