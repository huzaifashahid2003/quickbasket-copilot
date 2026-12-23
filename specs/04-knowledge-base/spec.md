# Spec: Help Center Knowledge Base

- Feature: 04 Help Center Knowledge Base
- Status: Checked

> A spec says WHAT and WHY. Do not write code, file names or libraries here.

## 1. Goal
Customers need reliable answers based only on QuickBasket's supplied Help Center pages. This feature makes those pages searchable, returns relevant passages with their sources, and clearly reports when content is absent or search infrastructure is unavailable.

## 2. User stories
- As a QuickBasket customer, I want my help question matched to relevant Help Center content, so that I can get an answer grounded in the store's published information.
- As a QuickBasket customer, I want the answer's source and a clear not-found or service-error result, so that I can distinguish missing information from a search failure.

## 3. Rules
- **K1:** The Markdown pages in `data/help/` are the sole source for Help Center answers. Each page has a title and sections; no other policy source is used for this feature.
- **K2:** Split pages at their headings. Do not split a section that is at most 800 characters. Split longer sections into chunks of at most 800 characters with exactly 100 characters of overlap between consecutive chunks. Each chunk retains its source filename, page title, and section heading.
- **K3:** Create embeddings for all chunks using the embedding model and dimension configured for the application. Search queries use that same configured embedding model and dimension.
- **K4:** Store Help Center chunks, embeddings, and their source metadata in the Pinecone index identified by `PINECONE_INDEX_HOST`. Use `PINECONE_NAMESPACE` to isolate Help Center vectors. This feature uses the dedicated `quickbasket_help` namespace; if the setting is unset or empty, its default is `quickbasket_help`. Indexing/rebuilding and searching use the same namespace. Pinecone is the approved replacement for Qdrant; there is no local-folder fallback.
- **K5:** Rebuilding clears and repopulates only the dedicated `quickbasket_help` namespace from the current pages. It reports success and page/chunk counts only after the complete rebuild succeeds. On failure, the namespace may contain partial or incomplete contents; return a clear error and never report success or complete counts. A subsequent retry must clear the dedicated namespace before rebuilding. Vectors in other namespaces remain unchanged. Use clear-and-rebuild; do not use staging or active namespaces or zero-downtime switching.
- **K6:** A search returns up to the three highest-scoring relevant chunks, ordered best first. Every result contains its text, human-readable source, page file, and score.
- **K7:** Read the similarity cutoff from the existing `MIN_SCORE` configuration; do not hardcode a cutoff value in application requirements. The configured Pinecone index metric has been verified as cosine, so interpret the returned Pinecone score using that metric. A result with score greater than or equal to `MIN_SCORE` is eligible. A result below `MIN_SCORE` is normal not-found with `found=false`, an empty results list, and `error=None`.
- **K8:** Missing Pinecone configuration, Pinecone service failures, and embedding failures produce a clear error result and do not crash the search. These errors are distinct from a normal not-found result. A failed search must not delete, modify, or rebuild existing Pinecone vectors.

