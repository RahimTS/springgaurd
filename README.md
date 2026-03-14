# SpringGuard AI

[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-0f766e.svg)](#quick-start)
[![FastAPI](https://img.shields.io/badge/framework-fastapi-059669.svg)](#tech-stack)
[![LangGraph](https://img.shields.io/badge/orchestration-langgraph-1d4ed8.svg)](#architecture)
[![Docker Ready](https://img.shields.io/badge/deployment-docker-1f2937.svg)](#quick-start)
[![License: MIT](https://img.shields.io/badge/license-MIT-111827.svg)](LICENSE)

**Multi-agent Spring Boot code review platform** with supervisor routing, parallel specialist agents, cross-talk enrichment, and live SSE observability.

SpringGuard AI flags production-grade issues such as N+1 queries, transaction boundary mistakes, concurrency hazards in singleton services, API design flaws, and test coverage gaps.

![Dashboard review in progress](docs/screenshot-review.png)

---

## Why It Stands Out

- **Specialized agents** instead of a single generic reviewer
- **Parallel fan-out/fan-in orchestration** for lower latency
- **Cross-talk pass** where agents leverage each other's findings
- **Per-agent model assignment** (cost/capability tuning)
- **Pydantic structured outputs** with robust JSON fallback
- **SSE streaming dashboard** for real-time execution visibility
- **A2A discovery endpoints** for capability introspection

## Architecture

```text
Code Input
   |
Supervisor (routes selected specialists)
   |
Parallel Specialists
  |- JPA + Transaction
  |- Concurrency
  |- API Design
  |- Security
  |- Test Quality
   |
Cross-Talk Router (conditional fan-out)
  |- Test Quality XT
  |- Concurrency XT
   |
Synthesizer (dedupe + prioritize + summarize)
```

## Tech Stack

| Layer | Technology | Why |
|---|---|---|
| API | FastAPI + SSE | Async API with real-time streaming events |
| Orchestration | LangGraph | Conditional routing, parallel execution, state reducers |
| LLM Access | OpenRouter | One API for multi-model orchestration |
| Output Safety | Pydantic | Structured output validation + typed schemas |
| Agent Discovery | A2A-style cards | Capability metadata and skill-based discovery |
| Tooling | uv + ruff + ty | Fast package/runtime/lint/type-check workflow |
| Deployment | Docker + Compose | Reproducible one-command startup |

## Quick Start

### Prerequisites

- Python 3.12+ or Docker
- OpenRouter API key: <https://openrouter.ai/keys>

### Option A: Docker (recommended)

```bash
git clone https://github.com/YOUR_USERNAME/springguard.git
cd springguard
cp .env.example .env
# add OPENROUTER_API_KEY in .env
docker compose up --build
```

Open:
- Dashboard: <http://localhost:8000/>
- API docs: <http://localhost:8000/docs>

### Option B: Local

```bash
git clone https://github.com/YOUR_USERNAME/springguard.git
cd springguard
cp .env.example .env
# add OPENROUTER_API_KEY in .env
uv sync
uv run uvicorn app.main:app --reload
```

## API Endpoints

| Method | Path | Description |
|---|---|---|
| POST | `/api/v1/review` | Full review (blocking response) |
| POST | `/api/v1/review/stream` | SSE streaming review events |
| GET | `/api/v1/a2a/discover` | Discover all agent cards |
| GET | `/api/v1/a2a/agents/{name}` | Agent card by name |
| GET | `/api/v1/a2a/discover/skill/{tag}` | Discover agents by skill tag |
| GET | `/api/v1/models` | Model assignments |
| GET | `/api/v1/graph/info` | Graph topology |
| GET | `/health` | Liveness |
| GET | `/ready` | Readiness |

## Findings Coverage

| Agent | Focus |
|---|---|
| JPA + Transaction | N+1 queries, transaction proxy boundary issues |
| Concurrency | Shared mutable state, async pitfalls, optimistic locking risks |
| API Design | DTO leakage, missing validation, pagination and semantics |
| Security | Authorization gaps, unsafe patterns, secret exposure |
| Test Quality | Coverage gaps and weak testing strategy |
| Cross-Talk Agents | Combined multi-agent risk patterns |

## Configuration

- Core config: `app/config.py`
- Env template: `.env.example`
- Optional request-level model override in `POST /api/v1/review` via `"model"`

Example assignments:

```python
model_assignments = {
    "supervisor": "google/gemini-2.5-flash",
    "jpa_transaction": "anthropic/claude-sonnet-4",
    "concurrency": "anthropic/claude-sonnet-4",
    "api_design": "google/gemini-2.5-pro",
    "security": "meta-llama/llama-4-maverick",
    "test_quality": "deepseek/deepseek-chat",
    "synthesizer": "anthropic/claude-sonnet-4",
}
```

## Project Structure

```text
springguard/
├── app/
│   ├── main.py
│   ├── config.py
│   ├── api/
│   │   ├── routes.py
│   │   └── sse.py
│   ├── agents/
│   │   ├── graph.py
│   │   ├── state.py
│   │   ├── base.py
│   │   ├── schemas.py
│   │   ├── supervisor.py
│   │   ├── synthesizer.py
│   │   └── ... specialist/cross-talk nodes
│   ├── a2a/
│   │   ├── cards.py
│   │   ├── registry.py
│   │   └── crosstalk.py
│   └── llm/
│       ├── openrouter.py
│       ├── models.py
│       └── json_utils.py
├── static/
│   └── index.html
├── Dockerfile
├── docker-compose.yml
├── .env.example
└── uv.lock
```

## Verification

```bash
curl http://localhost:8000/health
curl http://localhost:8000/ready
curl http://localhost:8000/api/v1/models
curl http://localhost:8000/api/v1/graph/info

curl -s -X POST http://localhost:8000/api/v1/review \
  -H "Content-Type: application/json" \
  -d '{"code": "@Service public class X { }"}'

curl -s -N -X POST http://localhost:8000/api/v1/review/stream \
  -H "Content-Type: application/json" \
  -d '{"code": "@Service public class X { }"}'
```

## License

MIT. See [LICENSE](LICENSE).
