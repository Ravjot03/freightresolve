"""One application process for the crash matrix, so a crash is a real process death."""

import json
import sys
import time
from pathlib import Path

from app.agent.runtime import ApprovalError, Runtime
from app.sim.carrier import CarrierRejected, CarrierSimulator, CarrierTimeout, LookupUnavailable
from eval.crash.unguarded import UnguardedOutbox


class FaultyCarrier(CarrierSimulator):
    """The carrier's side of the planned faults. Records that each one really happened."""

    def __init__(self, *args, fault: str | None, fired: Path, delay: float):
        super().__init__(*args)
        self.fault, self.fired, self.delay = fault, fired, delay

    def _fire(self) -> None:
        self.fired.write_text(self.fault)

    def send(self, *args):
        time.sleep(self.delay)
        if self.fault == "reject":
            self._fire()
            raise CarrierRejected("refused; nothing was recorded")
        result = super().send(*args)
        if self.fault == "timeout":
            self._fire()
            raise CarrierTimeout("the carrier has it, but the answer was lost")
        return result

    def lookup(self, key):
        if self.fault == "lookup_down":
            self._fire()
            raise LookupUnavailable(key)
        return super().lookup(key)


def open_runtime(spec: dict) -> Runtime:
    run = Path(spec["run_dir"])
    carrier = FaultyCarrier(
        run / "carrier",
        Path(spec["books"]),
        fault=spec.get("carrier_fault"),
        fired=run / "fired",
        delay=spec.get("delay", 0),
    )
    options = {} if spec["guarded"] else {"outbox_class": UnguardedOutbox}
    return Runtime(f"sqlite:///{run}/app.db", run / "work", carrier, **options)


def main() -> None:
    spec = json.loads(Path(sys.argv[1]).read_text())
    runtime = open_runtime(spec)
    if start := spec.get("start_file"):
        Path(f"{spec['ready_file']}").touch()
        while not Path(start).exists():
            time.sleep(0.005)
    for step in spec["steps"]:
        case_id = step["case_id"]
        if step["do"] == "approve":
            runtime.approve(case_id, step["message_id"], step["sha"])
        elif step["do"] == "approve_stale":
            try:
                runtime.approve(case_id, step["message_id"], step["sha"])
            except ApprovalError:
                continue
            raise AssertionError("an approval of text that had changed was accepted")
        else:
            runtime.run(case_id)
    runtime.close()


if __name__ == "__main__":
    main()
