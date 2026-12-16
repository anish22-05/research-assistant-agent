
"""
MCP server for Knowledge Graph (Neo4j).

RESPONSIBILITY:
- Expose the Knowledge Graph as MCP tools
- Provide four INTENT-BASED tools:
    1. explore_paper(paper_id)           — full paper context
    2. explore_author(author_name)       — full author context
    3. discover_research(discovery_type) — top authors/venues/trends
    4. summarize_paper(paper_id)         — KG-enriched LLM summary

- Different data source from RAG (Neo4j vs ChromaDB)
- Different lifecycle (can restart independently)
- Cleaner error isolation

TRANSPORT: stdio
USAGE: The host's client manager spawns this as a subprocess.
"""

import asyncio
import sys
from pathlib import Path

# ============================================================
# CRITICAL: sys.path must come BEFORE any local imports
# ============================================================
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# ============================================================
# Standard + MCP imports
# ============================================================
from mcp.server import MCPServer
# from mcp.server.stdio import stdio_server
from mcp.types import TextContent

# ============================================================
# Local imports (AFTER sys.path is fixed)
# ============================================================
from shared.config import (NEO4J_URI, NEO4J_USER, NEO4J_PASSWORD,
                           ENABLE_ABSTRACT_ENRICHMENT, ENRICH_MAILTO,
                           SEMANTIC_SCHOLAR_API_KEY, OPENALEX_API_KEY,
                           ENRICH_TIMEOUT_SECONDS)
from shared.logging_setup import setup_logger
from shared.llm_backend import generate_summary
from kg_pipeline.graph_queries import GraphQueries
from kg_pipeline.enrichment import AbstractFetcher, AbstractEnricher

# ============================================================
# Logger
# ============================================================
logger = setup_logger("kg_server")

# ============================================================
# Initialize Neo4j connection ONCE at module load
# ============================================================
logger.info(f"🔧 Connecting to Neo4j at {NEO4J_URI}")
try:
    graph = GraphQueries()
    logger.info(" Knowledge Graph connected")
except Exception as e:
    logger.error(f" Failed to connect to Neo4j: {e}")
    raise

# ============================================================
# Abstract enrichment: fill missing abstracts from free APIs and
# store them in Neo4j, so each paper is looked up at most once.
# ============================================================
setup_logger("kg_pipeline.enrichment")   # make enrichment logs visible
enricher = AbstractEnricher(
    graph,
    AbstractFetcher(mailto=ENRICH_MAILTO,
                    s2_api_key=SEMANTIC_SCHOLAR_API_KEY,
                    openalex_api_key=OPENALEX_API_KEY),
    timeout=ENRICH_TIMEOUT_SECONDS,
) if ENABLE_ABSTRACT_ENRICHMENT else None
logger.info(
    f" Abstract enrichment: {'on' if enricher else 'off'}"
    f"{' (Semantic Scholar key set)' if SEMANTIC_SCHOLAR_API_KEY else ''}"
)


async def _enrich(paper: dict, paper_id: str) -> dict:
    """If the paper has no abstract, fetch one (free APIs) and put it into
    `paper` in place. Returns the enrichment state (source, tldr, ...).
    Never raises: on any problem the tool simply works as before."""
    if enricher is None or (paper.get('abstract') or '').strip():
        return {}
    state = await enricher.ensure_abstract(paper_id)
    if state.get('abstract'):
        paper['abstract'] = state['abstract']
    if state.get('doi') and not paper.get('doi'):
        paper['doi'] = state['doi']
    return state


# ============================================================
# Create MCP server
# ============================================================
mcp = MCPServer("kg-server")


