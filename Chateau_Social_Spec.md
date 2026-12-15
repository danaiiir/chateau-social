# Chateau Social — Project Spec (Step 1)

AI Instagram content planner for **Chateau**, a fine-dining restaurant.

## 1. Locked decisions

| Topic | Decision |
|---|---|
| Plan length | 1 month, 2 posts/week → **8 posts** |
| Input | 10–60 restaurant photos per run + target month (e.g. December 2026) + optional notes |
| Orchestration | Python code (FastAPI backend, agent with native Gemini function calling) |
| LLM (text + vision) | Gemini API **free tier** via a Google AI Studio key; a current Flash model, set in `GEMINI_MODEL` (copy the exact ID from AI Studio, since model names change) |
| Embeddings | `gemini-embedding-001` (free tier) |
| Vector store + DB | Postgres + pgvector |
| Frontend | React (Vite) |
| Hosting (later) | AWS: S3, EC2 (Docker Compose), Secrets Manager, IAM role, CloudWatch |

Note: on the free tier, Google may use the prompts to improve its products. Only use photos the restaurant is happy to share.

## 2. User and outcome

- **User:** Chateau's social media manager or agency.
- **Outcome for one run:**
  1. 8 selected photos, each with a score and a reason; rejected photos with the reason
  2. A 3-column Instagram grid preview in posting order
  3. A 4-week calendar, 2 posts per week (default Tue and Fri evenings, configurable)
  4. A caption and hashtags for each post, with the knowledge-base sources used
  5. A monthly strategy: target audience, events and occasions, goals and KPIs, sources
  6. Review flags wherever the app is uncertain or data is missing

## 3. Pipeline (the agent's tools, in order)

1. `validate_upload`: file type (jpg/png/webp/heic), max 10 MB each, 10–60 files, and that the files open as images
2. `analyze_quality` (OpenCV, no LLM): sharpness (variance of Laplacian), exposure (brightness histogram), resolution, near-duplicates (perceptual hash). Rejects clear failures. **Only the top ~20 photos go on to Gemini**, which keeps the run inside free-tier limits.
3. `describe_photo` (Gemini vision): structured JSON per photo — category, dish guess, aesthetic score (1–10), composition notes, mood, colours, issues, confidence
4. `search_knowledge_base` (RAG over pgvector): brand voice, menu, events calendar, personas, Instagram guidelines. Returns text chunks with their source file and section.
5. `get_events_for_month`: events and occasions in the target month (from the events document)
6. `select_and_order_feed`: picks 8 photos, balances categories (dishes, drinks, interior, people/details), avoids two similar shots side by side, matches photos to events
7. `write_captions`: caption + hashtags for each post, citing the sources used; flags any dish not found in the menu
8. `write_strategy`: monthly summary with sources
9. `validate_output`: Pydantic schema; caption ≤ 2,200 characters; ≤ 30 hashtags (target 8–15); no banned brand words; every date falls inside the target month; every post has at least one source

## 4. Review / failure rules

| Situation | Behaviour |
|---|---|
| Fewer than 8 photos pass quality | Return the plan with the photos that passed, status `needs_review`, and say how many are missing |
| Photo confidence < 0.6, or dish not in menu | Flag the post for review; the caption avoids naming the dish |
| Non-restaurant photo | Reject with the reason |
| Gemini 429 or timeout | Retry with backoff (3 attempts), then status `failed` with a clear message |
| Output fails schema validation | One repair attempt, then `needs_review` |

## 5. Data model (Pydantic, simplified)

- `PhotoAnalysis`: id, filename, sharpness, exposure, duplicate_of, category, dish_guess, aesthetic_score, confidence, issues[], selected, reject_reason
- `Post`: order, photo_id, publish_at, caption, hashtags[], target_event, sources[], review_flags[]
- `Strategy`: month, audience[], events[], goals[], kpis[], content_pillars[], sources[]
- `Run`: id, status (`processing` / `completed` / `needs_review` / `failed`), created_at, photos[], posts[], strategy, flags[], errors[]

## 6. API

- `POST /api/runs`: multipart photos + `month` + optional `notes` → returns `run_id`
- `GET /api/runs/{id}`: status and the full result
- `GET /api/runs/{id}/photos/{photo_id}`: photo (from S3 in production)
- `GET /api/health`

## 7. Repo layout

```
chateau-social/
  backend/
    app/
      main.py            # FastAPI routes
      agent.py           # agent loop + tool registry
      tools/             # quality.py, vision.py, rag.py, planner.py, validate.py
      models.py          # Pydantic schemas
      config.py          # env vars
    tests/
    Dockerfile
  frontend/              # React (Vite)
  knowledge_base/        # brand_voice.md, menu.md, events.md, personas.md, instagram_guidelines.md
  eval/                  # test photo sets, results, prompt_log.md
  infra/                 # AWS notes, teardown script
  docker-compose.yml
  .env.example
  README.md
```

## 8. Demo scenarios (acceptance)

1. **Success:** 25 good photos, December 2026 → 8 posts, Christmas and New Year's Eve targeted, captions cite sources, status `completed`
2. **Review:** 12 photos, mostly blurry or dark → fewer than 8 selected, status `needs_review`, flags shown
3. **Failure:** a PDF renamed .jpg, or a forced API error → clear error message in the UI
