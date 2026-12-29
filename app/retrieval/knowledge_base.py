from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import asdict, dataclass
from pathlib import Path

from app.config import Settings
from app.llm.client import LLMClient, LLMError
from app.retrieval.bm25 import BM25Index
from app.retrieval.chunker import chunk_text
from app.retrieval.vector_store import VectorStore

logger = logging.getLogger(__name__)

SUPPORTED_SUFFIXES = {".md", ".txt", ".rst"}


@dataclass
class KnowledgeDocument:
    doc_id: str
    title: str
    source: str
    content: str


@dataclass
class KnowledgeChunk:
    chunk_id: str
    doc_id: str
    title: str
    source: str
    heading: str | None
    text: str


@dataclass
class RetrievedChunk:
    chunk_id: str
    doc_id: str
    title: str
    source: str
    heading: str | None
    text: str
    score: float
    retriever: str

    def citation(self) -> dict[str, str | float | None]:
        return {
            "chunk_id": self.chunk_id,
            "title": self.title,
            "source": self.source,
            "heading": self.heading,
            "score": round(self.score, 4),
        }


class KnowledgeBase:
    """Loads support articles, chunks them, and retrieves relevant passages."""

    def __init__(self, settings: Settings, llm: LLMClient) -> None:
        self.settings = settings
        self.llm = llm
        self.documents: list[KnowledgeDocument] = []
        self.chunks: list[KnowledgeChunk] = []
        self.bm25 = BM25Index()
        self.vectors = VectorStore(settings.index_dir / "vectors.json")
        self._chunk_by_id: dict[str, KnowledgeChunk] = {}

    @property
    def chunk_count(self) -> int:
        return len(self.chunks)

    def _doc_id(self, source: str) -> str:
        return hashlib.sha1(source.encode("utf-8")).hexdigest()[:12]

    def _chunk_id(self, doc_id: str, index: int, text: str) -> str:
        digest = hashlib.sha1(f"{doc_id}:{index}:{text}".encode("utf-8")).hexdigest()[:10]
        return f"{doc_id}-{index}-{digest}"

    def load_documents(self) -> list[KnowledgeDocument]:
        directory = self.settings.knowledge_dir
        directory.mkdir(parents=True, exist_ok=True)
        documents: list[KnowledgeDocument] = []
        for path in sorted(directory.rglob("*")):
            if not path.is_file() or path.suffix.lower() not in SUPPORTED_SUFFIXES:
                continue
            content = path.read_text(encoding="utf-8")
            title = path.stem.replace("-", " ").replace("_", " ").title()
            for line in content.splitlines():
                if line.startswith("# "):
                    title = line[2:].strip()
                    break
            relative = str(path.relative_to(directory)).replace("\\", "/")
            documents.append(
                KnowledgeDocument(
                    doc_id=self._doc_id(relative),
                    title=title,
                    source=relative,
                    content=content,
                )
            )
        self.documents = documents
        return documents

    def rebuild_chunks(self) -> None:
        chunks: list[KnowledgeChunk] = []
        for document in self.documents:
            pieces = chunk_text(
                document.content,
                chunk_size=self.settings.chunk_size,
                overlap=self.settings.chunk_overlap,
            )
            for index, piece in enumerate(pieces):
                chunks.append(
                    KnowledgeChunk(
                        chunk_id=self._chunk_id(document.doc_id, index, piece.text),
                        doc_id=document.doc_id,
                        title=document.title,
                        source=document.source,
                        heading=piece.heading,
                        text=piece.text,
                    )
                )
        self.chunks = chunks
        self._chunk_by_id = {chunk.chunk_id: chunk for chunk in chunks}
        self.bm25.fit([chunk.text for chunk in chunks])

    async def ingest(self, persist: bool = True) -> dict[str, int]:
        self.load_documents()
        self.rebuild_chunks()
        self.vectors.clear()

        if self.settings.enable_embeddings and self.llm.enabled and self.chunks:
            try:
                embeddings = await self.llm.embed([chunk.text for chunk in self.chunks])
                self.vectors.add([chunk.chunk_id for chunk in self.chunks], embeddings)
            except LLMError as exc:
                logger.warning("Embedding ingest skipped: %s", exc)

        if persist:
            self.persist()
        logger.info(
            "Knowledge base ingested: %s documents, %s chunks",
            len(self.documents),
            len(self.chunks),
        )
        return {"documents": len(self.documents), "chunks": len(self.chunks)}

    def persist(self) -> None:
        self.settings.index_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "documents": [asdict(document) for document in self.documents],
            "chunks": [asdict(chunk) for chunk in self.chunks],
        }
        (self.settings.index_dir / "knowledge.json").write_text(
            json.dumps(payload, indent=2),
            encoding="utf-8",
        )
        if self.vectors.matrix is not None:
            self.vectors.save()

    def load_index(self) -> bool:
        path = self.settings.index_dir / "knowledge.json"
        if not path.exists():
            return False
        payload = json.loads(path.read_text(encoding="utf-8"))
        self.documents = [KnowledgeDocument(**item) for item in payload.get("documents", [])]
        self.chunks = [KnowledgeChunk(**item) for item in payload.get("chunks", [])]
        self._chunk_by_id = {chunk.chunk_id: chunk for chunk in self.chunks}
        self.bm25.fit([chunk.text for chunk in self.chunks])
        self.vectors.load()
        return True

    async def ensure_ready(self) -> None:
        if self.load_index() and self.chunks:
            return
        await self.ingest(persist=True)

    def _bm25_search(self, query: str, top_k: int) -> list[RetrievedChunk]:
        scores = self.bm25.score(query)
        ranked = sorted(enumerate(scores), key=lambda item: item[1], reverse=True)
        results: list[RetrievedChunk] = []
        for index, score in ranked[:top_k]:
            if score <= 0:
                continue
            chunk = self.chunks[index]
            results.append(
                RetrievedChunk(
                    chunk_id=chunk.chunk_id,
                    doc_id=chunk.doc_id,
                    title=chunk.title,
                    source=chunk.source,
                    heading=chunk.heading,
                    text=chunk.text,
                    score=float(score),
                    retriever="bm25",
                )
            )
        return results

    async def _vector_search(self, query: str, top_k: int) -> list[RetrievedChunk]:
        if not (self.settings.enable_embeddings and self.llm.enabled and self.vectors.matrix is not None):
            return []
        try:
            embedding = (await self.llm.embed([query]))[0]
        except (LLMError, IndexError) as exc:
            logger.warning("Vector search skipped: %s", exc)
            return []
        results: list[RetrievedChunk] = []
        for chunk_id, score in self.vectors.search(embedding, top_k=top_k):
            chunk = self._chunk_by_id.get(chunk_id)
            if not chunk:
                continue
            results.append(
                RetrievedChunk(
                    chunk_id=chunk.chunk_id,
                    doc_id=chunk.doc_id,
                    title=chunk.title,
                    source=chunk.source,
                    heading=chunk.heading,
                    text=chunk.text,
                    score=score,
                    retriever="vector",
                )
            )
        return results

    def _fuse(self, lexical: list[RetrievedChunk], semantic: list[RetrievedChunk], top_k: int) -> list[RetrievedChunk]:
        if not semantic:
            return lexical[:top_k]
        scores: dict[str, float] = {}
        chosen: dict[str, RetrievedChunk] = {}
        for rank, item in enumerate(lexical):
            scores[item.chunk_id] = scores.get(item.chunk_id, 0.0) + 1.0 / (60 + rank)
            chosen[item.chunk_id] = item
        for rank, item in enumerate(semantic):
            scores[item.chunk_id] = scores.get(item.chunk_id, 0.0) + 1.0 / (60 + rank)
            existing = chosen.get(item.chunk_id)
            if existing is None or item.score > existing.score:
                chosen[item.chunk_id] = item
        ranked_ids = sorted(scores, key=lambda chunk_id: scores[chunk_id], reverse=True)[:top_k]
        fused: list[RetrievedChunk] = []
        for chunk_id in ranked_ids:
            item = chosen[chunk_id]
            fused.append(
                RetrievedChunk(
                    chunk_id=item.chunk_id,
                    doc_id=item.doc_id,
                    title=item.title,
                    source=item.source,
                    heading=item.heading,
                    text=item.text,
                    score=scores[chunk_id],
                    retriever="hybrid" if semantic else item.retriever,
                )
            )
        return fused

    async def search(self, query: str, top_k: int | None = None) -> list[RetrievedChunk]:
        await self.ensure_ready()
        limit = top_k or self.settings.retrieval_top_k
        lexical = self._bm25_search(query, top_k=max(limit * 2, limit))
        semantic = await self._vector_search(query, top_k=max(limit * 2, limit))
        return self._fuse(lexical, semantic, top_k=limit)

    def list_documents(self) -> list[dict[str, str | int]]:
        counts: dict[str, int] = {}
        for chunk in self.chunks:
            counts[chunk.doc_id] = counts.get(chunk.doc_id, 0) + 1
        return [
            {
                "doc_id": document.doc_id,
                "title": document.title,
                "source": document.source,
                "chunks": counts.get(document.doc_id, 0),
            }
            for document in self.documents
        ]
