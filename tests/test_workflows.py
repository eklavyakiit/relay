import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from relay import integrations
from relay.db import ActionRow, Session, WorkflowRow
from relay.main import app
from relay.models import Workflow
from relay.planner import generate, validate
from relay.templates import templates


def workflow(nodes=None, edges=None, **options):
    return {
        "name": "Test workflow",
        "demo": True,
        "nodes": nodes or [
            {"id": "start", "kind": "manual", "label": "Start"},
            {"id": "out", "kind": "output", "label": "Output"},
        ],
        "edges": edges or [{"source": "start", "target": "out"}],
        **options,
    }


def post_workflow(client, definition):
    response = client.post("/api/workflows", json=definition)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def execute(client, workflow_id, data=None):
    response = client.post(f"/api/workflows/{workflow_id}/runs", json={"data": data})
    assert response.status_code == 202, response.text
    return response.json()["id"]


def stream_until(client, run_id, status):
    with client.websocket_connect(f"/api/runs/{run_id}/stream") as stream:
        events = []
        while True:
            event = stream.receive_json()
            events.append(event)
            if event["status"] == status:
                return events


@pytest.mark.parametrize("edge", [
    {"source": "missing", "target": "out"},
    {"source": "start", "target": "out"},
    {"source": "out", "target": "out", "when": "false"},
])
def test_rejects_invalid_edges(edge):
    definition = workflow()
    definition["edges"].append(edge)
    with pytest.raises(ValidationError):
        Workflow.model_validate(definition)


def test_rejects_cycles():
    definition = workflow(
        [{"id": "s", "kind": "manual", "label": "Start"},
         {"id": "a", "kind": "transform", "label": "Transform"},
         {"id": "b", "kind": "output", "label": "Output"}],
        [{"source": "s", "target": "a"}, {"source": "a", "target": "b"}, {"source": "b", "target": "a"}],
    )
    with pytest.raises(ValidationError, match="cycle"):
        Workflow.model_validate(definition)


@pytest.mark.parametrize("index", range(5))
def test_template_execution(index):
    with TestClient(app) as client:
        definition = client.get("/api/templates").json()[index]
        workflow_id = post_workflow(client, definition)
        run_id = execute(client, workflow_id)
        events = stream_until(client, run_id, "succeeded")
        run = client.get(f"/api/runs/{run_id}").json()
        # The first success event is a node event. Follow the stream through the terminal run event.
        if run["status"] != "succeeded":
            with client.websocket_connect(f"/api/runs/{run_id}/stream") as stream:
                while True:
                    event = stream.receive_json()
                    if not event["node_id"] and event["status"] == "succeeded":
                        break
            run = client.get(f"/api/runs/{run_id}").json()
        assert events[0]["status"] == "running"
        assert run["demo"] and run["result"]["output"]


async def test_mocked_live_planning_and_invalid_tools(monkeypatch):
    calls = []

    async def fake(messages, *, json_mode=False):
        calls.append(json_mode)
        result = templates()[1]
        return json.dumps(result)

    monkeypatch.setattr(integrations, "complete", fake)
    result = await generate("Retrieve issues", False)
    assert result.name == "GitHub issue analyzer"
    assert not result.demo and calls == [True]
    definition = templates()[1]
    definition["nodes"][1]["config"]["tool"] = "unknown"
    with pytest.raises(ValueError, match="Unsupported"):
        await validate(Workflow.model_validate(definition))


def test_parallel_branches_and_retries(monkeypatch):
    ready = asyncio.Event()
    invoked = []
    original = integrations.invoke

    async def instrument(name, args, demo, action_key):
        if name == "datetime":
            zone = args.get("timezone", "UTC")
            invoked.append(zone)
            if len(invoked) == 2:
                ready.set()
            await asyncio.wait_for(ready.wait(), 1)
            if zone == "UTC" and invoked.count("UTC") == 1:
                raise RuntimeError("temporary")
        return await original(name, args, demo, action_key)

    monkeypatch.setattr(integrations, "invoke", instrument)
    nodes = [
        {"id": "start", "kind": "manual", "label": "Start"},
        {"id": "check", "kind": "branch", "label": "Check", "config": {"path": "enabled", "equals": True}},
        {"id": "left", "kind": "tool", "label": "Left", "retries": 1,
         "config": {"tool": "datetime", "args": {"timezone": "UTC"}}},
        {"id": "right", "kind": "tool", "label": "Right",
         "config": {"tool": "datetime", "args": {"timezone": "Asia/Kolkata"}}},
        {"id": "skip", "kind": "output", "label": "Skip"},
        {"id": "out", "kind": "output", "label": "Output"},
    ]
    edges = [{"source": "start", "target": "check"},
             {"source": "check", "target": "left", "when": "true"},
             {"source": "check", "target": "right", "when": "true"},
             {"source": "check", "target": "skip", "when": "false"},
             {"source": "left", "target": "out"}, {"source": "right", "target": "out"}]
    with TestClient(app) as client:
        run_id = execute(client, post_workflow(client, workflow(nodes, edges)), {"enabled": True})
        with client.websocket_connect(f"/api/runs/{run_id}/stream") as stream:
            while True:
                event = stream.receive_json()
                if not event["node_id"] and event["status"] in {"succeeded", "failed"}:
                    break
        run = client.get(f"/api/runs/{run_id}").json()
        assert run["status"] == "succeeded"
        assert set(run["result"]["out"]) == {"left", "right"}
        assert invoked.count("UTC") == 2
        assert "skip" not in run["result"]


