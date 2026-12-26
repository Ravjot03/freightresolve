const TONES: Record<string, string> = {
  AWAITING_APPROVAL: "bg-amber-100 text-amber-900 dark:bg-amber-900/40 dark:text-amber-200",
  AWAITING_CARRIER: "bg-sky-100 text-sky-900 dark:bg-sky-900/40 dark:text-sky-200",
  ESCALATED: "bg-rose-100 text-rose-900 dark:bg-rose-900/40 dark:text-rose-200",
  RESOLVED: "bg-emerald-100 text-emerald-900 dark:bg-emerald-900/40 dark:text-emerald-200",
  CLEAN: "bg-emerald-100 text-emerald-900 dark:bg-emerald-900/40 dark:text-emerald-200",
};

export function Status({ value }: { value: string }) {
  const tone = TONES[value] ?? "bg-slate-200 text-slate-800 dark:bg-slate-800 dark:text-slate-200";
  return (
    <span className={`inline-block whitespace-nowrap rounded px-2 py-0.5 text-xs font-semibold ${tone}`}>
      {value.replaceAll("_", " ")}
    </span>
  );
}

export function Problem({ message }: { message: string | null }) {
  return (
    <p role="alert" className={message ? "card border-rose-400 text-rose-700 dark:text-rose-300" : "sr-only"}>
      {message}
    </p>
  );
}