# ============================================================
# TOOL 1: explore_paper
# ============================================================
@mcp.tool()
async def explore_paper(paper_id: str) -> list:
    """
    Explore a research paper in depth.

    Returns comprehensive context about a paper: details, authors, citation
    network, venue, and collaborators.

    Use this for COMPLETE information about a specific paper.
    Do NOT use for topic search — use search_papers.
    Do NOT use for author queries — use explore_author.

    Args:
        paper_id: The paper ID (e.g., 'conf/neurips/2017/123') from search_papers.

    Returns:
        Formatted text with paper details, authors, citations, venue, and collaborators.
    """
    logger.info(f" explore_paper called: {paper_id}")
    try:
        context = graph.get_full_paper_context(paper_id)

        if not context.get('paper'):
            return [TextContent(
                type="text",
                text=(
                    f" Paper not found: `{paper_id}`\n\n"
                    f"Tip: Use `search_papers` to find valid paper IDs first."
                )
            )]

        paper = context['paper']
        await _enrich(paper, paper_id)   # fill a missing abstract (cached in Neo4j)
        output = []

        # ---- Paper details ----
        output.append(f" **{paper.get('title', 'Untitled')}**")
        output.append("=" * 60)
        output.append(f" Year: {paper.get('year', 'N/A')}")
        output.append(f" Type: {paper.get('type', 'N/A')}")
        output.append(f" Authors: {', '.join(paper.get('authors', []))}")
        if paper.get('venue'):
            output.append(f" Venue: {paper['venue']}")
        if paper.get('doi'):
            output.append(f" DOI: {paper['doi']}")
        if paper.get('abstract'):
            abstract = paper['abstract'][:400]
            output.append(f"\n Abstract:\n{abstract}...")

        # ---- Author profiles ----
        if context.get('authors'):
            output.append(f"\n **Author Profiles:**")
            for a in context['authors'][:3]:
                output.append(
                    f"  • {a.get('author')}: "
                    f"{a.get('paper_count', 0)} papers, "
                    f"{a.get('citations_received', 0)} citations"
                )

        # ---- Citation network ----
        if context.get('citations'):
            c = context['citations']
            output.append(f"\n **Citation Network:**")
            output.append(f"  • Cited by {c.get('cited_by_count', 0)} papers")
            output.append(f"  • Cites {c.get('cites_count', 0)} papers")

            if c.get('cited_by'):
                output.append(f"\n  **Top papers citing this work:**")
                for p in c['cited_by'][:5]:
                    output.append(
                        f"    - {p.get('title', 'Untitled')} "
                        f"({p.get('year', 'N/A')})"
                    )
            if c.get('cites'):
                output.append(f"\n  **Key papers this work cites:**")
                for p in c['cites'][:5]:
                    output.append(
                        f"    - {p.get('title', 'Untitled')} "
                        f"({p.get('year', 'N/A')})"
                    )

        # ---- Venue context ----
        if context.get('venue'):
            v = context['venue']
            output.append(f"\n **Venue Context:**")
            output.append(
                f"  • {v.get('venue')}: "
                f"{v.get('total_papers', 0):,} total papers"
            )

        # ---- Co-authors ----
        if context.get('coauthors'):
            output.append(f"\n **Frequent Collaborators:**")
            for co in context['coauthors'][:5]:
                output.append(
                    f"  • {co.get('collaborator')} "
                    f"({co.get('shared_papers', 0)} shared papers)"
                )

        # ---- Related authors ----
        if context.get('related_authors'):
            output.append(f"\n **Related Authors (same venue):**")
            for a in context['related_authors'][:5]:
                output.append(f"  • {a.get('author')}")

        return [TextContent(type="text", text="\n".join(output))]

    except Exception as e:
        logger.error(f" explore_paper failed: {e}")
        return [TextContent(type="text", text=f" Error exploring paper: {str(e)}")]


