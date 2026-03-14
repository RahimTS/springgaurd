"""
Supervisor agent â€” the routing brain. Structured output: structured output + timing.

The supervisor doesn't review code itself. It analyzes the code structure
and decides WHICH specialist agents are relevant, writing `agents_to_run`
into state. The conditional edge in graph.py reads that list and fans out
to exactly those specialists IN PARALLEL.

WHY a supervisor instead of always running all agents:
  - Cost: running 5 LLM calls on a 10-line utility class wastes money
  - Relevance: a pure utility class has no JPA or REST â€” those agents would
    just return empty findings
  - Speed: fewer agents = faster total review time
  - Signal/noise: users see focused findings, not a wall of "no issues"

The supervisor uses a fast/cheap model (Gemini Flash) since its job is
classification, not deep analysis.
"""

import logging
import time

from langchain_core.messages import HumanMessage, SystemMessage

from app.agents.schemas import SupervisorDecision
from app.agents.state import ReviewState
from app.config import settings
from app.llm.json_utils import parse_json_object
from app.llm.models import AGENT_SYSTEM_PROMPTS
from app.llm.openrouter import get_llm, get_structured_llm

logger = logging.getLogger(__name__)

AGENT_NAME = "supervisor"
VALID_AGENTS = ["jpa_transaction", "concurrency", "api_design", "security", "test_quality"]


def _validate_agents(agents: list) -> list[str]:
    """Filter to valid agent names. Falls back to all if nothing valid remains."""
    valid = [a for a in agents if a in VALID_AGENTS]
    if not valid:
        logger.warning("[supervisor] No valid agents in response, falling back to all")
        return VALID_AGENTS
    return valid


def _extract_token_usage(response) -> dict:
    """Best-effort token usage extraction from fallback AIMessage metadata."""
    try:
        if hasattr(response, "usage_metadata") and response.usage_metadata:
            return dict(response.usage_metadata)
        if hasattr(response, "response_metadata"):
            return response.response_metadata.get("usage", {}) or response.response_metadata.get(
                "token_usage", {}
            )
    except Exception:
        pass
    return {}


def supervisor_node(state: ReviewState) -> dict:
    """
    LangGraph NODE â€” routing brain with structured output + timing.

    Tries SupervisorDecision structured output first (returns agents list
    directly as a Pydantic object). Falls back to raw text + parse_json_object.
    Either way, writes `agents_to_run` and appends a timing entry.
    """
    logger.info("[supervisor] Analyzing code to determine relevant agents")
    start = time.time()
    model_override = state.get("requested_model")

    messages = [
        SystemMessage(content=AGENT_SYSTEM_PROMPTS[AGENT_NAME]),
        HumanMessage(content=state["code"]),
    ]

    agents_to_run = VALID_AGENTS  # safe default
    used_structured = False
    structured_error = ""

    # â”€â”€ Structured output path â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    structured_llm = get_structured_llm(
        AGENT_NAME, SupervisorDecision, model_override=model_override
    )
    if structured_llm is not None:
        try:
            result: SupervisorDecision = structured_llm.invoke(messages)
            agents_to_run = _validate_agents(result.agents)
            used_structured = True
            logger.info("[supervisor] Structured routing â†’ %s (reason: %s)", agents_to_run, result.reasoning)
        except Exception as exc:
            structured_error = str(exc)
            logger.warning("[supervisor] Structured invoke failed: %s â€” using fallback", exc)

    # â”€â”€ Fallback path â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    if not used_structured:
        try:
            llm = get_llm(AGENT_NAME, model_override=model_override)
            response = llm.invoke(messages)
            parsed = parse_json_object(str(response.content))
            agents_to_run = _validate_agents(parsed.get("agents", []))
            token_usage = _extract_token_usage(response)
            logger.info("[supervisor] Fallback routing â†’ %s", agents_to_run)
        except Exception as exc:
            logger.error("[supervisor] Both paths failed: %s â€” running all agents", exc)
            agents_to_run = VALID_AGENTS
            token_usage = {}
    else:
        token_usage = {}

    timing = {
        "agent_name": AGENT_NAME,
        "model_used": model_override
        or settings.model_assignments.get(AGENT_NAME, settings.default_model),
        "duration_seconds": round(time.time() - start, 2),
        "token_usage": token_usage,
        "used_structured_output": used_structured,
        "structured_attempted": structured_llm is not None,
        "structured_error": structured_error,
    }

    return {
        "agents_to_run": agents_to_run,
        "agents_completed": [AGENT_NAME],
        "agent_timings": [timing],
    }

