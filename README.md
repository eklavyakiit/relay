# Relay

Relay turns natural-language instructions into editable workflow graphs. Run a workflow by hand, on a schedule, or through an authenticated webhook. The dashboard shows node progress, approval requests, and output. Relay is MIT licensed and ships with a local demo that requires no external accounts.

- [Run locally](#run-locally)
- [Demo and live integrations](#demo-and-live-integrations)
- [Architecture](#architecture)
- [Workflow lifecycle](#workflow-lifecycle)
- [Configuration](#configuration)
- [API](#api)
- [MCP](#mcp)
- [Development and testing](#development-and-testing)
- [Troubleshooting](#troubleshooting)

## Run locally

Install Git, Python 3.11 or newer, uv, and Node.js 22 or newer with npm. Run the following commands from a terminal.

```sh
git clone https://github.com/eklavyakiit/relay.git
cd relay
uv sync --locked
npm --prefix frontend ci
npm --prefix frontend run build
uv run uvicorn relay.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

In PowerShell, use `npm.cmd` if the execution policy blocks `npm.ps1`.

1. Open [the local dashboard](http://127.0.0.1:8000).
2. In **Templates**, open **Internship email analyzer** to see the trigger, data retrieval, analysis, and output nodes.
3. Click **Run** to save and start the workflow. The execution panel shows events and the demo output. Open **Executions** to revisit the run.
4. To create a different graph, go to **Overview**, describe an automation under **Create with AI**, and keep **Demo mode** checked for a credential-free result.

The app initializes `relay.db` on startup in the repository root. Stop the local server with Ctrl+C.

### Docker Compose

With Docker and the Compose plugin installed, run these commands from the repository root:

```sh
docker compose up --build -d
docker compose logs -f relay
```

Open the same localhost address. Compose binds port 8000 on localhost and stores the database and generated encryption key in the named `relay-data` volume. Stop the service with `docker compose down`. The volume persists across restarts and ordinary shutdowns.

## Demo and live integrations

| Capability | Demo mode | Live mode |
| --- | --- | --- |
| Workflow generation | Matches common instructions to built-in templates or creates a local summary workflow | Calls Groq in JSON mode and validates the resulting graph |
| AI agents, summaries, and extraction | Runs deterministic local examples | Calls the configured Groq model |
| Gmail | Returns fixture messages labeled as demo data | Fetches matching subjects and snippets with OAuth |
| GitHub | Returns fixture issues or repository details | Reads the GitHub API. Public reads can use anonymous access |
| HTTP | Returns a fixture payload | Requests public HTTPS endpoints |
| JSON tools, date/time, and bundled MCP | Execute locally | Execute locally |

For live AI, save your Groq API key in **Settings** or configure `GROQ_API_KEY` in the environment. Choose an available model with JSON mode for planning and extraction. Uncheck **Demo mode** in the prompt form when generating a live workflow. The editor also has a **Demo** setting for the workflow being saved.

## Architecture

```mermaid
flowchart LR
    UI["React dashboard and React Flow"] -->|"HTTP / WebSocket"| API["FastAPI"]
    API --> Planner["LangGraph workflow planner"]
    Planner --> Groq["Groq"]
    API --> Engine["Deterministic async DAG runner"]
    Scheduler["APScheduler"] --> Engine
    Engine --> Agent["LangGraph agent"]
    Agent --> Groq
    Engine --> Tool["Typed tool registry"]
    Tool --> Services["HTTPS, GitHub, Gmail"]
    Tool --> MCP["MCP stdio client"]
    MCP --> Demo["Local demo / trusted MCP servers"]
    API --> Store["SQLAlchemy and SQLite"]
    Engine --> Store
    Scheduler --> Store
```

FastAPI and Pydantic define the API and workflow contracts. The frontend uses React, TypeScript, Vite, Tailwind CSS, Lucide, and React Flow. uv manages Python dependencies.

## Workflow lifecycle

1. Create a graph in the editor, load a template, or generate one from an instruction. Demo generation matches common instructions to a template and builds a local summary workflow for other prompts. Live generation requests a JSON object from Groq, then validates it with Pydantic and Relay's graph and tool rules.
2. Save the workflow. Relay requires one trigger, an output, and a connected acyclic graph. Each run uses a snapshot of the saved definition.
3. The runner executes ready nodes concurrently. A single parent passes its value directly. Multiple active parents pass a mapping keyed by node ID. A tool argument can use `{"$ref":"some.path"}` to select data from the input. Use an empty string to pass the whole input. Transform and output nodes accept a dotted `path`.
4. A conditional node compares its selected value with `equals` and routes by the true or false handle. Unreachable nodes are marked skipped. The branch emits both the boolean as `branch` and its original input as `data`.
5. Approval nodes wait for a decision up to their configured timeout and emit `approved` and `data`. Sensitive tools require a direct edge from the approval node named in their `approval` configuration. Live HTTP writes also require an allowlisted host. Relay records an action claim before dispatch and sends an idempotency header on HTTP writes.
6. SQLite stores events and terminal output. The dashboard streams events over WebSocket and can poll if the socket closes. For recurring or one-time schedules, use a scheduled trigger and add a schedule after saving.

### Node types

| Type | Role |
| --- | --- |
| Manual trigger | Starts from the editor or run API and passes through the run input |
| Scheduled trigger | Starts from a saved interval or timestamp and passes schedule metadata |
| Webhook trigger | Starts from an HTTP request authenticated with a workflow-specific token |
| LLM agent | Applies a prompt to upstream data via Groq in live mode |
| Tool invocation | Executes a registered tool by name with its configured arguments |
| Conditional branch | Routes data through the true or false handle based on an equality check |
| Data transformation | Selects a nested value using a dotted path |
| Human approval | Waits for an operator to approve or reject |
| Output | Publishes a value in the run result under the output node ID |

### Editor and schedules

Use **New workflow** for a starter graph. Add a node from the canvas menu, drag nodes to reposition them, and connect the source and target handles. Double-click a connection to remove it. Select a node to edit its type, configuration JSON, retries, and timeout. **Layout** reorganizes the graph, **Validate** checks it, and **Run** saves it before executing. Enter optional JSON under **Manual run input** in the workflow details, which are visible when no node is selected.

To schedule a workflow, change the trigger type to **Scheduled trigger**, save, then open **Workflow details**. Choose **Recurring** with an interval in seconds or **One time** with a local date and time. Saved schedules can be disabled from the same panel. Recurring schedules use elapsed intervals, so use **One time** when a specific calendar timestamp is required.

### Example configuration

A tool node can use the built-in `json` tool to select the first subject from the upstream object `{"items":[{"subject":"Research internship"}]}`.

```json
{
  "tool": "json",
  "args": {
    "value": { "$ref": "" },
    "path": "items.0.subject"
  }
}
```

Connect the tool to an **Output** node to expose the selected subject in the run result. For multiple active parent nodes, the path starts with the parent node ID, such as `gmail.items.0.subject`.

## Demo templates

| Template | What it runs |
| --- | --- |
| Internship email analyzer | Finds internship opportunities and requirements in fixture messages |
| GitHub issue analyzer | Counts and categorizes fixture issues |
| Research text summarizer | Uses a deterministic local summary of a sample abstract |
| API response analyzer | Extracts a fixture API payload |
| Daily AI briefing generator | Combines the current date with sample briefing content |

All five templates start with a manual trigger for immediate execution. To run the briefing on a schedule, change its trigger to **Scheduled trigger**, save, then add a recurring or one-time schedule.

## Configuration

Copy `.env.example` to `.env` to configure defaults. Dashboard settings override environment credentials when a value is saved. Resetting a dashboard value restores the environment default.

```powershell
Copy-Item .env.example .env
```

On macOS or Linux, use `cp .env.example .env`. Restart the API after editing environment overrides.

| Variable | Purpose |
| --- | --- |
| `GROQ_API_KEY`, `GROQ_MODEL` | Live planning, agents, summaries, and extraction. Select a model with JSON mode for planning and extraction. |
| `GITHUB_TOKEN` | Optional for public reads. Use a GitHub token with appropriate read permissions for private repositories. |
| `GMAIL_CLIENT_ID`, `GMAIL_CLIENT_SECRET`, `GMAIL_REFRESH_TOKEN` | OAuth credentials from a Google Cloud project with Gmail API enabled. Authorize an account for `https://www.googleapis.com/auth/gmail.readonly` with offline access and supply its refresh token. Relay exchanges it for short-lived access tokens. |
| `RELAY_ACCESS_TOKEN` | Access token for the shared workspace. Set a strong token before exposing Relay beyond localhost. |
| `RELAY_PUBLIC_ORIGIN` | External origin for a TLS reverse proxy, such as `https://relay.example.com`. |
| `RELAY_CREDENTIAL_KEY`, `RELAY_CREDENTIAL_KEY_FILE` | Fernet key or the path for a generated key. Preserve this key with the database backup. The default local path is `.relay-key`. |
| `RELAY_DATABASE_URL` | SQLite SQLAlchemy URL. Defaults to `sqlite:///relay.db`. |
| `RELAY_HTTP_WRITE_HOSTS` | Comma-separated exact hostnames allowed for approved public HTTPS writes. Redirects are disabled. |
| `RELAY_MCP_SERVERS` | Administrator-configured trusted stdio servers. |

### Access and persistence

The default launch commands bind to localhost. For shared access, configure `RELAY_ACCESS_TOKEN` and use a TLS reverse proxy with `RELAY_PUBLIC_ORIGIN` set to its external origin. Relay has one shared workspace. Anyone authorized to use the workspace can inspect saved graphs and run results.

Settings entered in the dashboard are encrypted in SQLite. Back up the database together with the configured Fernet key or generated key file. The database also stores workflow definitions, run results, events, and schedules. Keep credentials in the supported settings and environment variables. The workflow editor's configuration JSON becomes part of the saved workflow.

## API

Swagger UI is at `/docs`; the contract is available at `/openapi.json`. When a workspace access token is configured, API clients can send it as an `Authorization: Bearer …` header. The dashboard uses an HTTP-only session cookie.

| Method and route | Operation |
| --- | --- |
| `GET /api/health` | Check database readiness |
| `GET /api/templates` | List demo templates |
| `GET /api/workflows`, `POST /api/workflows` | List and save workflow definitions |
| `GET /api/workflows/{id}`, `PUT /api/workflows/{id}` | Read or update a saved workflow |
| `POST /api/workflows/validate` | Validate a definition |
| `POST /api/workflows/generate` | Generate a graph with `{"prompt":"...","demo":true}` |
| `POST /api/workflows/{id}/runs` | Start with `{"data":null}` or a JSON input |
| `GET /api/workflows/{id}/webhook` | Retrieve the hook path |
| `POST /api/hooks/{id}` | Start a webhook-triggered workflow using its dedicated Bearer token |
| `GET /api/runs`, `GET /api/runs/{id}`, `GET /api/runs/{id}/events` | List runs, retrieve a run, or replay events with an optional `after` cursor |
| `WS /api/runs/{id}/stream` | Replay and follow persisted execution events |
| `POST /api/runs/{id}/cancel` | Cancel an active run |
| `POST /api/runs/{id}/approvals/{node}` | Send a decision with `{"approved":true}` |
| `POST /api/workflows/{id}/schedules` | Add `{"kind":"interval","seconds":3600}` or a `once` schedule with an ISO timestamp in `at` |
| `GET /api/workflows/{id}/schedules`, `DELETE /api/schedules/{id}` | List workflow schedules or disable a schedule |
| `GET /api/tools`, `GET /api/mcp`, `GET /api/mcp/{name}/tools` | Inspect tools, servers, and discovered tool schemas |
| `PUT /api/mcp/{name}` | Enable or disable a configured server with `{"enabled":true}` |
| `GET /api/settings`, `PUT /api/settings/{key}` | Read configuration status or update a supported setting |

### Run a demo from the API

With the local API running in its default configuration, PowerShell can load a template, save it, and start a run.

```powershell
$base = 'http://127.0.0.1:8000/api'
$template = (Invoke-RestMethod "$base/templates")[0]
$workflow = Invoke-RestMethod "$base/workflows" -Method Post -ContentType 'application/json' -Body ($template | ConvertTo-Json -Depth 20)
$run = Invoke-RestMethod "$base/workflows/$($workflow.id)/runs" -Method Post -ContentType 'application/json' -Body '{"data":null}'
Invoke-RestMethod "$base/runs/$($run.id)"
```

The start call returns a run ID immediately. Read the run again if it is queued or running, or follow the event stream. For interactive requests on any operating system, open [Swagger UI](http://127.0.0.1:8000/docs).

### Webhooks

Set the workflow trigger to **Webhook trigger** and save. Use **Show webhook details** in the editor to get the endpoint path. On the Relay host, run `uv run python -m relay.webhook_token WORKFLOW_ID` to retrieve the workflow's dedicated token. For Compose, use `docker compose exec relay /app/.venv/bin/python -m relay.webhook_token WORKFLOW_ID`. Send the token as `Authorization: Bearer TOKEN` with a JSON body such as `{"data":{"message":"Hello Relay"}}`. HTTP 202 indicates that Relay accepted the run.

## MCP

The bundled `demo` server runs over stdio. In **Tools & MCP**, choose **Discover tools**. To use it in the editor, configure a tool node with `{"tool":"mcp:demo:word_count","args":{"text":"Hello Relay"}}`.

To add a trusted server, configure `RELAY_MCP_SERVERS` as a JSON object, for example `{"local":{"command":"python","args":["-m","your_mcp_server"]}}`, and restart Relay. The dashboard can enable or disable configured servers and discover their schemas. Live calls use names such as `mcp:local:lookup` and require an approval node. MCP commands run with the Relay process's OS permissions. Install only servers you trust.

## Development and testing

Start the backend on port 8000 as shown above. In a second terminal, start Vite.

```sh
npm --prefix frontend run dev
```

Open the URL Vite prints. Vite proxies API and WebSocket requests to port 8000. To verify the backend and the production frontend build, run:

```sh
uv run pytest -q
npm --prefix frontend run build
```

The tests cover graph validation, parallel execution, branching, retries, approval and cancellation, scheduling after restart, webhooks, credential storage, and local MCP discovery and invocation. Groq, Gmail, and GitHub tests use mocks and run without provider credentials.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| The API works but the dashboard is missing | Build the frontend, then restart the API from the repository root so it can serve `frontend/dist` |
| Port 8000 is already in use | Stop the other service or choose a different Uvicorn port. For frontend development, update the proxy target in `frontend/vite.config.ts` to match |
| Live generation fails | Confirm the key and model in **Settings** and check that the model supports JSON mode |
| Gmail rejects a request | Check that Gmail API is enabled and that the OAuth client and refresh token were issued together with the Gmail read-only scope |
| A configured MCP server shows no tools | Check the executable, arguments, and installed dependencies on the Relay host, then restart Relay and discover tools again |
| A tool waits for approval or fails to send | Check the direct approval edge, the tool's `approval` node ID, and the destination allowlist for HTTP writes |

## Known limitations

- Relay uses one application process per SQLite database. Running executions and approval waits terminate on restart. Enabled schedules resume and coalesce missed intervals into a single due run.
- A claim prevents automatic resends of a sensitive action within the same run. A later manual run is a new action. Cancelling or timing out a dispatched request cannot retract it.
- Access is shared by workspace, with no per-user identities, roles, or tenant boundaries. Run output can contain workflow input or retrieved content. Use trusted operators and restrict access to the SQLite file and its backups.
- Gmail returns subjects and snippets. GitHub requests one page of up to 25 issues. Scheduling supports intervals and one-time dates. Configured MCP transport is stdio.
- Demo mode uses fixtures for GitHub, Gmail, and HTTP. The clock and bundled MCP tools execute locally.

## Project layout

```text
relay/        API, DAG runner, planner, integrations, persistence, scheduling
frontend/     React dashboard and workflow editor
tests/        Validation, execution, API, and mocked integration tests
.env.example  Optional configuration and provider credentials
pyproject.toml and uv.lock  Python dependencies and test configuration
Dockerfile   Production build
compose.yaml Local Docker Compose service
```

## License

Relay is released under the [MIT License](LICENSE).
