# Order 6 local verification

An isolated Docker Compose pilot ran with the seeded Acme and Northstar documents
and extractive answers. Requests went through the web proxy to the running API.

| Run | Requests | Accuracy | Errors | p50 | p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Single pass, concurrency 2 | 12 | 100% | 0 | 84.57 ms | 1,064.00 ms |
| Three passes, concurrency 4 | 36 | 100% | 0 | 110.80 ms | 462.79 ms |

Both runs passed the default quality, latency and request-error gates. The second
run reused the running instance after the first run, so model warm-up and caching
can affect the comparison. These measurements describe this local environment.

A PostgreSQL custom-format snapshot was restored into a temporary database and
its migration revision was confirmed as `0010_ingestion_jobs`. The temporary
database was removed after verification.

All 96 backend tests passed against the isolated PostgreSQL environment.
Ruff passed across the repository. The scheduled GitHub workflow
and external identity provider require a configured deployment and have not been
run against a live pilot environment. No cloud deployment was created.
