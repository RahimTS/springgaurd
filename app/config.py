"""
Central configuration for SpringGuard AI.

WHY pydantic-settings: It validates all env vars at startup with type safety.
If OPENROUTER_API_KEY is missing, the app crashes immediately with a clear error
instead of failing silently on the first API call. This "fail fast" pattern saves
hours of debugging in production.

All other modules import `settings` from here â€” never use os.getenv() elsewhere.
"""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed config loaded from .env at startup.

    Adding a new env var? Add it here AND in .env.example.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        case_sensitive=False,
    )

    # App metadata and server defaults
    app_name: str = "SpringGuard AI"
    app_version: str = "0.1.0"
    debug: bool = False
    api_prefix: str = "/api/v1"
    port: int = 8000

    # OpenRouter â€” required, no default so startup fails if missing
    openrouter_api_key: str

    # OpenRouter is OpenAI-compatible; just swap the base_url
    openrouter_base_url: str = "https://openrouter.ai/api/v1"

    # Default model used when no model is specified in a request
    default_model: str = "anthropic/claude-sonnet-4"

    # Model assignments for each future agent (Structured output will wire these up).
    # Each agent is matched to a model by capability and cost trade-off:
    #   - supervisor: fast + cheap (Gemini Flash) for routing decisions
    #   - jpa_transaction / concurrency: deep reasoning (Claude Sonnet)
    #   - api_design: large context + best reasoning (Gemini Pro)
    #   - security: fast open-source model (Llama 4)
    #   - test_quality: cost-efficient (DeepSeek)
    #   - report_synthesizer: coherent long output (Claude Sonnet)
    model_assignments: dict[str, str] = {
        "supervisor": "google/gemini-2.5-flash",       # Fast + cheap â€” just routing
        "jpa_transaction": "google/gemini-2.5-flash",  # Deep Hibernate reasoning
        "concurrency": "google/gemini-2.5-flash",      # Complex pattern matching
        "api_design": "google/gemini-2.5-flash",       # Structural + context analysis
        "security": "google/gemini-2.5-flash",         # Well-documented OWASP patterns
        "test_quality": "deepseek/deepseek-chat",      # Cost-effective, good at tests
        "synthesizer": "deepseek/deepseek-chat",       # Synthesis + final report
    }


# Module-level singleton â€” import this, never instantiate Settings() yourself.
# Using a plain singleton (not lru_cache) so it loads once at import time and
# crashes at startup if config is invalid â€” exactly what we want.
settings = Settings()

