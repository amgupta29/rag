"""
Single source of truth for the LLM used across the backend.

Switch providers by setting two env vars — no code changes needed:

  LLM_PROVIDER=google_genai   LLM_MODEL=gemini-2.5-flash     (default)
  LLM_PROVIDER=anthropic      LLM_MODEL=claude-3-5-sonnet-20241022
  LLM_PROVIDER=openai         LLM_MODEL=gpt-4o
  LLM_PROVIDER=groq           LLM_MODEL=llama-3.3-70b-versatile

Each provider reads its API key from the standard LangChain env var:
  google_genai → GOOGLE_API_KEY   (GEMINI_API_KEY is bridged automatically below)
  anthropic    → ANTHROPIC_API_KEY
  openai       → OPENAI_API_KEY
  groq         → GROQ_API_KEY

Graph calls are traced in Langfuse via the per-request callback handler
(see app/observability/tracing.py).
"""

import os
from langchain.chat_models import init_chat_model

# Bridge GEMINI_API_KEY → GOOGLE_API_KEY so existing .env.keys works without
# renaming the key. When switching to another provider just add its key instead.
if not os.getenv("GOOGLE_API_KEY") and os.getenv("GEMINI_API_KEY"):
    os.environ["GOOGLE_API_KEY"] = os.environ["GEMINI_API_KEY"]

# Extra kwargs forwarded to the provider constructor.
# For google_genai: disable extended "thinking" mode — RAG generation is
# context extraction, not deep reasoning. Thinking adds 10-25s overhead
# on analytical queries. Set THINKING_BUDGET=1024 in .env to re-enable.
_provider = os.getenv("LLM_PROVIDER", "google_genai")
_extra: dict = {}
if _provider == "google_genai":
    _budget = int(os.getenv("THINKING_BUDGET", "0"))
    _extra["thinking_budget"] = _budget

llm = init_chat_model(
    model=os.getenv("LLM_MODEL", "gemini-2.5-flash"),
    model_provider=_provider,
    temperature=0,
    **_extra,
)
