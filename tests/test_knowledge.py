"""Offline acceptance tests for Feature 04's Help Center knowledge base."""

from __future__ import annotations

import importlib
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.documents import Document

from copilot import config
from tests.fakes import fake_embeddings


ROOT = Path(__file__).resolve().parents[1]
HELP_DIR = ROOT / "data" / "help"


class FakePineconeIndex:
    """Small in-memory stand-in for the Pinecone Index API used by the feature."""

    def __init__(self) -> None:
        self.namespaces: dict[str, dict[str, dict[str, Any]]] = {}
        self.deleted_namespaces: list[str] = []
        self.upserted_namespaces: list[str] = []
        self.queried_namespaces: list[str] = []
        self.query_matches: list[dict[str, Any]] = []
        self.query_error: Exception | None = None
        self.upsert_error: Exception | None = None

    def delete(self, *, delete_all: bool, namespace: str) -> None:
        assert delete_all is True
        self.deleted_namespaces.append(namespace)
        self.namespaces[namespace] = {}

    def upsert(self, *, vectors: list[dict[str, Any]], namespace: str) -> None:
        self.upserted_namespaces.append(namespace)
        if self.upsert_error is not None:
            raise self.upsert_error
        contents = self.namespaces.setdefault(namespace, {})
        for vector in vectors:
            contents[vector["id"]] = vector

    def query(
        self,
        *,
        vector: list[float],
        top_k: int,
        include_metadata: bool,
        namespace: str,
    ) -> dict[str, Any]:
        del vector, include_metadata
        self.queried_namespaces.append(namespace)
        if self.query_error is not None:
            raise self.query_error
        return {"matches": self.query_matches[:top_k]}


class RecordingEmbeddings:
    """Records calls while delegating vector generation to the shared fake."""

    def __init__(self) -> None:
        self.fake = fake_embeddings()
        self.document_batches: list[list[str]] = []
        self.queries: list[str] = []
        self.fail_query = False

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.document_batches.append(list(texts))
        return self.fake.embed_documents(texts)

    def embed_query(self, text: str) -> list[float]:
        self.queries.append(text)
        if self.fail_query:
            raise RuntimeError("fake embedding failure")
        return self.fake.embed_query(text)


def _knowledge() -> Any:
    """Import the Feature 04 module when it is implemented."""
    return importlib.import_module("copilot.knowledge")


def _search_match(
    *, text: str, file: str, title: str, heading: str, score: float
) -> dict[str, Any]:
    return {
        "id": f"{file}:{heading}",
        "score": score,
        "metadata": {
            "text": text,
            "file": file,
            "title": title,
            "heading": heading,
            "source": f"{title} › {heading}",
        },
    }


def _failure_message(result: Any) -> str:
    """Read a clear failure from either a result contract or a raised error."""
    if isinstance(result, BaseException):
        return str(result)
    if isinstance(result, dict):
        return str(result.get("error", ""))
    return ""


def test_K1a_loads_all_help_pages_and_sections() -> None:
    knowledge = _knowledge()

    pages = knowledge.load_help_pages(folder=str(HELP_DIR))

    source_files = sorted(HELP_DIR.glob("*.md"))
    pages_by_file = {page.metadata["file"]: page for page in pages}

    assert len(pages) == len(source_files)
    assert set(pages_by_file) == {source.name for source in source_files}
    for source in source_files:
        markdown = source.read_text(encoding="utf-8")
        expected_title = re.search(r"^#\s+(.+?)\s*$", markdown, re.MULTILINE)
        expected_sections = re.findall(r"^##\s+(.+?)\s*$", markdown, re.MULTILINE)
        page = pages_by_file[source.name]

        assert expected_title is not None
        assert page.metadata["title"] == expected_title.group(1)
        assert expected_sections
        assert all(f"## {heading}" in page.page_content for heading in expected_sections)


def test_K1b_only_indexes_help_page_content() -> None:
    knowledge = _knowledge()
    index = FakePineconeIndex()
    embeddings = RecordingEmbeddings()

    knowledge.build_index(index, embeddings, collection="quickbasket_help", folder=str(HELP_DIR))

    texts = [
        vector["metadata"]["text"]
        for vector in index.namespaces["quickbasket_help"].values()
    ]
    assert any("Rs 150" in text for text in texts)
    supplied_files = {path.name for path in HELP_DIR.glob("*.md")}
    assert all(vector["metadata"]["file"] in supplied_files for vector in index.namespaces["quickbasket_help"].values())
    assert all("data/policies.md" not in vector["metadata"].get("file", "") for vector in index.namespaces["quickbasket_help"].values())


