"""Deterministic, structure-aware Local RAG V2 chunk construction."""

from __future__ import annotations

import hashlib
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence


def _value(item: Any, *names: str, default: Any = None) -> Any:
    for name in names:
        if isinstance(item, Mapping) and name in item:
            return item[name]
        if hasattr(item, name):
            return getattr(item, name)
    return default


@dataclass
class DocumentBlock:
    text: str
    page: Optional[int] = None
    block_id: str = ""
    block_type: str = "paragraph"
    heading: str = ""
    section_path: List[str] = field(default_factory=list)


def layout_to_block(layout: Any, index: int = 0) -> Optional[DocumentBlock]:
    """Normalize known DocMind object/dict shapes without inventing metadata."""

    text = _value(
        layout,
        "markdown_content",
        "markdownContent",
        "text",
        "content",
        default="",
    )
    text = str(text or "").strip()
    if not text:
        return None
    raw_page = _value(
        layout, "page", "page_num", "pageNum", "page_number", "pageNumber"
    )
    try:
        page = int(raw_page) if raw_page is not None else None
    except (TypeError, ValueError):
        page = None
    block_id = str(
        _value(layout, "id", "layout_id", "layoutId", "block_id", "blockId", default=index)
    )
    block_type = str(
        _value(layout, "type", "layout_type", "layoutType", default="paragraph")
    ).lower()
    heading = str(_value(layout, "heading", "title", default="") or "").strip()
    section_path = _value(layout, "section_path", "sectionPath", default=[])
    if isinstance(section_path, str):
        section_path = [part.strip() for part in section_path.split("/") if part.strip()]
    elif not isinstance(section_path, Sequence):
        section_path = []
    return DocumentBlock(
        text=text,
        page=page,
        block_id=block_id,
        block_type=block_type,
        heading=heading,
        section_path=[str(value) for value in section_path if value],
    )


class StructureAwareChunker:
    """Chunk within blocks/sections and retain deterministic structural context."""

    HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
    SENTENCE_END = re.compile(r"(?<=[。！？.!?；;])\s*|\n+")

    def __init__(self, max_chars: int = 800, overlap_chars: int = 80):
        if max_chars < 128:
            raise ValueError("max_chars must be at least 128")
        if overlap_chars < 0 or overlap_chars >= max_chars:
            raise ValueError("overlap_chars must be between 0 and max_chars")
        self.max_chars = max_chars
        self.overlap_chars = overlap_chars

    def build_chunks(
        self,
        blocks: Iterable[DocumentBlock | Mapping[str, Any]],
        *,
        document_id: str,
        knowledge_base_id: str,
        user_id: str,
        filename: str,
        file_type: str = "",
        document_title: str = "",
    ) -> List[Dict[str, Any]]:
        normalized: List[DocumentBlock] = []
        for index, block in enumerate(blocks):
            value = block if isinstance(block, DocumentBlock) else layout_to_block(block, index)
            if value and value.text.strip():
                normalized.append(value)

        title = document_title.strip() or filename
        heading_stack: List[str] = []
        drafts: List[Dict[str, Any]] = []
        for block in normalized:
            block_sections = list(block.section_path)
            block_heading = block.heading
            pieces = self._structural_pieces(block.text, block.block_type)
            for piece_type, text, heading_level in pieces:
                if piece_type == "heading":
                    level = max(1, heading_level or 1)
                    heading_stack = heading_stack[: level - 1]
                    heading_stack.append(text)
                    block_heading = text
                    continue
                section_path = block_sections or list(heading_stack)
                preserve = block.block_type in {"table", "tableblock"}
                for part in self._split_text(text, preserve=preserve):
                    original = part.strip()
                    if not original:
                        continue
                    current_heading = block_heading or (section_path[-1] if section_path else "")
                    retrieval_lines = [f"Document: {title}"]
                    if section_path:
                        retrieval_lines.append(f"Section: {' > '.join(section_path)}")
                    elif current_heading:
                        retrieval_lines.append(f"Section: {current_heading}")
                    if block.page is not None:
                        retrieval_lines.append(f"Page: {block.page}")
                    retrieval_content = "\n".join(retrieval_lines) + "\n\n" + original
                    content_hash = hashlib.sha256(original.encode("utf-8")).hexdigest()
                    section_key = " > ".join(section_path) or current_heading or "root"
                    parent_section_id = "section_" + hashlib.sha256(
                        f"{document_id}|{section_key}".encode("utf-8")
                    ).hexdigest()[:20]
                    drafts.append({
                        "document_id": str(document_id),
                        "knowledge_base_id": str(knowledge_base_id),
                        "user_id": str(user_id),
                        "filename": filename,
                        "file_type": file_type,
                        "page_start": block.page,
                        "page_end": block.page,
                        "heading": current_heading,
                        "section_path": section_path,
                        "original_content": original,
                        "retrieval_content": retrieval_content,
                        "content_hash": content_hash,
                        "parent_section_id": parent_section_id,
                        "block_id": block.block_id,
                    })

        namespace = self._document_namespace(document_id)
        for index, draft in enumerate(drafts):
            draft["chunk_index"] = index
            draft["chunk_id"] = str(uuid.uuid5(
                namespace, f"{index}|{draft['content_hash']}|{draft['block_id']}"
            ))
        for index, draft in enumerate(drafts):
            draft["previous_chunk_id"] = drafts[index - 1]["chunk_id"] if index else ""
            draft["next_chunk_id"] = drafts[index + 1]["chunk_id"] if index + 1 < len(drafts) else ""
        return drafts

    @staticmethod
    def _document_namespace(document_id: str) -> uuid.UUID:
        try:
            return uuid.UUID(str(document_id))
        except ValueError:
            return uuid.uuid5(uuid.NAMESPACE_URL, f"local-rag-document:{document_id}")

    def _structural_pieces(self, text: str, block_type: str):
        if block_type in {"table", "tableblock"}:
            return [("content", text, None)]
        pieces = []
        buffer: List[str] = []
        for line in text.splitlines():
            match = self.HEADING.match(line.strip())
            if match:
                if buffer:
                    pieces.append(("content", "\n".join(buffer), None))
                    buffer = []
                pieces.append(("heading", match.group(2).strip(), len(match.group(1))))
            else:
                buffer.append(line)
        if buffer:
            pieces.append(("content", "\n".join(buffer), None))
        return pieces or [("content", text, None)]

    def _split_text(self, text: str, *, preserve: bool = False) -> List[str]:
        value = text.strip()
        if not value or len(value) <= self.max_chars or preserve:
            return [value] if value else []
        sentences = [item.strip() for item in self.SENTENCE_END.split(value) if item.strip()]
        if not sentences:
            sentences = [value]
        chunks: List[str] = []
        current = ""
        for sentence in sentences:
            if len(sentence) > self.max_chars:
                if current:
                    chunks.append(current)
                    current = ""
                start = 0
                while start < len(sentence):
                    chunks.append(sentence[start:start + self.max_chars])
                    start += max(1, self.max_chars - self.overlap_chars)
                continue
            candidate = (current + "\n" + sentence).strip() if current else sentence
            if len(candidate) <= self.max_chars:
                current = candidate
            else:
                chunks.append(current)
                overlap = current[-self.overlap_chars:] if self.overlap_chars else ""
                current = (overlap + "\n" + sentence).strip()
        if current:
            chunks.append(current)
        return chunks
