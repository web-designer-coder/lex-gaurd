# Phase 6 verification

Phase 6 is complete for the local functional scope. The default deployment uses local extractive answers. Hosted providers and Langfuse need credentials and a live deployment check.

## Results

| Area | Verification |
| --- | --- |
| Phase 1 | Readiness and a seeded workspace session through the web proxy passed. |
| Phase 2 | Parser, ranking and citation tests passed. A seeded refund question returned a cited answer through the web proxy. |
| Phase 3 | The live tool catalog and read invocation passed. The MCP client listed five tools and read the refund policy. |
| Phase 4 | A synthetic refund draft entered the approval inbox and was approved by the seeded billing lead. This created a draft and audit records. No payment was issued. |
| Phase 5 | Security hardening and red-team validation were not tested in this verification. |
| Phase 6 | Selected backend tests passed against disposable PostgreSQL, including gateway events, spending and latency summaries. Offline provider streaming and local OTLP/Langfuse receiver tests passed. Live dashboard endpoints returned successfully. |

Frontend component tests passed, including the model performance panel, and the production build passed. The browser was unavailable for interactive visual verification. Live HTTP checks used the deployed web proxy.

## Reproduce normal workspace checks

Run `python scripts/verify_workflows.py` against the seeded local stack. The optional `--exercise-draft` flag creates a synthetic draft and audit records. Run `python scripts/mcp_smoke.py` for the MCP read flow.

The model panel has no latency samples until hosted gateway requests run. Live provider response formats, billing and Langfuse ingestion remain unverified without real credentials.