def test_K2a_799_character_section_stays_unsplit() -> None:
    knowledge = _knowledge()
    page = Document(
        page_content="# Sample\n\n## Long section\n" + "a" * 799,
        metadata={"file": "sample.md", "title": "Sample"},
    )

    chunks = knowledge.split_pages([page], max_chars=800)

    assert len(chunks) == 1
    assert len(chunks[0].page_content) == 799
    assert chunks[0].metadata == {
        "file": "sample.md",
        "title": "Sample",
        "heading": "Long section",
        "source": "Sample › Long section",
    }


def test_K2b_800_character_section_stays_unsplit() -> None:
    knowledge = _knowledge()
    page = Document(
        page_content="# Sample\n\n## Long section\n" + "b" * 800,
        metadata={"file": "sample.md", "title": "Sample"},
    )

    chunks = knowledge.split_pages([page], max_chars=800)

    assert len(chunks) == 1
    assert len(chunks[0].page_content) == 800
    assert chunks[0].metadata["file"] == "sample.md"
    assert chunks[0].metadata["title"] == "Sample"
    assert chunks[0].metadata["heading"] == "Long section"


def test_K2c_801_character_section_splits_with_exact_overlap() -> None:
    knowledge = _knowledge()
    content = "".join(str(index % 10) for index in range(801))
    page = Document(
        page_content=f"# Sample\n\n## Long section\n{content}",
        metadata={"file": "sample.md", "title": "Sample"},
    )

    chunks = knowledge.split_pages([page], max_chars=800)

    assert [chunk.page_content for chunk in chunks] == [content[:800], content[700:801]]
    assert [len(chunk.page_content) for chunk in chunks] == [800, 101]
    assert chunks[0].page_content[-100:] == chunks[1].page_content[:100]
    assert all(chunk.metadata["file"] == "sample.md" for chunk in chunks)
    assert all(chunk.metadata["title"] == "Sample" for chunk in chunks)
    assert all(chunk.metadata["heading"] == "Long section" for chunk in chunks)


def test_K3a_index_and_query_use_configured_embeddings() -> None:
    knowledge = _knowledge()
    index = FakePineconeIndex()
    embeddings = RecordingEmbeddings()
    search = knowledge.HelpSearch(index, embeddings, collection="quickbasket_help", min_score=0.6)

    knowledge.build_index(index, embeddings, collection="quickbasket_help", folder=str(HELP_DIR))
    index.query_matches = [_search_match(text="delivery", file="03-delivery-times-and-fees.md", title="Delivery times and fees", heading="Delivery fee", score=0.8)]
    result = search.search("How much is delivery?")

    assert embeddings.document_batches
    assert embeddings.queries == ["How much is delivery?"]
    assert result["found"] is True


def test_K4a_index_and_search_use_configured_namespace() -> None:
    knowledge = _knowledge()
    index = FakePineconeIndex()
    embeddings = RecordingEmbeddings()

    knowledge.build_index(index, embeddings, collection="quickbasket_help", folder=str(HELP_DIR))
    search = knowledge.HelpSearch(index, embeddings, collection="quickbasket_help", min_score=0.6)
    index.query_matches = [_search_match(text="delivery fee Rs 150", file="03-delivery-times-and-fees.md", title="Delivery times and fees", heading="Delivery fee", score=0.9)]
    result = search.search("How much is delivery?")

    assert index.deleted_namespaces == ["quickbasket_help"]
    assert index.upserted_namespaces
    assert index.queried_namespaces == ["quickbasket_help"]
    assert result["results"][0]["file"] == "03-delivery-times-and-fees.md"


def test_K4b_empty_namespace_uses_quickbasket_help() -> None:
    knowledge = _knowledge()
    index = FakePineconeIndex()
    embeddings = RecordingEmbeddings()

    knowledge.build_index(index, embeddings, folder=str(HELP_DIR))
    search = knowledge.HelpSearch(index, embeddings)
    index.query_matches = [_search_match(text="Delivery fee", file="03-delivery-times-and-fees.md", title="Delivery times and fees", heading="Delivery fee", score=0.8)]
    search.search("How much is delivery?")

    assert index.deleted_namespaces == ["quickbasket_help"]
    assert index.queried_namespaces == ["quickbasket_help"]


