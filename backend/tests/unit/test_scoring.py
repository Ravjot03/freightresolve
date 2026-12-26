"""The evaluation's arithmetic, on made-up predictions with known answers."""

from eval.scoring import citation_valid, score


def truth(pro, decision, findings, expected, disputed):
    return {
        "pro_number": pro, "category": "c", "variant": "v", "decision": decision,
        "findings": findings, "expected_total": expected, "disputed_amount": disputed,
    }  # fmt: skip


def prediction(decision, findings, expected, disputed, *, inputs=True, citations=()):
    return {
        "decision": decision, "findings": findings, "expected_total": expected,
        "disputed_amount": disputed, "inputs_correct": inputs, "citations": list(citations),
        "seconds": 1.0,
    }  # fmt: skip


def test_precision_recall_amounts_and_misses():
    cases = [
        truth("A", "DISPUTE", ["RATE_MISMATCH"], "100.00", "10.00"),
        truth("B", "DISPUTE", ["FUEL_MISMATCH"], "200.00", "5.00"),
        truth("C", "PAY", [], "50.00", "0.00"),
    ]
    predicted = {
        "A": prediction("DISPUTE", ["RATE_MISMATCH"], "100.00", "10.00", citations=[True, False]),
        "B": prediction("PAY", [], "207.00", "0.00"),
        "C": prediction("DISPUTE", ["RATE_MISMATCH"], None, None),
    }
    result = score(cases, predicted)
    assert result["exceptions"]["precision"] == 0.5  # two predicted, one right
    assert result["exceptions"]["recall"] == 0.5  # two in truth, one found
    assert result["decision_accuracy"] == result["amounts_accuracy"] == round(1 / 3, 4)
    assert result["expected_total_error"] == {
        "cases": 2, "nonzero": 1, "max": "7.00", "no_total_given": 1,
    }  # fmt: skip
    assert result["citations"] == {"count": 2, "valid": 0.5}
    assert [m["pro_number"] for m in result["misses"]] == ["B", "C"]


def test_misread_inputs_are_left_out_of_the_total_error():
    cases = [truth("A", "PAY", [], "100.00", "0.00")]
    predicted = {"A": prediction("PAY", [], "90.00", "0.00", inputs=False)}
    assert score(cases, predicted)["expected_total_error"]["cases"] == 0


def test_a_citation_needs_a_document_of_the_case_a_real_page_and_a_read_field():
    documents = {7: {"pages": 1, "fields": {"fuel"}}}
    assert citation_valid({"document": 7, "page": 1, "field": "fuel"}, documents)
    assert not citation_valid({"document": 8, "page": 1, "field": "fuel"}, documents)
    assert not citation_valid({"document": 7, "page": 2, "field": "fuel"}, documents)
    assert not citation_valid({"document": 7, "page": 1, "field": "liftgate"}, documents)
