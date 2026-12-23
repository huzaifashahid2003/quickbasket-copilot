# Plan: Help Center Knowledge Base

- Spec: specs/04-knowledge-base/spec.md

> A plan says HOW. Do not add new rules here. If a rule is missing, add it to the spec first.

## 1. Approach
Load only the supplied Help Center Markdown pages, split by headings, and embed chunks with the configured Google embedding model and dimension. Store vectors and flat source metadata in the Pinecone index identified by `PINECONE_INDEX_HOST`, using `PINECONE_NAMESPACE` (default `quickbasket_help`) for both indexing and search. Keep the existing public function names, argument names, and success return shapes in Phase 2 section 4; treat its `collection` argument as the Pinecone namespace. Resolve the `build_index` failure contract before implementation.

## 2. Files
| File | New or changed | What it does |
|---|---|---|
| `copilot/knowledge.py` | New | Implements the specified page loading, splitting, Pinecone rebuild, and HelpSearch contracts. |
| `copilot/config.py` | Changed | Reuses `get_embeddings()` and `get_vector_client()`; loads `PINECONE_NAMESPACE` and the configured `MIN_SCORE` for the knowledge-base callers without adding public function names. |
| `.env.example` | Changed | Documents `PINECONE_NAMESPACE=quickbasket_help`; retains existing Pinecone host and `MIN_SCORE` settings. |
| `copilot/cli.py` | Changed | Adds the specified `rebuild-index` command and reports success only after the full rebuild succeeds. |
| `tests/test_knowledge.py` | New | One fake-only test for every K1–K8 acceptance criterion. Uses existing `fake_embeddings()` and a local fake Pinecone index; never uses network or a real model. |
| `TECH-REQUIREMENTS-PHASE-2.md` | Reconciliation required before implementation | Replace stale Qdrant package, settings, `get_vector_client()` return, helper, rebuild, and search wording with the approved Pinecone contract while preserving the section 4 knowledge function names and arguments. |

## 3. Data
Each Pinecone vector contains an embedding and metadata for its chunk. Metadata retains `text`, `file`, `title`, `heading`, and `source`. Use a deterministic vector ID derived from source file, section heading, and chunk ordinal so rebuilding the namespace replaces the same logical chunks.

Example metadata:

```json
{
  "text": "The delivery fee is Rs 150 per order.",
  "file": "03-delivery-times-and-fees.md",
  "title": "Delivery times and fees",
  "heading": "Delivery fee",
  "source": "Delivery times and fees › Delivery fee"
}
```

The namespace is `quickbasket_help`. A successful `build_index(...)` returns exactly `{"pages": int, "chunks": int}` as specified. Failure representation remains unresolved and is a blocker before implementation; it must not be inferred here.

## 4. Functions
| Function | Input | Output | Rules |
|---|---|---|---|
| `get_embeddings()` | None | Configured `GoogleGenerativeAIEmbeddings` | K3; use configured model and `EMBEDDING_DIM`. |
| `get_vector_client()` | None | Pinecone index handle from configured `PINECONE_API_KEY` and `PINECONE_INDEX_HOST` | K4, K8; namespace is passed to data operations, not used as a local fallback. |
| `load_help_pages(folder="data/help")` | Folder | One `Document` per Markdown page with `file` and `title` metadata | K1. |
| `split_pages(pages, max_chars=800)` | Page documents | Chunk documents with `file`, `title`, `heading`, and `source` metadata | K2; retain sections <=800 characters whole; longer sections use 100-character overlap. |
| `build_index(client, embeddings, collection="quickbasket_help", folder="data/help")` | Pinecone index, embeddings, namespace in the existing `collection` argument, and help folder | On success: `{"pages": int, "chunks": int}` | K3–K5; clear and rebuild only the namespace; do not report success or complete counts on failure. Exact failure contract requires resolution. |
| `HelpSearch(client, embeddings, collection="quickbasket_help", min_score=0.6)` | Pinecone index, embeddings, namespace in the existing `collection` argument, and configured cutoff | Search object | K3, K4, K6–K8; caller passes configured `MIN_SCORE`; retain section 4 public signature. |
| `HelpSearch.search(query)` | Query text | `{"found": bool, "results": [{"text", "source", "file", "score"}], "error": str or None}` | K6–K8; top three; normal not-found has empty results and `error=None`; failures return clear error and do not mutate vectors. |

## 5. Screens
None. Feature 04 provides the knowledge-base indexing and search behavior; customer chat and frontend screens are outside scope.

## 6. Test plan
| Test name | Checks criterion | Test file |
|---|---|---|
| `test_K1a_loads_all_help_pages_and_sections` | K1-a | `tests/test_knowledge.py` |
| `test_K1b_only_indexes_help_page_content` | K1-b | `tests/test_knowledge.py` |
| `test_K2a_799_character_section_stays_unsplit` | K2-a | `tests/test_knowledge.py` |
| `test_K2b_800_character_section_stays_unsplit` | K2-b | `tests/test_knowledge.py` |
| `test_K2c_801_character_section_splits_with_exact_overlap` | K2-c | `tests/test_knowledge.py` |
| `test_K3a_index_and_query_use_configured_embeddings` | K3-a | `tests/test_knowledge.py` |
| `test_K4a_index_and_search_use_configured_namespace` | K4-a | `tests/test_knowledge.py` |
| `test_K4b_empty_namespace_uses_quickbasket_help` | K4-b | `tests/test_knowledge.py` |
| `test_K5a_rebuild_twice_keeps_counts_and_unique_vectors` | K5-a | `tests/test_knowledge.py` |
| `test_K5b_failed_rebuild_reports_error_and_retry_clears_namespace` | K5-b | `tests/test_knowledge.py` |
| `test_K6a_delivery_question_returns_delivery_fee_first` | K6-a | `tests/test_knowledge.py` |
| `test_K6b_roman_urdu_fresh_food_query_returns_fresh_food_source` | K6-b | `tests/test_knowledge.py` |
| `test_K7a_below_min_score_is_normal_not_found` | K7-a | `tests/test_knowledge.py` |
| `test_K7b_equal_or_above_min_score_is_eligible` | K7-b | `tests/test_knowledge.py` |
| `test_K7c_lahore_shop_query_is_not_found_without_relevant_content` | K7-c | `tests/test_knowledge.py` |
| `test_K8a_missing_pinecone_configuration_returns_error_without_mutation` | K8-a | `tests/test_knowledge.py` |
| `test_K8b_pinecone_search_failure_returns_error_without_mutation` | K8-b | `tests/test_knowledge.py` |
| `test_K8c_embedding_search_failure_returns_error_without_mutation` | K8-c | `tests/test_knowledge.py` |
| `test_K8d_not_found_and_infrastructure_error_are_distinct` | K8-d | `tests/test_knowledge.py` |
| `test_K8e_rebuild_failure_returns_error_without_success_counts` | K8-e | `tests/test_knowledge.py` |

## 7. Risks
- Phase 2 section 4 still defines a Qdrant client and does not define `PINECONE_NAMESPACE`; reconcile that technical contract before implementation while preserving the exact public knowledge function names and arguments.
- The spec requires a clear `build_index(...)` failure result but does not choose a return-value or exception shape. Get approval for that contract before writing the K5-b/K8-e assertions or implementation.
- Simple clear-and-rebuild can leave `quickbasket_help` empty or partial after failure, and Pinecone may expose transiently incomplete search results during a rebuild. No staging namespace is in this plan.
- The configured Pinecone index dimension must match the configured embedding dimension; detect and report mismatch before claiming a successful rebuild.
