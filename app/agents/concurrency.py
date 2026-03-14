"""
Concurrency specialist agent + cross-talk node.

Specialist pass (concurrency_node): reviews code for thread-safety issues in isolation.
Cross-talk pass (concurrency_crosstalk_node): reads JPA agent findings specifically â€”
looks for entities flagged by JPA that also have concurrency implications
(missing @Version, @Async modifications without locking, etc.).

This cross-talk catches a class of bugs that neither agent finds alone:
"Entity X has no @Version AND is modified asynchronously" requires both
the JPA agent (to flag the missing @Version) and the concurrency agent
(to know X is accessed from @Async context).
"""

from app.a2a.crosstalk import crosstalk_bus
from app.agents.base import create_crosstalk_node, create_specialist_node
from app.agents.state import ReviewState

# â”€â”€ Specialist pass: standard specialist node â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
concurrency_node = create_specialist_node("concurrency")


# â”€â”€ Cross-talk pass: cross-talk context function â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
def _concurrency_context(state: ReviewState) -> str:
    """
    Build cross-talk context for the concurrency agent.

    Only reads JPA findings â€” those are the ones most likely to have
    concurrency implications (entity locking, lazy loading in async threads).
    """
    jpa_findings = crosstalk_bus.get_findings_by_agent(state, "jpa_transaction")
    if not jpa_findings:
        return ""
    return "JPA/Transaction agent findings:\n" + crosstalk_bus.format_findings_for_prompt(jpa_findings)


# â”€â”€ Cross-talk pass: cross-talk node â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
concurrency_crosstalk_node = create_crosstalk_node("concurrency", _concurrency_context)

