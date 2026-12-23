from collections import defaultdict, deque
from enum import StrEnum
from typing import Any, Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Kind(StrEnum):
    MANUAL = "manual"
    SCHEDULE = "schedule"
    WEBHOOK = "webhook"
    AGENT = "agent"
    TOOL = "tool"
    BRANCH = "branch"
    TRANSFORM = "transform"
    APPROVAL = "approval"
    OUTPUT = "output"


TRIGGERS = {Kind.MANUAL, Kind.SCHEDULE, Kind.WEBHOOK}
Identifier = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,80}$")]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Node(Contract):
    id: Identifier
    kind: Kind
    label: str = Field(min_length=1, max_length=120)
    config: dict[str, Any] = Field(default_factory=dict)
    x: float = 0
    y: float = 0
    retries: int = Field(default=0, ge=0, le=3)
    timeout: float = Field(default=30, gt=0, le=300)


class Edge(Contract):
    source: Identifier
    target: Identifier
    when: Literal["true", "false"] | None = None


class Workflow(Contract):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=4000)
    demo: bool = False
    nodes: list[Node] = Field(min_length=2, max_length=100)
    edges: list[Edge] = Field(max_length=500)

    @model_validator(mode="after")
    def validate_graph(self):
        nodes = {node.id: node for node in self.nodes}
        if len(nodes) != len(self.nodes):
            raise ValueError("Node identifiers must be unique")
        if sum(n.kind in TRIGGERS for n in self.nodes) != 1:
            raise ValueError("A workflow needs exactly one trigger")
        if not any(n.kind == Kind.OUTPUT for n in self.nodes):
            raise ValueError("A workflow needs an output")
        incoming = dict.fromkeys(nodes, 0)
        outgoing = defaultdict(list)
        seen = set()
        for edge in self.edges:
            if edge.source not in nodes or edge.target not in nodes:
                raise ValueError("Edge references an unknown node")
            if (edge.source, edge.target, edge.when) in seen:
                raise ValueError("Duplicate edge")
            seen.add((edge.source, edge.target, edge.when))
            if (nodes[edge.source].kind == Kind.BRANCH) != (edge.when is not None):
                raise ValueError("Only branch edges must specify true or false")
            incoming[edge.target] += 1
            outgoing[edge.source].append(edge.target)
        for node in nodes.values():
            if (incoming[node.id] == 0) != (node.kind in TRIGGERS):
                raise ValueError("Only the trigger can have no incoming edges")
        queue = deque(node for node, count in incoming.items() if count == 0)
        visited = 0
        while queue:
            visited += 1
            for target in outgoing[queue.popleft()]:
                incoming[target] -= 1
                if incoming[target] == 0:
                    queue.append(target)
        if visited != len(nodes):
            raise ValueError("Workflow contains a cycle")
        return self


class RunInput(Contract):
    data: Any = None


class Approval(Contract):
    approved: bool


class Generate(Contract):
    prompt: str = Field(min_length=3, max_length=5000)
    demo: bool = True


class ScheduleInput(Contract):
    kind: Literal["interval", "once"]
    seconds: int | None = Field(default=None, ge=10, le=31536000)
    at: str | None = None


class Setting(Contract):
    value: str = Field(max_length=16000)


class ToolToggle(Contract):
    enabled: bool