@pytest.mark.parametrize("decision", [True, False, None])
def test_sensitive_approval_and_cancellation(monkeypatch, decision):
    calls = []

    async def fake(name, args, demo, key):
        calls.append(key)
        return {"accepted": True}

    monkeypatch.setattr(integrations, "invoke", fake)
    nodes = [
        {"id": "start", "kind": "manual", "label": "Start"},
        {"id": "review", "kind": "approval", "label": "Review"},
        {"id": "send", "kind": "tool", "label": "Send",
         "config": {"tool": "http", "approval": "review", "args": {"method": "POST", "url": "https://example.com"}}},
        {"id": "out", "kind": "output", "label": "Output"},
    ]
    edges = [{"source": node["id"], "target": next_node["id"]} for node, next_node in zip(nodes, nodes[1:])]
    with TestClient(app) as client:
        run_id = execute(client, post_workflow(client, workflow(nodes, edges, demo=False)))
        stream_until(client, run_id, "awaiting_approval")
        assert not calls
        if decision is None:
            assert client.post(f"/api/runs/{run_id}/cancel").status_code == 200
        else:
            assert client.post(f"/api/runs/{run_id}/approvals/review", json={"approved": decision}).status_code == 200
        with client.websocket_connect(f"/api/runs/{run_id}/stream") as stream:
            while True:
                event = stream.receive_json()
                if not event["node_id"] and event["status"] in {"succeeded", "failed", "cancelled"}:
                    break
        assert event["status"] == {True: "succeeded", False: "failed", None: "cancelled"}[decision]
        assert calls == ([f"{run_id}:send"] if decision is True else [])
        if calls:
            with Session() as db:
                assert db.get(ActionRow, calls[0]).state == "succeeded"


def test_webhook_access_and_payload():
    with TestClient(app) as client:
        definition = workflow()
        definition["nodes"][0]["kind"] = "webhook"
        identifier = post_workflow(client, definition)
        hook = client.get(f"/api/workflows/{identifier}/webhook").json()
        assert client.post(hook["path"], json={"data": {"score": 3}}).status_code == 401
        assert "token" not in hook
        with Session() as db:
            token = db.get(WorkflowRow, identifier).webhook
        response = client.post(hook["path"], json={"data": {"score": 3}},
                               headers={"Authorization": "Bearer " + token})
        run_id = response.json()["id"]
        with client.websocket_connect(f"/api/runs/{run_id}/stream") as stream:
            while True:
                event = stream.receive_json()
                if not event["node_id"] and event["status"] == "succeeded":
                    break
        assert client.get(f"/api/runs/{run_id}").json()["result"] == {"out": {"score": 3}}


def test_schedule_survives_restart():
    definition = workflow()
    definition["nodes"][0]["kind"] = "schedule"
    with TestClient(app) as client:
        identifier = post_workflow(client, definition)
        when = datetime.now(timezone.utc) + timedelta(seconds=2)
        scheduled = client.post(f"/api/workflows/{identifier}/schedules", json={"kind": "once", "at": when.isoformat()})
        assert scheduled.status_code == 201, scheduled.text
    with TestClient(app) as client:
        import time
        for _ in range(40):
            history = client.get("/api/runs").json()
            if history and history[0]["status"] == "succeeded":
                break
            time.sleep(0.1)
        assert len(history) == 1 and history[0]["status"] == "succeeded"
        assert not client.get(f"/api/workflows/{identifier}/schedules").json()[0]["active"]


def test_real_mcp_discovery_and_invocation():
    with TestClient(app) as client:
        tools = client.get("/api/mcp/demo/tools")
        assert tools.status_code == 200, tools.text
        assert "mcp:demo:word_count" in {item["name"] for item in tools.json()}
        definition = workflow()
        definition["nodes"].append({"id": "mcp", "kind": "tool", "label": "Count",
                                    "config": {"tool": "mcp:demo:word_count", "args": {"text": "Hello Relay"}}})
        definition["edges"] = [{"source": "start", "target": "mcp"}, {"source": "mcp", "target": "out"}]
        run_id = execute(client, post_workflow(client, definition))
        with client.websocket_connect(f"/api/runs/{run_id}/stream") as stream:
            while True:
                event = stream.receive_json()
                if not event["node_id"] and event["status"] in {"failed", "succeeded"}:
                    break
        assert client.get(f"/api/runs/{run_id}").json()["result"] == {"out": {"words": 2}}


def test_encrypted_settings_never_return_secret(monkeypatch):
    from relay.db import SettingRow
    monkeypatch.setenv("RELAY_ACCESS_TOKEN", "access-token")
    with TestClient(app) as client:
        assert client.get("/api/settings").status_code == 401
        assert client.post("/api/session", json={"value": "access-token"}).status_code == 200
        assert client.put("/api/settings/GROQ_API_KEY", json={"value": "unique-test-secret"}).status_code == 200
        response = client.get("/api/settings")
        assert "unique-test-secret" not in response.text
        assert next(item for item in response.json() if item["key"] == "GROQ_API_KEY")["configured"]
        with Session() as db:
            assert db.get(SettingRow, "GROQ_API_KEY").value != "unique-test-secret"


async def test_rejected_http_private_ip(monkeypatch):
    monkeypatch.setattr(integrations.socket, "getaddrinfo", lambda *args, **kwargs: [(0, 0, 0, "", ("127.0.0.1", 443))])
    with pytest.raises(ValueError, match="public addresses"):
        await integrations.invoke("http", {"url": "https://example.com"}, False, None)
