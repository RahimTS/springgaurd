"""
A2A AgentCard definitions for all SpringGuard AI agents.

KEY A2A CONCEPT â€” What is an AgentCard?
  An AgentCard is a digital business card for an agent. In the A2A protocol
  (Google / Linux Foundation), each agent runs as its own service and publishes
  its card at /.well-known/agent.json. Clients fetch this URL to discover:
    - WHAT the agent can do (skills)
    - HOW to reach it (url)
    - WHAT formats it accepts/produces (input_modes, output_modes)
    - WHAT features it supports (capabilities: streaming, push_notifications)

  In our single-process architecture, all agents share one FastAPI server.
  We implement A2A cards here for TWO purposes:
    1. Discovery: the /api/v1/a2a/discover endpoint lets the UI (or other
       agents) browse all available specialist agents and their skills.
    2. Cross-talk: the skill tags drive skill-based agent discovery â€”
       "which agent knows about N+1 queries?" â†’ find by tag "n+1".

WHY THIS MATTERS FOR INTERVIEWS:
  Being able to say "we implement A2A agent cards for discovery while using
  LangGraph for orchestration" shows you understand that these are
  complementary, not competing. LangGraph = WHAT runs and WHEN.
  A2A = WHO is available and WHAT they can do.

We use the official a2a-sdk types (a2a.types.AgentCard etc.) to stay
protocol-compliant. The SDK was published by Google and is now under the
Linux Foundation's A2A working group.
"""

from a2a.types import AgentCapabilities, AgentCard, AgentSkill


