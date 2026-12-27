# Phase 7 functional evaluations

The versioned suite in `evals/functional_v1.json` contains 70 synthetic cases.

| Category | Cases | Checks |
| --- | ---: | --- |
| Grounding | 30 | Actual extractive answers cite the expected source sentence and every claim is an exact source quote. |
| No evidence | 6 | Empty retrieval results produce an insufficient-evidence response. |
| Tool contracts | 16 | Named production tool schemas accept or reject the supplied arguments as expected. |
| Answer schemas | 10 | The production answer contract accepts or rejects structured outputs as expected. |
| Refund decisions | 8 | The actual LangGraph workflow chooses automatic review or approval at the amount boundary. |

These cases exercise fixed evidence and tool contracts. They do not measure retrieval ranking against a live corpus or autonomous tool selection. The security-focused leak and injection evaluations in the original Phase 7 scope are outside this implementation.

## Run locally

```powershell
uv run python -m app.evals.run
uv run pytest -q tests/test_functional_evals.py
```

The command writes `.local/evals/functional.json`. Any failed case exits with status 1. The report includes per-case results and category accuracy. Use `--report <path>` to change the destination. The suite must contain at least 50 unique case IDs and all required categories.

## Optional model judge

Set `EVAL_JUDGE_MODEL` to a supported LiteLLM model ID and `EVAL_JUDGE_API_KEY` to its provider key, then run

```powershell
uv run python -m app.evals.run --judge --report .local/evals/judged.json
```

This sends the synthetic grounding questions, evidence and answers to the configured provider and may incur charges. Every judged grounding case must score at least 0.8. Provider errors fail the gate. The deterministic checks remain active. Live judge connectivity requires real credentials and was not verified locally.

## CI

The **Functional evaluation gate** job runs on pushes and pull requests and uploads JSON reports. To enable the paid judge, set the repository variable `ENABLE_EVAL_JUDGE` to `true`, set `EVAL_JUDGE_MODEL`, and configure the `EVAL_JUDGE_API_KEY` Actions secret. The hosted step is skipped for pull requests from forks. A failing job blocks merging when its status is configured as a required check in the repository.
