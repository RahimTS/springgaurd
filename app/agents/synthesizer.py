"""
Synthesizer agent - the quality gate with structured output and timing.

Runs AFTER all parallel specialist agents complete (LangGraph's implicit
fan-in). Reads the accumulated `findings` list and produces:
  - `synthesized_findings`: deduplicated, cross-referenced, sorted by severity
  - `summary`: executive summary of overall code health

WHY a separate synthesizer:
  - Multiple agents flag the same root cause from different angles
  - Severity sorting puts CRITICALs first
  - Executive summary for non-technical stakeholders
  - Cross-references show cascading problems
"""

import json
import logging
import time

from langchain_core.messages import HumanMessage, SystemMessage

from app.agents.schemas import SynthesizerOutput
from app.agents.state import ReviewState
from app.config import settings
from app.llm.json_utils import parse_json_object
from app.llm.models import AGENT_SYSTEM_PROMPTS
from app.llm.openrouter import get_llm, get_structured_llm

logger = logging.getLogger(__name__)

AGENT_NAME = "synthesizer"
SEVERITY_ORDER = {"CRITICAL": 0, "WARNING": 1, "INFO": 2}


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


def synthesizer_node(state: ReviewState) -> dict:
    """
    LangGraph NODE â€” merges and deduplicates findings. Structured output adds
    structured output (SynthesizerOutput schema) and timing tracking.

    If findings is empty, skips the LLM call entirely and returns immediately.
    On LLM failure, falls back to sorted raw findings (non-fatal).
    """
    # Merge specialist findings and cross-talk findings into one list.
    # The synthesizer deduplicates and cross-references across ALL of them.
    primary_findings = state.get("findings", [])
    crosstalk_findings = state.get("crosstalk_findings", [])
    findings = primary_findings + crosstalk_findings

    logger.info(
        "[synthesizer] Received %d findings (%d primary + %d crosstalk) from agents: %s",
        len(findings),
        len(primary_findings),
        len(crosstalk_findings),
        state.get("agents_completed", []),
    )
    start = time.time()
    model_override = state.get("requested_model")

    # â”€â”€ Short-circuit: nothing to synthesize â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    if not findings:
        logger.info("[synthesizer] No findings â€” skipping LLM call")
        timing = {
            "agent_name": AGENT_NAME,
            "model_used": model_override
            or settings.model_assignments.get(AGENT_NAME, settings.default_model),
            "duration_seconds": round(time.time() - start, 2),
            "token_usage": {},
            "used_structured_output": False,
            "structured_attempted": False,
            "structured_error": "",
        }
        return {
            "synthesized_findings": [],
            "summary": "No issues found. The code looks good!",
            "review_complete": True,
            "agents_completed": [AGENT_NAME],
            "agent_timings": [timing],
        }

    findings_json = json.dumps(findings, indent=2)
    messages = [
        SystemMessage(content=AGENT_SYSTEM_PROMPTS[AGENT_NAME]),
        HumanMessage(content=findings_json),
    ]

    used_structured = False
    structured_error = ""
    synthesized_findings = []
    summary = "Review complete."

    # â”€â”€ Structured output path â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    structured_llm = get_structured_llm(
        AGENT_NAME, SynthesizerOutput, model_override=model_override
    )
    if structured_llm is not None:
        try:
            result: SynthesizerOutput = structured_llm.invoke(messages)
            synthesized_findings = [f.model_dump() for f in result.synthesized_findings]
            summary = result.summary
            used_structured = True
            logger.info("[synthesizer] Structured output: %d synthesized findings", len(synthesized_findings))
        except Exception as exc:
            structured_error = str(exc)
            logger.warning("[synthesizer] Structured invoke failed: %s â€” using fallback", exc)

    # â”€â”€ Fallback path â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    if not used_structured:
        try:
            llm = get_llm(AGENT_NAME, model_override=model_override)
            response = llm.invoke(messages)
            parsed = parse_json_object(str(response.content))

            synthesized_findings = parsed.get("synthesized_findings", findings)
            summary = parsed.get("summary", "Review complete.")
            token_usage = _extract_token_usage(response)
            logger.info("[synthesizer] Fallback path: %d synthesized findings", len(synthesized_findings))

        except Exception as exc:
            logger.error("[synthesizer] Both paths failed: %s â€” returning sorted raw findings", exc)
            synthesized_findings = sorted(
                findings, key=lambda f: SEVERITY_ORDER.get(f.get("severity", "INFO"), 2)
            )
            summary = f"Synthesis failed ({exc}). Raw findings sorted by severity."
            token_usage = {}
    else:
        token_usage = {}

    # Guarantee CRITICAL-first ordering regardless of which path succeeded
    synthesized_findings.sort(
        key=lambda f: SEVERITY_ORDER.get(f.get("severity", "INFO"), 2)
    )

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
        "synthesized_findings": synthesized_findings,
        "summary": summary,
        "review_complete": True,
        "agents_completed": [AGENT_NAME],
        "agent_timings": [timing],
    }


