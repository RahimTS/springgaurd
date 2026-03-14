"""
Test Quality specialist agent + cross-talk node.

Specialist pass (test_quality_node): reviews the code for test coverage gaps.
Cross-talk pass (test_quality_crosstalk_node): reads ALL other agents' findings
and suggests specific tests that would catch those production issues.

The cross-talk version is more valuable than Specialist pass because it generates
targeted test suggestions â€” not generic coverage advice.
"""

from app.a2a.crosstalk import crosstalk_bus
from app.agents.base import create_crosstalk_node, create_specialist_node
from app.agents.state import ReviewState

# â”€â”€ Specialist pass: standard specialist node â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
test_quality_node = create_specialist_node("test_quality")


# â”€â”€ Cross-talk pass: cross-talk context function â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
def _test_quality_context(state: ReviewState) -> str:
    """
    Build cross-talk context for the test quality agent.

    Reads findings from ALL other agents (not test_quality itself) and formats
    them as a numbered list. The LLM uses this to suggest specific tests for
    each production issue found.
    """
    other_findings = crosstalk_bus.get_findings_excluding_agent(state, "test_quality")
    if not other_findings:
        return ""
    return crosstalk_bus.format_findings_for_prompt(other_findings)


# â”€â”€ Cross-talk pass: cross-talk node â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
test_quality_crosstalk_node = create_crosstalk_node("test_quality", _test_quality_context)

