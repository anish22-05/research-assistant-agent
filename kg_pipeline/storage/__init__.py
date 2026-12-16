#!/usr/bin/env python3
"""
storage - Storage layer for Knowledge Graph
Provides Neo4j client for database operations.
"""

from .neo4j_client import Neo4jClient

__all__ = ['Neo4jClient']