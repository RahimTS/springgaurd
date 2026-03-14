"""
Security specialist agent.

Focuses on Spring Security misconfigurations, injection vulnerabilities,
hardcoded secrets, missing authorization, and data exposure risks.

See app/agents/base.py for node implementation details.
See app/llm/models.py for the full system prompt.
"""

from app.agents.base import create_specialist_node

security_node = create_specialist_node("security")
