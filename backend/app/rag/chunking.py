"""Split the knowledge-base Markdown files into sections ("chunks") for RAG.

One chunk = one heading section, labelled "source_id > H2 > H3", so every search
hit can be shown as a clear source, e.g. "menu > Winter Tasting Menu > Lamb with Kozani Saffron".
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

MIN_CHARS = 40       # skip near-empty sections
MAX_CHARS = 1500     # split longer sections by paragraph


@dataclass
class Chunk:
    source_id: str
    section: str
    content: str     # text that gets embedded (includes document + section titles for context)

    @property
    def label(self) -> str:
        return f"{self.source_id} > {self.section}"


def parse_front_matter(text: str) -> tuple[dict, str]:
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.S)
    if not m:
        return {}, text
    meta = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    return meta, text[m.end():]


def _split_long(body: str) -> list[str]:
    if len(body) <= MAX_CHARS:
        return [body]
    parts, cur = [], ""
    for para in re.split(r"\n\s*\n", body):
        if cur and len(cur) + len(para) > MAX_CHARS:
            parts.append(cur.strip())
            cur = ""
        cur += para + "\n\n"
    if cur.strip():
        parts.append(cur.strip())
    return parts


def chunk_markdown(text: str, default_source: str) -> list[Chunk]:
    meta, body = parse_front_matter(text)
    source_id = meta.get("source_id", default_source)
    title = meta.get("title", source_id)

    chunks: list[Chunk] = []
    h2 = h3 = None
    buf: list[str] = []

    def flush():
        content = "\n".join(buf).strip()
        buf.clear()
        if len(content) < MIN_CHARS:
            return
        section = " > ".join(x for x in (h2, h3) if x) or "Overview"
        for i, part in enumerate(_split_long(content)):
            name = section if i == 0 else f"{section} (part {i + 1})"
            chunks.append(Chunk(source_id, name, f"Document: {title}\nSection: {name}\n\n{part}"))

    for line in body.splitlines():
        if line.startswith("# "):            # document title: not a section
            continue
        m2 = re.match(r"^##\s+(.+)", line)
        m3 = re.match(r"^###\s+(.+)", line)
        if m3:
            flush()
            h3 = re.sub(r"^\d+\.\s*", "", m3.group(1)).strip()
        elif m2:
            flush()
            h2, h3 = m2.group(1).strip(), None
        else:
            buf.append(line)
    flush()
    return chunks


def load_chunks(kb_dir: Path) -> list[Chunk]:
    chunks: list[Chunk] = []
    for path in sorted(kb_dir.glob("*.md")):
        chunks.extend(chunk_markdown(path.read_text(encoding="utf-8"), default_source=path.stem))
    return chunks