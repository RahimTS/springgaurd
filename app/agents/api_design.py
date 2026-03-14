"""
API Design specialist agent.

Focuses on REST API quality: entity leakage (no DTOs), missing validation,
unbounded collection responses, incorrect HTTP semantics, and missing
global exception handling.

See app/agents/base.py for node implementation details.
See app/llm/models.py for the full system prompt.
"""

from app.agents.base import create_specialist_node

api_design_node = create_specialist_node("api_design")
