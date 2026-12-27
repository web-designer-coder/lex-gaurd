# Knowledge retrieval

## Workflow

An authenticated knowledge administrator submits text or a `.txt`, `.md` or text-based `.pdf` file. The API validates the document ACL, chunks the text, embeds each chunk and writes a versioned document. A new version retires the previous version from search in the same transaction. Repeating an identical version is safe. Conflicting content or metadata returns HTTP 409.

Every query resolves the user's tenant, roles and groups from the identity database. The SQL first materializes the current authorized corpus. A document is visible to its tenant when explicitly marked tenant-wide or when at least one allowed role or group matches. Restricted documents cannot be tenant-wide. The same filter protects individual source lookups.

Dense ranking uses pgvector cosine distance. Lexical ranking uses PostgreSQL English text search for matching, stemming and stopword removal. BM25 is computed over authorized chunks with `k1=1.2` and `b=0.75`. The corpus statistics also use the authorized corpus. Reciprocal rank fusion combines the two rankings before the local cross-encoder reranks the candidates. The implementation uses exact vector scans for the filtered corpus. It has no approximate index or scale benchmark yet.

## Models and answers

The default embedding model is `BAAI/bge-small-en-v1.5` with 384 dimensions. The default reranker is `Xenova/ms-marco-MiniLM-L-6-v2`. FastEmbed downloads model files on first use. Compose persists them in `modelcache`. An initial download requires network access and can take several minutes. Model inference runs on CPU. The defaults target English text.

The default `ANSWER_MODE=extractive` returns exact source excerpts and citations locally. Hosted passage selection uses the configured routes in [MODEL_GATEWAY.md](MODEL_GATEWAY.md). Providers receive the question and authorized excerpts after local Presidio screening. LexGuard validates the returned passage IDs and assembles citations from the redacted excerpts. Titles and workspace identifiers stay outside the hosted prompt.

Both answer modes exclude chunks that match known instruction markers. The screening rules and English PII recognizers can miss unfamiliar formats and can withhold benign text. Presidio detects supported names, contact details, card and account formats, and selected national identifiers. Review tenant data requirements before enabling the hosted path. The authorized source endpoint can still return the original document excerpt.

Changing the embedding model requires a 384-dimensional model and reindexing documents under new versions. Queries exclude chunks from other embedding models. Set `RERANK_MIN_SCORE` to calibrate refusal behavior against representative data. The default raw cross-encoder cutoff is -2.0. It includes the seeded damaged-goods example, which scored approximately -0.77 in the local run. Recalibrate for your own corpus and model.

## Operations

The JSON ingestion endpoint is `POST /api/knowledge/documents`. File ingestion uses `POST /api/knowledge/documents/upload` with multipart fields `metadata` containing JSON and `file` containing the document. The query endpoint is `POST /api/knowledge/query` with a `question` field. An authorized citation can be rechecked at `GET /api/knowledge/sources/{chunk_id}`. Use the OpenAPI page for the complete contracts.

File uploads are limited to 5 MiB and PDFs to 100 pages. Scanned PDFs require OCR outside this phase. Extracted text is limited to 250,000 characters and ingestion to 512 chunks per document. The development seed is in `app/knowledge/fixtures.json` and can be rerun safely. It is disabled outside development.

## Evaluation

After seeding, run `docker compose run --rm api python -m app.knowledge.evaluate`. For a local Python environment, run `uv run python -m app.knowledge.evaluate`. The command reports recall@k, nDCG@k, refusal accuracy and observed ACL leaks. It exits nonzero when its gates fail. The default gates are recall@3 of at least 0.7, all four refusal cases passing and zero observed leaks. Options allow explicit threshold changes.

The initial local run used the real embedding and reranking models with PostgreSQL 19 in PGlite and pgvector. On the 16 synthetic cases, recall@3 and nDCG@3 were 1.0, refusal accuracy was 1.0 and observed ACL leaks were 0. The dataset is small and curated. These results do not establish production quality or prove the absence of leaks. CI also runs SQL integration tests against PostgreSQL with pgvector. Production concurrency and scale still need testing on a full PostgreSQL deployment.
