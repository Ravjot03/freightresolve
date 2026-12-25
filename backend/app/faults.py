"""Named points where the crash tests kill the process. Does nothing unless a test asks."""

import os

FAULT_POINTS = (
    "after_approval",
    "after_intent",
    "before_send",
    "after_carrier_received",
    "after_outbox_recorded",
)


def fault_point(name: str) -> None:
    if os.environ.get("FR_CRASH_AT") == name:
        os._exit(137)  # a real death: no cleanup, no exception handlers
