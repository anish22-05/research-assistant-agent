"""
This code file will prepare preprocessed josn file for further embeddings here we will pick the record points that are valuable
to my research_paper assistant so we need to give all relevent information to them."""
from typing import Dict, List, Optional
import logging
logger = logging.getLogger(__name__)
def get_document_text(record: Dict) -> str:
    """
    Create rich embeddings text using search_text as base,
    enriched with available metadata fields only when present.
    This handles missing fields gracefully and avoids adding empty/None values.
    """
    text_parts = []
    # start with search_text if available
    if record.get("search_text"):
        text_parts.append(record["search_text"])
    # Get search_text for duplicate checking 
    search_text = record.get("search_text", "").lower()
    # keywords Only if not already in search_text
    if record.get("keywords"):
        keywords = " ".join(record["keywords"]).lower()
        if keywords not in search_text:
            text_parts.append("keywords:"+" ".join(record["keywords"]))
    # Abstract only if adds value
    if record.get("abstract"):
        abstract = record["abstract"]
        if len(abstract) > 50 and abstract[:50].lower() not in search_text:
            if len(abstract) > 300:
                abstract = abstract[:300] + "..."
            text_parts.append(abstract)
    # Booktitle conference name
    if record.get("booktitle"):
        booktitle = record["booktitle"]
        if booktitle.lower() not in search_text:
            text_parts.append(f"Conference: {booktitle}")
    # Journal
    if record.get("journal"):
        journal = record["journal"]
        if journal.lower() not in search_text:
            text_parts.append(f"Journal: {journal}")
    # Publisher
    if record.get("publisher"):
        publisher = record["publisher"]
        if publisher.lower() not in search_text:
            text_parts.append(f"Publisher: {publisher}")
    # Series
    if record.get("series"):
        series = record["series"]
        if series.lower() not in search_text:
            text_parts.append(f"Series: {series}")
    # Volume
    if record.get("volume"):
        volume = record["volume"]
        if volume.lower() not in search_text:
            text_parts.append(f"Volume: {volume}")
    # DOI
    if record.get("doi"):
        doi = record["doi"]
        if doi.lower() not in search_text:
            text_parts.append(f"DOI: {doi}")
    # Year with decade context
    if record.get("year"):
        year = record["year"]
        if year not in search_text:
            text_parts.append(f"Year: {year}")
            if len(year) == 4:
                decade = f"{year[:-1]}0s"
                text_parts.append(f"Published in the {decade}")
    # Type with variations
    if record.get("type"):
        doc_type = record["type"]
        if doc_type not in search_text:
            text_parts.append(f"Type: {doc_type}")
        # Add common variations for better matching
        type_context = {
            "article": "Journal article research paper",
            "inproceedings": "conference paper proceedings",
            "proceedings": "conference proceedings",
            "book": "book monograph",
            "incollection": "book chapter",
            "phdthesis": "phd thesis dissertation doctoral",
            "mastersthesis": "master thesis masters",
            "www": "web article online publication webpage"
        }
        if doc_type in type_context:
            text_parts.append(type_context[doc_type])
    #Isbn 
    if record.get("isbn"):
        isbn = record["isbn"]
        if isbn.lower() not in search_text:
            text_parts.append(f"ISBN: {isbn}")
    # Chapter 
    if record.get("chapter"):
        chapter = record["chapter"]
        if chapter.lower() not in search_text:
            text_parts.append(f"Chapter: {chapter}")
    # Links domain context
    if record.get("ee_links"):
        first_link = record["ee_links"][0]
        if first_link:
            domain_context = ""
            if "doi.org" in first_link:
                domain_context = "Has DOI"
            elif "arxiv.org" in first_link:
                domain_context = "arxiv paper"
            elif "ieee" in first_link.lower():
                domain_context = "IEEE publication"
            elif "springer" in first_link.lower():
                domain_context = "Springer publication"
            elif "elsevier" in first_link.lower():
                domain_context = "Elsevier publication"
            elif "acm.org" in first_link:
                domain_context = "ACM publication"
            if domain_context and domain_context.lower() not in search_text:
                text_parts.append(domain_context)
    # Citations context
    if record.get("citations"):
        citations = record["citations"]
        if citations.get("crossref"):
            crossref = citations["crossref"]
            if crossref.lower() not in search_text:
                text_parts.append(f"Cross-referenced in: {crossref}")
        if citations.get("cite"):
            cite = citations["cite"]
            if cite.lower() not in search_text:
                text_parts.append(f"Cited by: {cite}")
    full_text = " ".join(text_parts)
    full_text = " ".join(full_text.split())
    # Fallback if text is empty
    if not full_text and record.get("title"):
        full_text = record["title"]
    return full_text
def prepare_metadata(record: Dict) -> Dict:
    """
    prepare metadata for chromadb storage
    returns only fields that exists and have values
    """
    metadata = {
        "key": record.get("key", ""),
        "type": record.get("type", ""),
        "year": record.get("year",""),
        "title": record.get("title", "")[:100],
    }
    # Add optional fields only if they exist
    optional_fields = ["booktitle", "journal","doi","publisher","isbn","series","volume"]
    for field in optional_fields:
        if record.get(field):
            metadata[field] = record[field]
    # Remove empty fields
    metadata = {k: v for k, v in metadata.items() if v}
    return metadata




