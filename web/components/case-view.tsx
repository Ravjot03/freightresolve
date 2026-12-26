"use client";

import { useState } from "react";

import { Problem, Status } from "@/components/ui";
import { api, type CaseDetail, changed, label, money, useApi } from "@/lib/api";

export function CaseView({ id }: { id: string }) {
  const path = `/api/cases/${encodeURIComponent(id)}`;
  const { data, error } = useApi<CaseDetail>(path);
  const [viewer, setViewer] = useState<{ id: number; page: number } | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function act(url: string, body: unknown) {
    setBusy(true);
    setProblem(null);
    try {
      await api(url, body);
    } catch (e) {
      setProblem((e as Error).message);
    } finally {
      setBusy(false);
      changed();
    }
  }

  if (!data) return <Problem message={error ?? "Loading…"} />;
  const first = data.documents.findLast((d) => d.type === "invoice") ?? data.documents[0];
  const shown = viewer ?? (first ? { id: first.id, page: 1 } : null);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-xl font-semibold">{data.id}</h1>
        <Status value={data.status} />
        <span>{data.carrier} · invoice {data.current_invoice} · PRO {data.pro_number}</span>
        {data.days_left !== null && (
          <span className={data.contest_warning ? "font-semibold text-rose-600" : "text-slate-500"}>
            {data.days_left} days left to contest
          </span>
        )}
      </div>
      <Problem message={problem ?? error} />

      <div className="grid gap-4 lg:grid-cols-2">
        <section aria-label="Documents" className="space-y-2">
          <div className="flex flex-wrap gap-2">
            {data.documents.map((d) => (
              <button
                key={d.id}
                type="button"
                className={`btn ${shown?.id === d.id ? "btn-primary" : ""}`}
                aria-pressed={shown?.id === d.id}
                onClick={() => setViewer({ id: d.id, page: 1 })}
              >
                {label(d.type)} {d.id}
              </button>
            ))}
          </div>
          {shown && (
            <iframe
              // A new key makes the viewer jump to the cited page.
              key={`${shown.id}-${shown.page}`}
              title={`Document ${shown.id}`}
              src={`/api/documents/${shown.id}/file#page=${shown.page}`}
              className="h-[75vh] w-full rounded-lg border border-slate-300 bg-white dark:border-slate-700"
            />
          )}
        </section>

        <div className="space-y-4">
          <section className="card" aria-labelledby="calc">
            <h2 id="calc" className="font-semibold">Calculation</h2>
            <p className="text-sm text-slate-500">
              {data.agreement_version && `Rate agreement version ${data.agreement_version}`}
              {data.freight_class && ` · class ${data.freight_class}`}
            </p>
            <table className="mt-2 w-full text-sm">
              <thead><tr><th>Line</th><th>Billed</th><th>Expected</th></tr></thead>
              <tbody>
                {data.lines.map((line, i) => (
                  <tr key={`${line.code}-${i}`} className={`border-t border-slate-200 dark:border-slate-800 ${line.expected !== null && line.expected !== line.billed ? "bg-rose-50 dark:bg-rose-950/40" : ""}`}>
                    <td>{label(line.code)}</td>
                    <td className="tabular-nums">{money(line.billed)}</td>
                    <td className="tabular-nums">{money(line.expected)}</td>
                  </tr>
                ))}
                <tr className="border-t-2 border-slate-400 font-semibold">
                  <td>Total</td>
                  <td className="tabular-nums">{money(data.billed_total)}</td>
                  <td className="tabular-nums" data-testid="expected-total">{money(data.expected)}</td>
                </tr>
              </tbody>
            </table>
            <p className="mt-2">Disputed: <strong data-testid="disputed">{money(data.disputed)}</strong>
              {data.recovered !== null && <> · Recovered: <strong data-testid="case-recovered">{money(data.recovered)}</strong></>}
            </p>
          </section>

          {data.findings.length > 0 && (
            <section className="card" aria-labelledby="findings">
              <h2 id="findings" className="font-semibold">Findings</h2>
              <ul className="space-y-3">
                {data.findings.map((f, i) => (
                  <li key={i}>
                    <p className="text-sm font-medium">{label(f.type)} → {label(f.action)}{f.delta && ` · ${money(f.delta)}`}</p>
                    <p className="text-sm">{f.reason}</p>
                    <p className="flex flex-wrap gap-x-3 text-sm">
                      {f.evidence.map((e, j) => (
                        <button key={j} type="button" className="cursor-pointer text-sky-700 underline dark:text-sky-300" onClick={() => setViewer({ id: e.document_id, page: e.page })}>
                          {label(e.document_type)}, page {e.page}: {label(e.field)}
                        </button>
                      ))}
                    </p>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {data.investigation && (
            <section className="card" aria-labelledby="summary">
              <h2 id="summary" className="font-semibold">Agent summary</h2>
              <p className="text-sm">{data.investigation.summary}</p>
              {data.investigation.open_questions.map((q, i) => (
                <p key={i} className="text-sm text-amber-700 dark:text-amber-300">Open question: {q}</p>
              ))}
            </section>
          )}

          {data.draft && (
            <DraftPanel
              key={data.draft.body_sha256}
              draft={data.draft}
              proposals={proposals(data).filter((p) => p.message_id === data.draft?.message_id)}
              path={path}
              busy={busy}
              act={act}
            />
          )}
          {proposals(data).some((p) => p.kind === "decision") && (
            <section className="card text-sm" aria-labelledby="proposals">
              <h2 id="proposals" className="font-semibold">Proposed by an assistant</h2>
              {proposals(data).filter((p) => p.kind === "decision").map((p, i) => (
                <p key={i}>{label(p.action ?? "")}: {p.why}</p>
              ))}
            </section>
          )}
          {(data.draft || data.status === "ESCALATED") && (
            <RejectPanel escalated={data.status === "ESCALATED"} path={path} busy={busy} act={act} />
          )}

          <section className="card" aria-labelledby="sim">
            <h2 id="sim" className="font-semibold">Carrier simulator</h2>
            <form
              className="flex flex-wrap items-end gap-2 text-sm"
              onSubmit={(e) => {
                e.preventDefault();
                const behavior = new FormData(e.currentTarget).get("behavior");
                act(`/api/sim/${data.id}/reply`, { behavior });
              }}
            >
              <label className="flex flex-col">Behavior
                <select name="behavior" className="field" defaultValue={data.behavior}>
                  {data.behaviors.map((b) => <option key={b} value={b}>{label(b)}</option>)}
                </select>
              </label>
              <button type="submit" className="btn" disabled={busy}>Set and reply now</button>
            </form>
          </section>

          {data.messages.some((m) => m.sent_at) && (
            <section className="card" aria-labelledby="messages">
              <h2 id="messages" className="font-semibold">Messages</h2>
              {data.messages.filter((m) => m.sent_at).map((m) => (
                <details key={m.id} className="text-sm">
                  <summary className="cursor-pointer">
                    {m.direction === "outbound" ? "Sent" : "Received"} {m.sent_at?.slice(0, 10)} · {label(m.kind)}
                  </summary>
                  <pre className="whitespace-pre-wrap font-sans">{m.body}</pre>
                </details>
              ))}
            </section>
          )}

          <section className="card" aria-labelledby="timeline">
            <h2 id="timeline" className="font-semibold">Timeline</h2>
            <ol className="text-sm">
              {data.timeline.map((e, i) => (
                <li key={i}>
                  <span className="tabular-nums text-slate-500">{e.at.slice(0, 10)}</span>{" "}
                  {e.type === "status" ? <>Status → {String(e.payload.to).replaceAll("_", " ")}</> : label(e.type)}
                  {typeof e.payload.why === "string" && <span className="text-slate-500"> ({e.payload.why})</span>}
                </li>
              ))}
            </ol>
          </section>
        </div>
      </div>
    </div>
  );
}

type Act = (url: string, body: unknown) => Promise<void>;

type Proposal = {
  kind: "message" | "decision";
  why: string;
  text?: string;
  action?: string;
  message_id?: number;
};

/** Suggestions left through the MCP server. They change nothing until the analyst acts. */
const proposals = (data: CaseDetail) =>
  data.timeline.filter((e) => e.type === "proposal").map((e) => e.payload as Proposal);

function DraftPanel({ draft, proposals, path, busy, act }: {
  draft: NonNullable<CaseDetail["draft"]>;
  proposals: Proposal[];
  path: string;
  busy: boolean;
  act: Act;
}) {
  const [body, setBody] = useState(draft.body);
  const edited = body !== draft.body;
  return (
    <section className="card space-y-2" aria-labelledby="draft">
      <h2 id="draft" className="font-semibold">Draft {label(draft.kind).toLowerCase()} message</h2>
      {proposals.map((p, i) => (
        <div key={i} className="rounded border border-dashed border-slate-400 p-2 text-sm">
          <p>An assistant proposes new wording: {p.why}</p>
          <pre className="whitespace-pre-wrap font-sans text-slate-500">{p.text}</pre>
          <button type="button" className="btn mt-1" onClick={() => setBody(p.text ?? "")}>
            Put in editor
          </button>
        </div>
      ))}
      <textarea aria-label="Message text" className="field h-64 w-full font-mono" value={body} onChange={(e) => setBody(e.target.value)} />
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          className="btn btn-primary"
          disabled={busy || edited}
          onClick={() => act(`${path}/approve`, { message_id: draft.message_id, body_sha256: draft.body_sha256 })}
        >
          Approve and send
        </button>
        <button type="button" className="btn" disabled={busy || !edited} onClick={() => act(`${path}/draft`, { message_id: draft.message_id, body })}>
          Save edit
        </button>
      </div>
      {edited && <p className="text-sm text-amber-700 dark:text-amber-300">Save your edit before approving. Approval covers exactly the saved text.</p>}
    </section>
  );
}

function RejectPanel({ escalated, path, busy, act }: {
  escalated: boolean;
  path: string;
  busy: boolean;
  act: Act;
}) {
  const [reason, setReason] = useState("");
  const send = (action: "accept" | "rework") => act(`${path}/reject`, { reason, action });
  const blocked = busy || !reason.trim();
  return (
    <section className="card space-y-2" aria-labelledby="reject">
      <h2 id="reject" className="font-semibold">{escalated ? "Your decision" : "Reject"}</h2>
      <label className="flex flex-col text-sm">Reason
        <input className="field" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} />
      </label>
      <div className="flex flex-wrap gap-2">
        <button type="button" className="btn" disabled={blocked} onClick={() => send("accept")}>Accept the bill</button>
        <button type="button" className="btn" disabled={blocked} onClick={() => send("rework")}>Ask for rework</button>
      </div>
    </section>
  );
}
