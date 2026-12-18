# Chateau Social

An AI content planner for **Chateau**, a fine-dining restaurant in Thessaloniki. Upload the restaurant's
photos and pick a month: the app checks every photo, selects 8 for the Instagram feed, schedules them
(2 posts a week), writes the captions and drafts the monthly marketing strategy, all grounded in the
restaurant's own knowledge base. A person reviews, edits and approves everything before publishing.

> Course project: an AI workflow with its own frontend, tool-calling agent, retrieval (RAG), validation
> and evaluation. Restaurant data in `knowledge_base/` is demo content.

## What it does

1. **Checks the photos**: sharpness, exposure, resolution and duplicates in code (OpenCV); then Gemini
   vision describes each photo and scores aesthetics and brand fit. Off-brand and non-restaurant photos
   are rejected with a reason.
2. **Plans the month**: an agent with 6 tools reads the events calendar, searches the knowledge base for
   audiences and grid rules, picks 8 photos and assigns each to an event or the monthly theme.
3. **Writes captions and strategy**: captions in the brand voice with hashtags and sources; a strategy
   with audiences, occasions, goals, KPIs and content pillars.
4. **Shows what is missing**: content gaps (e.g. "no truffle photo for truffle season"), timing problems
   and unconfirmed dishes become a to-do list instead of being guessed.
5. **Review in the app**: Instagram grid preview, calendar, editable captions (re-checked on save),
   approvals and the to-do list. A plan is "Approved" when every post and to-do is done.

## Architecture

```mermaid
flowchart LR
    UI["React frontend<br/>upload, feed preview,<br/>calendar, review"] -->|REST /api| API["FastAPI"]
    API --> P["Pipeline (background run)"]
    P --> Q["1. Quality tool<br/>OpenCV"]
    Q --> V["2. Vision tool<br/>Gemini, batched + cached"]
    V --> A["3. Planning agent<br/>Gemini function calling"]
    A -->|tools| T["events, KB search,<br/>candidates, slots,<br/>check + submit plan"]
    T --> KB[("pgvector<br/>knowledge base")]
    A --> W["4. Caption + strategy writer<br/>Gemini JSON"]
    W --> G["Code checks<br/>brand rules, grounding,<br/>sources, timing"]
    G --> DB[("Postgres<br/>runs")]
    API --> DB
```

| Step | Where | What keeps it honest |
|---|---|---|
| Photo quality | `app/tools/quality.py` | Region sharpness (keeps shallow depth-of-field shots), low-key aware exposure, dHash duplicates |
| Vision | `app/tools/vision.py` | Strict JSON schema; menu matches need visual evidence and human confirmation |
| Knowledge base | `app/rag/` | Section-level chunks with source labels; below a calibrated score (0.62) the answer is "no information" |
| Agent | `app/agent/planner.py`, `tools.py` | `submit_plan` rejects posts after their event, unknown sources, repeated categories, and events the photo does not show |
| Writer | `app/agent/writer.py`, `grounding.py` | Captions may only mention menu ingredients the photo shows; banned words, emoji, hashtag and length rules; one automatic rewrite, then human review |
| Review | `app/review.py`, `frontend/` | Edits are re-checked; approval is blocked while a caption fails |

## Tech stack

- **Gemini API (free tier)**: `gemini-3.5-flash-lite` for vision, agent and writing (500 requests/day),
  `gemini-embedding-001` for RAG. Free tier, multimodal, native function calling and JSON schemas.
- **FastAPI + Pydantic**: typed API and schemas shared by every step.
- **OpenCV / Pillow**: free, deterministic checks before any paid or rate-limited model call.
- **Postgres + pgvector**: one database for runs and embeddings.
- **React + Vite**: the review interface.
- **Docker Compose**: database locally; app + database on EC2.
- **AWS**: EC2, IAM, Secrets Manager, CloudWatch Logs, Systems Manager.

