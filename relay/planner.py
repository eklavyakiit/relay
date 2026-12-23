import json
from typing import TypedDict
from langgraph.graph import END, START, StateGraph
from . import integrations
from .models import Kind, Workflow


def has_reference(value):
    if isinstance(value, dict):
        if set(value) == {"$ref"}:
            if not isinstance(value["$ref"], str):
                raise ValueError("Data references must be dotted path strings")
            return True
        return any([has_reference(item) for item in value.values()])
    if isinstance(value, list):
        return any([has_reference(item) for item in value])
    return False


async def validate(workflow):
    nodes = {node.id: node for node in workflow.nodes}
    mcp_tools = {}
    for node in workflow.nodes:
        config = node.config
        if node.kind == Kind.TOOL:
            name = config.get("tool")
            arguments = config.get("args", {})
            if not isinstance(name, str) or not isinstance(arguments, dict):
                raise ValueError("Tool nodes need a tool name and arguments object")
            if set(arguments) == {"$ref"}:
                raise ValueError("Reference individual tool arguments by name")
            if name == "http" and arguments.get("method", "GET") not in (
                "GET", "HEAD", "POST", "PUT", "PATCH", "DELETE",
            ):
                raise ValueError("HTTP methods must be literal supported methods")
            dynamic = has_reference(arguments)
            if name in integrations.TOOLS and not dynamic:
                integrations.TOOLS[name].schema.model_validate(arguments)
            if name not in integrations.TOOLS:
                parts = name.split(":")
                if len(parts) != 3 or parts[0] != "mcp" or parts[1] not in integrations.servers():
                    raise ValueError("Unsupported tool")
                server = parts[1]
                if server not in mcp_tools:
                    mcp_tools[server] = {tool["name"] for tool in await integrations.discover(server)}
                if name not in mcp_tools[server]:
                    raise ValueError("Unsupported MCP tool")
            gate = config.get("approval")
            if is_sensitive(name, arguments):
                if not isinstance(gate, str) or gate not in nodes or nodes[gate].kind != Kind.APPROVAL:
                    raise ValueError("Sensitive tools require a named approval node")
                if not any(edge.source == gate and edge.target == node.id for edge in workflow.edges):
                    raise ValueError("Connect the named approval node directly to the sensitive tool")
        if node.kind in {Kind.TRANSFORM, Kind.BRANCH, Kind.OUTPUT} and not isinstance(config.get("path", ""), str):
            raise ValueError("Node paths must be strings")
        if node.kind == Kind.AGENT and not isinstance(config.get("prompt", ""), str):
            raise ValueError("Agent prompts must be strings")
    return workflow


def is_sensitive(name, args):
    return (name.startswith("mcp:") and not name.startswith("mcp:demo:")) or (
        name == "http" and args.get("method", "GET") not in ("GET", "HEAD")
    )


class PlanState(TypedDict):
    prompt: str
    definition: dict


async def request_plan(state: PlanState):
    schema = json.dumps(Workflow.model_json_schema())
    tools = {
        name: tool.schema.model_json_schema() for name, tool in integrations.TOOLS.items()
    }
    system = (
        "Return one workflow JSON object matching the supplied schema. Use a single trigger. "
        "Use only the supplied read-only tools with valid arguments. Do not propose writes. "
        "All nodes must be reachable. Branch config has path and equals, and edges have when. "
        "Tool arguments can use an object with the single key $ref and a dotted path into input; "
        "the empty path refers to all input. With multiple parents input is keyed by node ID. "
        "Output and transform support config.path. Agent uses config.prompt. "
        "Set demo to false. Schema: " + schema + " Tool schemas: " + json.dumps(tools)
    )
    raw = await integrations.complete([{"role": "system", "content": system},
                                       {"role": "user", "content": state["prompt"]}], json_mode=True)
    workflow = Workflow.model_validate_json(raw).model_copy(update={"demo": False})
    if any(n.kind == Kind.TOOL and (
        not isinstance(n.config.get("tool"), str) or n.config["tool"] not in integrations.TOOLS
        or not isinstance(n.config.get("args", {}), dict) or is_sensitive(n.config["tool"], n.config.get("args", {}))
    ) for n in workflow.nodes):
        raise ValueError("Generated workflows may only use built-in read-only tools")
    await validate(workflow)
    return {"definition": workflow.model_dump(mode="json")}


class AgentState(TypedDict):
    prompt: str
    data: object
    answer: str


async def request_answer(state: AgentState):
    answer = await integrations.complete([
        {"role": "system", "content": state["prompt"] or "Analyze the workflow data."},
        {"role": "user", "content": json.dumps(state["data"], ensure_ascii=False)[:50000]},
    ])
    return {"answer": answer}


def graph(schema, step):
    builder = StateGraph(schema)
    builder.add_node("respond", step)
    builder.add_edge(START, "respond")
    builder.add_edge("respond", END)
    return builder.compile()


planning_graph = graph(PlanState, request_plan)
agent_graph = graph(AgentState, request_answer)


async def generate(prompt, demo):
    if demo:
        from .templates import templates
        prompt_lower = prompt.lower()
        keywords = [("intern", "email", "gmail"), ("github", "issue"), ("research", "summar"),
                    ("api", "http"), ("brief", "daily")]
        matches = [sum(word in prompt_lower for word in group) for group in keywords]
        workflow = templates()[matches.index(max(matches))] if any(matches) else {
            "name": "Custom demo workflow", "description": "Runs a local summary of the instruction.",
            "demo": True,
            "nodes": [{"id": "start", "kind": "manual", "label": "Start"},
                      {"id": "summary", "kind": "tool", "label": "Summarize instruction", "x": 250,
                       "config": {"tool": "summarize", "args": {"text": prompt}}},
                      {"id": "output", "kind": "output", "label": "Output", "x": 500}],
            "edges": [{"source": "start", "target": "summary"}, {"source": "summary", "target": "output"}],
        }
        return await validate(Workflow.model_validate(workflow))
    planned = await planning_graph.ainvoke({"prompt": prompt})
    return Workflow.model_validate(planned["definition"])
