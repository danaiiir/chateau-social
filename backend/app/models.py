"""Pydantic schemas shared by the tools, the API and the frontend."""
from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------- quality (OpenCV)
class QualityReport(BaseModel):
    """Objective, model-free checks for one file."""

    photo_id: str
    filename: str
    sha256: str = ""
    valid: bool = True
    width: int = 0
    height: int = 0
    sharpness: float = 0.0          # Laplacian variance of the sharpest regions (higher = sharper)
    brightness: float = 0.0         # mean luminance 0-255
    dark_pct: float = 0.0           # % pixels almost black
    bright_pct: float = 0.0         # % pixels blown out
    quality_score: float = 0.0      # 0-100, combined
    dhash: str = ""
    duplicate_of: Optional[str] = None
    passed: bool = False
    issues: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------- vision (Gemini)
class PhotoCategory(str, Enum):
    dish = "dish"
    dessert = "dessert"
    drink = "drink"
    interior = "interior"
    table_setting = "table_setting"
    chef_kitchen = "chef_kitchen"
    guests_dining = "guests_dining"
    other = "other"


class VisionItem(BaseModel):
    """What Gemini returns for one photo. No numeric constraints here on purpose:
    Gemini's response_schema does not support them, we clamp values in code."""

    photo_id: str
    is_restaurant_content: bool
    category: PhotoCategory
    description: str
    dish_guess: Optional[str] = None
    menu_match: Optional[str] = None   # exact menu item name, or null
    menu_match_evidence: list[str] = Field(default_factory=list)   # visual cues that prove the match
    aesthetic_score: float             # 1-10
    brand_fit: float                   # 1-10
    mood: str
    dominant_colors: list[str]
    issues: list[str]
    confidence: float                  # 0-1


class VisionBatch(BaseModel):
    items: list[VisionItem]


# ---------------------------------------------------------------- combined
class PhotoAnalysis(BaseModel):
    photo_id: str
    filename: str
    quality: QualityReport
    vision: Optional[VisionItem] = None
    final_score: float = 0.0           # 0-100
    status: str = "rejected"           # candidate | rejected | review | quality_ok (quality-only runs)
    reject_reason: Optional[str] = None
    review_flags: list[str] = Field(default_factory=list)


class AnalysisResult(BaseModel):
    run_id: str
    total: int
    passed_quality: int
    sent_to_vision: int
    candidates: int
    vision_calls: int
    cache_hits: int
    photos: list[PhotoAnalysis]
    errors: list[str] = Field(default_factory=list)
    status: str = "completed"          # completed | needs_review | failed

# ---------------------------------------------------------------- knowledge base (RAG)
class KBHit(BaseModel):
    source_id: str
    section: str
    content: str
    score: float                       # cosine similarity 0-1


class KBSearchResult(BaseModel):
    query: str
    found: bool
    hits: list[KBHit]
    message: str
    best_score: float = 0.0

# ---------------------------------------------------------------- monthly plan (agent)
class PlanPost(BaseModel):
    order: int                          # 1 = first post of the month
    publish_at: str                     # ISO datetime, Europe/Athens
    photo_id: str
    filename: str
    category: str
    target_event: str
    rationale: str
    sources: list[str] = Field(default_factory=list)
    review_flags: list[str] = Field(default_factory=list)
    # filled in by the caption writer (Step 6b)
    caption: str = ""
    hashtags: list[str] = Field(default_factory=list)
    caption_sources: list[str] = Field(default_factory=list)
    caption_issues: list[str] = Field(default_factory=list)
    # human review (Step 7)
    approved: bool = False
    edited: bool = False


class AgentStep(BaseModel):
    step: int
    tool: str
    args: dict = Field(default_factory=dict)
    summary: str = ""


class MonthPlan(BaseModel):
    month: str
    status: str = "completed"           # completed | needs_review | failed
    posts: list[PlanPost] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    content_gaps: list[str] = Field(default_factory=list)   # what the team should still shoot/decide
    used_fallback: bool = False
    trace: list[AgentStep] = Field(default_factory=list)
    model_calls: int = 0


# ---------------------------------------------------------------- captions + strategy (Step 6b)
class CaptionDraft(BaseModel):
    order: int
    caption: str
    hashtags: list[str]
    sources_used: list[str]


class CaptionBatch(BaseModel):
    items: list[CaptionDraft]


class AudienceTarget(BaseModel):
    persona: str
    why: str


class StrategyDraft(BaseModel):
    summary: str
    audiences: list[AudienceTarget]
    events: list[str]
    goals: list[str]
    kpis: list[str]
    content_pillars: list[str]
    sources_used: list[str]


class Strategy(StrategyDraft):
    month: str
    todo: list[str] = Field(default_factory=list)          # content gaps + review items, added by code
    todo_done: list[int] = Field(default_factory=list)     # indexes of to-do items a human marked done
    issues: list[str] = Field(default_factory=list)


class RunResult(BaseModel):
    run_id: str
    month: str
    status: str = "processing"           # processing | completed | needs_review | approved | failed
    stage: str = ""                      # progress text while processing
    photo_dir: str = ""                  # where the run's photos are stored
    created_at: str = ""
    finished_at: str = ""
    analysis: Optional[AnalysisResult] = None
    plan: Optional[MonthPlan] = None
    strategy: Optional[Strategy] = None
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    model_calls: int = 0
