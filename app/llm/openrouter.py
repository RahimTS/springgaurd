"""
LLM factory for SpringGuard AI agents.

WHY ChatOpenRouter instead of the raw OpenAI SDK:
  LangGraph nodes communicate via LangChain message types (SystemMessage,
  HumanMessage, AIMessage). ChatOpenRouter speaks that language natively —
  llm.invoke(messages) accepts a list of LangChain messages and returns an
  AIMessage. The raw OpenAI SDK needs manual dict construction and doesn't
  integrate with LangGraph's tracing, streaming, or retry machinery.

WHY the factory pattern (get_llm) instead of a global singleton:
  Different agents use different models (see settings.model_assignments).
  A factory lets each agent call get_llm("jpa_transaction") and get the
  right model without knowing the model string itself. Model assignment
  becomes a config-file concern, not a code concern.

WHY temperature=0.1:
  Code review is deterministic analysis, not creative writing. Low temperature
  keeps findings consistent across repeated runs on the same code — important
  for regression testing and user trust.
"""

import logging

from langchain_openrouter import ChatOpenRouter
from pydantic import BaseModel

from app.config import settings

logger = logging.getLogger(__name__)


def _resolve_model(agent_name: str | None = None, model_override: str | None = None) -> str:
    """Resolve the model for an agent, honoring an optional request-level override."""
    if model_override:
        return model_override

    if agent_name and agent_name in settings.model_assignments:
        return settings.model_assignments[agent_name]

    return settings.default_model


def get_llm(agent_name: str | None = None, model_override: str | None = None) -> ChatOpenRouter:
    """
    Central LLM factory — returns a ChatOpenRouter instance for a given agent.

    Every agent node calls this to get its model. The model string is resolved
    from settings.model_assignments so swapping an agent's model is a .env
    change, not a code change.

    Args:
        agent_name: The agent requesting the LLM (e.g. "jpa_transaction").
                    If None or not found in model_assignments, falls back to
                    settings.default_model.

    Returns:
        A configured ChatOpenRouter instance ready for .invoke(messages).
    """
    model = _resolve_model(agent_name=agent_name, model_override=model_override)

    return ChatOpenRouter(
        model=model,
        api_key=settings.openrouter_api_key,
        temperature=0.1,
        max_tokens=2048,
    )


def get_structured_llm(
    agent_name: str, output_schema: type[BaseModel], model_override: str | None = None
):
    """
    Returns an LLM bound to a Pydantic output schema via with_structured_output().

    KEY CONCEPT — how with_structured_output() works:
      LangChain converts the Pydantic model to a JSON Schema and passes it to
      the model using the `json_schema` response format. The model is then
      constrained to return JSON that matches that schema exactly — no preamble,
      no code fences, no explanations. The LangChain layer deserializes the
      JSON directly into the Pydantic object before returning it to your code.

    This is preferred over raw text + regex extraction because:
      - Zero parsing errors (the model either succeeds or raises)
      - No need to strip code fences or handle preamble text
      - Type-safe: the return value is a real Pydantic object, not a dict

    TRADEOFF — not all models on OpenRouter support json_schema mode:
      - OpenAI models: full support
      - Anthropic Claude: full support
      - Google Gemini: supported on newer variants
      - Llama, Mistral, DeepSeek: partial / no support depending on variant

    When a model doesn't support it, with_structured_output() may raise at
    setup time OR at invoke time. Both cases are handled — callers receive None
    and fall back to the raw text + json_utils extraction path.

    Args:
        agent_name: Used to look up the model via get_llm().
        output_schema: A Pydantic BaseModel class (not an instance).

    Returns:
        A bound LLM ready for .invoke(messages) → Pydantic object,
        or None if structured output is not supported by this model.
    """
    try:
        llm = get_llm(agent_name, model_override=model_override)
        return llm.with_structured_output(output_schema, method="json_schema")
    except Exception as exc:
        logger.warning(
            "[%s] Structured output not supported (model=%s): %s — will use fallback",
            agent_name,
            _resolve_model(agent_name=agent_name, model_override=model_override),
            exc,
        )
        return None
