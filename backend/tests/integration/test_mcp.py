"""PRD milestone 8: an MCP client can read a case and cannot send."""

import asyncio
import json
import subprocess
import sys

from mcp import Client, StdioServerParameters
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import models as db
from app.mcp.server import build_server
from tests.integration.cases import load, pick, status

TOOLS = {"list_cases", "get_case", "propose_message", "propose_decision"}


def call(server, *requests):
    async def run():
        async with Client(server) as client:
            tools = {t.name for t in (await client.list_tools()).tools}
            return tools, [await client.call_tool(name, args) for name, args in requests]

    return asyncio.run(run())


def _snapshot(runtime, case_id):
    with Session(runtime.engine) as session:
        messages = session.scalars(select(db.Message).order_by(db.Message.id)).all()
        approvals = session.scalars(select(db.Approval)).all()
        return (
            status(runtime, case_id),
            [(m.body, m.sent_at) for m in messages],
            len(approvals),
            runtime.carrier.inbox(),
        )


def test_a_client_can_read_and_propose_but_not_change_anything(runtime, dataset, tmp_path, db_url):
    [case_id] = load(runtime, dataset, tmp_path / "in", pick(dataset, variant="golden")).values()
    before = _snapshot(runtime, case_id)
    tools, results = call(
        build_server(db_url),
        ("list_cases", {}),
        ("get_case", {"case_id": case_id}),
        ("propose_message", {"case_id": case_id, "text": "Kinder words.", "reason": "tone"}),
        ("propose_decision", {"case_id": case_id, "action": "accept", "reason": "agreed"}),
    )
    assert tools == TOOLS
    assert not any(r.is_error for r in results)
    case = json.loads(results[1].content[0].text)
    assert case["disputed"] == "180.00" and case["findings"][0]["evidence"]
    assert "body_sha256" not in case["draft"]  # nothing to build an approval from
    assert _snapshot(runtime, case_id) == before
    with Session(runtime.engine) as session:
        proposals = session.scalars(select(db.Event).where(db.Event.type == "proposal")).all()
        assert [p.payload["kind"] for p in proposals] == ["message", "decision"]


def test_bad_requests_are_refused(runtime, db_url):
    _, results = call(
        build_server(db_url),
        ("get_case", {"case_id": "FR-9999"}),
        ("propose_decision", {"case_id": "FR-9999", "action": "accept", "reason": "x"}),
        ("list_cases", {"status": "PAID"}),
    )
    assert all(r.is_error for r in results)


def test_the_server_cannot_reach_the_code_that_sends():
    script = (
        "import sys, app.mcp.server; "
        "print([m for m in ('app.agent.outbox', 'app.agent.runtime', 'app.agent.graph', "
        "'app.sim.carrier') if m in sys.modules])"
    )
    out = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, check=True
    )
    assert out.stdout.strip() == "[]"


def test_over_stdio(runtime, db_url, tmp_path):
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "app.mcp.server"],
        env={"DATABASE_URL": db_url, "PATH": "/usr/bin:/bin"},
        cwd=str(tmp_path),
    )
    tools, [result] = call(parameters, ("list_cases", {}))
    assert tools == TOOLS and not result.is_error
