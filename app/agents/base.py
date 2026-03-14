"""
Factory for specialist agent nodes â€” Structured output.

WHAT'S NEW IN PHASE 4:
  1. Structured output via with_structured_output(FindingsList)
     â†’ LLM returns a Pydantic object directly, no string parsing needed
  2. Graceful fallback to raw text + json_utils extraction
     â†’ handles models that don't support json_schema mode
  3. Timing and token tracking per agent
     â†’ production observability: who's slow, who's expensive

TWO-PATH ARCHITECTURE:

  â”Œâ”€ Structured path (preferred) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”
  â”‚  get_structured_llm(agent_name, FindingsList)                      â”‚
  â”‚  â†’ LLM constrained by JSON schema                                  â”‚
  â”‚  â†’ Returns FindingsList Pydantic object directly                   â”‚
  â”‚  â†’ result.findings is already a list[Finding]                      â”‚
  â”‚  âœ“ Zero parsing errors  âœ— Token metadata not available             â”‚
  â””â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”˜

  â”Œâ”€ Fallback path (if structured output not supported) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”
  â”‚  get_llm(agent_name)                                               â”‚
  â”‚  â†’ LLM returns raw AIMessage with text content                     â”‚
  â”‚  â†’ json_utils.parse_findings() extracts JSON from any format       â”‚
  â”‚  âœ“ Works with any model  âœ“ Token metadata available                â”‚
  â”‚  âœ— Slight parse-failure risk (mitigated by json_utils pipeline)    â”‚
  â””â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”˜

WHY TRACK TIMING:
  In a parallel multi-agent system, timing data answers:
  - Which agent is the bottleneck? (optimize its model or prompt)
  - Are agents actually running in parallel? (similar durations â†’ yes)
  - What's the cost per review? (token_usage Ã— model price)
  These are the questions interviewers ask about production systems.
"""

import logging
import time
from collections.abc import Callable

from langchain_core.messages import HumanMessage, SystemMessage

from app.agents.schemas import FindingsList
from app.agents.state import AgentTiming, ReviewState
from app.config import settings
from app.llm.json_utils import parse_findings
from app.llm.models import AGENT_SYSTEM_PROMPTS
from app.llm.openrouter import get_llm, get_structured_llm

logger = logging.getLogger(__name__)


def _extract_token_usage(response) -> dict:
    """
    Best-effort token usage extraction from a LangChain AIMessage.

    Token usage is stored inconsistently across providers:
      - OpenAI: response.usage_metadata
      - Anthropic: response.response_metadata["usage"]
      - Gemini: response.usage_metadata (different key names)
    We try both common locations and return what we find.
    Returns empty dict if unavailable â€” it's observability data, not critical.

    NOTE: On the structured output path, the response is a Pydantic object
    (not an AIMessage), so this function is not called there. That's a known
    tradeoff of with_structured_output() â€” you gain reliability, lose metadata.
    """
    try:
        if hasattr(response, "usage_metadata") and response.usage_metadata:
            return dict(response.usage_metadata)
        if hasattr(response, "response_metadata"):
            return response.response_metadata.get("usage", {}) or \
                   response.response_metadata.get("token_usage", {})
    except Exception:
        pass
    return {}


def _build_timing(
    agent_name: str,
    start: float,
    used_structured: bool,
    token_usage: dict,
    model_override: str | None = None,
    structured_attempted: bool = False,
    structured_error: str = "",
) -> AgentTiming:
    """Construct the timing dict appended to state["agent_timings"]."""
    return {
        "agent_name": agent_name,
        "model_used": model_override
        or settings.model_assignments.get(agent_name, settings.default_model),
        "duration_seconds": round(time.time() - start, 2),
        "token_usage": token_usage,
        "used_structured_output": used_structured,
        "structured_attempted": structured_attempted,
        "structured_error": structured_error,
    }


