"""The live investigation and drafting code against a stub client."""

import json
from decimal import Decimal
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.live import ModelBrain, tool_definitions
from app.agent.runtime import Runtime
from app.agent.tools import MAX_TOOL_CALLS, TOOL_NAMES
from app.config import Settings
from app.db import models as db
from app.llm import Meter, Models
from app.sim.carrier import CarrierSimulator
from tests.integration.cases import load, pick


def block(**fields):
    return SimpleNamespace(**fields)


class Scripted:
    """Asks for ten tools, answers with a citation of a foreign document, then drafts."""

    def __init__(self):
        self.requests = []
        api = SimpleNamespace(create=self._create)
        self.messages, self.beta = api, SimpleNamespace(messages=api)

    def _create(self, **request):
        self.requests.append(request)
        usage = SimpleNamespace(input_tokens=100, output_tokens=10)

        def reply(stop, *content):
            return SimpleNamespace(stop_reason=stop, content=list(content), usage=usage)

        if "tools" not in request:
            return reply("end_turn", block(type="text", text="We question the liftgate fee."))
        if len(request["messages"]) == 1:
            calls = [
                block(type="tool_use", id=f"t{i}", name="get_shipment", input={}) for i in range(10)
            ]
            return reply("tool_use", *calls)
        answer = {
            "summary": "Liftgate was not performed.",
            "evidence": [{"document_id": 999, "page": 1, "field": "liftgate"}],
            "recommended_decision": "DISPUTE",
            "open_questions": [],
        }
        return reply("end_turn", block(type="text", text=json.dumps(answer)))


def test_tool_limit_citations_figures_and_call_log(db_url, dataset, tmp_path):
    client, calls = Scripted(), []
    meter = Meter(Decimal(1), ledger=tmp_path / "spend.jsonl", record=calls.append)
    brain = ModelBrain(Models(Settings(), meter, client=client), "claude-sonnet-5-6")
    carrier = CarrierSimulator(tmp_path / "carrier", dataset / "carrier" / "books.json")
    runtime = Runtime(db_url, tmp_path / "work", carrier, brain=brain, calls=calls)
    [case_id] = load(runtime, dataset, tmp_path / "in", pick(dataset, variant="golden")).values()

    results = client.requests[1]["messages"][-1]["content"]
    assert sum(not r.get("is_error", False) for r in results) == MAX_TOOL_CALLS
    with Session(runtime.engine) as session:
        case = session.get(db.Case, case_id)
        body = session.scalar(select(db.Message.body))
        logged = session.scalars(select(db.ModelCall)).all()
    assert case.status == "AWAITING_APPROVAL"
    assert case.investigation["evidence"] == []
    assert "removed" in case.investigation["open_questions"][-1]
    assert "We question the liftgate fee." in body and "$180.00" in body
    assert [c.node for c in logged] == ["investigate", "investigate", "draft"]
    assert {c.case_id for c in logged} == {case_id}
    runtime.close()


def test_the_model_is_given_no_tool_that_writes():
    assert [t["name"] for t in tool_definitions()] == list(TOOL_NAMES)
    assert all(t["strict"] and t["name"].startswith("get_") for t in tool_definitions())
