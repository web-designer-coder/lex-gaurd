# Order 6 · Pilot operations

The pilot scorecard measures answers through the running web API. It checks the cited
source, quoted evidence, expected answer phrases, request errors and end-to-end latency.
The bundled cases use synthetic Acme and Northstar policies. They are a starting
benchmark and need replacement or extension with reviewer-approved pilot examples.

## Local run

Start and seed the stack as described in [README.md](README.md), then run

```powershell
python -m app.pilot.scorecard
python -m app.pilot.scorecard --concurrency 4 --repeats 3 --report .local/pilot/load.json
```

The default target is `http://localhost:5173`. The runner reads the local demo accounts
from `.local/credentials.json`, signs in once per required account, queries the workspace
and signs out. Results go to `.local/pilot/scorecard.json` by default. Queries can
generate ordinary traces and may incur model-provider charges when hosted answers are
enabled. Use an isolated environment for load runs and agree on the request budget first.

Exit 0 means all gates passed, 1 means a quality, latency or request-error gate failed,
and 2 means setup failed. The default gates require at least 90% case accuracy, p95
at or below 15,000 ms and zero request errors. Set `--min-accuracy` and
`--max-p95-ms` to the pilot's agreed targets. Concurrency and repeats each range from
1 to 20. The runner reports nearest-rank p95 and median request duration, including
failed requests. A small sample cannot establish production capacity.

## Pilot cases

Use `--cases path.json` and `--accounts path.json` for another workspace. See
[`evals/pilot_v1.json`](evals/pilot_v1.json) for the case format. Each case selects
one account by tenant slug and role, names a source by external key and lists phrases
that must appear in the answer. Account entries contain `tenant`, `roles`, `email`
and `password`. Exactly one account must match each tenant and role. Keep account
files and private case data out of version control.

The scorecard measures phrase and citation agreement. Reviewers should also sample
answers for completeness, ambiguity and usefulness. Use representative questions,
including paraphrases, and review failures before changing thresholds.

## Scheduled checks and alerts

The `Pilot quality scorecard` GitHub Actions workflow is disabled until the repository
variable `PILOT_ENABLED` is `true`. Set `PILOT_BASE_URL` to the reachable pilot
web origin and the Actions secret `PILOT_ACCOUNTS_JSON` to the account array.
Optionally set `PILOT_CASES_JSON` to a complete case suite and set
`PILOT_MIN_ACCURACY` and `PILOT_MAX_P95_MS` to agreed thresholds. Use dedicated
pilot accounts. The runner must be able to reach the origin.

The workflow runs every six hours and can also be launched manually. Failed gates
fail the workflow and publish the scorecard artifact when available. Configure GitHub
Actions failure notifications for the pilot owner. This is periodic measurement,
and GitHub scheduling can be delayed. It is not a continuous availability monitor.
The local CI check separately runs the scorecard against a seeded API.

## Database snapshots

```powershell
python scripts/pilot_snapshot.py
python scripts/pilot_snapshot.py --verify-restore
```

The script exports the Compose database to a new file under `.local/backups`.
The optional verification restores the export into a newly created temporary
database, checks the migration revision and removes that temporary database.
It leaves the snapshot in place. Use `--project` for a different Compose project
and `--output` for a new destination. Existing files are never overwritten.
Snapshots contain workspace data. Arrange storage, retention and periodic restore
drills with the deployment owner. This script does not configure managed database
backups or restore over a running workspace.

## Release handoff

1. Deploy the application and persistent services using the target environment's
   deployment process. See [DEPLOYMENT_NOTES.md](DEPLOYMENT_NOTES.md).
2. Confirm readiness and perform a real sign-in with the configured identity
   provider if the pilot uses SSO. Provider connectivity requires that environment.
3. Seed or import approved pilot documents and review the case expectations.
4. Run a single scorecard, then an agreed bounded load run. Record latency,
   quality, errors and the environment used.
5. Verify a snapshot restore and enable scheduled checks and owner notifications.
6. Review failures and decide whether to expand the pilot.

The local verification is recorded in [PILOT_VERIFICATION.md](PILOT_VERIFICATION.md).
Cloud deployment, provider sign-in and scheduled notifications require a configured
external environment.
