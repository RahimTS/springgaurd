"""
LangGraph StateGraph for multi-agent review with cross-talk.

GRAPH TOPOLOGY:

    START
      â”‚
      â–¼
  supervisor â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ routes to relevant specialists
      â”‚
      â–¼ (conditional fan-out)
 â”Œâ”€â”€â”€â”€â”¼â”€â”€â”€â”€â”¬â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”¬â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”
 â–¼    â–¼    â–¼          â–¼           â–¼
jpa  conc  api     security   test    â† specialists: parallel initial review
 â”‚    â”‚    â”‚          â”‚           â”‚
 â””â”€â”€â”€â”€â”¼â”€â”€â”€â”€â”´â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”´â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”˜
      â–¼
  cross_talk_router â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ checks if cross-talk is warranted
      â”‚
      â–¼ (conditional fan-out â€” skips to synthesizer if no findings)
 â”Œâ”€â”€â”€â”€â”¤
 â–¼    â–¼
test_xt  conc_xt                      â† cross-talk: parallel enrichment
 â”‚    â”‚
 â””â”€â”€â”€â”€â”˜
      â–¼
  synthesizer â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ merges findings + crosstalk_findings
      â”‚
      â–¼
     END

CORE COMPONENTS:
  - cross_talk_router: synchronization node between Specialist pass and Cross-talk pass
  - test_quality_crosstalk: adds missing tests based on all Specialist pass findings
  - concurrency_crosstalk: adds concurrency issues based on JPA findings

KEY LANGGRAPH CONCEPT â€” Synchronization nodes:
  cross_talk_router is a no-op node (returns {} with no state changes).
  Its purpose is purely structural: it gives LangGraph a single fan-in point
  after all parallel specialists, before the conditional Cross-talk pass fan-out.
  Without it, you'd need edges from EVERY specialist to EVERY cross-talk node.

KEY LANGGRAPH CONCEPT â€” Conditional skip:
  If Specialist pass found no findings, cross_talk_router routes directly to
  synthesizer, skipping Cross-talk pass entirely. No LLM calls wasted on empty input.
"""

import logging

from langgraph.graph import END, START, StateGraph

from app.agents.api_design import api_design_node
from app.agents.concurrency import concurrency_crosstalk_node, concurrency_node
from app.agents.jpa_transaction import jpa_transaction_node
from app.agents.security import security_node
from app.agents.state import ReviewState
from app.agents.supervisor import supervisor_node
from app.agents.synthesizer import synthesizer_node
from app.agents.test_quality import test_quality_crosstalk_node, test_quality_node

logger = logging.getLogger(__name__)

SPECIALIST_NODES = [
    "jpa_transaction",
    "concurrency",
    "api_design",
    "security",
    "test_quality",
]

CROSSTALK_NODES = [
    "test_quality_crosstalk",
    "concurrency_crosstalk",
]


def _route_to_specialists(state: ReviewState) -> list[str]:
    """Specialist pass fan-out: supervisor's selection â†’ parallel specialist nodes."""
    agents = state.get("agents_to_run", SPECIALIST_NODES)
    logger.info("[graph] Specialist pass routing to: %s", agents)
    return agents


def cross_talk_router_node(state: ReviewState) -> dict:
    """
    Synchronization node between Specialist pass and Cross-talk pass.

    KEY LANGGRAPH CONCEPT â€” No-op synchronization:
      This node returns {} (no state changes). Its job is purely structural:
      it's the single fan-in point after all parallel Specialist pass specialists.
      LangGraph won't proceed until ALL Specialist pass nodes that have edges pointing
      here have completed. Then the conditional edge decides Cross-talk pass routing.

    This is a common LangGraph pattern: use a no-op node when you need to
    synchronize parallel branches before making a routing decision.
    """
    findings_count = len(state.get("findings", []))
    logger.info("[cross_talk_router] Specialist pass complete. %d findings accumulated.", findings_count)
    return {}


def _route_to_crosstalk(state: ReviewState) -> list[str]:
    """
    Cross-talk pass conditional routing: decides which cross-talk agents to run.

    Skips cross-talk entirely if Specialist pass found nothing â€” no point querying
    other agents' findings if there are none.

    Runs concurrency cross-talk only if JPA agent found issues (since the
    concurrency cross-talk specifically queries JPA findings).
    """
    findings = state.get("findings", [])

    if not findings:
        logger.info("[cross_talk_router] No Specialist pass findings â†’ skipping to synthesizer")
        return ["synthesizer"]

    agents = []

    # Test quality always cross-talks when there are findings â€”
    # it can suggest tests for ANY other agent's finding
    agents.append("test_quality_crosstalk")

    # Concurrency cross-talk only runs if JPA found something â€”
    # its context_fn specifically queries jpa_transaction findings
    jpa_findings = [f for f in findings if f.get("agent") == "jpa_transaction"]
    if jpa_findings:
        agents.append("concurrency_crosstalk")
        logger.info("[cross_talk_router] JPA findings detected â†’ enabling concurrency cross-talk")

    logger.info("[cross_talk_router] Cross-talk pass routing to: %s", agents)
    return agents


def build_review_graph():
    """
    Build and compile the review graph with specialist and cross-talk passes.

    Returns a thread-safe CompiledGraph. Each .invoke() gets its own
    isolated state copy â€” safe for concurrent FastAPI requests.
    """
    graph = StateGraph(ReviewState)

    # â”€â”€ Specialist pass nodes â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    graph.add_node("supervisor", supervisor_node)
    graph.add_node("jpa_transaction", jpa_transaction_node)
    graph.add_node("concurrency", concurrency_node)
    graph.add_node("api_design", api_design_node)
    graph.add_node("security", security_node)
    graph.add_node("test_quality", test_quality_node)

    # â”€â”€ Synchronization + Cross-talk pass nodes â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    graph.add_node("cross_talk_router", cross_talk_router_node)
    graph.add_node("test_quality_crosstalk", test_quality_crosstalk_node)
    graph.add_node("concurrency_crosstalk", concurrency_crosstalk_node)

    # â”€â”€ Final node â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    graph.add_node("synthesizer", synthesizer_node)

    # â”€â”€ Specialist pass edges â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    graph.add_edge(START, "supervisor")
    graph.add_conditional_edges(
        "supervisor",
        _route_to_specialists,
        {node: node for node in SPECIALIST_NODES},
    )
    # All Specialist pass specialists fan-in to the cross-talk router
    for node in SPECIALIST_NODES:
        graph.add_edge(node, "cross_talk_router")

    # â”€â”€ Cross-talk pass edges â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    # cross_talk_router conditionally fans out to cross-talk agents or skips to synthesizer
    graph.add_conditional_edges(
        "cross_talk_router",
        _route_to_crosstalk,
        {
            "test_quality_crosstalk": "test_quality_crosstalk",
            "concurrency_crosstalk": "concurrency_crosstalk",
            "synthesizer": "synthesizer",   # skip path when no Specialist pass findings
        },
    )
    # Cross-talk pass cross-talk agents fan-in to synthesizer
    for node in CROSSTALK_NODES:
        graph.add_edge(node, "synthesizer")

    # â”€â”€ Exit â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    graph.add_edge("synthesizer", END)

    compiled = graph.compile()
    logger.info(
        "Cross-talk graph compiled. specialists=[%s] -> cross_talk_router -> crosstalk=[%s] -> synthesizer",
        ", ".join(SPECIALIST_NODES),
        ", ".join(CROSSTALK_NODES),
    )
    return compiled


# Compile once at import time â€” reused across all requests
review_graph = build_review_graph()


