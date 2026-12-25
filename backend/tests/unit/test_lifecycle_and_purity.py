import ast
from datetime import date
from itertools import product
from pathlib import Path

import pytest

import app.domain
from app.domain.lifecycle import (
    IllegalTransition,
    Status,
    contest_by,
    contest_warning,
    transition,
)

# Copied from PRD section 8, plus decision 0001, so a change to the code table is caught.
ALLOWED = """
NEW:CLEAN NEW:INVESTIGATING INVESTIGATING:AWAITING_APPROVAL INVESTIGATING:ESCALATED
AWAITING_APPROVAL:AWAITING_CARRIER AWAITING_APPROVAL:ACCEPTED AWAITING_APPROVAL:INVESTIGATING
AWAITING_APPROVAL:ESCALATED AWAITING_CARRIER:VERIFYING AWAITING_CARRIER:AWAITING_APPROVAL
AWAITING_CARRIER:ESCALATED VERIFYING:RESOLVED VERIFYING:INVESTIGATING VERIFYING:ESCALATED
ESCALATED:INVESTIGATING ESCALATED:ACCEPTED
""".split()


@pytest.mark.parametrize("current,new", list(product(Status, Status)))
def test_every_transition(current, new):
    if f"{current}:{new}" in ALLOWED:
        assert transition(current, new) is new
    else:
        with pytest.raises(IllegalTransition):
            transition(current, new)


def test_contest_deadline():
    deadline = contest_by(date(2026, 1, 1))
    assert deadline == date(2026, 6, 30)
    assert not contest_warning(deadline, date(2026, 5, 30))
    assert contest_warning(deadline, date(2026, 5, 31))


def test_domain_imports_no_database_network_or_model_code():
    allowed = {"collections", "datetime", "decimal", "enum", "functools", "json", "pathlib",
               "pydantic", "app"}  # fmt: skip
    for path in Path(app.domain.__file__).parent.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            for name in names:
                assert name.split(".")[0] in allowed, f"{path.name} imports {name}"
                if name.startswith("app."):
                    assert name.startswith("app.domain"), f"{path.name} imports {name}"