## 4. Acceptance criteria
- **K1-a:** Given all supplied Markdown files in `data/help/`, when Help Center pages are loaded, then every Markdown page is represented with its title and sections. For example, `03-delivery-times-and-fees.md` has the title “Delivery times and fees” and sections “Delivery hours,” “Delivery fee,” and “Same day and next day.”
- **K1-b:** Given a Help Center answer request, when its source content is selected, then it comes only from the supplied Help Center pages. For example, delivery-fee facts come from “Delivery fee” in `03-delivery-times-and-fees.md`, which says the fee is Rs 150 per order and delivery is free when items cost Rs 5,000 or more.
- **K2-a:** Given a section containing exactly 799 characters, when pages are split, then it remains one unsplit 799-character chunk with its source filename, page title, and section heading.
- **K2-b:** Given a section containing exactly 800 characters, when pages are split, then it remains one unsplit 800-character chunk with its source filename, page title, and section heading.
- **K2-c:** Given a section containing exactly 801 characters, when pages are split, then it becomes two chunks: characters 1–800 (800 characters) and characters 701–801 (101 characters). The chunks share exactly characters 701–800 (100 characters), neither exceeds 800 characters, and both retain the source filename, page title, and section heading.
- **K3-a:** Given `EMBEDDING_MODEL=gemini-embedding-001` and `EMBEDDING_DIM=768`, when chunks are indexed and a search query is run, then chunk and query embeddings use that configured model and dimension.
- **K4-a:** Given `PINECONE_INDEX_HOST` identifies the configured Pinecone index and `PINECONE_NAMESPACE` is set to `quickbasket_help`, when Help Center vectors are indexed and then searched, then both operations use that same index and namespace, and retrieved vectors retain their chunk text and source metadata.
- **K4-b:** Given `PINECONE_NAMESPACE` is unset or empty, when the Help Center index is built and searched, then both operations use the default namespace `quickbasket_help` in the index identified by `PINECONE_INDEX_HOST`; no local-folder fallback is used.
- **K5-a:** Given the same supplied pages and configuration, when the `quickbasket_help` namespace is rebuilt twice, then each complete rebuild reports identical page and chunk counts and the namespace contains exactly one vector per chunk, with no duplicates from the repeated rebuild.
- **K5-b:** Given a rebuild fails after clearing or partway through writing vectors, when that rebuild ends, then `quickbasket_help` may contain partial or incomplete contents, it returns a clear error, and it does not report success or complete page/chunk counts. Given the same configuration and pages, when a rebuild is retried, then it first clears `quickbasket_help`, then rebuilds it, and completes without duplicate vectors; vectors in other namespaces remain unchanged.
- **K6-a:** Given the indexed page `03-delivery-times-and-fees.md`, when searching “How much is delivery?”, then the first result is the “Delivery times and fees › Delivery fee” passage, includes its source and score, and no more than three results are returned in descending score order.
- **K6-b:** Given the indexed page `09-fresh-food-quality.md`, when searching “doodh kharab tha, wapas kar sakte hain?”, then a relevant passage from that page is returned, such as “Fresh food quality › Milk and yogurt,” with its source and score. That section says spoiled or expired milk or yogurt may be requested for refund within 1 day of delivery.
- **K7-a:** Given the configured Pinecone index metric is cosine and the best returned score is below the configured `MIN_SCORE`, when searching, then the result is `found=false`, has an empty results list, and has `error=None`.
- **K7-b:** Given the configured Pinecone index metric is cosine and the best returned score is equal to or above the configured `MIN_SCORE`, when searching, then that result is eligible and the result is `found=true` with up to three best results ordered by score.
- **K7-c:** Given Help Center content relevant to the supplied pages is not found for “Do you have a shop in Lahore?”, when searching, then the normal not-found result is returned if the best score is below the configured cutoff; no Lahore shop claim is made.
- **K8-a:** Given `PINECONE_API_KEY` or `PINECONE_INDEX_HOST` is missing, when a search needs the Pinecone index, then it returns `found=false`, an empty results list, and a clear configuration error. It does not silently switch to local storage or delete, modify, or rebuild existing Pinecone vectors.
- **K8-b:** Given Pinecone cannot be reached or its query fails, when searching, then it returns `found=false`, an empty results list, and a clear Pinecone service error without raising an uncaught exception or deleting, modifying, or rebuilding existing Pinecone vectors.
- **K8-c:** Given the configured embedding operation fails for a query, when searching, then it returns `found=false`, an empty results list, and a clear embedding error without raising an uncaught exception or deleting, modifying, or rebuilding existing Pinecone vectors.
- **K8-d:** Given a successful search with no result scoring at or above `MIN_SCORE`, when it returns not found, then `error` is `None`; given a Pinecone or embedding failure, then `error` contains a clear explanation. A normal lack of matching content is never reported as an infrastructure or embedding error.
- **K8-e:** Given a rebuild fails while clearing, embedding, or writing the `quickbasket_help` namespace, when the rebuild ends, then it returns a clear error, does not report partial indexing as successful, and leaves the namespace safe for a subsequent clear-and-rebuild.

## 5. Edge cases
- A Help Center folder has no Markdown pages, or a page has no extractable title or sections.
- A section is exactly 800 characters and remains whole, or a longer section is split into chunks with exactly 100 characters of overlap.
- `PINECONE_NAMESPACE` is unset or empty; the Help Center still uses the dedicated `quickbasket_help` namespace for both indexing and search.
- The Pinecone index is unavailable, its namespace cannot be queried, or the embedding model cannot embed a page or query.
- The best cosine score is immediately below, exactly equal to, or above the configured `MIN_SCORE`.
- A rebuild fails after clearing or partway through writing; the next rebuild must safely replace the incomplete contents.
- Search succeeds but no result is relevant enough to meet `MIN_SCORE`; this is not an error.
- “Do you have a shop in Lahore?” has no relevant supplied Help Center content and must not elicit an invented location claim.

## 6. Not included
- Customer-agent tools, conversation behavior, login, or customer data access.
- Ticket creation, refund processing, or staff workflows.
- Frontend, web chat, or backend endpoints.
- Web search or any content source outside `data/help/`.
- Changes to Phase 1 behavior, store rules, or supplied Help Center content.

## 7. Questions and client answers
| Question | Client's answer |
|---|---|
| Which vector service replaces the Qdrant references in the Phase 2 brief and technical requirements? | Pinecone is approved. `PINECONE_INDEX_HOST` identifies the index; `PINECONE_NAMESPACE` identifies the Help Center namespace and defaults to `quickbasket_help`. The configured index metric was verified as cosine. The Phase 2 technical requirements still name Qdrant packages, settings, client contracts, and test helpers; those requirements remain to be reconciled before implementation. |
| What error return shape should a failed rebuild use? | Unresolved in the Phase 2 technical requirements. K5 requires a clear failure result and forbids reporting partial indexing as success; the exact `build_index` failure return/exception contract must be reconciled before implementation. |

## 8. Change log
- v1 (2026-12-23): Feature 04 specification drafted with K1–K8 and approved Pinecone namespace behavior.
