"use client";

import { useCallback, useEffect, useState } from "react";

export type CaseRow = {
  id: string;
  carrier: string;
  invoice_number: string;
  pro_number: string;
  status: string;
  decision: string | null;
  billed: string;
  expected: string | null;
  disputed: string | null;
  recovered: string | null;
  next_action: string;
  next_action_at: string | null;
  contest_by: string;
  days_left: number | null;
  contest_warning: boolean;
};

export type Queue = {
  cases: CaseRow[];
  totals: { in_dispute: string; recovered: string };
  counts: Record<string, number>;
  needs_review: { id: number; type: string; confidence: number | null }[];
  now: string;
  llm_mode: string;
  load: { running: boolean; done: number; total: number; error: string | null };
};

export type Evidence = { document_id: number; page: number; field: string; document_type: string };

export type CaseDetail = CaseRow & {
  current_invoice: string;
  lines: { code: string; billed: string; expected: string | null }[];
  billed_total: string | null;
  freight_class: string | null;
  agreement_version: number | null;
  flags: string[];
  findings: {
    type: string;
    reason: string;
    action: string;
    delta: string | null;
    evidence: Evidence[];
  }[];
  investigation: { summary: string; open_questions: string[] } | null;
  draft: { message_id: number; kind: string; body: string; body_sha256: string } | null;
  messages: { id: number; direction: string; kind: string; body: string; sent_at: string | null }[];
  documents: { id: number; type: string }[];
  timeline: { type: string; at: string; payload: Record<string, unknown> }[];
  behavior: string;
  behaviors: string[];
};

const CHANGED = "freightresolve:changed";

export async function api<T>(path: string, body?: unknown): Promise<T> {
  const init: RequestInit =
    body === undefined
      ? {}
      : body instanceof FormData
        ? { method: "POST", body }
        : {
            method: "POST",
            headers: { "content-type": "application/json" },
            body: JSON.stringify(body),
          };
  const response = await fetch(path, init);
  if (!response.ok) {
    const problem = await response.json().catch(() => null);
    const detail = typeof problem?.detail === "string" ? problem.detail : response.statusText;
    throw new Error(detail);
  }
  return response.json();
}

/** Tells every view on the page to read the server again. */
export const changed = () => window.dispatchEvent(new Event(CHANGED));

export function useApi<T>(path: string) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const reload = useCallback(() => {
    api<T>(path).then(
      (value) => {
        setData(value);
        setError(null);
      },
      (problem: Error) => setError(problem.message),
    );
  }, [path]);
  useEffect(() => {
    reload();
    window.addEventListener(CHANGED, reload);
    return () => window.removeEventListener(CHANGED, reload);
  }, [reload]);
  return { data, error, reload };
}

export const money = (value: string | null) =>
  value === null
    ? "—"
    : Number(value).toLocaleString("en-US", { style: "currency", currency: "USD" });

export const label = (value: string) =>
  value
    .replaceAll("_", " ")
    .toLowerCase()
    .replace(/\b(bol|pod|pro)\b/g, (word) => word.toUpperCase())
    .replace(/^./, (c) => c.toUpperCase());
