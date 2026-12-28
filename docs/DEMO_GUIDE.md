# Five minutes with Veridex

Follow the [README setup](../README.md#interactive-portfolio-demo--m16-under-verification). Use a short checkout path without spaces, an ordinary user account and a trusted workstation. The launcher uses a private Unix socket and embedded Qdrant. It needs neither Docker nor a running system database. The separate [Docker rehearsal](release.md) still rejects logins.

Run `make demo` and leave that terminal open. Visit http://127.0.0.1:8765/demo. Use `DEMO_PORT=8766 make demo` if needed. Port 8000 is reserved. Local demo roles are selectable identities, so never forward the port or use real records. The normal login screen at the root is separate.

| Minute | Show | Explain |
|---|---|---|
| 1 | Open Overview and Document library as analyst | Counts reflect the current grants. CTR-044 has a superseded first version and a current revision. |
| 2 | Open Ask Veridex and choose a Q3 question. Press Ask and open the citation | USD 5 million approved less USD 3.2 million spent leaves USD 1.8 million. Decimal division gives 64%. The October revision has a different scope. |
| 3 | Ask for INV-072, then try the unsupported claim. Switch to outsider | Compare both totals. Missing evidence results in abstention. Switching roles discards the prior workspace. |
| 4 | Select owner and upload a synthetic PDF under Processing and jobs | Confirm local processing, refresh after normalization, explicitly approve and refresh again. Only the owner may approve. Retry appears during an eligible transient failure backoff. Editors can upload and revise. |
| 5 | Compare hybrid and corrective traces, evaluation results and health | More searches lost coverage. Recorded benchmark timings and live readiness have different scopes. |

In the M17 workspace, Overview's research shortcuts prefill existing supported questions, while current document links open a title-filtered library. The research panel separates the answer from its sources: select a citation to open the authorized excerpt in the right-hand drawer; press Escape or Close preview to return. Editing a question clears its previous sources. On mobile, the evidence panel stacks below research and the navigation scrolls independently.

Search retrieves matching evidence. Chat recognizes the listed prompts and M11 contract questions. The version prompt targets CTR-044. The default uses exact extraction and code for arithmetic. If the pinned local M11 model and llama-completion already exist, start with `DEMO_GEMMA=1 make demo` to enable offline contract clause selection. One inference runs at a time. Missing or busy inference falls back to retrieval. Never download a model on startup.

Use `make demo-status` and `make demo-stop` from the same checkout. Ctrl-C also requests shutdown. Restart preserves data. After stopping, `make demo-reset` requires typing RESET and removes the marked demo directory only. A surviving postmaster.pid requires operator inspection. Do not remove IPC segments or stop unrelated clusters.

For release verification prepare the [release assets and Chromium](release.md), then run `make gate-M16` with the demo stopped. It exercises two sequential starts of a disposable cluster and then runs gate-M15, including Docker and security checks. Browser screenshots are generated under .veridex only after the workflow reaches the capture steps.

### M18 synthetic email workspace

In Ask Veridex choose **Search**, then search `LANTERN-905`. Open the PDF attachment citation to inspect the message ID and original page evidence. `ZEPHYR-427` is in the message body; `NIGHTFALL-512` is in the restricted reply and is not visible to the reader. The thread is provenance, never an access grant. The latest demo seeds two synthetic emails using a separate revision marker so existing M16 records need not be reset.

After starting the demo, an authorized owner can stage a folder of synthetic `.eml` exports and run the following (get the corpus ID from the workspace API; use the same mailbox identifier for repeated imports):

```sh
uv run --locked --group dataset --group embeddings python -m veridex.mailbox \
  /path/to/synthetic-mail --url http://127.0.0.1:8765 \
  --corpus YOUR_CORPUS_UUID --mailbox synthetic-v1 --confirm-synthetic
```

This scans at most 100 local message files per run. It replays existing registry receipts rather than duplicating documents; it is not a provider delta API or a remote mailbox connection. Newly registered messages remain quarantined until the approved local worker and explicit owner publication workflow finish. The import stops on errors, preserves already committed receipts, and may safely be re-run with identical inputs. No personal or organizational mail in the demo. Run `make gate-M18` to verify all inherited gates and the new email tests.


## Public live answer-first demo (M25)

Open the [public document assistant](https://workspace-showcase.up.railway.app/showcase).
Ask “What is the approved amount for CR-017?” and open the USD 500,000 citation.
Ask “When is LANTERN-905 inspection scheduled?” to verify the email attachment.
Ask “What is the invoice total for INV-072?” to see conflicting sources.
Ask “What is the approved amount for CR-999?” to see insufficient evidence.
Search evidence is a separate ranked-passage mode. Desktop and mobile
citations expose current source excerpts, not unrestricted document access.
Only supported synthetic questions are answered; no LLM requests are made.
For the cumulative release gate run `make gate-M25`; see [M25](milestones/M25.md).

## AI research (M26)

In the live demo select **AI research**, type “What termination notice does the latest supplier agreement require?”, and check the fictional-corpus consent box. The actual hosted model selected the current contract's 30-calendar-day notice and the citation opened the exact line in CTR-044 v2. Use **Ask a question** for deterministic answers and **Search evidence** for ranked passages without provider calls. Do not enter confidential or personal information. If the model quota is exhausted, use the other two modes. The account-level Free allowance and hosting trial are not permanent guarantees. See [M26](milestones/M26.md) for evaluation and operational evidence.


## Hiring-manager walkthrough — final live release

Open [Veridex](https://workspace-showcase.up.railway.app/showcase) without a
login. Use fictional data only.

| Time | Interaction | What it demonstrates |
| --- | --- | --- |
| 0:00–1:00 | Select **Ask a question**. Ask “What is the approved amount for CR-017?” Verify USD 500,000.00 in the workbook citation. | Schema-preserving extraction, version-aware retrieval, exact financial values and source visibility. |
| 1:00–2:00 | Ask “When is LANTERN-905 inspection scheduled?” Verify November 23, 2026 in the email attachment. | MIME and attachment parsing, provenance and original-page evidence. |
| 2:00–3:00 | Ask “What is the invoice total for INV-072?” Compare the conflicting citations; “What is the approved amount for CR-999?” abstains. | Conflict handling, missing-evidence behavior, avoiding fabricated answers. |
| 3:00–4:00 | Select **AI research**, consent to synthetic-only provider use, and ask “What termination notice does the latest supplier agreement require?” Verify 30 calendar days in the current contract. If quota is unavailable, switch to exact answers or retrieval. | Real bounded Groq evidence selection, validated citations, admission and cost limits. |
| 4:00–5:00 | Open **Quality & traces**. Compare the live HTTP result and trace ID with the separate historical evaluations. | Observability, evaluation design, reproducibility, honest metric boundaries, and operational controls. |

The protected workspace is for the authorized owner/readers; do not share
test credentials or enable anonymous document writes. In an interview, explain
the independently reviewed synthetic email/PDF ingestion, grant transition,
and exact verified private answer recorded in [M27](milestones/M27.md).
Discuss the rollback and final release [M29](milestones/M29.md), including
why only the accepted runtime is pinned. A browser trace is session-only.

## M36 public workspace

Start in **Ask a question**. Choose **Verify a budget change**, open the
citation and compare the reading view with **Exact source**. Use **Search
evidence** to find passages by keyword. On desktop, **Search by title**
submits a document title as a keyword query. The title itself may be
absent from the indexed text. The full library is in the navigation menu.
**AI research** requires separate consent and only accepts fictional data.
