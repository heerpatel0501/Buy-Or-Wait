# Buy or Wait? Solution

This directory contains the AI-powered financial agent to solve the "Buy or Wait?" task.

## Architecture: Hybrid AI + Deterministic Financial Engine

1. **Authentication & Authorization (`code/auth.py`, `code/security.py`):** Argon2id password verification against hashed user records and explicit IDOR ownership checks.
2. **Data Loading (`code/data_loader.py`):** Strict `user_id` scoping that includes both request-level and user-level messages/images.
3. **AI Extraction Layer (`code/llm.py`):** Uses `gemini-2.5-flash` strictly to extract structured facts (`ExtractedFact`) from untrusted messages (English/Indonesian) and images. Retries transient errors, caches to `.llm_cache.json`, and tracks real token usage in `token_usage.json`.
4. **Conflict Resolver (`code/resolver.py`):** Applies problem-statement precedence rules and normalizes legacy/LLM fact types (`amendment`, `modify_amount`, `delay`, `cancellation`, `end_income`, `add_income`, `percentage_change`, `settlement`, etc.).
5. **Financial State Layer (`code/state.py`):** Reconstructs recurring expenses by category (no rotating-description double-counting), detects ended/seasonal/gig income streams, projects confirmed future salary forward, preserves pending debits dated `<= request_date`, ignores pending credits, and converts foreign currencies per event using exact dated rates.
6. **Simulator, Solver, Optimizer & Verifier:** Pure `Decimal` 90-day daily simulation, exact integer-cent binary search, `max_installment_months` enforcement, strict 6-priority ranking, and fail-closed verification with human-readable explanations (`code/explanation.py`).

## Setup

```bash
pip install -r requirements.txt
```

Create `.env` in the repository root (copy from `.env.example`):
```bash
GEMINI_API_KEY=your_api_key_here
```

## Running Batch Evaluation

```bash
python main.py                  # Full dataset (uses Gemini for messages/images)
python main.py --no-llm         # Deterministic engine only (no API calls)
python main.py --samples --no-llm --output sample_pred.csv
python code/main.py             # Equivalent wrapper
```

## Running the Web UI

```bash
streamlit run code/app.py
```

Default seeded accounts (`user_01`, `user_26`) use the password from `SAFEPAY_DEMO_PASSWORD` (defaults to `SafePay2026!` hashed with Argon2id).
