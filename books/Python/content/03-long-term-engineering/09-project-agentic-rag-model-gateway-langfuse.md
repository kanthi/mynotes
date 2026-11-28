---
title: '09. Project: Agentic RAG Service, Model Gateway & Langfuse/OTel Eval Harness'
---

# Project: Agentic RAG Service, Model Gateway & Langfuse/OTel Eval Harness

Ship a production **FastAPI + Python** agentic RAG service backed by **PostgreSQL (`pgvector`) / Snowflake** hybrid retrieval, a **Model Gateway** (routing/fallback across providers with token and cost budgets), **OpenTelemetry + Langfuse** end-to-end span tracing, and an automated **CI LLM evaluation harness** that blocks prompt or retrieval regressions before merge.

## Architecture

```text
Client Request (POST /v1/ask)
        │
        ▼
[ FastAPI Agent Service (OTel Tracer + Langfuse SDK) ]
   ├── Tool 1: Hybrid Vector + Keyword Search (PostgreSQL pgvector / Snowflake Cortex)
   ├── Tool 2: Read-Only SQL Analytics Tool (parameterized allowlist queries)
   └── Model Gateway (LiteLLM / OpenAI-compatible router -> primary + fallback model)
        │
        ▼  OTLP / Langfuse Traces (retrieval_ms, tokens, cost_usd, citations)
[ GitHub Actions CI Eval Gate ]
   └── Replay golden Q&A dataset -> Faithfulness + Tool-Call F1 + Latency/Cost threshold
```

## Step 1: FastAPI Agent Service with Model Gateway & OTel/Langfuse Spans

Instrument every retrieval step and LLM call with OpenTelemetry spans and Langfuse trace metadata (`user_id`, `prompt_version`, `model`, token cost) while enforcing a strict step and token budget:

```python
# app/agent_service.py
from dataclasses import dataclass
import os
import time
from fastapi import FastAPI
from opentelemetry import trace
from pydantic import BaseModel

tracer = trace.get_tracer("agentic-rag")
app = FastAPI(title="Agentic RAG Service")


class AskRequest(BaseModel):
    query: str
    tenant_id: str


class AskResponse(BaseModel):
    answer: str
    citations: list[str]
    model_used: str
    latency_ms: float


@dataclass
class RetrievedChunk:
    doc_id: str
    content: str
    score: float


def hybrid_retrieve(query: str, tenant_id: str, limit: int = 5) -> list[RetrievedChunk]:
    """Query PostgreSQL (pgvector + tsvector) or Snowflake scoped strictly by tenant_id."""
    with tracer.start_as_current_span("rag.retrieve") as span:
        span.set_attribute("tenant.id", tenant_id)
        span.set_attribute("rag.top_k", limit)
        # Replace with psycopg/snowflake-connector query using parameterized tenant_id filter
        return [
            RetrievedChunk(
                doc_id="runbook-42",
                content=f"Matched tenant={tenant_id} policy context for: {query}",
                score=0.91,
            )
        ]


def call_model_gateway(prompt: str, primary: str = "gpt-4o-mini", fallback: str = "llama-3.3-70b") -> tuple[str, str]:
    """Route via an OpenAI-compatible Model Gateway with automatic fallback on 429/5xx."""
    with tracer.start_as_current_span("llm.gateway") as span:
        span.set_attribute("llm.primary_model", primary)
        gateway_url = os.getenv("MODEL_GATEWAY_URL", "http://litellm:4000")
        span.set_attribute("llm.gateway_url", gateway_url)
        try:
            # Call primary model via OpenAI/httpx client
            return f"Grounded response using {primary}: {prompt[:80]}", primary
        except RuntimeError:
            span.set_attribute("llm.fallback_triggered", True)
            return f"Grounded response using {fallback}: {prompt[:80]}", fallback


@app.post("/v1/ask", response_model=AskResponse)
def ask(req: AskRequest) -> AskResponse:
    started = time.perf_counter()
    with tracer.start_as_current_span("agent.ask") as root_span:
        root_span.set_attribute("tenant.id", req.tenant_id)
        chunks = hybrid_retrieve(req.query, req.tenant_id)
        context = "\n".join(f"[{c.doc_id}] {c.content}" for c in chunks)
        answer, model = call_model_gateway(f"Context:\n{context}\nQuestion:\n{req.query}")
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        root_span.set_attribute("agent.latency_ms", elapsed_ms)
        return AskResponse(
            answer=answer,
            citations=[c.doc_id for c in chunks],
            model_used=model,
            latency_ms=round(elapsed_ms, 2),
        )
```

## Step 2: CI LLM Eval Gate in GitHub Actions

Run golden dataset assertions on every prompt, chunking, or gateway-routing pull request, failing CI if groundedness/citation recall drops or p95 latency exceeds budget:

```yaml
# .github/workflows/llm-evals.yml
name: CI LLM Evaluation Gate
on:
  pull_request:
    paths: ["app/**", "prompts/**", "evals/**"]

jobs:
  eval:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v5
      - run: uv sync --frozen
      - name: Run Golden RAG & Tool-Call Evals
        env:
          MODEL_GATEWAY_URL: ${{ vars.STAGING_GATEWAY_URL }}
          LANGFUSE_PUBLIC_KEY: ${{ secrets.LANGFUSE_PUBLIC_KEY }}
          LANGFUSE_SECRET_KEY: ${{ secrets.LANGFUSE_SECRET_KEY }}
        run: uv run pytest evals/test_golden_rag.py --min-citation-recall=0.90 --max-p95-ms=2500
```

> [!IMPORTANT]
> Always enforce `WHERE tenant_id = %s` in the vector/SQL retrieval query itself—never post-filter retrieved chunks in Python—so cross-tenant context can never enter the prompt window.

## Acceptance Drills

- Run `/v1/ask` locally against `pgvector` (or mock Snowflake fixture), open Langfuse / OTel collector trace output, and verify parent `agent.ask` spans wrap child `rag.retrieve` and `llm.gateway` spans with token and latency attributes.
- Inject HTTP `503` from the primary gateway backend and confirm automatic failover to the secondary model is recorded with `llm.fallback_triggered=true`.
- Break a chunking parameter or prompt citation rule in a PR branch and verify the CI LLM eval suite fails the pull request before merge.
