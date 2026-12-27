# FreightResolve

**A case is not closed until the money is proven right.**

Freight carriers often bill the wrong rate, a service nobody asked for, or the same shipment twice.
An agent that handles freight billing exceptions for a broker: it audits each carrier invoice, opens
a case for anything wrong, drafts a dispute, waits for a person to approve it, follows up, and closes
the case only after the corrected invoice passes a fresh audit.

**A portfolio project. All companies, shipments, documents and money are fictional. No real messages
are sent: the carrier is a simulator.**

![Case page: the invoice beside the calculation, findings and draft](docs/screenshots/case.png)

Built with Python, FastAPI, LangGraph, the Anthropic SDK (Claude Haiku and Sonnet), Docling OCR,
SQLite, the Model Context Protocol, Next.js and Playwright.

```mermaid
flowchart LR
    A[Read documents] --> B[Audit<br/>code computes money]
    B --> C[Investigate and draft]
    C --> D{Person approves<br/>this exact text}
    D --> E[Send once]
    E --> F[Read reply]
    F --> G{Corrected bill<br/>passes audit?}
    G -- yes --> H[Resolved]
    G -- no --> C
```

## Run it

Needs Python 3.12 (or 3.11), Node 22 and `make`. Developed on macOS; no Docker.

```
make setup && make demo
```

Open http://127.0.0.1:3000 and click **Load demo data**. The first load reads the scanned documents
with OCR (it downloads the OCR models once) and takes a few minutes. The demo makes no model calls,
so it needs no API key and costs nothing. [docs/demo-script.md](docs/demo-script.md) is a
ten-minute walkthrough.

On Linux without a GPU, install CPU-only PyTorch before `make setup`, or several gigabytes of CUDA
libraries come with it:

```
python3 -m venv .venv
.venv/bin/pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
```

To use Claude models, put `ANTHROPIC_API_KEY` and `LLM_MODE=live` in `.env` and run `make dev`.
Spending stops at `MAX_SPEND_USD` (default 10).

## How it works

- **Code computes money.** A rules engine in `Decimal` prices each invoice against the rate
  agreement. No model output is used as an amount.
- **Code owns case state.** Only a transition table changes a status.
- **Nothing is sent without approval of that exact text.** Editing a draft voids the approval.
- **One send per message**, through an outbox with a unique idempotency key and a lookup before
  any retry.
- **Documents are data.** Text in a document or a carrier reply is never followed as an instruction.

Models do two jobs: Claude Haiku reads fields from documents, and Claude Sonnet investigates and
drafts. [docs/architecture.md](docs/architecture.md) has the diagram.

## Results

Full run on 2026-12-25 on synthetic data, seed 42. Held-out split, 18 cases, run once:

| | Rules only | Single model call | Full agent |
| --- | --- | --- | --- |
| Decision correct | 94.4% | 77.8% | 100% |
| Both amounts correct | 94.4% | 77.8% | 100% |
| Exception precision / recall | 100% / 100% | 71.4% / 83.3% | 100% / 100% |
| Model cost per case | $0 | $0.015 | $0.059 |

**What the gap means:** rules only and the full agent differ by one case, a scanned invoice the text
patterns could not read and Claude Haiku could. The agent's decisions come from the rules engine, so
100% shows that extraction and the workflow held up on synthetic data, not that a model can price
freight invoices.

The full agent had no duplicate send, no unapproved send and no wrongly closed case. The send path
also passed all 13 crash scenarios, against 7 for an unguarded baseline
([reports/crash-matrix.md](reports/crash-matrix.md)).

Read these with the [limitations](#limitations). Every miss is listed in
[reports/eval.md](reports/eval.md).

## Commands

```
make demo        # fresh database, synthetic data, no model calls
make demo-again  # restart the demo on the same database
make dev         # the app with the settings in .env
make test        # about 7 minutes, mostly the crash matrix
make e2e         # browser test of the golden case
make eval        # reports/eval.md, free; LIVE=1 prints a cost estimate first
make accuracy    # field extraction on development documents
make crashtest   # reports/crash-matrix.md
```

![Case queue](docs/screenshots/queue.png)

## MCP server

An MCP client can read cases and leave proposals. It has no tool that approves, sends or changes a
status; proposals appear on the case page for the analyst. Client configuration (stdio), after
`make setup migrate`:

```json
{
  "mcpServers": {
    "freightresolve": {
      "command": "/path/to/repo/.venv/bin/python",
      "args": ["-m", "app.mcp.server"]
    }
  }
}
```

It reads the database named in `.env`, the one `make dev` uses.

## Limitations

- The data is synthetic, with three document layouts that the text patterns were written for.
  Nothing here says how well it reads real freight documents.
- The full agent's decisions and amounts come from the rules engine, and the same person wrote both
  that engine and the data generator from one specification. The quality of the model's
  investigation and drafts is not measured.
- The single model call was not given the audit rules, so it is not a like-for-like comparison.
- The carrier is a simulator that can be asked whether it received a message. Email cannot.
- No sign-in, no accounts, one analyst, one machine. Both servers listen on localhost only.
- A document that cannot be read is flagged, but its values cannot be corrected on screen.
- The CI workflow has never run.

## Layout

`backend/app` (domain, extraction, agent, api, sim, mcp) · `web` · `data` (generator) · `eval` ·
`reports` · `docs` ([case study](docs/case-study.md), [rule
decisions](docs/decisions/0001-rule-interpretations.md))

## License

[MIT](LICENSE)
