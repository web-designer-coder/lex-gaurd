# Local development retrospective

## Damaged-goods questions returned no answer

The seeded damaged-goods question ranked the correct document at approximately -0.77. The original raw-score cutoff of 0.0 rejected it. The local default moved to -2.0 after checking a small set of seeded questions and unrelated examples. A regression test covers the observed score and a low-scoring example. The cutoff still needs calibration against each deployment's own questions and documents.

## Compose database port conflict

The Windows host could not bind the default PostgreSQL port 55432 during a rebuild. The existing local environment had previously used 15432. Restoring `DB_HOST_PORT=15432` in the local `.env` allowed Compose to start with the existing database volume. Host-side database URLs must match the selected port.

## Follow-up work

- Expand the relevance evaluation set beyond the small synthetic corpus.
- Verify hosted model and Langfuse integration with deployment credentials.
- Record representative latency and cost under the intended workload.
