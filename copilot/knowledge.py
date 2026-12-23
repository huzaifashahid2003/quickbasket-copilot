"""Help Center Markdown loading and retrieval helpers."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from copilot import config
from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings


_TITLE_PATTERN = re.compile(r"^#\s+(.+?)\s*$", re.MULTILINE)
_SECTION_PATTERN = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)
_CHUNK_OVERLAP = 100


def load_help_pages(folder: str = "data/help") -> list[Document]:
    """Load each Markdown help page with its source filename and title."""
    pages: list[Document] = []
    for path in sorted(Path(folder).glob("*.md")):
        content = path.read_text(encoding="utf-8")
        title_match = _TITLE_PATTERN.search(content)
        title = title_match.group(1).strip() if title_match else ""
        pages.append(
            Document(
                page_content=content,
                metadata={"file": path.name, "title": title},
            )
        )
    return pages


def split_pages(pages: list[Document], max_chars: int = 800) -> list[Document]:
    """Split Markdown sections into bounded chunks with fixed overlap."""
    if max_chars <= _CHUNK_OVERLAP:
        raise ValueError("max_chars must be greater than the 100-character overlap.")

    chunks: list[Document] = []
    for page in pages:
        section_matches = list(_SECTION_PATTERN.finditer(page.page_content))
        for section_index, section_match in enumerate(section_matches):
            body_start = section_match.end()
            body_end = (
                section_matches[section_index + 1].start()
                if section_index + 1 < len(section_matches)
                else len(page.page_content)
            )
            section_text = page.page_content[body_start:body_end].strip()
            if not section_text:
                continue

            metadata = {
                "file": page.metadata.get("file", ""),
                "title": page.metadata.get("title", ""),
                "heading": section_match.group(1).strip(),
                "source": (
                    f"{page.metadata.get('title', '')} \u203a "
                    f"{section_match.group(1).strip()}"
                ),
            }
            start = 0
            while start < len(section_text):
                end = min(start + max_chars, len(section_text))
                chunks.append(
                    Document(
                        page_content=section_text[start:end],
                        metadata=metadata.copy(),
                    )
                )
                if end == len(section_text):
                    break
                start = end - _CHUNK_OVERLAP

    return chunks


def _embed_chunks(embeddings: Embeddings, chunks: list[Document]) -> list[list[float]]:
    """Embed indexed chunks through the configured embeddings instance."""
    return embeddings.embed_documents([chunk.page_content for chunk in chunks])


def _embed_query(embeddings: Embeddings, query: str) -> list[float]:
    """Embed a search query through the same configured embeddings instance."""
    return embeddings.embed_query(query)


def build_index(
    client: Any,
    embeddings: Embeddings,
    collection: str = "quickbasket_help",
    folder: str = "data/help",
) -> dict[str, bool | int | str]:
    """Clear and rebuild one Pinecone namespace from the supplied help pages."""
    try:
        namespace = _resolved_namespace(collection)
        pages = load_help_pages(folder)
        chunks = split_pages(pages)
        vectors = _embed_chunks(embeddings, chunks)
        if len(vectors) != len(chunks):
            raise ValueError("The embedding model returned an unexpected vector count.")

        client.delete(delete_all=True, namespace=namespace)
        vector_records = [
            {
                "id": _vector_id(chunk, index),
                "values": vector,
                "metadata": {
                    **chunk.metadata,
                    "text": chunk.page_content,
                },
            }
            for index, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True))
        ]
        if vector_records:
            client.upsert(vectors=vector_records, namespace=namespace)
    except Exception as error:
        message = config._safe_error_message(error)
        return {"ok": False, "error": f"Help Center rebuild failed: {message}"}

    return {"ok": True, "pages": len(pages), "chunks": len(chunks)}


def _resolved_namespace(collection: str) -> str:
    if collection == "quickbasket_help":
        return config._pinecone_namespace()
    return collection


def _vector_id(chunk: Document, index: int) -> str:
    identity = "\0".join(
        (
            str(chunk.metadata.get("file", "")),
            str(chunk.metadata.get("heading", "")),
            str(index),
        )
    )
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


class HelpSearch:
    """Search Help Center chunks in one Pinecone namespace."""

    def __init__(
        self,
        client: Any,
        embeddings: Embeddings,
        collection: str = "quickbasket_help",
        min_score: float | None = None,
    ) -> None:
        self.client = client
        self.embeddings = embeddings
        self.collection = _resolved_namespace(collection)
        self.min_score = config._min_score() if min_score is None else min_score

    def search(
        self, query: str
    ) -> dict[str, bool | list[dict[str, str | float]] | str | None]:
        try:
            query_vector = _embed_query(self.embeddings, query)
        except Exception as error:
            message = config._safe_error_message(error)
            return {
                "found": False,
                "results": [],
                "error": f"Help Center embedding failed: {message}",
            }

        try:
            response = self.client.query(
                vector=query_vector,
                top_k=3,
                include_metadata=True,
                namespace=self.collection,
            )
            matches = _response_matches(response)
            results = [
                result
                for result in (_match_result(match) for match in matches)
                if result["score"] >= self.min_score
            ]
            results.sort(key=lambda result: result["score"], reverse=True)
        except Exception as error:
            message = config._safe_error_message(error)
            return {
                "found": False,
                "results": [],
                "error": f"Pinecone search failed: {message}",
            }

        if not results:
            return {"found": False, "results": [], "error": None}
        return {"found": True, "results": results[:3], "error": None}


def _response_matches(response: Any) -> list[Any]:
    if isinstance(response, dict):
        matches = response.get("matches", [])
    else:
        matches = getattr(response, "matches", [])
    return list(matches or [])


def _match_result(match: Any) -> dict[str, str | float]:
    if isinstance(match, dict):
        metadata = match.get("metadata", {})
        score = match.get("score", 0.0)
    else:
        metadata = getattr(match, "metadata", {})
        score = getattr(match, "score", 0.0)
    if not isinstance(metadata, dict):
        raise ValueError("Pinecone returned a match without metadata.")
    return {
        "text": str(metadata.get("text", "")),
        "source": str(metadata.get("source", "")),
        "file": str(metadata.get("file", "")),
        "score": float(score),
    }