def test_K5a_rebuild_twice_keeps_counts_and_unique_vectors() -> None:
    knowledge = _knowledge()
    index = FakePineconeIndex()
    embeddings = RecordingEmbeddings()

    first = knowledge.build_index(index, embeddings, collection="quickbasket_help", folder=str(HELP_DIR))
    second = knowledge.build_index(index, embeddings, collection="quickbasket_help", folder=str(HELP_DIR))

    assert first["pages"] == second["pages"]
    assert first["chunks"] == second["chunks"]
    assert first["chunks"] == len(index.namespaces["quickbasket_help"])
    assert index.deleted_namespaces == ["quickbasket_help", "quickbasket_help"]


def test_K5b_failed_rebuild_reports_error_and_retry_clears_namespace() -> None:
    knowledge = _knowledge()
    index = FakePineconeIndex()
    embeddings = RecordingEmbeddings()
    index.namespaces["quickbasket_help"] = {"old": {"id": "old"}}
    index.namespaces["other"] = {"keep": {"id": "keep"}}
    index.upsert_error = RuntimeError("fake write failure")

    failed = knowledge.build_index(index, embeddings, collection="quickbasket_help", folder=str(HELP_DIR))

    assert isinstance(failed, dict)
    assert set(failed) == {"ok", "error"}
    assert failed["ok"] is False
    assert isinstance(failed["error"], str)
    assert failed["error"]
    assert index.namespaces["quickbasket_help"] != {"old": {"id": "old"}}
    assert index.namespaces["other"] == {"keep": {"id": "keep"}}
    index.upsert_error = None
    retried = knowledge.build_index(index, embeddings, collection="quickbasket_help", folder=str(HELP_DIR))
    assert retried == {
        "ok": True,
        "pages": len(list(HELP_DIR.glob("*.md"))),
        "chunks": len(index.namespaces["quickbasket_help"]),
    }
    assert index.deleted_namespaces == ["quickbasket_help", "quickbasket_help"]


def test_K6a_delivery_question_returns_delivery_fee_first() -> None:
    knowledge = _knowledge()
    index = FakePineconeIndex()
    embeddings = RecordingEmbeddings()
    index.query_matches = [
        _search_match(text="The delivery fee is Rs 150 per order.", file="03-delivery-times-and-fees.md", title="Delivery times and fees", heading="Delivery fee", score=0.91),
        _search_match(text="Delivery is available during listed hours.", file="03-delivery-times-and-fees.md", title="Delivery times and fees", heading="Delivery hours", score=0.7),
    ]

    result = knowledge.HelpSearch(index, embeddings, collection="quickbasket_help", min_score=0.6).search("How much is delivery?")

    assert result["found"] is True
    assert result["results"][0]["file"] == "03-delivery-times-and-fees.md"
    assert result["results"][0]["source"] == "Delivery times and fees › Delivery fee"
    assert result["results"][0]["score"] == 0.91
    assert len(result["results"]) <= 3
    assert [item["score"] for item in result["results"]] == sorted((item["score"] for item in result["results"]), reverse=True)


def test_K6b_roman_urdu_fresh_food_query_returns_fresh_food_source() -> None:
    knowledge = _knowledge()
    index = FakePineconeIndex()
    embeddings = RecordingEmbeddings()
    index.query_matches = [_search_match(text="Spoiled or expired milk or yogurt may be requested for refund within 1 day of delivery.", file="09-fresh-food-quality.md", title="Fresh food quality", heading="Milk and yogurt", score=0.88)]

    result = knowledge.HelpSearch(index, embeddings, collection="quickbasket_help", min_score=0.6).search("doodh kharab tha, wapas kar sakte hain?")

    assert result["found"] is True
    assert result["results"][0]["file"] == "09-fresh-food-quality.md"
    assert result["results"][0]["source"] == "Fresh food quality › Milk and yogurt"
    assert result["results"][0]["score"] == 0.88


def test_K7a_below_min_score_is_normal_not_found() -> None:
    knowledge = _knowledge()
    index = FakePineconeIndex()
    index.query_matches = [_search_match(text="weak", file="03-delivery-times-and-fees.md", title="Delivery times and fees", heading="Delivery fee", score=0.59)]

    result = knowledge.HelpSearch(index, RecordingEmbeddings(), collection="quickbasket_help", min_score=0.6).search("How much is delivery?")

    assert result == {"found": False, "results": [], "error": None}


