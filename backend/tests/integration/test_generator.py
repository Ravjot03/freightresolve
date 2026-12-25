import ast
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

import pytest
from pypdf import PdfReader

import app
from app.domain.audit import audit
from data.generator.build import build
from data.generator.cases import MIX, counts_for
from tests.integration.truth_adapter import audit_inputs


@pytest.fixture(scope="session")
def dataset(tmp_path_factory):
    out = tmp_path_factory.mktemp("dataset")
    build(out, seed=42, count=60)
    return out


def digest(root: Path) -> dict[str, str]:
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def load(dataset: Path, name: str):
    return json.loads((dataset / name).read_text())


def test_same_seed_builds_the_same_bytes(dataset, tmp_path):
    build(tmp_path, seed=42, count=60)
    assert digest(tmp_path) == digest(dataset)


def test_other_seed_differs(dataset, tmp_path):
    build(tmp_path, seed=43, count=60)
    assert digest(tmp_path) != digest(dataset)


def test_mix_and_split(dataset):
    cases = load(dataset, "truth/cases.json")
    assert Counter(c["category"] for c in cases) == MIX
    assert Counter(c["split"] for c in cases) == {"development": 42, "held_out": 18}
    held = {c["category"] for c in cases if c["split"] == "held_out"}
    assert held == set(MIX)


@pytest.mark.parametrize("total", [10, 37, 60, 200])
def test_case_count_is_a_parameter(total):
    assert sum(counts_for(total).values()) == total


def test_about_a_quarter_are_scans_and_scans_have_no_text_layer(dataset):
    documents = load(dataset, "truth/documents.json")
    paperwork = {n: d for n, d in documents.items() if d["type"] not in ("agreement",)}
    share = sum(d["scanned"] for d in paperwork.values()) / len(paperwork)
    assert 0.18 < share < 0.32
    for name, doc in documents.items():
        text = "".join(p.extract_text() for p in PdfReader(dataset / "documents" / name).pages)
        assert bool(text.strip()) is not doc["scanned"], name


def test_rules_engine_agrees_with_independently_built_truth(dataset):
    """Perfect inputs give exactly the generator's decision, findings and amounts."""
    inputs = audit_inputs(dataset)
    misses = []
    cases = load(dataset, "truth/cases.json")
    # Development split only: held-out cases are reserved for the evaluation.
    for case in (c for c in cases if c["split"] == "development"):
        result = audit(inputs[case["invoice_number"]])
        got = (
            result.decision.value,
            sorted(f.type.value for f in result.findings),
            None if result.expected_total is None else str(result.expected_total),
            None if result.disputed_amount is None else str(result.disputed_amount),
        )
        want = (
            case["decision"],
            case["findings"],
            case["expected_total"],
            case["disputed_amount"],
        )
        if got != want:
            misses.append((case["variant"], case["invoice_number"], got, want))
    assert not misses


def _strings(path: Path):
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            yield node.value
        if isinstance(node, ast.ImportFrom | ast.Import):
            yield from [getattr(node, "module", None) or ""] + [a.name for a in node.names]


def test_application_code_never_refers_to_ground_truth():
    root = Path(app.__file__).parent
    truth_path = re.compile(r"(^|[/\\.])truth($|[/\\.])")
    for path in root.rglob("*.py"):
        for value in _strings(path):
            assert not truth_path.search(value), f"{path.relative_to(root)}: {value!r}"
            # The carrier's own books belong to the simulator alone.
            if "books.json" in value:
                assert path.relative_to(root).parts[0] == "sim", path
