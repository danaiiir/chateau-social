"""Knowledge-base chunking (no API, no database needed)."""
from app.config import settings
from app.rag.chunking import chunk_markdown, load_chunks

SAMPLE = """---
source_id: demo
title: Demo Doc
---

# Demo Doc

## First section
Some text that is long enough to be kept as a chunk of its own.

## Second
### 1. Sub item
Details about the sub item, also long enough to be kept.

## Tiny
x
"""


def test_front_matter_sections_and_labels():
    chunks = chunk_markdown(SAMPLE, default_source="fallback")
    labels = [c.label for c in chunks]
    assert labels == ["demo > First section", "demo > Second > Sub item"]   # "Tiny" skipped, numbering removed
    assert chunks[0].content.startswith("Document: Demo Doc\nSection: First section")
    assert "source_id" not in chunks[0].content                            # front matter not embedded


def test_real_knowledge_base_has_expected_sections():
    labels = [c.label for c in load_chunks(settings.knowledge_base_dir)]
    assert {c.split(" > ")[0] for c in labels} == {
        "brand_voice", "events_calendar", "instagram_guidelines", "menu", "personas"}
    assert any("Lamb with Kozani Saffron" in l for l in labels)
    assert any(l == "events_calendar > January 2027" for l in labels)