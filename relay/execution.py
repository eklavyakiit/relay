import asyncio
import json
import logging
import os
from collections import defaultdict
from uuid import uuid4

from sqlalchemy import select as query
from sqlalchemy.exc import IntegrityError
from . import integrations
from .db import ActionRow, EventRow, RunRow, Session, WorkflowRow, now
from .models import Kind, TRIGGERS, Workflow
from .planner import agent_graph, is_sensitive
from .settings import KEYS, configured
from .templates import sample_analysis

logger = logging.getLogger("relay.execution")
FINAL = {"succeeded", "failed", "cancelled", "interrupted"}


def record(run_id, status, node_id=None, detail=None, *, run_status=None, result=None):
    with Session.begin() as db:
        db.add(EventRow(run_id=run_id, status=status, node_id=node_id, detail=detail))
        if run_status:
            run = db.get(RunRow, run_id)
            run.status = run_status
            if run_status in FINAL:
                run.finished = now()
                run.result = result
    logger.info("run_id=%s node_id=%s status=%s", run_id, node_id or "-", status)


def event_data(event):
    return {"id": event.id, "run_id": event.run_id, "time": event.time,
            "node_id": event.node_id, "status": event.status, "detail": event.detail}


def redact(value):
    secrets = [configured(key) for key in KEYS - {"GROQ_MODEL"}]
    secrets.append(os.getenv("RELAY_ACCESS_TOKEN", ""))
    secrets = sorted(filter(None, secrets), key=len, reverse=True)
    private_keys = {"authorization", "access_token", "refresh_token", "api_key", "password", "client_secret"}

    def scrub(item):
        if isinstance(item, dict):
            return {scrub(key): scrub(child) for key, child in item.items() if str(key).lower() not in private_keys}
        if isinstance(item, list):
            return [scrub(child) for child in item]
        if isinstance(item, str):
            for secret in secrets:
                item = item.replace(secret, "[redacted]")
        return item

    return scrub(value)


def resolve(value, data):
    if isinstance(value, dict):
        if set(value) == {"$ref"}:
            return integrations.select(data, value["$ref"])
        return {key: resolve(item, data) for key, item in value.items()}
    if isinstance(value, list):
        return [resolve(item, data) for item in value]
    return value


