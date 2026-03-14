"""
A2A Cross-Talk Bus â€” agent-to-agent query mechanism.

KEY A2A CONCEPT â€” Cross-talk:
  In the full A2A protocol, cross-talk happens via HTTP: Agent A sends a Task
  request to Agent B's A2A endpoint and waits for B's response. This lets
  agents with different specializations collaborate on a shared problem.

  In our single-process LangGraph architecture, we implement the same PATTERN
  without the HTTP overhead. After Specialist pass (parallel specialists complete),
  we have a Cross-talk pass where cross-talk agents read each other's findings from
  the shared state and produce additional insights.

  EXAMPLE CROSS-TALK FLOW:
    Specialist pass: JPA agent flags "Order entity: N+1 on items, missing @Version"
    Cross-talk pass:
      - Test Quality agent reads JPA findings â†’
        adds "Missing @DataJpaTest for N+1 behavior on Order.items"
      - Concurrency agent reads JPA findings â†’
        adds "Order entity lacks @Version but is modified in @Async processOrderAsync()"

  The result is findings that NO SINGLE AGENT could produce alone â€” they emerge
  from the conversation between agents.

WHY USE A SHARED STATE BUS INSTEAD OF DIRECT AGENT CALLS:
  LangGraph's state acts as an async message bus. Because all agents write to
  the same state, cross-talk agents can read ANY previous agent's output without
  the original agent needing to know it will be read. This is the pub-sub pattern:
  JPA agent "publishes" findings to state, cross-talk agents "subscribe" by reading.
"""

import logging

from app.agents.state import ReviewState

logger = logging.getLogger(__name__)


class CrossTalkBus:
    """
    Read-only interface for querying other agents' findings from shared state.

    Cross-talk nodes call these helpers to build focused context prompts.
    They never write to state directly â€” the node function handles that.
    """

    @staticmethod
    def get_findings_by_agent(state: ReviewState, agent_name: str) -> list[dict]:
        """Return all findings produced by a specific agent."""
        return [f for f in state.get("findings", []) if f.get("agent") == agent_name]

    @staticmethod
    def get_findings_by_category(state: ReviewState, category: str) -> list[dict]:
        """Return all findings matching a category (e.g. 'JPA', 'THREAD_SAFETY')."""
        return [f for f in state.get("findings", []) if f.get("category") == category]

    @staticmethod
    def get_findings_by_severity(state: ReviewState, severity: str) -> list[dict]:
        """Return all findings at a given severity level ('CRITICAL', 'WARNING', 'INFO')."""
        return [f for f in state.get("findings", []) if f.get("severity") == severity]

    @staticmethod
    def get_findings_excluding_agent(state: ReviewState, agent_name: str) -> list[dict]:
        """Return findings from all agents EXCEPT the specified one."""
        return [f for f in state.get("findings", []) if f.get("agent") != agent_name]

    @staticmethod
    def format_findings_for_prompt(findings: list[dict]) -> str:
        """
        Format a list of findings as a human-readable string for injection into prompts.

        Cross-talk agents include this in their HumanMessage so the LLM can
        reason about what other agents found before adding its own insights.
        """
        if not findings:
            return "No findings from other agents."

        lines = []
        for i, f in enumerate(findings, 1):
            agent = f.get("agent", "unknown")
            severity = f.get("severity", "INFO")
            issue = f.get("issue", "No description")
            category = f.get("category", "")
            lines.append(f"{i}. [{agent}] [{severity}] [{category}] {issue}")

        return "\n".join(lines)


# Module-level singleton â€” stateless, safe to share
crosstalk_bus = CrossTalkBus()