def create_specialist_node(agent_name: str) -> Callable[[ReviewState], dict]:
    """
    Factory: returns a LangGraph node function for the given specialist agent.

    The returned function:
      - Has signature (state: ReviewState) -> dict  (standard node contract)
      - Tries structured output first, falls back to raw text extraction
      - Tracks timing and appends it to state["agent_timings"]
      - Is non-fatal: errors are recorded in state["errors"], not raised

    LangGraph identifies nodes by __name__, so we set it explicitly to keep
    graph visualisations and log lines readable.

    Args:
        agent_name: Key in AGENT_SYSTEM_PROMPTS and settings.model_assignments.
    """

    def node(state: ReviewState) -> dict:
        """
        LangGraph NODE â€” specialist code reviewer with structured output + timing.

        Returns a partial state update. operator.add reducers on `findings`,
        `agents_completed`, `errors`, and `agent_timings` mean this node's
        lists are APPENDED to the shared state, not replaced.
        """
        logger.info("[%s] Starting review", agent_name)
        start = time.time()
        model_override = state.get("requested_model")
        structured_error = ""

        system_prompt = AGENT_SYSTEM_PROMPTS[agent_name]
        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=state["code"]),
        ]

        # â”€â”€ Structured output path â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
        # Try to get the LLM bound to FindingsList schema. If the model doesn't
        # support json_schema mode, get_structured_llm returns None and we skip
        # straight to the fallback.
        structured_llm = get_structured_llm(
            agent_name, FindingsList, model_override=model_override
        )

        if structured_llm is not None:
            try:
                result: FindingsList = structured_llm.invoke(messages)
                findings = [f.model_dump() for f in result.findings]
                for f in findings:
                    f["agent"] = agent_name

                logger.info("[%s] Structured output: %d findings", agent_name, len(findings))
                timing = _build_timing(
                    agent_name,
                    start,
                    used_structured=True,
                    token_usage={},
                    model_override=model_override,
                    structured_attempted=True,
                    structured_error="",
                )
                # Token metadata not available on structured output path â€”
                # the Pydantic object has no .usage_metadata attribute
                return {
                    "findings": findings,
                    "agents_completed": [agent_name],
                    "agent_timings": [timing],
                }
            except Exception as exc:
                # with_structured_output can fail at invoke time too (not just setup).
                # Fall through to the raw text path rather than failing the agent.
                structured_error = str(exc)
                logger.warning("[%s] Structured output invoke failed: %s â€” using fallback", agent_name, exc)

        # â”€â”€ Fallback path (raw text + extraction) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
        try:
            llm = get_llm(agent_name, model_override=model_override)
            response = llm.invoke(messages)
            findings = parse_findings(str(response.content))

            for f in findings:
                f["agent"] = agent_name

            token_usage = _extract_token_usage(response)
            logger.info("[%s] Fallback path: %d findings | tokens=%s", agent_name, len(findings), token_usage)
            timing = _build_timing(
                agent_name,
                start,
                used_structured=False,
                token_usage=token_usage,
                model_override=model_override,
                structured_attempted=structured_llm is not None,
                structured_error=structured_error,
            )

            return {
                "findings": findings,
                "agents_completed": [agent_name],
                "agent_timings": [timing],
            }

        except Exception as exc:
            logger.error("[%s] Both paths failed: %s", agent_name, exc)
            timing = _build_timing(
                agent_name,
                start,
                used_structured=False,
                token_usage={},
                model_override=model_override,
                structured_attempted=structured_llm is not None,
                structured_error=structured_error,
            )
            return {
                "findings": [],
                "agents_completed": [agent_name],
                "errors": [f"{agent_name}: {exc}"],
                "agent_timings": [timing],
            }

    node.__name__ = f"{agent_name}_node"
    return node