class Runner:
    def __init__(self):
        self.tasks = {}
        self.approvals = {}

    def create(self, workflow_id, data, trigger=None):
        with Session.begin() as db:
            run_id, definition = self.stage(db, workflow_id, trigger)
        self.launch(run_id, definition, data)
        return run_id

    @staticmethod
    def stage(db, workflow_id, trigger):
        workflow = db.get(WorkflowRow, workflow_id)
        if not workflow:
            raise KeyError(workflow_id)
        definition = Workflow.model_validate(workflow.definition)
        actual = next(node.kind for node in definition.nodes if node.kind in TRIGGERS)
        if trigger is not None and actual != trigger:
            raise ValueError("Workflow has a different trigger")
        run_id = uuid4().hex
        db.add(RunRow(id=run_id, workflow_id=workflow_id, definition=workflow.definition, status="queued"))
        return run_id, definition

    def launch(self, run_id, definition, data):
        self.tasks[run_id] = asyncio.create_task(self.execute(run_id, definition, data))
        self.tasks[run_id].add_done_callback(lambda _: self.tasks.pop(run_id, None))

    async def execute(self, run_id, workflow, data):
        outputs = {}
        pending = {node.id: node for node in workflow.nodes}
        incoming = defaultdict(list)
        for edge in workflow.edges:
            incoming[edge.target].append(edge)
        record(run_id, "running", run_status="running")
        try:
            while pending:
                ready = [node for node in pending.values()
                         if all(edge.source not in pending for edge in incoming[node.id])]
                async with asyncio.TaskGroup() as group:
                    for node in ready:
                        edges = incoming[node.id]
                        active = [edge.source for edge in edges if edge.source in outputs and
                                  (edge.when is None or outputs[edge.source]["branch"] == (edge.when == "true"))]
                        if edges and not active:
                            record(run_id, "skipped", node.id)
                            continue
                        parent_data = {source: outputs[source] for source in active}
                        value = (next(iter(parent_data.values())) if len(parent_data) == 1
                                 else parent_data) if edges else data
                        group.create_task(self.run_node(run_id, workflow, node, value, parent_data, outputs))
                for node in ready:
                    del pending[node.id]
            result = {node.id: outputs[node.id] for node in workflow.nodes
                      if node.kind == Kind.OUTPUT and node.id in outputs}
            record(run_id, "succeeded", run_status="succeeded", result=redact(result))
        except asyncio.CancelledError:
            record(run_id, "cancelled", run_status="cancelled")
        except Exception:
            record(run_id, "failed", run_status="failed")

    async def run_node(self, run_id, workflow, node, data, parents, outputs):
        tool = node.config.get("tool", "")
        sensitive = node.kind == Kind.TOOL and is_sensitive(tool, node.config.get("args", {}))
        retries = 0 if sensitive or node.kind == Kind.APPROVAL else node.retries
        for attempt in range(retries + 1):
            record(run_id, "running", node.id, {"attempt": attempt + 1})
            try:
                async with asyncio.timeout(node.timeout):
                    result = await self.evaluate(run_id, workflow, node, data, parents)
                    json.dumps(result, allow_nan=False)
                outputs[node.id] = result
                record(run_id, "succeeded", node.id)
                return
            except asyncio.CancelledError:
                record(run_id, "cancelled", node.id)
                raise
            except Exception as error:
                if isinstance(error, TimeoutError):
                    message = "Node timed out"
                elif node.kind == Kind.TOOL:
                    message = "Tool failed. Check its arguments, credentials, network policy, or approval."
                else:
                    message = "Node failed. Check its input and settings."
                record(run_id, "retrying" if attempt < retries else "failed", node.id, {"message": message})
                if attempt == retries:
                    raise
                await asyncio.sleep(0.5 * (2 ** attempt))

    async def evaluate(self, run_id, workflow, node, data, parents):
        config = node.config
        demo = workflow.demo
        if node.kind in TRIGGERS:
            return data
        if node.kind in {Kind.TRANSFORM, Kind.OUTPUT}:
            return integrations.select(data, config.get("path", ""))
        if node.kind == Kind.BRANCH:
            return {"branch": integrations.select(data, config.get("path", "")) == config.get("equals"), "data": data}
        if node.kind == Kind.AGENT:
            if demo:
                return sample_analysis(config.get("operation"), data)
            return (await agent_graph.ainvoke({"prompt": config.get("prompt", ""), "data": data}))["answer"]
        if node.kind == Kind.APPROVAL:
            key = (run_id, node.id)
            waiter = asyncio.get_running_loop().create_future()
            self.approvals[key] = waiter
            downstream = {edge.target for edge in workflow.edges if edge.source == node.id}
            actions = [{"label": step.label, "tool": step.config["tool"]}
                       for step in workflow.nodes if step.id in downstream and step.kind == Kind.TOOL
                       and step.config.get("approval") == node.id]
            record(run_id, "awaiting_approval", node.id, redact({"label": node.label, "actions": actions}))
            try:
                approved = await waiter
                return {"approved": approved, "data": data}
            finally:
                self.approvals.pop(key, None)
        tool = config["tool"]
        args = resolve(config.get("args", {}), data)
        if not is_sensitive(tool, args):
            return await integrations.invoke(tool, args, demo, None)
        if demo:
            return await integrations.invoke(tool, args, True, None)
        gate = parents.get(config.get("approval"))
        if not isinstance(gate, dict) or gate.get("approved") is not True:
            raise ValueError("Sensitive action needs active approval")
        # Durable at-most-once claim. A crash or ambiguous timeout leaves the claim intact.
        action_key = f"{run_id}:{node.id}"
        try:
            with Session.begin() as db:
                db.add(ActionRow(key=action_key, state="claimed"))
        except IntegrityError:
            raise ValueError("This external action was already attempted") from None
        result = await integrations.invoke(tool, args, demo, action_key)
        with Session.begin() as db:
            db.get(ActionRow, action_key).state = "succeeded"
        return result

    def approve(self, run_id, node_id, decision):
        future = self.approvals.get((run_id, node_id))
        if not future or future.done():
            return False
        record(run_id, "approved" if decision else "rejected", node_id)
        future.set_result(decision)
        return True

    def recover(self):
        with Session() as db:
            active = db.scalars(query(RunRow.id).where(RunRow.status.not_in(FINAL))).all()
        for run_id in active:
            record(run_id, "interrupted", run_status="interrupted")

    async def close(self):
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
