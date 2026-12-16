#!/usr/bin/env python3
"""
kg_pipeline - Knowledge Graph Pipeline for DBLP Data
Extracts, transforms, and loads DBLP data into Neo4j.
"""

from .extractors import DBLPXMLParser
from .processor import NodeProcessor
from .relations import RelationExtractor
from .exporters import Neo4jExporter
from .storage import Neo4jClient
from .graph_queries import GraphQueries
__all__ = [
    'DBLPXMLParser',
    'NodeProcessor',
    'RelationExtractor',
    'Neo4jExporter'
    'Neo4jClient',
    'GraphQueries'
]

__version__ = '1.0.0'
__author__ = 'Anish'