import asyncio
import hmac
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select, text

from . import integrations
from .db import EventRow, RunRow, ScheduleRow, Session, SettingRow, WorkflowRow, initialize
from .execution import FINAL, Runner, event_data, redact, record
from .models import Approval, Generate, Kind, RunInput, ScheduleInput, Setting, ToolToggle, Workflow
from .planner import generate, validate
from .scheduling import Scheduling, next_time, schedule_data
from .settings import KEYS, configured, set_value
from .templates import templates

logger = logging.getLogger("relay")
runner = Runner()
scheduling = Scheduling(runner)


@asynccontextmanager
async def lifespan(app):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s level=%(levelname)s logger=%(name)s %(message)s")
    for name in ("apscheduler.executors.default", "httpx"):
        logging.getLogger(name).setLevel(logging.WARNING)
    initialize()
    runner.recover()
    scheduling.start()
    try:
        yield
    finally:
        scheduling.stop()
        await runner.close()


app = FastAPI(title="Relay API", version="0.1.0", lifespan=lifespan)


def verified(value):
    token = os.getenv("RELAY_ACCESS_TOKEN", "")
    return not token or hmac.compare_digest(value.encode(), token.encode())


def origin_allowed(headers, scheme, host):
    origin = headers.get("origin")
    public = os.getenv("RELAY_PUBLIC_ORIGIN")
    return not origin or origin in {f"{scheme}://{host}", public}


def access(request: Request):
    if not origin_allowed(request.headers, request.url.scheme, request.headers.get("host")):
        raise HTTPException(403, "Origin denied")
    bearer = request.headers.get("authorization", "").removeprefix("Bearer ")
    if not verified(bearer or request.cookies.get("relay_session", "")):
        raise HTTPException(401, "Relay access token required")


auth = [Depends(access)]


@app.exception_handler(RequestValidationError)
async def invalid_request(request, error):
    return JSONResponse({"detail": [{"path": list(item["loc"]), "message": redact(item["msg"])}
                                     for item in error.errors()]}, status_code=422)


@app.exception_handler(Exception)
async def unexpected(request, error):
    logger.error("request_failed method=%s type=%s", request.method, type(error).__name__)
    return JSONResponse({"detail": "Unexpected server error"}, status_code=500)


@app.get("/api/health")
def health():
    with Session() as db:
        db.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.post("/api/session")
def sign_in(payload: Setting, request: Request, response: Response):
    if not origin_allowed(request.headers, request.url.scheme, request.headers.get("host")):
        raise HTTPException(403, "Origin denied")
    if not verified(payload.value):
        raise HTTPException(401, "Access token rejected")
    response.set_cookie("relay_session", payload.value, httponly=True, samesite="strict",
                        secure=request.url.scheme == "https" or os.getenv("RELAY_PUBLIC_ORIGIN", "").startswith("https://"))
    return {"ok": True}


def workflow_data(row):
    return {"id": row.id, "updated": row.updated, **row.definition}


def get_row(model, id):
    with Session() as db:
        row = db.get(model, id)
    if not row:
        raise HTTPException(404, "Resource not found")
    return row


async def checked(payload):
    try:
        return await validate(payload)
    except ValueError as error:
        raise HTTPException(422, redact(str(error))) from None
    except Exception:
        raise HTTPException(422, "Could not validate MCP tools") from None


@app.get("/api/templates", dependencies=auth)
def list_templates():
    return templates()


@app.get("/api/workflows", dependencies=auth)
def list_workflows():
    with Session() as db:
        return [workflow_data(row) for row in db.scalars(select(WorkflowRow).order_by(WorkflowRow.updated.desc()))]


@app.get("/api/workflows/{workflow_id}", dependencies=auth)
def get_workflow(workflow_id: str):
    return workflow_data(get_row(WorkflowRow, workflow_id))


@app.post("/api/workflows/validate", dependencies=auth)
async def validate_workflow(payload: Workflow):
    await checked(payload)
    return {"valid": True}


@app.post("/api/workflows/generate", dependencies=auth)
async def generate_workflow(payload: Generate):
    try:
        async with asyncio.timeout(60):
            return await generate(payload.prompt, payload.demo)
    except Exception:
        raise HTTPException(422, "Could not generate a valid workflow. Check Groq settings or try a simpler instruction.") from None