A run uses about 8 Gemini requests: photo descriptions are cached by file hash, so re-runs only pay for
planning and writing.

## Run it locally

Requirements: Python 3.11+, Node 20+, Docker Desktop, a free API key from
[Google AI Studio](https://aistudio.google.com).

```bash
# 1. configuration
cp .env.example .env          # then set GEMINI_API_KEY (and model IDs if they differ)

# 2. Python environment
python -m venv .venv
.venv\Scripts\activate        # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r backend/requirements.txt

# 3. database
docker compose up -d db

# 4. API  (indexes the knowledge base on start)
cd backend
uvicorn app.main:app --reload --port 8001

# 5. frontend  (new terminal)
cd frontend
npm install
npm run dev                   # http://localhost:5173
```

Or from the command line, without the frontend:

```bash
cd backend
python -m scripts.run_month ../test_photos --month 2027-01
```

Test photos are not in the repository: see [`test_photos/README.md`](test_photos/README.md).

## Tests and evaluation

```bash
cd backend
python -m pytest -q                                   # 42 tests, no API key needed (fake Gemini)
python -m scripts.analyze_folder ../test_photos       # photo analysis vs eval/labels.csv
python -m scripts.eval_rag                            # retrieval: 12 answerable + 4 unanswerable questions
```

| Evaluation | Result |
|---|---|
| Photo selection vs human labels (45 photos) | 33/33 agreement on clear select/reject cases |
| Retrieval | 16/16 (right section found; unanswerable questions return "no information") |
| Agent rules (January) | No post after its event; timing and missing-content gaps reported |
| Caption grounding | 5/8 grounded in v1, 8/8 after adding the photo-grounding check |

Every prompt and threshold change, with the reason and the measured effect, is recorded in
[`eval/prompt_log.md`](eval/prompt_log.md). Raw results are in `eval/results/`.

## Deployment (AWS)

Production runs on one EC2 instance (t3.small, Amazon Linux 2023) with Docker Compose: one container
serves the API and the built frontend on port 80, a second runs Postgres + pgvector.

- **Secrets Manager** holds the Gemini key; the app reads it through the instance's **IAM role**
  (the role can only read that secret and write its logs).
- **CloudWatch Logs** collects the container logs (`/chateau-social`).
- **Security group** allows HTTP from the owner's IP only; no SSH (Session Manager instead).
- About **$24/month** always on (about $0.80/day), less when the instance is stopped between demos.

Step-by-step guide, cost estimate and teardown: [`docs/DEPLOY_AWS.md`](docs/DEPLOY_AWS.md).
Files: `Dockerfile`, `docker-compose.prod.yml`, `infra/`.

## Known limitations

- A vision model cannot know whether a dish is really Chateau's: menu matches are always flagged for
  human confirmation.
- The retrieval threshold separates relevant from irrelevant questions by a small margin (0.636 vs 0.608).
- Captions can still contain small sensory flourishes not visible in the photo (e.g. "floral notes").
- The knowledge base covers December 2026 to March 2027; other months are planned without events and
  report the gap.
- Gemini free-tier limits (requests per minute/day) apply; the app waits and retries on rate limits.

## Project structure

```
backend/
  app/
    main.py              API routes
    pipeline.py          full run: analysis -> plan -> captions -> strategy
    review.py            human edits and approvals
    tools/               quality (OpenCV), vision (Gemini), analysis
    rag/                 chunking + pgvector store
    agent/               schedule, tools, planner, writer, grounding
  scripts/               run_month, plan_month, analyze_folder, eval_rag, index_kb
  tests/                 42 pytest tests
frontend/                React + Vite app
knowledge_base/          brand voice, menu, events, personas, Instagram guidelines
eval/                    labels, prompt log, results
infra/                   EC2 user data, update script, IAM policy
docs/DEPLOY_AWS.md       AWS deployment guide
Dockerfile               production image (frontend build + API)
docker-compose.yml       local database
docker-compose.prod.yml  production (EC2)
```