# ============================================================
# TOOL 2: explore_author
# ============================================================
@mcp.tool()
def explore_author(
    author_name: str,
    papers_limit: int = 10,
    collab_limit: int = 10
) -> list:
    """
    Explore an author's research profile.

    Returns publication count, total citations, active years, top venues,
    recent papers, and frequent collaborators.

    Use this for "who is X?" or "what has X published?" questions.
    Do NOT use this for finding a specific paper by an author.

    Args:
        author_name: The author's full name (must match the database exactly).
        papers_limit: Max recent papers to show (default: 10).
        collab_limit: Max collaborators to show (default: 10).

    Returns:
        Formatted text with author profile, recent papers, and collaborators.
    """
    logger.info(f" explore_author called: {author_name}")
    try:
        profile = graph.get_author_profile(author_name)
        papers = graph.get_author_papers(author_name, limit=papers_limit)
        coauthors = graph.get_coauthors(author_name, limit=collab_limit)

        if not profile and not papers:
            return [TextContent(
                type="text",
                text=(
                    f" Author not found: `{author_name}`\n\n"
                    f"Tip: Author names must match exactly. Try "
                    f"`discover_research('authors')` to see valid names."
                )
            )]

        output = []
        output.append(f" **{author_name}**")
        output.append("=" * 60)

        # ---- Profile stats ----
        if profile:
            output.append(f" Total papers: {profile.get('paper_count', 0):,}")
            output.append(
                f" Citations received: "
                f"{profile.get('citations_received', 0):,}"
            )
            output.append(
                f" Active years: "
                f"{profile.get('first_year') or '?'} - "
                f"{profile.get('latest_year') or '?'}"
            )
            if profile.get('top_venues'):
                output.append(
                    f"️ Top venues: {', '.join(profile['top_venues'][:5])}"
                )

        # ---- Recent papers ----
        if papers:
            output.append(f"\n **Recent Papers ({len(papers)}):**")
            for i, p in enumerate(papers, 1):
                output.append(
                    f"  {i}. {p.get('title', 'Untitled')} "
                    f"({p.get('year', 'N/A')})"
                )
                output.append(f"  ID: `{p.get('id')}`")

        # ---- Collaborators ----
        if coauthors:
            output.append(f"\n **Frequent Collaborators ({len(coauthors)}):**")
            for co in coauthors:
                output.append(
                    f"  • {co.get('collaborator')} "
                    f"({co.get('shared_papers', 0)} shared papers)"
                )

        return [TextContent(type="text", text="\n".join(output))]

    except Exception as e:
        logger.error(f" explore_author failed: {e}")
        return [TextContent(type="text", text=f" Error exploring author: {str(e)}")]


# ============================================================
# TOOL 3: discover_research
# ============================================================
@mcp.tool()
def discover_research(discovery_type: str, limit: int = 10) -> list:
    """
    Discover high-level patterns in the research landscape.

    Modes:
    - 'authors': Most prolific authors by publication count
    - 'venues': Top conferences/journals by paper count
    - 'trends': Publication counts over the last N years

    Use for "who are the top researchers?", "what are the top venues?",
    or "how has research grown?".

    Args:
        discovery_type: One of 'authors', 'venues', or 'trends'.
        limit: Number of results (default: 10). For 'trends', this is
               the number of years to look back.

    Returns:
        Formatted text with the requested discovery results.
    """
    logger.info(f" discover_research called: type={discovery_type}, limit={limit}")
    try:
        output = []

        if discovery_type == "authors":
            data = graph.get_top_authors(limit=limit)
            if not data:
                return [TextContent(type="text", text="No authors found.")]
            output.append(f" **Top {len(data)} Authors by Publication Count**")
            output.append("=" * 50)
            for i, a in enumerate(data, 1):
                output.append(
                    f"{i}. **{a.get('author')}** — "
                    f"{a.get('paper_count', 0):,} papers"
                )

        elif discovery_type == "venues":
            data = graph.get_top_venues(limit=limit)
            if not data:
                return [TextContent(type="text", text="No venues found.")]
            output.append(f" **Top {len(data)} Venues by Paper Count**")
            output.append("=" * 50)
            for i, v in enumerate(data, 1):
                output.append(
                    f"{i}. **{v.get('venue')}** — "
                    f"{v.get('paper_count', 0):,} papers"
                )

        elif discovery_type == "trends":
            data = graph.get_research_trends(years=limit)
            if not data:
                return [TextContent(type="text", text="No trend data found.")]
            output.append(f" **Research Trends (last {limit} years)**")
            output.append("=" * 50)
            for t in data:
                output.append(
                    f"{t.get('year')}: {t.get('paper_count', 0):,} papers"
                )

        else:
            return [TextContent(
                type="text",
                text=(
                    f" Unknown discovery_type: `{discovery_type}`\n\n"
                    f"Valid options: 'authors', 'venues', 'trends'"
                )
            )]

        return [TextContent(type="text", text="\n".join(output))]

    except Exception as e:
        logger.error(f" discover_research failed: {e}")
        return [TextContent(type="text", text=f" Error: {str(e)}")]


