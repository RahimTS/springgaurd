"""
Pydantic output schemas for all agents.

KEY CONCEPT — Dual purpose of these models:
  1. Structured output schema: passed to llm.with_structured_output(Schema),
     which constrains the LLM to return JSON matching this exact shape.
     The LLM never produces free text — it fills in the fields directly.

  2. Validation layer: even on the fallback path (raw text + extraction),
     we validate parsed dicts against these models before using them.
     This catches missing/malformed fields early, with clear error messages.

WHY Pydantic over plain TypedDicts:
  - Field-level descriptions get passed to the model as hints via json_schema
  - .model_dump() gives a plain dict for state storage
  - Validation errors are descriptive ("severity must be CRITICAL/WARNING/INFO")
  - IDEs and type checkers understand the shape
"""

from pydantic import BaseModel, Field


class Finding(BaseModel):
    """
    A single code review finding from a specialist agent.

    The field descriptions are deliberately verbose — they're included
    in the JSON schema sent to the LLM, which helps it fill in values correctly.
    """

    issue: str = Field(description="One-line summary of the problem")
    severity: str = Field(description="One of: CRITICAL, WARNING, INFO")
    category: str = Field(
        description="Domain category — e.g. JPA, TRANSACTION, THREAD_SAFETY, AUTH, REST_DESIGN"
    )
    explanation: str = Field(
        description="2-3 sentences explaining WHY this is dangerous in production"
    )
    suggestion: str = Field(description="Corrected code snippet or recommended approach")


class FindingsList(BaseModel):
    """
    Wrapper for a list of findings.

    WHY a wrapper instead of directly using list[Finding]:
      with_structured_output() expects a BaseModel subclass (a JSON object
      at the top level), not a JSON array. Wrapping findings in an object
      satisfies this requirement while keeping the internal structure clean.
    """

    findings: list[Finding] = Field(
        default_factory=list,
        description="List of code review findings. Empty list if no issues found.",
    )


class SupervisorDecision(BaseModel):
    """The supervisor's routing decision — which agents to invoke and why."""

    agents: list[str] = Field(
        description="List of specialist agent names to invoke. Valid values: "
        "jpa_transaction, concurrency, api_design, security, test_quality"
    )
    reasoning: str = Field(
        description="Brief explanation of why these agents were selected based on code structure"
    )


class SynthesizedFinding(BaseModel):
    """A finding after synthesis — enriched with cross-reference metadata."""

    issue: str
    severity: str
    category: str
    explanation: str
    suggestion: str
    flagged_by: list[str] = Field(
        description="Which agent names flagged this issue"
    )
    cross_references: str = Field(
        default="",
        description="Notes about related findings or cascading issues",
    )


class SynthesizerOutput(BaseModel):
    """The synthesizer's merged and deduplicated report."""

    synthesized_findings: list[SynthesizedFinding] = Field(
        description="Deduplicated findings sorted by severity: CRITICAL → WARNING → INFO"
    )
    summary: str = Field(
        description="3-5 sentence executive summary of overall code health"
    )