@app.post("/api/workflows", status_code=201, dependencies=auth)
async def create_workflow(payload: Workflow):
    await checked(payload)
    with Session.begin() as db:
        row = WorkflowRow(id=uuid4().hex, definition=payload.model_dump(mode="json"), webhook=uuid4().hex)
        db.add(row)
        db.flush()
    return workflow_data(row)


@app.put("/api/workflows/{workflow_id}", dependencies=auth)
async def update_workflow(workflow_id: str, payload: Workflow):
    await checked(payload)
    with Session.begin() as db:
        row = db.get(WorkflowRow, workflow_id)
        if not row:
            raise HTTPException(404, "Workflow not found")
        row.definition = payload.model_dump(mode="json")
        if not any(node.kind == Kind.SCHEDULE for node in payload.nodes):
            for entry in db.scalars(select(ScheduleRow).where(ScheduleRow.workflow_id == workflow_id)):
                entry.active = False
        db.flush()
    return workflow_data(row)


@app.get("/api/workflows/{workflow_id}/webhook", dependencies=auth)
def webhook_info(workflow_id: str):
    row = get_row(WorkflowRow, workflow_id)
    if not any(node["kind"] == "webhook" for node in row.definition["nodes"]):
        raise HTTPException(409, "A webhook trigger is required")
    return {"path": f"/api/hooks/{row.id}"}


@app.post("/api/hooks/{workflow_id}", status_code=202)
async def webhook(workflow_id: str, payload: RunInput, request: Request):
    row = get_row(WorkflowRow, workflow_id)
    received = request.headers.get("authorization", "").removeprefix("Bearer ")
    if not hmac.compare_digest(received.encode(), row.webhook.encode()):
        raise HTTPException(401, "Webhook token required")
    return start_run(workflow_id, payload.data, Kind.WEBHOOK)


def start_run(workflow_id, data, trigger=None):
    try:
        return {"id": runner.create(workflow_id, data, trigger)}
    except KeyError:
        raise HTTPException(404, "Workflow not found") from None
    except ValueError as error:
        raise HTTPException(409, str(error)) from None


@app.post("/api/workflows/{workflow_id}/runs", status_code=202, dependencies=auth)
async def manual_run(workflow_id: str, payload: RunInput):
    return start_run(workflow_id, payload.data)


def run_data(row):
    return {"id": row.id, "workflow_id": row.workflow_id, "name": row.definition["name"],
            "demo": row.definition["demo"], "status": row.status, "created": row.created,
            "finished": row.finished, "result": row.result}


@app.get("/api/runs", dependencies=auth)
def list_runs(workflow_id: str | None = None):
    stmt = select(RunRow).order_by(RunRow.created.desc()).limit(100)
    if workflow_id:
        stmt = stmt.where(RunRow.workflow_id == workflow_id)
    with Session() as db:
        return [run_data(row) for row in db.scalars(stmt)]


@app.get("/api/runs/{run_id}", dependencies=auth)
def get_run(run_id: str):
    return run_data(get_row(RunRow, run_id))


def events_since(run_id, since=0, limit=500):
    with Session() as db:
        return [event_data(event) for event in db.scalars(select(EventRow).where(
            EventRow.run_id == run_id, EventRow.id > since).order_by(EventRow.id).limit(limit))]


@app.get("/api/runs/{run_id}/events", dependencies=auth)
def get_events(run_id: str, after: int = 0):
    get_row(RunRow, run_id)
    return events_since(run_id, after)


@app.websocket("/api/runs/{run_id}/stream")
async def stream(socket: WebSocket, run_id: str):
    scheme = "https" if socket.url.scheme == "wss" else "http"
    bearer = socket.headers.get("authorization", "").removeprefix("Bearer ")
    if not verified(bearer or socket.cookies.get("relay_session", "")) or not origin_allowed(
        socket.headers, scheme, socket.headers.get("host"),
    ):
        await socket.close(1008)
        return
    with Session() as db:
        if not db.get(RunRow, run_id):
            await socket.close(1008)
            return
    await socket.accept()
    cursor = 0
    try:
        while True:
            events = events_since(run_id, cursor)
            for event in events:
                await socket.send_json(event)
                cursor = event["id"]
            if len(events) == 500:
                continue
            with Session() as db:
                done = db.get(RunRow, run_id).status in FINAL
            if done:
                await socket.close()
                return
            try:
                await asyncio.wait_for(socket.receive_text(), timeout=0.25)
            except TimeoutError:
                continue
    except WebSocketDisconnect:
        pass


