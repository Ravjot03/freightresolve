# Architecture

```mermaid
flowchart TB
    analyst([Analyst]) --> web[Web app<br/>Next.js]
    web --> api[API<br/>FastAPI]
    client([MCP client]) --> mcp[MCP server<br/>read and propose only]

    api --> runtime[Runtime]
    runtime --> ingest[Ingest<br/>Docling and OCR text,<br/>fields by patterns or Haiku]
    runtime --> graph

    subgraph graph [Case graph, LangGraph, checkpointed]
        direction LR
        audit --> investigate --> guard --> draft --> approval --> send --> wait
        wait --> reply[ingest reply] --> verify
    end

    audit -.-> rules[Rules engine<br/>pure Python, Decimal]
    verify -.-> rules
    investigate -.-> sonnet[Claude Sonnet<br/>read-only tools]
    draft -.-> sonnet
    send --> outbox[Outbox<br/>approval check, idempotency key,<br/>lookup, world unchanged]
    outbox --> carrier[(Carrier simulator<br/>own database)]
    carrier -. replies .-> reply

    ingest --> db[(SQLite<br/>cases, documents, messages,<br/>append-only history)]
    graph --> db
    mcp --> db
    api --> db
```

Besides the path shown, verify can return a case to investigate, and any step that cannot go on
safely moves it to `ESCALATED` for a person. The full table of transitions is in
`backend/app/domain/lifecycle.py`.

## What each boundary guarantees

| Boundary | Guarantee | Enforced by |
| --- | --- | --- |
| `domain/` | Money and state rules need no database, network or model | an import test |
| Model to money | The model can make a decision more cautious, never set an amount | `agent/guard.py` |
| Draft to send | The text sent is the text approved | body hash on the approval, rechecked at send |
| Send to carrier | A retry or a second worker does not send twice | unique key, claim, lookup first |
| Documents to model | Document text is wrapped as data; investigation tools only read | `agent/tools.py`, safety tests |
| MCP to the app | No path to sending | the server imports no send code; a test checks it |
| Application to truth | The app never reads the generator's answers | an audit-hook test |

## The send, in order

1. Find an approval matching the current text. None: do not send.
2. Record the intent, with its key, before calling the carrier.
3. Claim the intent, so only one worker proceeds.
4. Ask the carrier whether it already has the key. If it does, record that and stop.
5. Check the case, invoice, replies and text are as they were when approved.
6. Send, then record the result and the new status together.

If the carrier cannot be asked, or anything has moved, a person decides. A small window remains
between step 5 and step 6.
