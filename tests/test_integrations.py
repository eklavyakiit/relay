import json
from types import SimpleNamespace

import httpx

from relay import integrations
from relay.planner import agent_graph, generate


async def test_github_read_and_gmail_oauth(monkeypatch):
    requests = []
    credentials = {
        "GITHUB_TOKEN": "github-fixture",
        "GMAIL_CLIENT_ID": "gmail-client",
        "GMAIL_CLIENT_SECRET": "gmail-secret",
        "GMAIL_REFRESH_TOKEN": "gmail-refresh",
    }
    monkeypatch.setattr(integrations, "configured", lambda key, default="": credentials.get(key, default))

    def respond(request):
        requests.append(request)
        host, path = request.url.host, request.url.path
        if host == "api.github.com":
            assert request.headers["Authorization"] == "Bearer github-fixture"
            assert path == "/repos/sample/project/issues"
            return httpx.Response(200, json=[{"number": 5, "title": "Issue"}, {"number": 6, "pull_request": {}}])
        if host == "oauth2.googleapis.com":
            assert b"grant_type=refresh_token" in request.content
            assert b"refresh_token=gmail-refresh" in request.content
            return httpx.Response(200, json={"access_token": "gmail-access"})
        assert host == "gmail.googleapis.com"
        assert request.headers["Authorization"] == "Bearer gmail-access"
        if path.endswith("/messages"):
            assert request.url.params["q"] == "is:unread internship"
            return httpx.Response(200, json={"messages": [{"id": "sample-id"}]})
        assert path.endswith("/messages/sample-id")
        return httpx.Response(200, json={"payload": {"headers": [{"name": "Subject", "value": "Research internship"}]},
                                         "snippet": "Submit a work sample."})

    real_client = httpx.AsyncClient

    def client(**kwargs):
        return real_client(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr(integrations.httpx, "AsyncClient", client)
    issues = await integrations.invoke("github", {"repository": "sample/project"}, False, None)
    mail = await integrations.invoke("gmail", {"query": "is:unread internship"}, False, None)
    assert [item["number"] for item in issues["items"]] == [5]
    assert mail["items"] == [{"id": "sample-id", "subject": "Research internship", "snippet": "Submit a work sample."}]
    assert len(requests) == 4


async def test_groq_json_planner_and_agent_contract(monkeypatch):
    monkeypatch.setattr(integrations, "configured", lambda key, default="": {
        "GROQ_API_KEY": "fake-groq", "GROQ_MODEL": "configured-model",
    }.get(key, default))
    definition = {
        "name": "Example", "nodes": [
            {"id": "s", "kind": "manual", "label": "Start"},
            {"id": "o", "kind": "output", "label": "Out"},
        ], "edges": [{"source": "s", "target": "o"}],
    }

    class GroqStub:
        def __init__(self, **kwargs):
            assert kwargs["api_key"] == "fake-groq"
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def create(self, **kwargs):
            assert kwargs["model"] == "configured-model"
            if "response_format" in kwargs:
                assert kwargs["response_format"] == {"type": "json_object"}
                assert kwargs["messages"][-1]["content"] == "Make a workflow"
                text = json.dumps(definition)
            else:
                assert json.loads(kwargs["messages"][-1]["content"]) == {"case": 42}
                text = "Case reviewed"
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))])

    monkeypatch.setattr(integrations, "AsyncGroq", GroqStub)
    assert (await generate("Make a workflow", False)).name == "Example"
    assert (await agent_graph.ainvoke({"prompt": "Summarize", "data": {"case": 42}}))["answer"] == "Case reviewed"