@app.post("/api/runs/{run_id}/cancel", dependencies=auth)
async def cancel(run_id: str):
    row = get_row(RunRow, run_id)
    task = runner.tasks.get(run_id)
    if row.status in FINAL or not task or task.done():
        raise HTTPException(409, "Run is no longer active")
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    if get_row(RunRow, run_id).status == "queued":
        record(run_id, "cancelled", run_status="cancelled")
    return {"ok": True}


@app.post("/api/runs/{run_id}/approvals/{node_id}", dependencies=auth)
async def approve(run_id: str, node_id: str, decision: Approval):
    if not runner.approve(run_id, node_id, decision.approved):
        raise HTTPException(409, "Approval is no longer pending")
    return {"ok": True}


@app.get("/api/workflows/{workflow_id}/schedules", dependencies=auth)
def list_schedules(workflow_id: str):
    with Session() as db:
        return [schedule_data(row) for row in db.scalars(select(ScheduleRow).where(ScheduleRow.workflow_id == workflow_id))]


@app.post("/api/workflows/{workflow_id}/schedules", status_code=201, dependencies=auth)
async def add_schedule(workflow_id: str, payload: ScheduleInput):
    workflow = get_row(WorkflowRow, workflow_id)
    if not any(node["kind"] == "schedule" for node in workflow.definition["nodes"]):
        raise HTTPException(409, "A scheduled trigger is required")
    try:
        when = next_time(payload)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    with Session.begin() as db:
        row = ScheduleRow(id=uuid4().hex, workflow_id=workflow_id, spec=payload.model_dump(),
                          next_at=when.isoformat(), active=True)
        db.add(row)
    return schedule_data(row)


@app.delete("/api/schedules/{schedule_id}", dependencies=auth)
async def remove_schedule(schedule_id: str):
    with Session.begin() as db:
        row = db.get(ScheduleRow, schedule_id)
        if not row:
            raise HTTPException(404, "Schedule not found")
        row.active = False
    return {"ok": True}


@app.get("/api/settings", dependencies=auth)
def list_settings():
    return [{"key": key, "configured": bool(configured(key)),
             **({"model": configured(key, "llama-3.3-70b-versatile")} if key == "GROQ_MODEL" else {})}
            for key in sorted(KEYS)]


@app.put("/api/settings/{key}", dependencies=auth)
async def update_setting(key: str, payload: Setting):
    if key not in KEYS:
        raise HTTPException(404, "Unknown setting")
    set_value(key, payload.value)
    return {"ok": True}


@app.get("/api/tools", dependencies=auth)
def list_tools():
    return [{"name": name, "description": tool.description, "input": tool.schema.model_json_schema(),
             "output": tool.output.json_schema()} for name, tool in integrations.TOOLS.items()]


@app.get("/api/mcp", dependencies=auth)
def list_servers():
    return [{"name": name, "enabled": integrations.server_enabled(name), "local_demo": name == "demo"}
            for name in integrations.servers()]


@app.put("/api/mcp/{name}", dependencies=auth)
async def toggle_server(name: str, payload: ToolToggle):
    if name not in integrations.servers():
        raise HTTPException(404, "MCP server not found")
    with Session.begin() as db:
        db.merge(SettingRow(key="mcp:" + name, value="enabled" if payload.enabled else "disabled"))
    return {"ok": True}


@app.get("/api/mcp/{name}/tools", dependencies=auth)
async def discover_server(name: str):
    if name not in integrations.servers():
        raise HTTPException(404, "MCP server not found")
    try:
        return await integrations.discover(name)
    except Exception:
        raise HTTPException(502, "MCP tool discovery failed") from None


dist = Path(os.getenv("RELAY_FRONTEND_DIR", "frontend/dist"))
if dist.is_dir():
    app.mount("/", StaticFiles(directory=dist, html=True), name="dashboard")
