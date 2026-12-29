from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class TextChunk:
    text: str
    start: int
    end: int
    heading: str | None = None


HEADING_RE = re.compile(r"^(#{1,6})\s+(.+)$", re.MULTILINE)


def _normalize(text: str) -> str:
    return re.sub(r"\r\n?", "\n", text).strip()


def chunk_text(text: str, chunk_size: int = 700, overlap: int = 120) -> list[TextChunk]:
    """Split markdown-like text into overlapping chunks, preferring paragraph boundaries."""
    cleaned = _normalize(text)
    if not cleaned:
        return []

    sections: list[tuple[str | None, str, int]] = []
    matches = list(HEADING_RE.finditer(cleaned))
    if not matches:
        sections.append((None, cleaned, 0))
    else:
        if matches[0].start() > 0:
            preamble = cleaned[: matches[0].start()].strip()
            if preamble:
                sections.append((None, preamble, 0))
        for index, match in enumerate(matches):
            start = match.start()
            end = matches[index + 1].start() if index + 1 < len(matches) else len(cleaned)
            heading = match.group(2).strip()
            body = cleaned[start:end].strip()
            sections.append((heading, body, start))

    chunks: list[TextChunk] = []
    for heading, section, section_start in sections:
        if len(section) <= chunk_size:
            chunks.append(
                TextChunk(
                    text=section,
                    start=section_start,
                    end=section_start + len(section),
                    heading=heading,
                )
            )
            continue

        paragraphs = re.split(r"\n{2,}", section)
        buffer = ""
        buffer_start = section_start
        cursor = section_start
        for paragraph in paragraphs:
            paragraph = paragraph.strip()
            if not paragraph:
                cursor += 2
                continue
            candidate = f"{buffer}\n\n{paragraph}".strip() if buffer else paragraph
            if len(candidate) <= chunk_size:
                if not buffer:
                    buffer_start = cursor
                buffer = candidate
            else:
                if buffer:
                    chunks.append(
                        TextChunk(
                            text=buffer,
                            start=buffer_start,
                            end=buffer_start + len(buffer),
                            heading=heading,
                        )
                    )
                    overlap_text = buffer[-overlap:] if overlap else ""
                    buffer = f"{overlap_text}\n\n{paragraph}".strip() if overlap_text else paragraph
                    buffer_start = max(section_start, cursor - len(overlap_text))
                else:
                    for offset in range(0, len(paragraph), max(chunk_size - overlap, 1)):
                        piece = paragraph[offset : offset + chunk_size]
                        chunks.append(
                            TextChunk(
                                text=piece,
                                start=cursor + offset,
                                end=cursor + offset + len(piece),
                                heading=heading,
                            )
                        )
                    buffer = ""
            cursor += len(paragraph) + 2
        if buffer:
            chunks.append(
                TextChunk(
                    text=buffer,
                    start=buffer_start,
                    end=buffer_start + len(buffer),
                    heading=heading,
                )
            )
    return chunks
