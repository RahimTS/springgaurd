"""API routes for SpringGuard AI.

Exposes review, streaming, model metadata, graph metadata, and A2A discovery endpoints.
"""

import logging
import time

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.api.sse import stream_review
from app.agents.graph import CROSSTALK_NODES, SPECIALIST_NODES, review_graph
from app.config import settings

router = APIRouter()
logger = logging.getLogger(__name__)

try:
    from app.a2a.registry import agent_registry

    _a2a_import_error = ""
except Exception as exc:  # pragma: no cover - optional dependency path
    agent_registry = None
    _a2a_import_error = str(exc)
    logger.warning("A2A features disabled at startup: %s", exc)


def _require_agent_registry():
    """Return registry or raise a service-unavailable error when A2A is unavailable."""
    if agent_registry is None:
        detail = "A2A SDK unavailable in active interpreter"
        if _a2a_import_error:
            detail = f"{detail}: {_a2a_import_error}"
        raise HTTPException(status_code=503, detail=detail)
    return agent_registry


class ReviewRequest(BaseModel):
    """Incoming review payload."""

    code: str
    model: str | None = None


class AgentTimingResponse(BaseModel):
    """Timing and observability data for one agent execution."""

    agent_name: str
    model_used: str
    duration_seconds: float
    token_usage: dict
    used_structured_output: bool
    structured_attempted: bool
    structured_error: str


class ReviewResponse(BaseModel):
    """Final multi-agent review response."""

    findings: list[dict]
    crosstalk_findings: list[dict]
    synthesized_findings: list[dict]
    summary: str
    agents_requested: list[str]
    agents_completed: list[str]
    errors: list[str]
    agent_timings: list[AgentTimingResponse]
    total_duration_seconds: float
    total_findings: int
    crosstalk_log: list[str]


@router.post("/review", response_model=ReviewResponse)
def review_code(body: ReviewRequest) -> ReviewResponse:
    """Run full review: supervisor routing -> specialists -> cross-talk -> synthesis."""
    start = time.time()

    try:
        result = review_graph.invoke(
            {
                "code": body.code,
                "language": "java",
                "requested_model": body.model,
                "agents_to_run": [],
                "findings": [],
                "agents_completed": [],
                "errors": [],
                "synthesized_findings": [],
                "summary": "",
                "agent_timings": [],
                "review_complete": False,
                "crosstalk_findings": [],
                "crosstalk_log": [],
            }
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Graph execution failed: {exc}") from exc

    total_duration = round(time.time() - start, 2)

    raw_timings = result.get("agent_timings", [])
    agent_timings = [
        AgentTimingResponse(
            agent_name=t.get("agent_name", "unknown"),
            model_used=t.get("model_used", "unknown"),
            duration_seconds=t.get("duration_seconds", 0.0),
            token_usage=t.get("token_usage", {}),
            used_structured_output=t.get("used_structured_output", False),
            structured_attempted=t.get("structured_attempted", False),
            structured_error=t.get("structured_error", ""),
        )
        for t in raw_timings
    ]

    specialist_findings = result.get("findings", [])
    cross_talk_findings = result.get("crosstalk_findings", [])

    return ReviewResponse(
        findings=specialist_findings,
        crosstalk_findings=cross_talk_findings,
        synthesized_findings=result.get("synthesized_findings", []),
        summary=result.get("summary", ""),
        agents_requested=result.get("agents_to_run", []),
        agents_completed=result.get("agents_completed", []),
        errors=result.get("errors", []),
        agent_timings=agent_timings,
        total_duration_seconds=total_duration,
        total_findings=len(specialist_findings) + len(cross_talk_findings),
        crosstalk_log=result.get("crosstalk_log", []),
    )


@router.post("/review/stream")
async def review_code_stream(body: ReviewRequest) -> StreamingResponse:
    """Run streaming review over SSE so clients can render progress in real time."""
    return StreamingResponse(
        stream_review(body.code),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/graph/info")
def graph_info() -> dict:
    """Return graph topology metadata."""
    return {
        "description": "A2A agent cards, discovery, and cross-talk",
        "pattern": "supervisor -> parallel specialists -> cross-talk -> synthesizer",
        "nodes": ["supervisor"] + SPECIALIST_NODES + ["cross_talk_router"] + CROSSTALK_NODES + ["synthesizer"],
        "specialist_nodes": SPECIALIST_NODES,
        "crosstalk_nodes": CROSSTALK_NODES,
        "total_llm_calls_per_review": (
            f"1 (supervisor) + N (specialists, max {len(SPECIALIST_NODES)}) "
            f"+ M (cross-talk, max {len(CROSSTALK_NODES)}) + 1 (synthesizer)"
        ),
        "a2a_features": ["agent_cards", "discovery", "skill_search", "cross_talk"],
    }


@router.get("/models")
def get_model_assignments() -> dict:
    """Return model assignment map."""
    return {
        "assignments": settings.model_assignments,
        "default_model": settings.default_model,
        "description": (
            "Each agent uses a different model via OpenRouter. "
            "supervisor=fast/cheap for routing, specialists=domain-optimal, "
            "synthesizer=best writing quality."
        ),
    }


@router.get("/a2a/discover")
def discover_agents() -> dict:
    """List all available review agents and their A2A cards."""
    registry = _require_agent_registry()
    cards = registry.get_all_cards()
    return {
        "protocol": "A2A v0.3.0",
        "total": len(cards),
        "agents": {name: card.model_dump() for name, card in cards.items()},
    }


@router.get("/a2a/agents/{agent_name}")
def get_agent_card(agent_name: str) -> dict:
    """Return one specific A2A agent card by name."""
    registry = _require_agent_registry()
    card = registry.get_card(agent_name)
    if not card:
        raise HTTPException(status_code=404, detail=f"Agent '{agent_name}' not found")
    return card.model_dump()


@router.get("/a2a/discover/skill/{skill_tag}")
def discover_by_skill(skill_tag: str) -> dict:
    """Find agents by skill tag."""
    registry = _require_agent_registry()
    cards = registry.find_by_skill(skill_tag)
    return {
        "skill_tag": skill_tag,
        "total": len(cards),
        "agents": [c.model_dump() for c in cards],
    }
