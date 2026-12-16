"""
Extract all fields from DBLP XML for knowledge Graph
"""
import gzip
import re
from pathlib import Path
from typing import Dict, List, Optional, Any, Tuple
from lxml import etree
from datetime import datetime
import logging

logger = logging.getLogger(__name__)
# All DBLP record types
RECORD_TYPES = {
    "article", "inproceedings","proceedings","book",
    "incollection","phdthesis",'mastersthesis',"www"
}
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


class DBLPXMLParser:
    """
    Extract all files from DBLP XML for knowledge Graph.
    This is optimized for speed and handles large files efficiently.
    """
    def __init__(self):
        self.record_count = 0
        self.stats = {
            'total': 0,
            'with_authors':0,
            'with_abstract': 0,
            'with_keywords':0,
            'with_citations':0,
            'with_venue': 0,
            'record_types':{}
        }
    def parse_file(self, xml_path:str,batch_size:int=5000,limit: int=None):
        """
        Parse the DBLP XML file and extract ALL records.
        Args: 
            xml_path: Path to dblp.xml.gz
            limit: Max records to process (None=all)
        Return:
            List of extracted records
        """
        if not Path(xml_path).exists():
            raise FileNotFoundError(f"XML File not found: {xml_path}")
        logger.info(f"Parsing: {xml_path}")
        logger.info(f"Batch size: {batch_size:,}")
        records = []
        total = 0
        _require_dtd(xml_path)
        with gzip.open(xml_path,'rb') as f:
            context = etree.iterparse(
                f,
                events =("end",),
                tag = tuple(RECORD_TYPES),
                recover = True,
                huge_tree = True,
                load_dtd=True, no_network=True, resolve_entities=True,  # needs dblp.dtd next to the XML
            )
            for event, elem in context:
                record = self._parse_record(elem)
                if record:
                    records.append(record)
                    total += 1
                    self._update_stats(record) 
                elem.clear()
                parent = elem.getparent()
                if parent is not None:
                    parent.remove(elem)
                if len(records) >= batch_size:
                    yield records
                    records = []
                if limit and total >= limit:
                    break
        if records:
            yield records

    def _parse_record(self,elem) -> Optional[Dict]:
        """Parse a single XML element into a dictionary."""
        record = {
            #=== Identification===
            'key': elem.get('key',''),
            'type': elem.tag,
            'mdate': elem.get('mdate',''),
            #===Content====
            'title': '',
            'abstract':'',
            'keywords':[],
            #===Authors====
            'authors':[], #List of {'name':str, 'orcid':str}
            #====Publication====
            'year': '',
            'month': '',
            'volume': '',
            'number': '',
            'pages': '',
            'booktitle': '',
            'journal': '',
            'school':'',
            #===Identifiers===
            'doi': '',
            'isbn': '',
            'issn': '',
            'ee_links': [],
            'url': '',
            #==Citations==
            'crossref':'',
            'citations':{},
            'references':[],
            #===Publishing===
            'publisher': '',
            'series':'',
            'chapter':'',
            #===Additional==
            'note':'',
            'timestamp': datetime.now().isoformat()
        }
        #Extract all fields
        self._extract_text_fields(elem, record)
        self._extract_complex_fields(elem,record)
        # Clean and validate
        record = self._clean_record(record)
        #Only return records with minimum required fields
        if record.get('title') or record.get('abstract'):
            return record
        return None
    def _extract_text_fields(self,elem, record:Dict)-> None:
        """Extract simple text fields."""
        field_map = {
            'title': 'title',
            'abstract': 'abstract',
            'year': 'year',
            'month':'month',
            'volume': 'volume',
            'number': 'number',
            'pages':'pages',
            'booktitle':'booktitle',
            'journal':'journal',
            'school':'school',
            'doi':'doi',
            'isbn':'isbn',
            'issn':'issn',
            'url':'url',
            'publisher':'publisher',
            'series': 'series',
            'chapter':'chapter',
            'note': 'note',
            'crossref': 'crossref'
        }
        for xml_tag, record_key in field_map.items():
            field_elem = elem.find(xml_tag)
            if field_elem is not None and field_elem.text:
                record[record_key] = self._clean_text(field_elem.text)
    def _extract_complex_fields(self,elem, record:Dict) -> None:
        """Extract complex fields (authors, keywords, citations, etc)"""
        #Authors 
        for author_elem in elem.findall("author"):
            author_data = self._extract_author(author_elem)
            if author_data:
                record['authors'].append(author_data)
        # Editors
        for editor_elem in elem.findall("editor"):
            editor_data = self._extract_author(editor_elem)
            if editor_data and editor_data not in record['authors']:
                record['authors'].append(editor_data)
        # keywords
        keywords_elem = elem.find("keywords")
        if keywords_elem is not None and keywords_elem.text:
            raw = self._clean_text(keywords_elem.text)
            record['keywords'] = [kw.strip() for kw in re.split(r'[,;|]\s*',raw) if kw]
        # EE links
        for ee_elem in elem.findall("ee"):
            if ee_elem.text and ee_elem.text.strip():
                record['ee_links'].append(self._clean_text(ee_elem.text))
        # References
        for ref_elem in elem.findall("ref"):
            if ref_elem.text and ref_elem.text.strip():
                record['references'].append(self._clean_text(ref_elem.text))
        # Citations (from cite element)
        cite_elem = elem.find("cite")
        if cite_elem is not None and cite_elem.text:
            record['citations']['cite'] = self._clean_text(cite_elem.text)
    def _extract_author(self, author_elem) -> Optional[Dict]:
        """Extract author with full name and ORCID."""
        name_parts = []
        for part in ["first","last","middle"]:
            part_elem = author_elem.find(part)
            if part_elem is not None and part_elem.text:
                name_parts.append(part_elem.text.strip())
        if name_parts:
            full_name = " ".join(name_parts)
        else:
            full_name = self._clean_text(author_elem.text) if author_elem.text else ""
        if not full_name:
            return None
        #Extract ORCID
        orcid = ""
        orcid_elem = author_elem.find("orcid")
        if orcid_elem is not None and orcid_elem.text:
            orcid = self._clean_text(orcid_elem.text)
        return {
            'name': full_name,
            'orcid': orcid
        }
    def _clean_text(self, text:str) -> str:
        """Clean and normalize text."""
        if not text:
            return ""
        # Normalize whitespace to single spaces
        text = re.sub(r'\s+',' ', text.strip())
        # Unescape XML entities
        text = text.replace('&amp;','&').replace('&lt;','<').replace('&gt;','>')
        text = text.replace('&quot;','"').replace('&apos;',"'")
        return text
    def _clean_record(self,record:Dict)-> Dict:
        """Remove empty fields from record."""
        return {k: v for k,v in record.items() if v not in ([],{},"",None)}
    def _update_stats(self,record: Dict) -> None:
        """Update parsing statistics."""
        self.stats['total'] += 1
        if record.get('authors'):
            self.stats['with_authors'] += 1
        if record.get('abstract'):
            self.stats['with_abstract'] +=1 
        if record.get('keywords'):
            self.stats['with_keywords'] += 1
        if record.get('citations'):
            self.stats['with_citations'] +=1
        if record.get('booktitle') or record.get('journal'):
            self.stats['with_venue'] += 1
        record_type = record.get('type','unknown')
        self.stats['record_types'][record_type] = self.stats['record_types'].get(record_type,0) + 1
    def get_stats(self) -> Dict:
        """Get parsing statistics"""
        return self.stats





