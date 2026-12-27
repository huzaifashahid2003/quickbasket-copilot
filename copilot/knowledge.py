"""Help Center Markdown loading and retrieval helpers."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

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
        self._documents_api = False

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
            results = self._search_results(query_vector)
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

    def _search_results(
        self, query_vector: list[float]
    ) -> list[dict[str, str | float]]:
        if self._documents_api:
            matches = _document_matches(self.client, self.collection, query_vector)
            raw_results = [_document_match_result(match) for match in matches]
        else:
            try:
                response = self.client.query(
                    vector=query_vector,
                    top_k=3,
                    include_metadata=True,
                    namespace=self.collection,
                )
            except Exception as error:
                if not _is_document_schema_error(error):
                    raise
                self._documents_api = True
                matches = _document_matches(self.client, self.collection, query_vector)
                raw_results = [_document_match_result(match) for match in matches]
            else:
                raw_results = [
                    _match_result(match) for match in _response_matches(response)
                ]

        results = [
            result for result in raw_results if result["score"] >= self.min_score
        ]
        results.sort(key=lambda result: result["score"], reverse=True)
        return results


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


def _is_document_schema_error(error: Exception) -> bool:
    message = str(error).casefold()
    return "document schema" in message or "documents api" in message


def _document_matches(
    client: Any, namespace: str, query_vector: list[float]
) -> list[Any]:
    client_config = getattr(client, "config", None)
    host = str(getattr(client_config, "host", "") or "").rstrip("/")
    api_key = str(getattr(client_config, "api_key", "") or "")
    if not host or not api_key:
        raise RuntimeError("Pinecone document search configuration is missing.")
    response = httpx.post(
        f"{host}/namespaces/{quote(namespace, safe='')}/documents/search",
        headers={
            "Api-Key": api_key,
            "X-Pinecone-API-Version": "2026-07",
        },
        json={
            "include_fields": ["text", "source", "file", "title", "heading"],
            "score_by": [
                {
                    "type": "dense_vector",
                    "fields": ["embedding"],
                    "values": query_vector,
                }
            ],
            "top_k": 3,
        },
        timeout=30.0,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError("Pinecone document search returned an invalid response.")
    matches = payload.get("matches", [])
    return list(matches or [])


def _document_match_result(match: Any) -> dict[str, str | float]:
    if not isinstance(match, dict):
        raise ValueError("Pinecone returned a document match without fields.")
    score = match.get("_score", match.get("score", 0.0))
    return {
        "text": str(match.get("text", "")),
        "source": str(match.get("source", "")),
        "file": str(match.get("file", "")),
        "score": float(score),
    }
