"use client";

import { Problem } from "@/components/ui";
import { label, money, useApi } from "@/lib/api";

type Metrics = {
  operational: {
    cases: Record<string, number>;
    in_dispute: string;
    recovered: string;
    documents: number;
    model_calls: number;
    model_cost_usd: string;
  };
  evaluation: unknown;
};

export default function ResultsPage() {
  const { data, error } = useApi<Metrics>("/api/metrics");
  if (!data) return <Problem message={error ?? "Loading…"} />;
  const o = data.operational;
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">Results</h1>
      <section className="card" aria-labelledby="operational">
        <h2 id="operational" className="font-semibold">This session</h2>
        <dl className="grid grid-cols-2 gap-x-6 text-sm sm:max-w-md">
          <dt>In dispute</dt><dd>{money(o.in_dispute)}</dd>
          <dt>Recovered</dt><dd>{money(o.recovered)}</dd>
          <dt>Documents</dt><dd>{o.documents}</dd>
          <dt>Model calls</dt><dd>{o.model_calls}</dd>
          <dt>Model cost</dt><dd>${Number(o.model_cost_usd).toFixed(4)}</dd>
          {Object.entries(o.cases).map(([status, count]) => (
            <div key={status} className="contents"><dt>{label(status)}</dt><dd>{count}</dd></div>
          ))}
        </dl>
      </section>
      <section className="card" aria-labelledby="evaluation">
        <h2 id="evaluation" className="font-semibold">Evaluation</h2>
        <p className="text-sm">{data.evaluation ? "See reports/eval.md." : "No evaluation has been run yet."}</p>
      </section>
    </div>
  );
}
