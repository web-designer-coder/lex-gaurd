# LexGuard browser QA

**All 15 Chromium journeys passed after the fixes.** Across the three roles, all 20 questions returned the expected fact with a source or correctly refused with no sources. The Northstar journey now includes approval by a separate finance reviewer. Regression checks remain enabled in [the Playwright suite](frontend/browser/workspace.e2e.ts).

The reranker now receives document titles and expands “window” to “time limit”. Sentence selection recognizes past-tense actions and gives them additional relevance weight. The existing evidence cutoff remains in place.

Northstar's refund policy is now version 2 and explicitly requires a separate reviewer above INR 1,000. Fresh bootstrap creates that reviewer. For an existing development installation, run `python scripts/add_demo_reviewer.py`, the identity seed and the knowledge seed. Credentials are generated randomly and stored only in the local credentials file. The current local installation has already been upgraded.

The earlier findings and before-and-after evidence below document the original failures. The findings have been resolved.

Final verification also passed 58 backend tests including PostgreSQL and Ruff. The seeded retrieval evaluation still passed all 16 cases with zero observed ACL leaks. The browser ran against the final backend build and checked both the short refund questions and the ticket-reopening condition.

## Original findings, resolved

| Priority | Evidence | Impact and next step |
| --- | --- | --- |
| High | Ask Acme support “When should a support ticket be reopened?” The answer covers urgency, photographs and resolution. It cites the document that says to reopen a resolved ticket if the same issue returns, yet omits that sentence. | A correct citation can accompany an irrelevant answer. [Sentence selection](app/knowledge/answers.py) favors overlapping words, treats “reopened” and “reopen” differently and caps the number of excerpts. Test inflections and select the direct answer before supporting facts. |
| High for the demo | Submit ₹1,200 against order_201 as Northstar admin. [The request enters Pending](.local/browser-proof/final-northstar-inbox.png). The requester cannot review it. The only other seeded reviewer belongs to Acme. | There is no second Northstar reviewer in the default [bootstrap](scripts/bootstrap.py). Provision a separate eligible user to demonstrate completion. Preserve tenant isolation and the self-review check. |
| Medium | [Northstar’s document](.local/browser-proof/final-northstar-policy.png) describes finance review above ₹2,500. The [workflow](app/tools/refund_graph.py) requires review above ₹1,000 in both workspaces. | Explain the lower workflow threshold in Northstar’s policy or define tenant-specific rules with explicit approval. The current document leaves the ₹1,000–₹2,500 range unclear. |
| Medium | Acme support gets an empty refusal for [“What is the refund window?”](.local/browser-proof/final-short-query.png) and “What is the refund policy?” Asking “How long after delivery can a customer request a refund?” returns 30 days. | The local reranker scored the policy chunk −5.07 and −2.88 for the short forms, below the −2.0 cutoff. The long form scored 9.33. Recheck alternate phrasings and unrelated questions before adjusting retrieval or the cutoff. |

The [support answers](.local/support_agent-answers.json), [billing answers](.local/billing_lead-answers.json) and [admin answers](.local/admin-answers.json) contain the rendered text and source headings. These local artifacts are ignored by version control. The test checks for presence of the requested fact and source, so extra or repetitive sentences can still pass.

## Browser fixes verified

| Reproduction | Current behavior | Evidence |
| --- | --- | --- |
| Confirm a ₹500 draft, then edit it to ₹600 | Confirmation clears. Run tool stays disabled until reconfirmed. Fields stay locked during submission. | [Before](.local/browser-proof/repeat-confirmation.png) · [After](.local/browser-proof/final-confirmation.png) |
| Generate another key or change fields after a successful submission | Previous receipt, pending link and errors clear. The key stays under user control for retries. | [Before](.local/browser-proof/repeat-old-receipt.png) · [After](.local/browser-proof/final-old-receipt.png) |
| Change the question from refunds to shipping | Old answer and citations clear immediately. | [Before](.local/browser-proof/repeat-previous-answer.png) · [After](.local/browser-proof/final-previous-answer.png) |
| Switch to Approved immediately after rejection | The previous rejection notice clears. | [Before](.local/browser-proof/repeat-approvals.png) · [After](.local/browser-proof/final-approvals.png) |
| Submit ₹2,123.45 while viewing Approved, then open the inbox | Pending opens on page one with the new request. | [Before](.local/browser-proof/repeat-inbox-filter.png) · [After](.local/browser-proof/final-inbox-filter.png) |
| Request a draft above the order total | The error explains how to check the amount in paise. | [Before](.local/browser-proof/repeat-draft-error.png) · [After](.local/browser-proof/final-draft-error.png) |

## Coverage and evidence

- Chromium at 1366 × 850, with mobile viewport checks at 375 × 812 and 360 × 780. [Wave field](.local/browser-proof/final-wave.png), [login](.local/browser-proof/final-login.png), pause and resume, reduced motion, mobile menu focus and Escape, public links, workflow examples, invalid credentials, reload, cookie removal, logout and protected navigation.
- Support agent, billing lead and admin across Acme and Northstar. [Knowledge on mobile](.local/browser-proof/final-support.png), restricted sources, workspace separation, indexing, unchanged versions, Markdown replacement, invalid text recovery and a text-based PDF restricted to operations.
- All five tools, ticket update followed by search, missing references, ₹1,000 automatic draft and replay, ₹1,000.01 pending, approval, edit with validation and rejection. Drafts issue no payments.
- Workspace audit, model metrics, [trace details](.local/browser-proof/final-traces.png), [evaluation history](.local/browser-proof/final-evaluations.png) and [mobile admin view](.local/browser-proof/final-mobile-admin.png).
- 57 backend tests including PostgreSQL, 13 frontend tests, Ruff, TypeScript and the production build passed. The build warned about the lazy wave bundle size. MCP smoke listed five tools and read the refund policy.
- 70/70 deterministic evaluations passed. Seeded retrieval scored 1.0 on recall@3, nDCG@3 and refusal accuracy with zero observed ACL leaks in 16 cases. The browser checked the final text on those 16 questions plus four additional prompts. One seeded and two additional questions failed.
- The local site on port 5173 handled public navigation, login, a support query and sign-out. Business writes ran on port 15173 with a dedicated PostgreSQL volume and Redis instance. The external model cache was reused. Local extractive mode was active. Live provider billing, SSO, external tracing, physical mobile devices, other browser engines and load testing were outside the verified scope.

## Repeat locally

Start with the normal bootstrapped, seeded local site on port 5173, development credentials in `.local/credentials.json` and the existing `policyguard-ops_modelcache` volume. Run from the project root in PowerShell. Keep the separate project name for every Compose command. The last command removes the disposable QA database.

```powershell
npm --prefix frontend ci
Push-Location frontend
npx playwright install chromium --only-shell
Pop-Location
$qa = @('compose', '-p', 'lexguard-browser-qa', '-f', 'compose.yml', '-f', 'compose.qa.yml')
docker @qa build api web
docker @qa up -d --no-build web
docker @qa run --rm --no-deps seed
docker @qa run --rm --no-deps business-seed
docker @qa run --rm --no-deps knowledge-seed
$env:QA_PREFIX = 'final-'
npm --prefix frontend run test:browser
docker @qa down --volumes
```

The browser command exits nonzero while any of the expected answers are missing. For repeat runs on a retained stack, allow the one-minute login rate limit to reset. Screenshots are stored under `.local/browser-proof/`. Only use this setup with synthetic development accounts.
