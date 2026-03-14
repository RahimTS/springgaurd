"""
SSE (Server-Sent Events) streaming adapter for LangGraph.

Wraps review_graph.stream() and translates per-node state updates into
SSE events the browser can consume in real time.

APPROACH C â€” server-side state accumulation:
  We iterate review_graph.stream() ONCE, emit SSE events as each node
  completes, AND accumulate state updates to build the final result.
  After the stream ends, one final "review_completed" event carries the
  full findings so the dashboard can render the report.

  Why not double-invoke (Approach A)?
    Running the graph twice doubles LLM cost and latency.
  Why not client-side accumulation (Approach B)?
    The synthesizer rewrites and deduplicates findings â€” clients would
    need to replicate that logic. Server accumulation is simpler.

SSE FORMAT (IETF spec):
  event: <type>\\n
  data: <json>\\n
  \\n
  The double-newline terminates each event. EventSource / fetch ReadableStream
  parse this automatically.
"""

import asyncio
import json
import logging
import time
from typing import AsyncGenerator

from app.agents.graph import review_graph

logger = logging.getLogger(__name__)

# â”€â”€ Specialist node names (excludes supervisor, router, synthesizer) â”€â”€â”€â”€â”€â”€â”€â”€
SPECIALIST_NODES = {
    "jpa_transaction",
    "concurrency",
    "api_design",
    "security",
    "test_quality",
}

CROSSTALK_NODES = {
    "test_quality_crosstalk",
    "concurrency_crosstalk",
}


def format_sse_event(event_type: str, data: dict) -> str:
    """
    Serialize a dict as an SSE event string.

    SSE is a plain-text protocol:
      event: <type>\\n
      data: <json_string>\\n
      \\n  â† double newline terminates the event

    The browser's EventSource API (or our fetch reader) splits on \\n\\n
    and parses event/data lines automatically.
    """
    return f"event: {event_type}\ndata: {json.dumps(data)}\n\n"


