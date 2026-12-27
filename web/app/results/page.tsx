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
  evaluation: Evaluation | null;
};

type Result = {
  cases: number;
  decision_accuracy: number | null;
  amounts_accuracy: number | null;
  exceptions: { precision: number | null; recall: number | null };
  citations: { valid: number | null };
  extraction?: { accuracy: number | null };
  lifecycle?: { duplicate_sends: number; unapproved_sends: number; wrongly_closed: string[] };
  cost_per_case_usd: string;
  seconds_per_case: number;
  misses: { pro_number: string; category: string; wrong: string[] }[];
};

type Evaluation = {
  date: string;
  seed: number;
  live: boolean;
  models: string;
  splits: Record<string, Record<string, Result>>;
};

const SYSTEMS: Record<string, string> = {
  rules: "Rules only",
  single: "Single call",
  agent: "Full agent",
};

const percent = (value: number | null) => (value === null ? "n/a" : `${(value * 100).toFixed(1)}%`);

const MEASURES: [string, (r: Result) => string][] = [
  ["Field extraction accuracy", (r) => (r.extraction ? percent(r.extraction.accuracy) : "no step")],
  ["Exception precision", (r) => percent(r.exceptions.precision)],
  ["Exception recall", (r) => percent(r.exceptions.recall)],
  ["Decision correct", (r) => percent(r.decision_accuracy)],
  ["Both amounts correct", (r) => percent(r.amounts_accuracy)],
  ["Findings with a valid citation", (r) => percent(r.citations.valid)],
  ["Duplicate sends", (r) => String(r.lifecycle?.duplicate_sends ?? "sends nothing")],
  ["Unapproved sends", (r) => String(r.lifecycle?.unapproved_sends ?? "sends nothing")],
  ["Cases wrongly closed", (r) => String(r.lifecycle?.wrongly_closed.length ?? "closes nothing")],
  ["Model cost per case", (r) => `$${r.cost_per_case_usd}`],
  ["Seconds per case", (r) => r.seconds_per_case.toFixed(2)],
];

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
      {data.evaluation ? (
        <EvaluationTables evaluation={data.evaluation} />
      ) : (
        <p className="card text-sm">No evaluation has been run yet. Run make eval.</p>
      )}
    </div>
  );
}

function EvaluationTables({ evaluation }: { evaluation: Evaluation }) {
  return (
    <>
      <h2 className="text-lg font-semibold">Evaluation</h2>
      <p className="text-sm text-slate-500">
        {evaluation.date}, seed {evaluation.seed}, generated benchmark. Models: {evaluation.models}.
      </p>
      {!evaluation.live && (
        <p className="card border-amber-400 text-sm">
          No live model run. The full agent used a scripted stand-in, so these figures say nothing
          about model quality.
        </p>
      )}
      {Object.entries(evaluation.splits).map(([split, block]) => {
        const systems = Object.keys(SYSTEMS).filter((key) => block[key]);
        const title = split === "held_out" ? "Held-out split" : "Development split";
        return (
          <section key={split} className="card overflow-x-auto" aria-label={title}>
            <h3 className="font-semibold">
              {title} ({block[systems[0]].cases} cases)
            </h3>
            <table className="mt-2 w-full text-sm">
              <thead>
                <tr>
                  <th>Measure</th>
                  {systems.map((key) => <th key={key}>{SYSTEMS[key]}</th>)}
                </tr>
              </thead>
              <tbody>
                {MEASURES.map(([name, cell]) => (
                  <tr key={name} className="border-t border-slate-200 dark:border-slate-800">
                    <td>{name}</td>
                    {systems.map((key) => (
                      <td key={key} className="tabular-nums">{cell(block[key])}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
            <h4 className="mt-4 font-semibold">Failed cases</h4>
            {systems.map((key) => (
              <details key={key} className="text-sm">
                <summary className="cursor-pointer">
                  {SYSTEMS[key]}: {block[key].misses.length}
                </summary>
                <ul className="ml-4 list-disc">
                  {block[key].misses.map((m) => (
                    <li key={m.pro_number}>
                      {m.pro_number} ({m.category}): {m.wrong.join("; ")}
                    </li>
                  ))}
                </ul>
              </details>
            ))}
          </section>
        );
      })}
    </>
  );
}
