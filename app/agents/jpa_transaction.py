"""
JPA + Transaction specialist agent.

Refactored in Parallel orchestration to use the create_specialist_node factory from base.py.
The logic is identical to Cross-talk pass â€” we just eliminated the duplication now
that all specialist agents follow the same pattern.

See app/agents/base.py for the full implementation and docstrings explaining
WHY the factory pattern is used and HOW the node communicates via state.
"""

from app.agents.base import create_specialist_node

jpa_transaction_node = create_specialist_node("jpa_transaction")