def get_agent_cards(base_url: str = "http://localhost:5477") -> dict[str, AgentCard]:
    """
    Build AgentCards for all SpringGuard AI agents.

    Args:
        base_url: The URL where this FastAPI server is running.
                  Each card's `url` field points to the agent's A2A endpoint.

    Returns:
        Dict mapping agent_name â†’ AgentCard.
    """
    # A2A AgentCapabilities: tracks what the agent supports.
    # streaming=False: we use sync invoke, not streaming (Production adds SSE).
    # push_notifications=False: we don't push results to webhooks (Production).
    # state_transition_history=True: LangGraph tracks state transitions.
    base_capabilities = AgentCapabilities(
        streaming=False,
        push_notifications=False,
        state_transition_history=True,
    )

    return {
        "supervisor": AgentCard(
            name="Supervisor Agent",
            description=(
                "Analyzes Spring Boot code structure and routes to relevant specialist agents. "
                "Uses a fast/cheap model for classification, not deep analysis."
            ),
            version="1.0.0",
            url=f"{base_url}/api/v1/a2a/agents/supervisor",
            skills=[
                AgentSkill(
                    id="code_routing",
                    name="Code Analysis Routing",
                    description=(
                        "Analyzes Java code structure to determine which specialist agents "
                        "are relevant. Selects a minimal subset to reduce cost and noise."
                    ),
                    tags=["routing", "classification", "orchestration", "supervisor"],
                    examples=[
                        "Which agents should review this @RestController?",
                        "Route this JPA repository to the right specialists",
                    ],
                ),
            ],
            capabilities=base_capabilities,
            default_input_modes=["text/plain"],
            default_output_modes=["application/json"],
        ),

        "jpa_transaction": AgentCard(
            name="JPA & Transaction Agent",
            description=(
                "Detects JPA/Hibernate anti-patterns and @Transactional misuse "
                "in Spring Boot applications. Uses Claude Sonnet for deep Hibernate reasoning."
            ),
            version="1.0.0",
            url=f"{base_url}/api/v1/a2a/agents/jpa_transaction",
            skills=[
                AgentSkill(
                    id="jpa_review",
                    name="JPA & Hibernate Review",
                    description=(
                        "Finds N+1 queries, fetch strategy problems (EAGER on @OneToMany), "
                        "entity lifecycle issues, cascade misuse, missing projections."
                    ),
                    tags=["jpa", "hibernate", "n+1", "entity", "lazy-loading", "fetch-strategy", "cascade"],
                    examples=[
                        "Review this JPA repository for N+1 queries",
                        "Check FetchType usage on entity relationships",
                    ],
                ),
                AgentSkill(
                    id="transaction_review",
                    name="Transaction Boundary Review",
                    description=(
                        "Finds @Transactional on private methods (proxy bypass), "
                        "self-invocation (this.method()), propagation pitfalls, "
                        "checked exceptions not triggering rollback."
                    ),
                    tags=["transaction", "spring-proxy", "rollback", "propagation", "self-invocation"],
                    examples=[
                        "Check @Transactional placement",
                        "Find transaction proxy bypass issues",
                    ],
                ),
            ],
            capabilities=AgentCapabilities(
                streaming=False,
                push_notifications=False,
                state_transition_history=True,
            ),
            default_input_modes=["text/plain"],
            default_output_modes=["application/json"],
        ),

        "concurrency": AgentCard(
            name="Concurrency Agent",
            description=(
                "Detects thread-safety issues in Spring Boot singleton beans: "
                "shared mutable state, @Async pitfalls, missing optimistic locking."
            ),
            version="1.0.0",
            url=f"{base_url}/api/v1/a2a/agents/concurrency",
            skills=[
                AgentSkill(
                    id="thread_safety_review",
                    name="Thread Safety Review",
                    description=(
                        "Finds shared mutable state in @Service singletons, "
                        "thread-unsafe objects (HashMap, SimpleDateFormat), "
                        "and race conditions."
                    ),
                    tags=["thread-safety", "singleton", "mutable-state", "race-condition", "concurrent-hashmap"],
                    examples=[
                        "Review this service for thread-safety issues",
                        "Check for shared mutable state in Spring beans",
                    ],
                ),
                AgentSkill(
                    id="async_review",
                    name="Async & Scheduling Review",
                    description=(
                        "Finds @Async void methods with no error handling, "
                        "@Scheduled without distributed locks, missing @Version."
                    ),
                    tags=["async", "scheduled", "optimistic-locking", "version", "completable-future"],
                    examples=[
                        "Check @Async error handling",
                        "Find @Scheduled methods without distributed locks",
                    ],
                ),
            ],
            capabilities=base_capabilities,
            default_input_modes=["text/plain"],
            default_output_modes=["application/json"],
        ),

        "api_design": AgentCard(
            name="API Design Agent",
            description=(
                "Reviews REST API design quality: DTO usage, validation, "
                "pagination, error handling, HTTP semantics."
            ),
            version="1.0.0",
            url=f"{base_url}/api/v1/a2a/agents/api_design",
            skills=[
                AgentSkill(
                    id="rest_design_review",
                    name="REST Design Review",
                    description=(
                        "Finds entity exposure (no DTOs), missing @Valid, "
                        "unbounded collections, wrong HTTP verbs, no error handler."
                    ),
                    tags=["rest", "dto", "validation", "pagination", "error-handling", "http-semantics"],
                    examples=[
                        "Review this @RestController for design issues",
                        "Check if entities are exposed directly",
                    ],
                ),
            ],
            capabilities=base_capabilities,
            default_input_modes=["text/plain"],
            default_output_modes=["application/json"],
        ),

        "security": AgentCard(
            name="Security Agent",
            description=(
                "Reviews Spring Security configuration and common vulnerabilities: "
                "auth gaps, injection risks, hardcoded secrets."
            ),
            version="1.0.0",
            url=f"{base_url}/api/v1/a2a/agents/security",
            skills=[
                AgentSkill(
                    id="security_scan",
                    name="Security Vulnerability Scan",
                    description=(
                        "Finds missing auth annotations, SQL injection via native queries, "
                        "hardcoded secrets, CSRF misconfiguration, exposed actuators."
                    ),
                    tags=["auth", "injection", "secrets", "csrf", "actuator", "owasp", "spring-security"],
                    examples=[
                        "Check this endpoint for missing authorization",
                        "Find hardcoded credentials",
                    ],
                ),
            ],
            capabilities=base_capabilities,
            default_input_modes=["text/plain"],
            default_output_modes=["application/json"],
        ),

        "test_quality": AgentCard(
            name="Test Quality Agent",
            description=(
                "Identifies test coverage gaps and anti-patterns, especially for "
                "issues found by other agents. Supports cross-talk to target gaps precisely."
            ),
            version="1.0.0",
            url=f"{base_url}/api/v1/a2a/agents/test_quality",
            skills=[
                AgentSkill(
                    id="coverage_analysis",
                    name="Test Coverage Analysis",
                    description=(
                        "Finds missing tests for critical paths, integration test gaps, "
                        "@DataJpaTest misuse, and tests without proper rollback."
                    ),
                    tags=["testing", "coverage", "integration-test", "junit", "mockito", "data-jpa-test"],
                    examples=[
                        "What tests are missing for this service?",
                        "Check test coverage for JPA repositories",
                    ],
                ),
                AgentSkill(
                    id="cross_talk_tests",
                    name="Cross-Talk Test Gap Analysis",
                    description=(
                        "Given findings from other agents, suggests specific tests "
                        "that would catch those production issues."
                    ),
                    tags=["cross-talk", "test-gap", "coverage-gap", "targeted-testing"],
                    examples=[
                        "Given this N+1 finding, what tests would catch it?",
                        "Suggest tests for the @Transactional issues found",
                    ],
                ),
            ],
            capabilities=base_capabilities,
            default_input_modes=["text/plain"],
            default_output_modes=["application/json"],
        ),

        "synthesizer": AgentCard(
            name="Synthesizer Agent",
            description=(
                "Merges and deduplicates findings from all specialist agents. "
                "Cross-references related issues and produces an executive summary."
            ),
            version="1.0.0",
            url=f"{base_url}/api/v1/a2a/agents/synthesizer",
            skills=[
                AgentSkill(
                    id="finding_synthesis",
                    name="Finding Deduplication & Synthesis",
                    description=(
                        "Removes duplicate findings across agents, sorts by severity, "
                        "adds cross-references, and writes an executive summary."
                    ),
                    tags=["synthesis", "deduplication", "prioritization", "summary"],
                    examples=[
                        "Deduplicate and prioritize these findings from 5 agents",
                        "Write an executive summary of the code review",
                    ],
                ),
            ],
            capabilities=base_capabilities,
            default_input_modes=["application/json"],
            default_output_modes=["application/json"],
        ),
    }

