"""FastAPI backend for Chateau Social.

Run locally (from the backend folder):  uvicorn app.main:app --reload
Interactive API docs:                    http://localhost:8000/docs
"""
from __future__ import annotations

import logging
import shutil
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps
from pydantic import BaseModel

from . import db
from .config import REPO_DIR, settings
from .agent.schedule import parse_month
from .models import AnalysisResult, KBSearchResult, RunResult
from . import review
from .pipeline import run_pipeline
from .rag import store as kb
from .tools.analysis import run_analysis

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("chateau")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings.uploads_dir.mkdir(parents=True, exist_ok=True)
    try:
        db.init_db()
        kb.index_knowledge_base()      # only embeds sections that are new or changed
    except Exception as exc:  # noqa: BLE001
        log.warning("Startup: database or knowledge base not ready: %s", exc)
    yield


app = FastAPI(title="Chateau Social API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],   # Vite dev server (Step 8)
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health():
    database = db.check_db()
    kb_files = sorted(p.name for p in settings.knowledge_base_dir.glob("*.md"))
    return {
        "status": "ok" if database["ok"] else "degraded",
        "database": database,
        "gemini": {"api_key_set": bool(settings.gemini_api_key), "model": settings.gemini_model},
        "knowledge_base": kb_files,
    }


@app.post("/api/analyze", response_model=AnalysisResult)
def analyze(
    files: list[UploadFile] = File(..., description="Restaurant photos (jpg, png, webp, heic)"),
    quality_only: bool = Query(False, description="Skip Gemini, run only the OpenCV checks"),
):
    """Step 4 test endpoint: upload photos, get quality + vision analysis per photo."""
    if not settings.min_photos <= len(files) <= settings.max_photos:
        raise HTTPException(
            status_code=422,
            detail=f"Upload between {settings.min_photos} and {settings.max_photos} photos (got {len(files)}).",
        )
    run_id = uuid.uuid4().hex[:12]
    run_dir = settings.uploads_dir / run_id
    run_dir.mkdir(parents=True)
    paths: list[Path] = []
    for i, f in enumerate(files):
        safe = Path(f.filename or f"photo_{i}").name                # no path traversal
        dest = run_dir / f"{i + 1:02d}_{safe}"
        with dest.open("wb") as out:
            shutil.copyfileobj(f.file, out)
        paths.append(dest)

    result = run_analysis(paths, quality_only=quality_only, run_id=run_id)
    db.save_run(run_id, result.status, result.model_dump(mode="json"))
    log.info("run %s: %s, %d candidates, %d vision calls", run_id, result.status,
             result.candidates, result.vision_calls)
    return result


@app.post("/api/kb/reindex")
def kb_reindex():
    """Re-read knowledge_base/*.md and embed new or changed sections."""
    try:
        return kb.index_knowledge_base()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"Indexing failed: {exc}")


@app.get("/api/kb/search", response_model=KBSearchResult)
def kb_search(
    q: str = Query(..., min_length=3, description="Question or topic"),
    k: int = Query(4, ge=1, le=10),
    source: list[str] | None = Query(None, description="Limit to sources, e.g. menu, events_calendar"),
):
    try:
        return kb.search(q, k=k, sources=source)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail=f"Search failed: {exc}")

# ------------------------------------------------------------------ full runs (Step 6b)
def _save_uploads(run_id: str, files: list[UploadFile]) -> list[Path]:
    run_dir = settings.uploads_dir / run_id
    run_dir.mkdir(parents=True)
    paths = []
    for i, f in enumerate(files):
        safe = Path(f.filename or f"photo_{i}").name                 # no path traversal
        dest = run_dir / f"{i + 1:02d}_{safe}"
        with dest.open("wb") as out:
            shutil.copyfileobj(f.file, out)
        paths.append(dest)
    return paths


def _run_in_background(paths: list[Path], month: str, run_id: str) -> None:
    try:
        run_pipeline(paths, month, run_id)
    except Exception as exc:  # noqa: BLE001 — never leave a run stuck in "processing"
        log.exception("run %s crashed", run_id)
        failed = RunResult(run_id=run_id, month=month, status="failed", errors=[f"run crashed: {exc}"])
        db.save_run(run_id, "failed", failed.model_dump(mode="json"), month=month)


