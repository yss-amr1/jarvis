"""Turn one source file into text + summary (local models only)."""
from __future__ import annotations

import asyncio
import io
import json
from dataclasses import dataclass, field
from pathlib import Path

from jarvis.nightly.scrub import scrub_secrets

SUMMARY_PROMPT = ("Summarize the following content in at most 3 sentences for a personal memory index. "
                  "Mention names, dates, amounts and topics. Plain text only.\n\n")
IMAGE_PROMPT = ("Describe this image in 2-4 sentences for a personal memory index: what it shows, the setting, "
                "people or objects, and transcribe any visible text exactly. Plain text only.")


@dataclass
class Extracted:
    title: str
    text: str
    summary: str
    tags: list[str] = field(default_factory=list)


def extract_document_text(path: Path, max_chars: int = 200_000) -> str:
    ext = path.suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader
        reader = PdfReader(str(path))
        text = "\n".join((p.extract_text() or "") for p in reader.pages[:40])
    elif ext == ".docx":
        import docx
        text = "\n".join(p.text for p in docx.Document(str(path)).paragraphs)
    elif ext == ".xlsx":
        import openpyxl
        wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
        rows = []
        for ws in wb.worksheets:
            rows.append(f"# {ws.title}")
            for row in ws.iter_rows(max_row=200, values_only=True):
                rows.append(" | ".join("" if v is None else str(v) for v in row))
        text = "\n".join(rows)
    elif ext == ".pptx":
        from pptx import Presentation
        text = "\n".join(sh.text_frame.text for slide in Presentation(str(path)).slides
                         for sh in slide.shapes if sh.has_text_frame)
    else:
        text = path.read_text(encoding="utf-8", errors="replace")
    return text[:max_chars]


def parse_transcript(path: Path, max_chars: int = 400_000) -> str:
    """Claude Code JSONL -> 'User:/Assistant:' lines; text blocks only (no tools, no thinking); scrubbed."""
    out: list[str] = []
    with path.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(rec, dict) or rec.get("type") not in ("user", "assistant"):
                continue
            content = (rec.get("message") or {}).get("content")
            if isinstance(content, str):
                parts = [content]
            elif isinstance(content, list):
                parts = [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
            else:
                parts = []
            text = " ".join(p.strip() for p in parts if p and p.strip())
            if text:
                out.append(f"{'User' if rec['type'] == 'user' else 'Assistant'}: {text}")
    return scrub_secrets("\n".join(out)[:max_chars])[0]


def _image_bytes(path: Path) -> bytes:
    from PIL import Image
    try:
        import pillow_heif
        pillow_heif.register_heif_opener()
    except ImportError:
        pass
    with Image.open(path) as im:
        im = im.convert("RGB")
        im.thumbnail((1024, 1024))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=85)
        return buf.getvalue()


def make_extractor(cfg, ollama, transcriber_factory=None):
    n = cfg.nightly
    state = {"transcriber": None}

    async def summarize(text: str, limit: int = 6000) -> str:
        return await ollama.generate(n.text_model, SUMMARY_PROMPT + text[:limit])

    async def extract(item) -> Extracted:
        p = item.path
        if item.kind == "image":
            img = await asyncio.to_thread(_image_bytes, p)
            desc = await ollama.generate(n.vision_model, IMAGE_PROMPT, images=[img])
            return Extracted(p.name, desc, desc, ["image"])
        if item.kind == "transcript":
            text = await asyncio.to_thread(parse_transcript, p)
            summary = await summarize(text, 12000) if text else "Empty session."
            return Extracted(f"Claude Code session {p.stem[:8]}", text, summary, ["claude-code"])
        if item.kind == "audio":
            if state["transcriber"] is None and transcriber_factory:
                state["transcriber"] = transcriber_factory()
            tr = state["transcriber"]

            def transcribe() -> str:  # faster-whisper segments are lazy: consume them in the worker thread
                segments, _ = tr.model.transcribe(str(p), language="en", beam_size=1)
                return " ".join(s.text.strip() for s in segments)
            text = await asyncio.to_thread(transcribe)
            return Extracted(p.name, text, await summarize(text) if text else "No speech.", ["audio"])
        text = scrub_secrets(await asyncio.to_thread(extract_document_text, p))[0]
        summary = await summarize(text) if text.strip() else "No extractable text."
        return Extracted(p.name, text, summary, ["document", p.suffix.lower().lstrip(".")])
    return extract