# ============================================================
# TOOL 4: summarize_paper
# ============================================================
@mcp.tool()
async def summarize_paper(paper_id: str, detail_level: str = "medium") -> list:
    """
    Summarize a research paper with knowledge-graph context.
    Three-tier confirmation process:
        1. Abstract present -> LLM Summarizes from abstract + KG
        2. No abstract, neighbours exist -> LLM infers from same-author same-venue papers 
        3. No abstract, no neighbors   -> honest title-only assessment, explicitly labelled as inference.
    Use for quick previous before commiting to reading.
    Do not use to search for papers - use search_paper.
    Do not use for full citation breakdown -use explore_paper.
    Args:
        paper_id: The paper ID from search_papers or explore_paper
        detail_level: 'short'(2-3 sentences), 'medium' (1 paragraph),
                        or 'detailed' (structured breakdown), Default: 'medium'.
    Returns:
        A formatted summary whose footer states which tier produced it.
    """
    logger.info(f"summarize_paper called: {paper_id} (detail={detail_level})")
    try:
        context= graph.get_full_paper_context(paper_id)
        if not context.get('paper'):
            return [TextContent(
                type="text",
                text = (
                    f" Paper not found: `{paper_id}`\n\n"
                    f"Tip: Use `search_papers` to find valid paper IDs."
                )
            )]
        paper = context['paper']
        enriched = await _enrich(paper, paper_id)   # may turn Tier 3 into Tier 1
        title = paper.get('title','Untitled')
        authors = paper.get('authors',[]) or [
            a.get('author') for a in (context.get('authors') or [])
        ]
        # ----Check what data we actually have
        abstract = (paper.get('abstract') or '').strip()
        has_abstract = bool(abstract)
        #----Build the KG context string---
        kg_context_parts = []
        if context.get('citations'):
            c = context['citations']
            kg_context_parts.append(
                f"Cited by {c.get('cited_by_count',0)} papers, "
                f"cites {c.get('cites_count',0)} papers."
            )
        if context.get('authors'):
            author_lines = []
            for a in context['authors'][:3]:
                author_lines.append(
                    f"{a.get('author')} "
                    f"({a.get('paper_count',0)} papers, "
                    f"{a.get('citations_received',0)} citations)"
                )
            kg_context_parts.append("Authors: " + "; ".join(author_lines))
        if context.get('venue'):
            v = context['venue']
            kg_context_parts.append(
                f"Published in {v.get('venue')} "
                f"({v.get('total_papers',0):,} total papers)."
            )
        kg_context = "\n".join(kg_context_parts)
        #----Detail-length phrasing
        if detail_level == "short":
            length_instruction=(
                "Write 2-3 sentences. Focus on the single most important "
                "contribution. No bullet points."
            )
        elif detail_level == "detailed":
            length_instruction = (
                "Write a structured breakdown:\n"
                "- **What it's about** (1-2 sentences)\n"
                "- **Main contribution** (1-2 sentences)\n"
                "- **Method** (1-2 sentences)\n"
                "- **Significance** (1-2 sentences, using KG context)\n"
                "- **Who should read it** (1 sentence)"
            )
        else:
            length_instruction =(
                "Write a single paragraph (4-6 sentences) covering: what "
                "the paper is about, its main contribution, and why it "
                "matters. Use the KG context to comment on significance."
            )
        # Tier 1 - Abstract present-----
        if has_abstract:
            prompt = f"""You are a research assistant helping a user decide
whether to read a paper.
PAPER METADATA:
Title: {title}
Year: {paper.get('year','N/A')}
Abstract: {abstract[:1500]}
{"One-line TLDR: " + enriched['tldr'] if enriched.get('tldr') else ""}
KNOWLEDGE GRAPH CONTEXT:
{kg_context if kg_context else 'No additional context available.'}
INSTRUCTIONS:
{length_instruction}
Do not invent facts. Base everything on the abstract and metadata above.
Do not mention "KG" or "Knowledge graph" -- Use the context naturally.
"""
            provenance = (
                f"Based on abstract (via {enriched['source']}) + metadata"
                if enriched.get('source') else "Based on abstract + metadata"
            )
            tier = 1
        # NO abstract -> try neighbours before falling back to title-only
        else:
            neighbours = graph.get_neighbour_context(paper_id, limit=5)
            #----Tier 2: neighbours available
            if neighbours:
                neighbours_lines = []
                for n in neighbours:
                    shared = n.get("shared_authors") or []
                    tag = (
                        f"shared author(s): {', '.join(shared)}"
                        if shared else "same venue"
                    )
                    neighbours_lines.append(
                        f"- {n.get('title','Untitled')} "
                        f"({n.get('year','N/A')}; {tag}): "
                        f"{(n.get('abstract') or '')[:220]}..."
                    )
                neighbours_text = "\n".join(neighbours_lines)
                prompt = f"""You are a research assistant. The abstract of the
target paper is MISSING, but we have nearby papers by the same author(s)
or venue.
TARGET PAPER:
Title: {title}
Year: {paper.get('year','N/A')}
Authors: {', '.join(authors) if authors else 'Unknown'}

KNOWLEDGE GRAPH CONTEXT:
{kg_context if kg_context else 'No additional context available.'}
NEARBY PAPERS (for inferring the research area - do NOT copy their results):
{neighbours_text}
INSTRUCTIONS:
{length_instruction}
Ground every claim in the nearby papers or the KG metadata. Where you are inferring rather than stating, use words "likely", 
"appears to", "consistent with". Do NOT invent a methodology, dataset, or result that is not visible in the nearby papers.
"""
                provenance = (
                    f"Abstract missing - inferred from {len(neighbours)} "
                    f"nearby papers (same authors / venue)"
                )
                tier = 2
            #----Tier3: no neighbours- honest title-only fallback
            else:
                venue_hint = (
                    context['venue'].get('venue')
                    if context.get('venue') else None
                )
                field_hint = ""
                if context.get('authors'):
                    top = context['authors'][0].get('top_venues') or []
                    if top:
                        field_hint = (
                            f"First author's frequent venues: "
                            f"{', '.join(top[:3])}. "
                        )
                if venue_hint:
                    field_hint += f"Venue: {venue_hint}."
                # Exact citation sentence computed here so the small LLM
                # never has to pick the number (it confused cites / cited-by).
                cited_by = (context.get('citations') or {}).get('cited_by_count', 0) or 0
                if cited_by == 0:
                    citation_sentence = ("The knowledge graph records no citations "
                                         "to this paper yet, so its impact cannot be judged.")
                elif cited_by == 1:
                    citation_sentence = "The paper has been cited by 1 other paper in the knowledge graph."
                else:
                    citation_sentence = (f"The paper has been cited by {cited_by} other "
                                         f"papers in the knowledge graph.")
                prompt = f"""You are a research assistant. This paper's
abstract is MISSING and no nearby papers were found.
WHAT WE KNOW:
Title: {title}
Year: {paper.get('year','N/A')}
Authors: {', '.join(authors) if authors else 'Unknown'}
{field_hint}
KNOWLEDGE GRAPH CONTEXT:
{kg_context if kg_context else 'No additional context available.'} 
INSTRUCTIONS:
Give a 2-3 sentence assessment of what this paper LIKELY covers based ONLY
on the title, authors, venue and citation count above. Be explicit that you are 
inferring from the title alone. DO NOT invent a methodology,
results, or conclusions.
Required format (copy the citation sentence exactly as written):
"Based on the title, this paper likely explores [topic]. [If field hints
are present: The venue/authorship suggests [field].] {citation_sentence}
However, the abstract is not available, so the specific contributions cannot be confirmed.".          
"""
                provenance = (
                    "Abstract missing -- inferred from title + metadata only "
                    "(no neighbour papers found)"
                )
                tier = 3
        # Call the LLM backend -------
        logger.info(f"Calling LLM backend for summary (tier {tier})...")
        summary = await generate_summary(prompt)
        # Format output
        output = []
        output.append(f" **Summary: {title}**")
        output.append("=" * 60)
        output.append(summary)
        output.append("")
        output.append("-" * 60)
        output.append(provenance)
        if authors:
            output.append(f"Authors: {', '.join(authors[:3])}")
        if context.get('citations'):
            c = context['citations']
            output.append(
                f"Cited by {c.get('cited_by_count',0)} papers "
                f"| cites {c.get('cites_count',0)}"
            )
        output.append(f"Paper ID: `{paper_id}`")
        output.append(
            f"\n Next: `explore_paper('{paper_id}')` for full context, "
            f"or `schedule_reading('{paper_id}',...)` to plan reading."
        )
        return [TextContent(type="text", text="\n".join(output))]
    except Exception as e:
        logger.error(f"summarize_paper failed: {e}")
        return [TextContent(
            type= "text",
            text=f"Error summarizing paper: {str(e)}"
        )]
# ============================================================
# Server entry point
# ============================================================
def main():
    """Start the KG MCP server on stdio transport."""
    logger.info("=" * 60)
    logger.info(" KG Server starting (stdio transport)")
    logger.info("=" * 60)

    mcp.run()

if __name__ == "__main__":
    main()