def create_crosstalk_node(
    agent_name: str,
    context_fn,  # (state: ReviewState) -> str
) -> Callable[[ReviewState], dict]:
    """
    Factory: returns a Cross-talk pass cross-talk node for the given agent.

    KEY DIFFERENCE FROM create_specialist_node:
      - Regular nodes receive raw code and return findings
      - Cross-talk nodes receive raw code + other agents' findings and return
        ADDITIONAL findings that only make sense in light of that context

    The context_fn argument extracts the relevant subset of other agents'
    findings and formats them as a string for the LLM prompt. This keeps
    each cross-talk node's logic focused: the node itself is generic, the
    context_fn encodes what "relevant context" means for that agent.

    Return key is `crosstalk_findings` (not `findings`) so the synthesizer
    can distinguish Specialist pass findings from Cross-talk pass cross-talk enrichments.

    Args:
        agent_name: Maps to a "{agent_name}_crosstalk" key in AGENT_SYSTEM_PROMPTS.
        context_fn: Called with state, returns a formatted string of relevant
                    other-agent findings. If it returns empty string, the LLM
                    call is skipped.
    """
    crosstalk_prompt_key = f"{agent_name}_crosstalk"

    def node(state: ReviewState) -> dict:
        """
        LangGraph NODE â€” cross-talk enrichment agent.

        Runs in Cross-talk pass (after all Specialist pass specialists complete).
        Reads Specialist pass findings via context_fn, adds Cross-talk pass enrichments to
        `crosstalk_findings`. Appends a log entry for UI observability.
        """
        logger.info("[%s_crosstalk] Starting cross-talk analysis", agent_name)
        start = time.time()
        model_override = state.get("requested_model")

        other_findings_context = context_fn(state)

        if not other_findings_context:
            logger.info("[%s_crosstalk] No relevant findings to cross-reference â€” skipping", agent_name)
            return {
                "crosstalk_findings": [],
                "crosstalk_log": [f"{agent_name}_crosstalk: no relevant findings to cross-reference"],
                "agents_completed": [f"{agent_name}_crosstalk"],
                "agent_timings": [_build_timing(
                    f"{agent_name}_crosstalk", start,
                    used_structured=False, token_usage={},
                    model_override=model_override,
                )],
            }

        system_prompt = AGENT_SYSTEM_PROMPTS.get(crosstalk_prompt_key, "")
        if not system_prompt:
            logger.warning("[%s_crosstalk] No system prompt found for key '%s'", agent_name, crosstalk_prompt_key)
            return {
                "crosstalk_findings": [],
                "crosstalk_log": [f"{agent_name}_crosstalk: no system prompt configured"],
                "agents_completed": [f"{agent_name}_crosstalk"],
                "agent_timings": [_build_timing(
                    f"{agent_name}_crosstalk", start,
                    used_structured=False, token_usage={},
                    model_override=model_override,
                )],
            }

        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=(
                f"Original code:\n```java\n{state['code']}\n```\n\n"
                f"Findings from other agents:\n{other_findings_context}\n\n"
                "Based on the above, identify any ADDITIONAL issues in your area of "
                "expertise that are related to these findings. Return a JSON array."
            )),
        ]

        try:
            llm = get_llm(agent_name, model_override=model_override)
            response = llm.invoke(messages)
            new_findings = parse_findings(str(response.content))

            for f in new_findings:
                f["agent"] = f"{agent_name}_crosstalk"
                f.setdefault("cross_references", "cross-talk pass")

            token_usage = _extract_token_usage(response)
            log_entry = (
                f"{agent_name}_crosstalk: cross-referenced "
                f"{len(state.get('findings', []))} findings â†’ added {len(new_findings)} new"
            )
            logger.info("[%s_crosstalk] %s", agent_name, log_entry)

            return {
                "crosstalk_findings": new_findings,
                "crosstalk_log": [log_entry],
                "agents_completed": [f"{agent_name}_crosstalk"],
                "agent_timings": [_build_timing(
                    f"{agent_name}_crosstalk", start,
                    used_structured=False, token_usage=token_usage,
                    model_override=model_override,
                )],
            }

        except Exception as exc:
            logger.error("[%s_crosstalk] Failed: %s", agent_name, exc)
            return {
                "crosstalk_findings": [],
                "crosstalk_log": [f"{agent_name}_crosstalk: error â€” {exc}"],
                "agents_completed": [f"{agent_name}_crosstalk"],
                "errors": [f"{agent_name}_crosstalk: {exc}"],
                "agent_timings": [_build_timing(
                    f"{agent_name}_crosstalk", start,
                    used_structured=False, token_usage={},
                    model_override=model_override,
                )],
            }

    node.__name__ = f"{agent_name}_crosstalk_node"
    return node


