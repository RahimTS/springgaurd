"""
A2A Agent Registry â€” discovery service for all SpringGuard AI agents.

KEY A2A CONCEPT â€” Discovery:
  In a full A2A deployment, each agent runs as a separate service and publishes
  its card at /.well-known/agent.json. A2A clients discover agents by fetching
  these URLs. The registry pattern centralizes this in a single-process app.

  Our /api/v1/a2a/discover endpoint mimics what you'd get by fetching every
  agent's /.well-known/agent.json in a microservices setup. This lets a future
  UI or external orchestrator browse available capabilities without hard-coding
  agent names.

SKILL-BASED DISCOVERY:
  Beyond "list all agents", the registry supports tag-based search:
    agent_registry.find_by_skill("n+1")  â†’ [jpa_transaction AgentCard]
    agent_registry.find_by_skill("async") â†’ [concurrency AgentCard]

  This is how a smarter supervisor could work in Production: instead of a fixed
  set of specialist agents, it queries the registry to find whoever knows about
  the code patterns it detected.
"""

import logging

from a2a.types import AgentCard

from app.a2a.cards import get_agent_cards

logger = logging.getLogger(__name__)


class AgentRegistry:
    """
    Central registry of all A2A agent cards.

    In a microservices deployment this would be a service-discovery system
    (Consul, etcd, or the A2A Hub). Here it's a singleton dict loaded at startup.
    """

    def __init__(self, base_url: str = "http://localhost:5477") -> None:
        self._cards: dict[str, AgentCard] = get_agent_cards(base_url)
        logger.info("AgentRegistry initialized with %d agents: %s", len(self._cards), list(self._cards.keys()))

    def get_card(self, agent_name: str) -> AgentCard | None:
        """Return the card for a specific agent, or None if not found."""
        return self._cards.get(agent_name)

    def get_all_cards(self) -> dict[str, AgentCard]:
        """Return all registered agent cards."""
        return self._cards

    def find_by_skill(self, skill_tag: str) -> list[AgentCard]:
        """
        Find all agents that have at least one skill matching the given tag.

        Enables tag-based discovery: "who knows about n+1?" â†’ jpa_transaction.
        Case-insensitive match against each skill's tags list.
        """
        results = []
        tag_lower = skill_tag.lower()
        for card in self._cards.values():
            for skill in card.skills:
                if any(tag_lower in t.lower() for t in (skill.tags or [])):
                    results.append(card)
                    break  # don't add the same card twice
        return results

    def find_by_name_fragment(self, fragment: str) -> list[AgentCard]:
        """Find agents whose name contains the given fragment (case-insensitive)."""
        frag = fragment.lower()
        return [c for c in self._cards.values() if frag in c.name.lower()]


# Module-level singleton â€” created once at import time with the default base URL.
# The /api/v1/a2a/discover endpoint uses this. In production the base_url would
# come from settings (e.g. settings.public_base_url).
agent_registry = AgentRegistry()