@app.post("/api/runs", status_code=202)
def create_run(
    background: BackgroundTasks,
    files: list[UploadFile] = File(..., description="Restaurant photos (jpg, png, webp, heic)"),
    month: str = Form(..., description="Month to plan, e.g. 2027-01"),
):
    """Start a full run (analysis -> plan -> captions -> strategy). Poll GET /api/runs/{run_id}."""
    try:
        parse_month(month)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if not settings.min_photos <= len(files) <= settings.max_photos:
        raise HTTPException(status_code=422,
                            detail=f"Upload between {settings.min_photos} and {settings.max_photos} photos (got {len(files)}).")
    if not db.check_db()["ok"]:
        raise HTTPException(status_code=503, detail="Database is not available - start it with: docker compose up -d db")

    run_id = uuid.uuid4().hex[:12]
    paths = _save_uploads(run_id, files)
    queued = RunResult(run_id=run_id, month=month, status="processing")
    db.save_run(run_id, "processing", queued.model_dump(mode="json"), month=month)
    background.add_task(_run_in_background, paths, month, run_id)
    return {"run_id": run_id, "status": "processing", "poll": f"/api/runs/{run_id}"}


@app.get("/api/runs")
def runs(limit: int = Query(20, ge=1, le=100)):
    return db.list_runs(limit)


@app.get("/api/runs/{run_id}", response_model=RunResult)
def get_run(run_id: str):
    result = db.get_run(run_id)
    if result is None:
        raise HTTPException(status_code=404, detail="run not found")
    run = RunResult.model_validate(result)
    if review.recheck_captions(run):          # stored checks may be from older rules
        db.save_run(run.run_id, run.status, run.model_dump(mode="json"), month=run.month)
    return run


# ------------------------------------------------------------------ photos (with thumbnails)
def _load_run(run_id: str) -> RunResult:
    data = db.get_run(run_id)
    if data is None:
        raise HTTPException(status_code=404, detail="run not found")
    return RunResult.model_validate(data)


@app.get("/api/runs/{run_id}/photos/{filename}")
def get_photo(run_id: str, filename: str, w: int | None = Query(None, ge=64, le=2048)):
    """A photo of a run. ?w=480 returns a cached JPEG thumbnail (fast grids)."""
    name = Path(filename).name
    path = settings.uploads_dir / Path(run_id).name / name
    if not path.is_file():                                   # runs started from a folder (scripts)
        run = _load_run(run_id)
        known = {p.filename for p in run.analysis.photos} if run.analysis else set()
        path = Path(run.photo_dir) / name
        if name not in known or not path.is_file():
            raise HTTPException(status_code=404, detail="photo not found")
    if not w:
        return FileResponse(path)
    thumb = settings.data_dir / "thumbs" / f"{Path(run_id).name}_{w}_{name}.jpg"
    if not thumb.is_file():
        thumb.parent.mkdir(parents=True, exist_ok=True)
        with Image.open(path) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            im.thumbnail((w, w * 2))
            im.save(thumb, "JPEG", quality=82)
    return FileResponse(thumb, media_type="image/jpeg")


# ------------------------------------------------------------------ human review (Step 7)
class PostUpdate(BaseModel):
    caption: str | None = None
    hashtags: list[str] | None = None
    approved: bool | None = None


class TodoUpdate(BaseModel):
    done: bool


def _save(run: RunResult) -> RunResult:
    db.save_run(run.run_id, run.status, run.model_dump(mode="json"), month=run.month)
    return run


@app.patch("/api/runs/{run_id}/posts/{order}", response_model=RunResult)
def edit_post(run_id: str, order: int, body: PostUpdate):
    """Edit a caption/hashtags (re-checked against the brand rules) or approve a post."""
    run = _load_run(run_id)
    try:
        review.update_post(run, order, caption=body.caption, hashtags=body.hashtags, approved=body.approved)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return _save(run)


@app.patch("/api/runs/{run_id}/todo/{index}", response_model=RunResult)
def edit_todo(run_id: str, index: int, body: TodoUpdate):
    run = _load_run(run_id)
    try:
        review.set_todo(run, index, body.done)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return _save(run)


# ------------------------------------------------------------------ built frontend (production)
_dist = REPO_DIR / "frontend" / "dist"
if _dist.is_dir():
    app.mount("/", StaticFiles(directory=_dist, html=True), name="frontend")