def test_K7b_equal_or_above_min_score_is_eligible() -> None:
    knowledge = _knowledge()
    for score in (0.6, 0.61):
        index = FakePineconeIndex()
        index.query_matches = [_search_match(text="delivery fee", file="03-delivery-times-and-fees.md", title="Delivery times and fees", heading="Delivery fee", score=score)]

        result = knowledge.HelpSearch(index, RecordingEmbeddings(), collection="quickbasket_help", min_score=0.6).search("How much is delivery?")

        assert result["found"] is True
        assert result["results"][0]["score"] == score


def test_K7c_lahore_shop_query_is_not_found_without_relevant_content() -> None:
    knowledge = _knowledge()
    index = FakePineconeIndex()
    index.query_matches = [_search_match(text="Karachi grocery delivery", file="03-delivery-times-and-fees.md", title="Delivery times and fees", heading="Delivery hours", score=0.2)]

    result = knowledge.HelpSearch(index, RecordingEmbeddings(), collection="quickbasket_help", min_score=0.6).search("Do you have a shop in Lahore?")

    assert result == {"found": False, "results": [], "error": None}


def test_K8a_missing_pinecone_configuration_returns_error_without_mutation(monkeypatch: pytest.MonkeyPatch) -> None:
    index = FakePineconeIndex()
    index.namespaces["quickbasket_help"] = {"kept": {"id": "kept"}}
    initialized: list[bool] = []

    def forbidden_pinecone(*, api_key: str) -> object:
        del api_key
        initialized.append(True)
        raise AssertionError("Pinecone must not initialize without a host")

    monkeypatch.setenv("PINECONE_API_KEY", "fake-test-key")
    monkeypatch.setenv("PINECONE_INDEX_HOST", "")
    monkeypatch.setattr(config, "Pinecone", forbidden_pinecone)

    with pytest.raises(ValueError, match="PINECONE_INDEX_HOST is missing"):
        config.get_vector_client()

    assert initialized == []
    assert index.namespaces["quickbasket_help"] == {"kept": {"id": "kept"}}
    assert index.deleted_namespaces == []
    assert index.upserted_namespaces == []


def test_K8b_pinecone_search_failure_returns_error_without_mutation() -> None:
    knowledge = _knowledge()
    index = FakePineconeIndex()
    index.namespaces["quickbasket_help"] = {"kept": {"id": "kept"}}
    index.query_error = RuntimeError("fake query failure")

    result = knowledge.HelpSearch(index, RecordingEmbeddings(), collection="quickbasket_help", min_score=0.6).search("How much is delivery?")

    assert result["found"] is False
    assert result["results"] == []
    assert "Pinecone" in result["error"] or "query" in result["error"].lower()
    assert index.namespaces["quickbasket_help"] == {"kept": {"id": "kept"}}
    assert index.deleted_namespaces == []
    assert index.upserted_namespaces == []


def test_K8c_embedding_search_failure_returns_error_without_mutation() -> None:
    knowledge = _knowledge()
    index = FakePineconeIndex()
    index.namespaces["quickbasket_help"] = {"kept": {"id": "kept"}}
    embeddings = RecordingEmbeddings()
    embeddings.fail_query = True

    result = knowledge.HelpSearch(index, embeddings, collection="quickbasket_help", min_score=0.6).search("How much is delivery?")

    assert result["found"] is False
    assert result["results"] == []
    assert "embedding" in result["error"].lower()
    assert index.namespaces["quickbasket_help"] == {"kept": {"id": "kept"}}
    assert index.deleted_namespaces == []
    assert index.upserted_namespaces == []


def test_K8d_not_found_and_infrastructure_error_are_distinct() -> None:
    knowledge = _knowledge()
    normal_index = FakePineconeIndex()
    normal_index.query_matches = [_search_match(text="unrelated", file="03-delivery-times-and-fees.md", title="Delivery times and fees", heading="Delivery fee", score=0.1)]
    normal = knowledge.HelpSearch(normal_index, RecordingEmbeddings(), collection="quickbasket_help", min_score=0.6).search("Do you have a shop in Lahore?")
    failed_index = FakePineconeIndex()
    failed_index.query_error = RuntimeError("fake service outage")
    failed = knowledge.HelpSearch(failed_index, RecordingEmbeddings(), collection="quickbasket_help", min_score=0.6).search("How much is delivery?")

    assert normal == {"found": False, "results": [], "error": None}
    assert failed["found"] is False
    assert failed["results"] == []
    assert failed["error"]


