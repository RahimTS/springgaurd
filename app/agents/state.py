"""
Shared state schema for the SpringGuard AI review graph.

DATA FLOW THROUGH THE GRAPH:
  1. User sends code â†’ `code` and `language` are set at graph entry (START)
  2. Supervisor analyzes structure â†’ writes `agents_to_run`
  3. Conditional edge fans out to selected specialist nodes IN PARALLEL (Specialist pass)
  4. Each specialist appends to `findings` and `agents_completed`
  5. cross_talk_router synchronizes â€” checks if cross-talk is warranted
  6. Cross-talk agents run IN PARALLEL (Cross-talk pass) â€” they read `findings` from Specialist pass
     and append to `crosstalk_findings` and `crosstalk_log`
  7. Synthesizer reads BOTH `findings` + `crosstalk_findings` â†’ produces final report
  8. Graph reaches END with `review_complete = True`

KEY LANGGRAPH CONCEPT â€” State is how nodes communicate:
  In a regular Python call chain you'd pass return values between functions.
  LangGraph works differently: every node receives the FULL current state,
  does its work, and returns a PARTIAL dict of only the keys it changed.
  LangGraph merges that partial update back into the shared state automatically.

  Nodes are fully decoupled â€” jpa_transaction_node doesn't know security_node
  exists. They just read what they need and write back what they produced.

KEY LANGGRAPH CONCEPT â€” Annotated reducers (operator.add):
  For plain fields (str, bool, list without annotation), the last write wins.

  For list fields annotated with `Annotated[list, operator.add]`, LangGraph
  APPENDS the returned list to the existing list instead of replacing it.

  Example: findings=[A] and jpa_node returns {"findings": [B]}
           â†’ state becomes {"findings": [A, B]}

  This is what enables PARALLEL fan-out: all 5 specialist agents write to
  `findings` simultaneously and their results accumulate without conflict.
"""

import operator
from typing import Annotated, NotRequired, TypedDict


class AgentTiming(TypedDict):
    """Timing data for a single agent execution."""

    agent_name: str
    model_used: str
    duration_seconds: float
    token_usage: dict
    used_structured_output: bool
    structured_attempted: bool
    structured_error: str


class ReviewState(TypedDict):
    """
    The central state object flowing through the entire LangGraph graph.

    Fields
    ------
    code : str
        Java source code submitted for review. Set once at entry, never modified.

    language : str
        Always "java" for now. Reserved for future Kotlin/Groovy support.

    agents_to_run : list[str]
        Set by the supervisor node. Drives the conditional edge that fans out
        to specialist agents. Example: ["jpa_transaction", "concurrency", "security"].
        Plain list â€” supervisor owns this field entirely (last write wins).

    findings : Annotated[list[dict], operator.add]
        Raw findings accumulated from all specialists. Each entry:
          {
            "issue":       str,   # one-line problem summary
            "severity":    str,   # "CRITICAL" | "WARNING" | "INFO"
            "category":    str,   # domain-specific (JPA, THREAD_SAFETY, AUTH, etc.)
            "explanation": str,   # why this is dangerous in production
            "suggestion":  str,   # corrected code or approach
            "agent":       str,   # which agent produced this finding
          }
        Uses operator.add â€” each parallel specialist APPENDS its list.

    agents_completed : Annotated[list[str], operator.add]
        Names of agents that finished (success or error). Each agent appends
        its own name. Useful for debugging which agents actually ran.

    errors : Annotated[list[str], operator.add]
        Non-fatal errors during graph execution. A failing agent appends here
        and returns empty findings â€” the graph continues with other agents.

    synthesized_findings : list[dict]
        Output of the synthesizer node. Deduplicated, cross-referenced, and
        sorted by severity. Replaces `findings` as the canonical output.
        Each entry adds a "flagged_by" list and optional "cross_references".

    summary : str
        Executive summary written by the synthesizer. 3-5 sentence overview
        of the overall code health.

    review_complete : bool
        Set to True by the synthesizer. Sanity check â€” False means something
        went wrong in graph execution.
    """

    # â”€â”€ Input (set once at START, read by all agents) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    code: str
    language: str
    requested_model: NotRequired[str]

    # â”€â”€ Supervisor output (drives conditional fan-out edge) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    agents_to_run: list[str]

    # â”€â”€ Accumulators (parallel agents APPEND, never replace) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    findings: Annotated[list[dict], operator.add]
    agents_completed: Annotated[list[str], operator.add]
    errors: Annotated[list[str], operator.add]

    # â”€â”€ Synthesizer output (final cleaned report) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    synthesized_findings: list[dict]
    summary: str

    # â”€â”€ Observability (NEW in Structured output) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    # Each agent appends one AgentTiming dict when it finishes.
    # operator.add means timings accumulate across all parallel agents.
    # Schema per entry:
    #   {
    #     "agent_name":            str,   # which agent
    #     "model_used":            str,   # e.g. "anthropic/claude-sonnet-4"
    #     "duration_seconds":      float, # wall-clock time for this agent
    #     "token_usage":           dict,  # {"input_tokens": N, "output_tokens": N}
    #     "used_structured_output": bool, # True = Pydantic path, False = fallback
    #   }
    agent_timings: Annotated[list[AgentTiming], operator.add]

    # â”€â”€ Cross-talk (NEW in Cross-talk) â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    # Findings added during the cross-talk pass, after the initial parallel review.
    # These emerge from agents querying each other's results â€” insights that no
    # single agent could produce in isolation.
    # operator.add: each cross-talk agent appends its additional findings.
    crosstalk_findings: Annotated[list[dict], operator.add]

    # Human-readable log of what each cross-talk agent queried and found.
    # Exposed in the API response so the UI can show "Test Quality agent
    # cross-referenced 3 JPA findings and added 2 test gaps".
    crosstalk_log: Annotated[list[str], operator.add]

    # â”€â”€ Metadata â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    review_complete: bool


