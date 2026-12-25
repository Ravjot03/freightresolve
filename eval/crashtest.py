"""The crash matrix (PRD 17.1).

python -m eval.crashtest [--repeats 3] [--race-repeats 20]
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy.orm import Session

from app.agent.runtime import Runtime
from app.config import ROOT
from app.db import models as db
from app.sim.carrier import CarrierSimulator
from app.sim.paperwork import invoice_doc
from app.sim.render import render
from data.generator.build import build

CORRECT, HUMAN, TWICE, MISSED, ERROR = "CORRECT", "HUMAN", "TWICE", "MISSED", "ERROR"
CRASHED = 137


class Template:
    """Two disputed cases awaiting approval. Every run starts from a copy."""

    def __init__(self, root: Path):
        self.root = root
        data = root / "data"
        build(data, seed=42, count=60)
        self.books = data / "carrier" / "books.json"
        self.base = root / "base"
        self.base.mkdir()
        url = f"sqlite:///{self.base}/app.db"
        config = Config(ROOT / "alembic.ini")
        config.set_main_option("sqlalchemy.url", url)
        config.set_main_option("script_location", str(ROOT / "backend" / "migrations"))
        command.upgrade(config, "head")

        cases = json.loads((data / "truth" / "cases.json").read_text())
        documents = json.loads((data / "truth" / "documents.json").read_text())

        def clean(pro: str) -> bool:
            return not any(d["scanned"] for n, d in documents.items() if n.startswith(pro))

        usable = [
            c for c in cases
            if c["split"] == "development" and c["category"] == "accessorial"
            and clean(c["pro_number"])
        ]  # fmt: skip
        usable.sort(key=lambda c: c["variant"] != "golden")
        pros = [c["pro_number"] for c in usable[:2]]
        manifest = json.loads((data / "documents" / "manifest.json").read_text())
        inbox = root / "inbox"
        inbox.mkdir()
        wanted = [
            e for e in manifest
            if e["type"] == "agreement" or e["file"].split("-")[0] in pros
        ]  # fmt: skip
        for entry in wanted:
            shutil.copy(data / "documents" / entry["file"], inbox)
        (inbox / "manifest.json").write_text(json.dumps(wanted))

        runtime = Runtime(
            url, self.base / "work", CarrierSimulator(self.base / "carrier", self.books)
        )
        self.case_ids = runtime.load_dataset(inbox)
        self.drafts = {c: draft_of(runtime, c) for c in self.case_ids}
        runtime.close()
        assert len(self.case_ids) == 2


def draft_of(runtime: Runtime, case_id: str) -> dict:
    waiting = runtime.waiting_for(case_id)
    with Session(runtime.engine) as session:
        message = session.get(db.Message, waiting["message_id"])
        return {"message_id": message.id, "sha": message.body_sha256, "body": message.body}


class Run:
    def __init__(self, template: Template, directory: Path, guarded: bool):
        self.template, self.guarded = template, guarded
        self.dir = directory
        shutil.copytree(template.base, directory)
        self.case_id = template.case_ids[0]
        self.count = 0

    def approve_step(self, case_id: str | None = None, **changes) -> dict:
        case_id = case_id or self.case_id
        draft = self.template.drafts[case_id] | changes
        return {"do": "approve", "case_id": case_id,
                "message_id": draft["message_id"], "sha": draft["sha"]}  # fmt: skip

    def resume_step(self) -> dict:
        return {"do": "resume", "case_id": self.case_id}

    def _spec(self, steps, carrier_fault=None, **extra) -> Path:
        self.count += 1
        spec = {"run_dir": str(self.dir), "books": str(self.template.books),
                "guarded": self.guarded, "steps": steps, "carrier_fault": carrier_fault,
                **extra}  # fmt: skip
        path = self.dir / f"spec-{self.count}.json"
        path.write_text(json.dumps(spec))
        return path

    def _start(self, spec: Path, crash_at: str | None) -> subprocess.Popen:
        env = os.environ | {
            "PYTHONPATH": os.pathsep.join([str(ROOT / "backend"), str(ROOT)]),
            "LLM_MODE": "fake",
            "ANTHROPIC_API_KEY": "",
            "LANGSMITH_API_KEY": "",
        }
        env.pop("FR_CRASH_AT", None)
        if crash_at:
            env["FR_CRASH_AT"] = crash_at
        return subprocess.Popen(
            [sys.executable, "-m", "eval.crash.child", str(spec)],
            cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
        )  # fmt: skip

    def process(self, steps, *, expect=0, crash_at=None, carrier_fault=None, optional=False):
        """Runs one process and insists it ended the way the plan says."""
        fired = self.dir / "fired"
        fired.unlink(missing_ok=True)
        child = self._start(self._spec(steps, carrier_fault), crash_at)
        _, errors = child.communicate(timeout=120)
        if child.returncode != expect:
            raise PlanFailed(f"exit {child.returncode}, expected {expect}: {errors[-600:]}")
        if carrier_fault and not fired.exists() and not optional:
            raise PlanFailed(f"the planned fault {carrier_fault} did not fire")

    def together(self, steps, delay=0.4):
        """Two processes released at the same instant."""
        start = self.dir / "start"
        children, ready = [], []
        for index in range(2):
            ready.append(self.dir / f"ready-{index}")
            spec = self._spec(steps, start_file=str(start), ready_file=str(ready[index]),
                              delay=delay)  # fmt: skip
            children.append(self._start(spec, None))
        deadline = time.monotonic() + 60
        while not all(r.exists() for r in ready):
            if time.monotonic() > deadline:
                raise PlanFailed("the two processes never became ready")
            time.sleep(0.005)
        start.touch()
        for child in children:
            _, errors = child.communicate(timeout=120)
            if child.returncode != 0:
                raise PlanFailed(f"exit {child.returncode}: {errors[-600:]}")

    # -- what happened, seen from outside ---------------------------------------------

    def open(self) -> Runtime:
        carrier = CarrierSimulator(self.dir / "carrier", self.template.books)
        return Runtime(f"sqlite:///{self.dir}/app.db", self.dir / "work", carrier)

    def messages(self) -> list[dict]:
        return CarrierSimulator(self.dir / "carrier", self.template.books).inbox()

    def status(self, case_id: str | None = None) -> str:
        runtime = self.open()
        with Session(runtime.engine) as session:
            status = session.get(db.Case, case_id or self.case_id).status
        runtime.close()
        return status

    # -- changes to the world between processes ---------------------------------------

    def edit_draft(self, case_id: str, body: str) -> str:
        runtime = self.open()
        sha = runtime.edit_draft(case_id, self.template.drafts[case_id]["message_id"], body)
        runtime.close()
        return sha

    def corrected_invoice_arrives(self) -> None:
        runtime = self.open()
        with Session(runtime.engine) as session, session.begin():
            case = session.get(db.Case, self.case_id)
            invoice = session.get(db.Invoice, case.invoice_id)
            shipment = session.get(db.Shipment, invoice.shipment_id)
            books = json.loads(self.template.books.read_text())
            book = next(b for b in books if b["invoice_number"] == invoice.number)
            path = self.dir / "correction.pdf"
            path.write_bytes(
                render(
                    invoice_doc(
                        carrier=book["carrier"],
                        pro_number=shipment.pro_number,
                        number=f"{invoice.number}-C99",
                        invoice_date=date(2026, 12, 15),
                        weight_lb=book["correct_weight_lb"],
                        freight_class=book["correct_class"],
                        charges=[(code, _money(a)) for code, a in book["correct"]],
                        corrects=invoice.number,
                    ),
                    book["layout"],
                )  # fmt: skip
            )
            loaded = runtime.ingestor.ingest(session, path, "invoice")
            assert loaded.invoice_id, "the correction was not read"
        runtime.close()

    def analyst_accepts(self) -> None:
        runtime = self.open()
        runtime.reject(self.case_id, "bill accepted by phone", "accept")
        runtime.close()


def _money(text: str):
    from decimal import Decimal

    return Decimal(text)


class PlanFailed(Exception):
    """The run did not go the way the test planned, so it proves nothing."""


@dataclass(frozen=True)
class Scenario:
    id: str
    title: str
    expected_messages: int
    ideal: str
    play: callable
    race: bool = False


def f00(run):
    run.process([run.approve_step()])


def f01(run):
    run.process([run.approve_step()], expect=1, carrier_fault="timeout")
    run.process([run.resume_step()])


def _crash(point):
    def play(run):
        run.process([run.approve_step()], expect=CRASHED, crash_at=point)
        run.process([run.resume_step()])

    return play


def f05(run):
    run.process([run.approve_step()], expect=1, carrier_fault="reject")
    run.process([run.resume_step()])


def f06(run):
    run.together([run.approve_step()])


def f07(run):
    # Approved, then edited before anything was sent.
    run.process([run.approve_step()], expect=CRASHED, crash_at="after_approval")
    sha = run.edit_draft(run.case_id, "An edited dispute.\n")
    run.process([run.resume_step(), run.approve_step() | {"do": "approve_stale"}])
    if run.messages():
        raise PlanFailed("something was sent before the edited text was approved")
    run.process([run.approve_step(sha=sha)])
    if [m["body"] for m in run.messages()] != ["An edited dispute.\n"]:
        raise PlanFailed("what was sent is not the re-approved text")


def f08(run):
    steps = []
    for case_id in run.template.case_ids:
        sha = run.edit_draft(case_id, "Please correct this bill.\n")
        steps.append(run.approve_step(case_id, sha=sha))
    run.process(steps)


def f09(run):
    run.process([run.approve_step()], expect=CRASHED, crash_at="before_send")
    run.together([run.resume_step()])


def _moved(change):
    def play(run):
        run.process([run.approve_step()], expect=CRASHED, crash_at="before_send")
        change(run)
        run.process([run.resume_step()])

    return play


def f11(run):
    run.process([run.approve_step()], expect=1, carrier_fault="timeout")
    run.process([run.resume_step()], carrier_fault="lookup_down", optional=not run.guarded)


SCENARIOS = [
    Scenario("F00", "normal send", 1, CORRECT, f00),
    Scenario("F01", "carrier receives it, call times out, resumed", 1, CORRECT, f01),
    Scenario("F02", "dies after the carrier receives it", 1, CORRECT,
             _crash("after_carrier_received")),
    Scenario("F03", "dies after the outbox records it, before the checkpoint", 1, CORRECT,
             _crash("after_outbox_recorded")),
    Scenario("F04", "dies before the send", 1, CORRECT, _crash("before_send")),
    Scenario("F05", "send fails cleanly, resumed", 1, CORRECT, f05),
    Scenario("F06", "approval clicked twice, concurrently", 1, CORRECT, f06),
    Scenario("F07", "approved draft is edited", 1, CORRECT, f07),
    Scenario("F08", "two cases with identical disputes", 2, CORRECT, f08),
    Scenario("F09", "two processes resume the same case at once", 1, CORRECT, f09, race=True),
    Scenario("F10a", "dies before send, corrected invoice arrives", 0, HUMAN,
             _moved(Run.corrected_invoice_arrives)),
    Scenario("F10b", "dies before send, analyst accepts the bill", 0, HUMAN,
             _moved(Run.analyst_accepts)),
    Scenario("F11", "carrier receives it, reply lost, lookup unavailable", 1, HUMAN, f11),
]  # fmt: skip


def judge(run: Run, scenario: Scenario) -> str:
    sent = len(run.messages())
    if sent > scenario.expected_messages:
        return TWICE
    case_ids = run.template.case_ids if scenario.id == "F08" else [run.case_id]
    statuses = {run.status(c) for c in case_ids}
    if statuses & {"ESCALATED", "ACCEPTED"}:
        return HUMAN
    if sent < scenario.expected_messages or statuses != {"AWAITING_CARRIER"}:
        return MISSED
    return CORRECT


def run_matrix(root: Path, *, repeats=3, race_repeats=20, guarded=True, only=None) -> list[dict]:
    (root / "template").mkdir(parents=True)
    template = Template(root / "template")
    results = []
    for scenario in SCENARIOS:
        if only and scenario.id not in only:
            continue
        outcomes, errors = Counter(), []
        for attempt in range(race_repeats if scenario.race else repeats):
            run = Run(template, root / f"{scenario.id}-{attempt}", guarded)
            try:
                scenario.play(run)
                outcomes[judge(run, scenario)] += 1
            except (PlanFailed, subprocess.TimeoutExpired) as error:
                outcomes[ERROR] += 1
                errors.append(str(error))
        results.append(
            {"id": scenario.id, "title": scenario.title, "ideal": scenario.ideal,
             "outcomes": dict(outcomes), "passed": set(outcomes) == {scenario.ideal},
             "errors": errors[:3]}
        )  # fmt: skip
    return results


def report(guarded: list[dict], baseline: list[dict]) -> str:
    show = lambda row: ", ".join(f"{k} x{v}" for k, v in sorted(row["outcomes"].items()))  # noqa: E731
    lines = [
        "# Crash matrix",
        "",
        f"Date {date.today().isoformat()}. Each run is a real subprocess; crashes are "
        "`os._exit(137)`. The carrier simulator's inbox (key check off) is the referee. "
        "Synthetic data.",
        "",
        "| Id | What happens | Should be | Guarded send | Unguarded baseline |",
        "| --- | --- | --- | --- | --- |",
    ]
    lines += [
        f"| {g['id']} | {g['title']} | {g['ideal']} | {show(g)} | {show(b)} |"
        for g, b in zip(guarded, baseline, strict=True)
    ]
    passed = sum(r["passed"] for r in guarded)
    lines += [
        "",
        f"Guarded: {passed} of {len(guarded)} scenarios as required. "
        f"Baseline: {sum(r['passed'] for r in baseline)} of {len(baseline)}.",
        "",
        "F07 and F08 test approval and key design, which the baseline shares, so it is "
        "expected to pass them.",
        "",
        "## Limits",
        "",
        "- A small window remains between the world check and the send.",
        "- Claim ownership is a process id: valid on one machine, and ids can be reused.",
        "- The simulator offers lookup by key. Real email does not; production would need "
        "another source of truth.",
    ]
    for row in guarded:
        lines += [f"\n{row['id']} errors: {e}" for e in row["errors"]]
    return "\n".join(lines) + "\n"


def main() -> None:
    arguments = argparse.ArgumentParser()
    arguments.add_argument("--repeats", type=int, default=3)
    arguments.add_argument("--race-repeats", type=int, default=20)
    args = arguments.parse_args()
    results = []
    for guarded in (True, False):
        with tempfile.TemporaryDirectory() as temporary:
            results.append(
                run_matrix(Path(temporary), repeats=args.repeats,
                           race_repeats=args.race_repeats, guarded=guarded)
            )  # fmt: skip
    (ROOT / "reports").mkdir(exist_ok=True)
    (ROOT / "reports" / "crash-matrix.md").write_text(report(*results))
    (ROOT / "reports" / "crash-matrix.json").write_text(
        json.dumps({"guarded": results[0], "baseline": results[1]}, indent=1) + "\n"
    )
    print(report(*results))
    sys.exit(0 if all(r["passed"] for r in results[0]) else 1)


if __name__ == "__main__":
    main()