async def stream_review(code: str) -> AsyncGenerator[str, None]:
    """
    Stream LangGraph execution events as SSE.

    Yields SSE-formatted strings as each graph node completes.
    Final "review_completed" event includes accumulated full results.

    Event sequence (typical):
      review_started
      supervisor_decided        â† which agents were selected
      agent_completed * N       â† one per Specialist pass specialist
      crosstalk_started
      crosstalk_completed * M   â† one per Cross-talk pass agent
      synthesis_completed       â† summary text
      review_completed          â† full findings payload for rendering
    """
    initial_state: dict = {
        "code": code,
        "language": "java",
        "findings": [],
        "agents_completed": [],
        "errors": [],
        "review_complete": False,
        "agent_timings": [],
        "crosstalk_findings": [],
        "crosstalk_log": [],
        "agents_to_run": [],
        "synthesized_findings": [],
        "summary": "",
    }

    start_time = time.time()

    # â”€â”€ Accumulators (Approach C) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    acc_findings: list[dict] = []
    acc_crosstalk: list[dict] = []
    acc_timings: list[dict] = []
    final_synthesized: list[dict] = []
    final_summary = ""

    yield format_sse_event("review_started", {
        "timestamp": start_time,
        "message": "Review started â€” waiting for supervisor",
    })

    try:
        # stream_mode="updates" yields {node_name: state_update_dict} per node
        for event in review_graph.stream(initial_state, stream_mode="updates"):
            for node_name, update in event.items():
                # LangGraph may yield None for no-op nodes (e.g. cross_talk_router
                # which returns {}). Guard here so .get() calls below never fail.
                if update is None:
                    update = {}

                elapsed = round(time.time() - start_time, 2)

                # â”€â”€ Accumulate regardless of node type â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
                acc_findings.extend(update.get("findings", []))
                acc_crosstalk.extend(update.get("crosstalk_findings", []))
                acc_timings.extend(update.get("agent_timings", []))
                if update.get("synthesized_findings"):
                    final_synthesized = update["synthesized_findings"]
                if update.get("summary"):
                    final_summary = update["summary"]

                # â”€â”€ Emit per-node SSE event â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
                if node_name == "supervisor":
                    agents_to_run = update.get("agents_to_run", [])
                    yield format_sse_event("supervisor_decided", {
                        "agents": agents_to_run,
                        "elapsed_seconds": elapsed,
                        "message": f"Supervisor selected: {', '.join(agents_to_run)}",
                    })

                elif node_name == "cross_talk_router":
                    yield format_sse_event("crosstalk_started", {
                        "elapsed_seconds": elapsed,
                        "findings_so_far": len(acc_findings),
                        "message": f"Specialist pass complete ({len(acc_findings)} findings) â€” cross-talk starting",
                    })

                elif node_name in CROSSTALK_NODES:
                    agent_base = node_name.replace("_crosstalk", "")
                    ct_findings = update.get("crosstalk_findings", [])
                    ct_log = update.get("crosstalk_log", [])
                    yield format_sse_event("crosstalk_completed", {
                        "agent": agent_base,
                        "node": node_name,
                        "findings_count": len(ct_findings),
                        "log": ct_log,
                        "elapsed_seconds": elapsed,
                        "message": ct_log[0] if ct_log else f"{node_name}: +{len(ct_findings)} findings",
                    })

                elif node_name == "synthesizer":
                    synthesized = update.get("synthesized_findings", [])
                    summary = update.get("summary", "")
                    yield format_sse_event("synthesis_completed", {
                        "synthesized_count": len(synthesized),
                        "summary": summary,
                        "elapsed_seconds": elapsed,
                        "message": f"Synthesizer merged {len(acc_findings) + len(acc_crosstalk)} findings â†’ {len(synthesized)} unique",
                    })

                elif node_name in SPECIALIST_NODES:
                    findings = update.get("findings", [])
                    errors = update.get("errors", [])
                    timings = update.get("agent_timings", [])

                    if errors:
                        yield format_sse_event("agent_error", {
                            "agent": node_name,
                            "errors": errors,
                            "elapsed_seconds": elapsed,
                            "message": f"{node_name} error: {errors[0] if errors else 'unknown'}",
                        })
                    else:
                        critical = sum(1 for f in findings if f.get("severity") == "CRITICAL")
                        warning = sum(1 for f in findings if f.get("severity") == "WARNING")
                        info = sum(1 for f in findings if f.get("severity") == "INFO")
                        model_used = timings[0].get("model_used", "") if timings else ""
                        duration = timings[0].get("duration_seconds", 0) if timings else 0

                        yield format_sse_event("agent_completed", {
                            "agent": node_name,
                            "findings_count": len(findings),
                            "severity_breakdown": {
                                "critical": critical,
                                "warning": warning,
                                "info": info,
                            },
                            "model_used": model_used,
                            "duration_seconds": duration,
                            "elapsed_seconds": elapsed,
                            "message": (
                                f"{node_name}: {len(findings)} findings "
                                f"({critical}C / {warning}W / {info}I) in {duration}s"
                            ),
                        })

                # Tiny sleep to ensure the chunk is flushed to the client
                await asyncio.sleep(0.01)

        # â”€â”€ Final event with full accumulated results â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
        total_time = round(time.time() - start_time, 2)
        yield format_sse_event("review_completed", {
            "findings": acc_findings,
            "crosstalk_findings": acc_crosstalk,
            "synthesized_findings": final_synthesized,
            "summary": final_summary,
            "agent_timings": acc_timings,
            "total_findings": len(acc_findings) + len(acc_crosstalk),
            "total_duration_seconds": total_time,
            "message": f"Review complete in {total_time}s â€” {len(final_synthesized)} unique findings",
        })

    except Exception as exc:
        logger.error("SSE stream error: %s", exc)
        yield format_sse_event("error", {
            "message": str(exc),
            "timestamp": time.time(),
        })