def test_K8e_rebuild_failure_returns_error_without_success_counts() -> None:
    knowledge = _knowledge()
    index = FakePineconeIndex()
    index.upsert_error = RuntimeError("fake write failure")

    result = knowledge.build_index(index, RecordingEmbeddings(), collection="quickbasket_help", folder=str(HELP_DIR))

    assert isinstance(result, dict)
    assert set(result) == {"ok", "error"}
    assert result["ok"] is False
    assert isinstance(result["error"], str)
    assert result["error"]
    assert index.deleted_namespaces == ["quickbasket_help"]


class DocumentSchemaIndex(FakePineconeIndex):
    """Fake index that rejects vector queries and exposes host/API-key config."""

    def __init__(self) -> None:
        super().__init__()
        self.config = SimpleNamespace(
            host="https://index.example", api_key="test-api-key"
        )

    def query(
        self,
        *,
        vector: list[float],
        top_k: int,
        include_metadata: bool,
        namespace: str,
    ) -> dict[str, Any]:
        del vector, top_k, include_metadata
        self.queried_namespaces.append(namespace)
        raise RuntimeError(
            "This index has a document schema, so reads must go through the "
            "documents API. Use POST /namespaces/{namespace}/documents/search."
        )


class FakeDocumentResponse:
    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return {
            "matches": [
                {
                    "_id": "delivery-fee",
                    "_score": 0.93,
                    "text": "The delivery fee is Rs 150 per order.",
                    "file": "03-delivery-times-and-fees.md",
                    "title": "Delivery times and fees",
                    "heading": "Delivery fee",
                    "source": "Delivery times and fees › Delivery fee",
                },
                {
                    "_id": "weak-match",
                    "_score": 0.55,
                    "text": "Unrelated weak match.",
                    "file": "03-delivery-times-and-fees.md",
                    "title": "Delivery times and fees",
                    "heading": "Delivery hours",
                    "source": "Delivery times and fees › Delivery hours",
                },
            ]
        }


def test_K8f_document_schema_search_uses_documents_api(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    knowledge = _knowledge()
    index = DocumentSchemaIndex()
    embeddings = RecordingEmbeddings()
    calls: list[dict[str, Any]] = []

    def fake_post(
        url: str,
        *,
        headers: dict[str, str],
        json: dict[str, Any],
        timeout: float,
    ) -> FakeDocumentResponse:
        calls.append(
            {"url": url, "headers": headers, "json": json, "timeout": timeout}
        )
        return FakeDocumentResponse()

    monkeypatch.setattr(
        knowledge,
        "httpx",
        SimpleNamespace(post=fake_post),
        raising=False,
    )
    search = knowledge.HelpSearch(
        index,
        embeddings,
        collection="quickbasket_help",
        min_score=0.6,
    )

    result = search.search("How much is delivery?")
    again = search.search("What is the delivery charge?")

    assert result == {
        "found": True,
        "results": [
            {
                "text": "The delivery fee is Rs 150 per order.",
                "source": "Delivery times and fees › Delivery fee",
                "file": "03-delivery-times-and-fees.md",
                "score": 0.93,
            }
        ],
        "error": None,
    }
    assert again["found"] is True
    assert index.queried_namespaces == ["quickbasket_help"]
    assert len(calls) == 2
    assert calls[0]["url"] == (
        "https://index.example/namespaces/quickbasket_help/documents/search"
    )
    assert calls[0]["headers"]["Api-Key"] == "test-api-key"
    assert calls[0]["headers"]["X-Pinecone-API-Version"] == "2026-07"
    assert calls[0]["json"]["top_k"] == 3
    assert calls[0]["json"]["include_fields"] == [
        "text",
        "source",
        "file",
        "title",
        "heading",
    ]
    assert calls[0]["json"]["score_by"][0]["type"] == "dense_vector"
    assert calls[0]["json"]["score_by"][0]["fields"] == ["embedding"]
    assert calls[0]["json"]["score_by"][0]["values"]


def test_K8g_document_api_failure_returns_controlled_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    knowledge = _knowledge()
    index = DocumentSchemaIndex()

    def failing_post(*args: Any, **kwargs: Any) -> Any:
        del args, kwargs
        raise RuntimeError("documents API unavailable")

    monkeypatch.setattr(
        knowledge,
        "httpx",
        SimpleNamespace(post=failing_post),
        raising=False,
    )

    result = knowledge.HelpSearch(
        index,
        RecordingEmbeddings(),
        collection="quickbasket_help",
        min_score=0.6,
    ).search("How much is delivery?")

    assert result["found"] is False
    assert result["results"] == []
    assert "Pinecone search failed" in result["error"]
    assert "documents API unavailable" in result["error"]
