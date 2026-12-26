"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { Problem, Status } from "@/components/ui";
import { api, changed, label, money, type Queue, useApi } from "@/lib/api";

const STATUSES = [
  "CLEAN", "AWAITING_APPROVAL", "AWAITING_CARRIER", "ESCALATED", "RESOLVED", "ACCEPTED",
];

export default function QueuePage() {
  const [status, setStatus] = useState("");
  const [sort, setSort] = useState("id");
  const { data, error, reload } = useApi<Queue>(`/api/cases?status=${status}&sort=${sort}`);
  const [problem, setProblem] = useState<string | null>(null);
  const loading = data?.load.running ?? false;

  useEffect(() => {
    if (!loading) return;
    const timer = setInterval(reload, 1000);
    return () => clearInterval(timer);
  }, [loading, reload]);

  async function send(path: string, body: unknown) {
    setProblem(null);
    try {
      await api(path, body);
    } catch (e) {
      setProblem((e as Error).message);
    }
    changed();
  }

  if (!data) return <Problem message={error ?? "Loading…"} />;
  const empty = Object.keys(data.counts).length === 0;

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">Case queue</h1>
      <Problem message={problem ?? error ?? data.load.error} />

      <dl className="flex flex-wrap gap-3">
        <div className="card min-w-48">
          <dt className="text-sm text-slate-500">Money in dispute</dt>
          <dd className="text-2xl font-semibold" data-testid="in-dispute">{money(data.totals.in_dispute)}</dd>
        </div>
        <div className="card min-w-48">
          <dt className="text-sm text-slate-500">Money recovered</dt>
          <dd className="text-2xl font-semibold" data-testid="recovered">{money(data.totals.recovered)}</dd>
        </div>
      </dl>

      {loading && (
        <div className="card" role="status">
          Reading documents: {data.load.done} of {data.load.total}
          <progress className="ml-3 w-64" value={data.load.done} max={data.load.total || 1} />
        </div>
      )}
      {empty && !loading && (
        <div className="card">
          <p className="mb-3">No cases yet. Loading reads every document, which takes a few minutes the first time.</p>
          <button type="button" className="btn btn-primary" onClick={() => send("/api/demo/load", {})}>
            Load demo data
          </button>
        </div>
      )}

      <div className="flex flex-wrap gap-4 text-sm">
        <label className="flex items-center gap-2">
          Status
          <select className="field" value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">All</option>
            {STATUSES.map((s) => (
              <option key={s} value={s}>{label(s)} ({data.counts[s] ?? 0})</option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-2">
          Sort by
          <select className="field" value={sort} onChange={(e) => setSort(e.target.value)}>
            <option value="id">Case</option>
            <option value="days_left">Days left to contest</option>
            <option value="disputed">Disputed amount</option>
          </select>
        </label>
      </div>

      <div className="card overflow-x-auto p-0">
        <table className="w-full text-sm">
          <thead>
            <tr>
              <th>Case</th><th>Carrier</th><th>Billed</th><th>Expected</th><th>Disputed</th>
              <th>Status</th><th>Next action</th><th>Days left</th>
            </tr>
          </thead>
          <tbody>
            {data.cases.map((c) => (
              <tr key={c.id} className="border-t border-slate-200 dark:border-slate-800">
                <td><Link className="font-medium text-sky-700 underline dark:text-sky-300" href={`/cases/${c.id}`}>{c.id}</Link></td>
                <td>{c.carrier}</td>
                <td className="tabular-nums">{money(c.billed)}</td>
                <td className="tabular-nums">{money(c.expected)}</td>
                <td className="tabular-nums">{money(c.disputed)}</td>
                <td><Status value={c.status} /></td>
                <td>{c.next_action}</td>
                <td className={c.contest_warning ? "font-semibold text-rose-600" : ""}>
                  {c.days_left ?? "—"}{c.contest_warning ? " (contest soon)" : ""}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {data.needs_review.length > 0 && (
        <section className="card" aria-labelledby="review">
          <h2 id="review" className="font-semibold">Documents that need a person ({data.needs_review.length})</h2>
          <p className="text-sm text-slate-500">They could not be read with confidence, so no values were taken from them.</p>
          <ul className="mt-2 text-sm">
            {data.needs_review.map((d) => (
              <li key={d.id}>
                <a className="underline" href={`/api/documents/${d.id}/file`} target="_blank">
                  {label(d.type)}, document {d.id}
                </a>
              </li>
            ))}
          </ul>
        </section>
      )}

      <form
        className="card flex flex-wrap items-end gap-3 text-sm"
        onSubmit={(e) => {
          e.preventDefault();
          send("/api/documents", new FormData(e.currentTarget));
        }}
      >
        <h2 className="w-full font-semibold">Upload a document</h2>
        <label className="flex flex-col">Type
          <select name="type" className="field">
            <option value="invoice">Invoice</option>
            <option value="bol">Bill of lading</option>
            <option value="pod">Proof of delivery</option>
            <option value="certificate">Weight certificate</option>
            <option value="agreement">Rate agreement</option>
          </select>
        </label>
        <label className="flex flex-col">PDF file
          <input name="file" type="file" accept="application/pdf" required className="field" />
        </label>
        <button type="submit" className="btn">Upload</button>
      </form>
    </div>
  );
}
