"""Step 1 — screenshot or text in, structured JobPost out."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

from app.config import settings
from app.core.llm import Spend, parse_structured
from app.pipeline.prompts import EXTRACT_SYSTEM
from app.schemas.job_post import JobPost

_MEDIA_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}

# Magic bytes, so a mislabelled extension does not produce a 400 from the API.
_MAGIC = [
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
]


def _media_type(path: Path, data: bytes) -> str:
    for prefix, mime in _MAGIC:
        if data.startswith(prefix):
            return mime
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    suffix = path.suffix.lower()
    if suffix in _MEDIA_TYPES:
        return _MEDIA_TYPES[suffix]
    raise ValueError(
        f"{path.name}: not a PNG, JPEG, GIF or WebP image. "
        "Screenshot it again, or paste the post text instead."
    )


def extract_from_text(text: str, *, spend: Spend | None = None) -> JobPost:
    """Extract from pasted post text."""
    if not text.strip():
        raise ValueError("Empty post text.")
    content = (
        "Here is the text of a post, pasted by the candidate. Extract it.\n\n"
        "<post>\n" + text.strip() + "\n</post>"
    )
    return parse_structured(
        step="extract",
        system=EXTRACT_SYSTEM,
        content=content,
        output_model=JobPost,
        effort=settings.apply_effort_extract,
        spend=spend,
    )


def extract_from_images(
    paths: list[Path], *, note: str | None = None, spend: Spend | None = None
) -> JobPost:
    """Extract from one or more screenshots of the same post.

    Several images are treated as one post — useful when a long post needs two
    screenshots to capture, which is the common case on a phone.
    """
    if not paths:
        raise ValueError("No images given.")

    blocks: list[dict[str, Any]] = []
    for path in paths:
        data = path.read_bytes()
        if not data:
            raise ValueError(f"{path.name} is empty.")
        blocks.append(
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": _media_type(path, data),
                    "data": base64.standard_b64encode(data).decode("utf-8"),
                },
            }
        )

    instruction = (
        f"{'These screenshots are' if len(paths) > 1 else 'This screenshot is'} of one "
        "hiring post. Extract it. Read every address character by character."
    )
    if note:
        instruction += f"\n\nThe candidate added this note: {note}"
    blocks.append({"type": "text", "text": instruction})

    return parse_structured(
        step="extract",
        system=EXTRACT_SYSTEM,
        content=blocks,
        output_model=JobPost,
        effort=settings.apply_effort_extract,
        spend=spend,
    )


def extract(
    source: str | Path | list[Path], *, note: str | None = None, spend: Spend | None = None
) -> JobPost:
    """Dispatch on what the caller handed us: text, one path, or several paths."""
    if isinstance(source, list):
        return extract_from_images(source, note=note, spend=spend)
    if isinstance(source, Path):
        return extract_from_images([source], note=note, spend=spend)

    candidate = Path(source)
    # A short string that names a readable file is a path; anything else is post text.
    if len(source) < 400 and "\n" not in source and candidate.is_file():
        return extract_from_images([candidate], note=note, spend=spend)
    return extract_from_text(source, spend=spend)
