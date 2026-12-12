"""Public response contracts and validation at the game/archive boundary."""

from collections import Counter
from datetime import datetime
from typing import Annotated, Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, RootModel, field_validator, model_validator

MIN_GODOT_INT = -(1 << 63)
MAX_GODOT_INT = (1 << 63) - 1
MAX_SAFE_INT = (1 << 53) - 1


class DomainError(ValueError):
    def __init__(self, code: str, message: str, stage: str = "analysis", retryable: bool = False):
        super().__init__(message)
        self.code, self.stage, self.retryable = code, stage, retryable


class Model(BaseModel):
    # Extensions from a newer compatible mod can be retained verbatim.
    model_config = ConfigDict(strict=True, extra="allow", allow_inf_nan=False)


class Endpoint(Model):
    node_id: str
    port_id: str


class Connection(Model):
    source: Endpoint = Field(alias="from")
    to: Endpoint


class Metric(Model):
    state: Literal["observed", "unavailable", "unsupported", "non_finite", "exact_integer"]
    unit: str | None
    kind: str | None = None
    exact: Annotated[str, Field(pattern=r"^-?[0-9]{1,20}$")] | None = None

    @model_validator(mode="after")
    def exact_value(self):
        if (self.state == "exact_integer") != (self.exact is not None):
            raise ValueError("An exact integer needs its decimal representation.")
        if self.exact is not None:
            integer = int(self.exact)
            if not MIN_GODOT_INT <= integer <= MAX_GODOT_INT or str(integer) != self.exact:
                raise ValueError("Expected a canonical signed 64-bit integer.")
        if self.model_extra and "value" in self.model_extra:
            raise ValueError("A metric value belongs on the port, outside its metadata.")
        return self


class Upgrade(Model):
    action: str
    basis: str
    level: int
    next_level: int
    max_level: int
    cost: float | int
    currency: str
    affordable: bool
    unit: str
    current_base_speed: float | int
    next_base_speed: float | int


class Port(Model):
    id: str
    name: str
    direction: str
    resource: str | None
    source: Endpoint | None
    targets: list[Endpoint]
    count: float | int | None
    production: float | int | None
    required: float | int | None
    metrics: dict[str, Metric] = {}
    role: str | None = None
    active_targets: list[Endpoint] = []


class Resource(Model):
    id: str
    name: str | None = None
    description: str | None = None


class Node(Model):
    id: str
    name: str
    type: str
    category: str | None = None  # pre-filter mods
    ports: list[Port] | None = None
    paused: bool | None = None
    settings: dict[str, bool | str | int | float | None] = {}
    upgrade: Upgrade | None = None


class Graph(Model):
    nodes: list[Node]
    connections: list[Connection]
    external_node_ids: list[str] = []


class Group(Model):
    id: str
    name: str


class Membership(Group):
    members: list[str]


class Count(Model):
    id: str
    node_count: int = Field(ge=0)


class Groups(Model):
    categories: list[Count]
    node_groups: list[Group]


class NodeRecord(Node):
    kind: Literal["node", "external_node"]


class PortRecord(Model):
    kind: Literal["port"]
    node_id: str
    id: str
    name: str
    direction: str
    resource: str | None
    source: Endpoint | None
    count: float | int | None
    production: float | int | None
    required: float | int | None


class EdgeRecord(Connection):
    kind: Literal["connection", "port_target"]


class Page(Model):
    records: list[Annotated[NodeRecord | PortRecord | EdgeRecord, Field(discriminator="kind")]]
    next_cursor: str | None


class Status(Model):
    status: Literal["offline", "loading", "ready"]
    game_version: str | None
    mod_version: str | None = None
    supports_snapshots: bool | None = None
    expected_game_version: str | None = None
    adapter_message: str | None = None


class SnapshotDoc(Graph):
    external_node_ids: list[str]
    schema_version: Literal[1]
    session_id: str = Field(min_length=1)
    desktop_id: str = Field(min_length=1)
    tick: int = Field(ge=0)
    captured_at: str
    monotonic_ms: int = Field(ge=0)
    phase: Literal["post_tick"]
    game_version: str
    scope: dict[str, Any]
    groups: list[Membership]
    sim_time: float | None = None
    time_multiplier: float | None = None
    capture_us: int | None = Field(default=None, ge=0)
    serialize_us: int | None = Field(default=None, ge=0)

    @field_validator("schema_version", mode="before")
    @classmethod
    def integer_schema(cls, value):
        if type(value) is not int:
            raise ValueError("The schema version must be an integer.")
        return value

    @model_validator(mode="after")
    def validate_identity(self):
        if datetime.fromisoformat(self.captured_at.replace("Z", "+00:00")).utcoffset() is None:
            raise ValueError("A capture timestamp must include its UTC offset.")
        scope = Scope.model_validate(self.scope)
        ids = {n.id for n in self.nodes}
        if len(ids) != len(self.nodes) or not set(self.external_node_ids) <= ids:
            raise ValueError("Invalid snapshot node identities.")
        external = set(self.external_node_ids)
        selected = ids - external
        if len(external) != len(self.external_node_ids) or len({g.id for g in self.groups}) != len(
            self.groups
        ):
            raise ValueError("Duplicate group or external identity.")
        if any(len(set(g.members)) != len(g.members) or not set(g.members) <= selected for g in self.groups):
            raise ValueError("Invalid group membership.")
        for edge in self.connections:
            if edge.source.node_id not in ids or edge.to.node_id not in ids:
                raise ValueError("Connection endpoint outside the declared graph.")
        for node in self.nodes:
            if (
                node.id in selected
                and scope.detail == "detailed"
                and node.ports is None
                and getattr(node, "adapter_state", None) != "unsupported"
            ):
                raise ValueError("A detailed selected node is missing port coverage.")
            for port in node.ports or ():
                for name in ("count", "required", "production"):
                    metadata = port.metrics.get(name)
                    value = getattr(port, name)
                    if metadata is None or (metadata.state == "observed") != (value is not None):
                        raise ValueError(f"Port has inconsistent {name} availability.")
                    if type(value) is int and abs(value) > MAX_SAFE_INT:
                        raise ValueError(f"Use an exact integer string for {name}.")
            if node.ports is not None and len({p.id for p in node.ports}) != len(node.ports):
                raise ValueError("Duplicate port ID in a node.")
        self._validate_wires()
        return self

    def _validate_wires(self) -> None:
        detailed = {n.id for n in self.nodes if n.ports is not None}
        wires = Counter(
            (e.source.node_id, e.source.port_id, e.to.node_id, e.to.port_id)
            for e in self.connections
            if e.source.node_id in detailed and e.to.node_id in detailed
        )
        incoming = set()
        outgoing: Counter[tuple[str, str, str, str]] = Counter()
        for node in self.nodes:
            for port in node.ports or ():
                src = port.source
                if src and src.node_id in detailed:
                    if port.direction not in {"input", "bidirectional"}:
                        raise ValueError("A source must feed an input.")
                    incoming.add((src.node_id, src.port_id, node.id, port.id))
                for dst in port.targets:
                    if dst.node_id in detailed:
                        if port.direction not in {"output", "bidirectional"}:
                            raise ValueError("Targets require an output.")
                        outgoing[node.id, port.id, dst.node_id, dst.port_id] += 1
        if wires != outgoing or incoming != wires.keys():
            raise ValueError("Connections disagree with the detailed ports.")


IdList = Annotated[list[Annotated[str, Field(min_length=1)]], Field(min_length=1, max_length=500)]


class Scope(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    categories: IdList | None = None
    group_ids: IdList | None = None
    node_ids: IdList | None = None
    radius: int = Field(default=0, ge=0, le=12)
    include_neighbors: bool = False
    detail: Literal["compact", "detailed"] = "detailed"

    @field_validator("radius", mode="before")
    @classmethod
    def integral_radius(cls, value):
        if type(value) is float and value.is_integer() and abs(value) <= MAX_SAFE_INT:
            return int(value)
        return value

    @model_validator(mode="after")
    def validate_scope(self):
        if self.radius and not self.node_ids:
            raise ValueError("Neighborhood radius requires node_ids.")
        for values in (self.categories, self.group_ids, self.node_ids):
            if values is not None and any(not item for item in values):
                raise ValueError("IDs must be nonempty.")
        return self

    def wire(self) -> dict:
        data = self.model_dump(exclude_none=True)
        for key in ("categories", "group_ids", "node_ids"):
            if key in data:
                data[key] = sorted(set(data[key]))
        return data


class ErrorInfo(Model):
    code: str
    stage: str
    retryable: bool
    hint: str


class Reference(Model):
    snapshot_id: str
    session_id: str
    desktop_id: str
    tick: int
    captured_at: str
    source: Literal["live_capture", "retained", "imported"]
    evaluated_at: str
    age_seconds: float
    scope: dict
    node_count: int
    connection_count: int
    schema_version: Literal[1]
    phase: Literal["post_tick"]
    game_version: str
    monotonic_ms: int
    expires_in_seconds: int
    external_count: int
    released: bool = False
    archive_id: str | None = None
    name: str | None = None


class ResultRecord(Model):
    kind: str


T = TypeVar("T")


class AnalysisPage(Model, Generic[T]):
    records: list[T]
    next_cursor: str | None
    complete: bool


class ArchiveRecord(Model):
    archive_id: str
    name: str | None
    captured_at: str | None
    saved_at: str


class ArchivePage(AnalysisPage[ArchiveRecord]):
    matched: int = Field(ge=0)
    unreadable_metadata: int = Field(ge=0)
    limits_hit: list[str]


BasicQueryMode = Literal["summary", "search", "nodes", "trace", "path", "topology", "boundary", "components"]
QueryMode = BasicQueryMode | Literal["resources"]


class GraphPage(AnalysisPage[ResultRecord]):
    mode: BasicQueryMode
    limits_hit: list[str]
    snapshot: Reference


class ResourceTotals(Model):
    kind: Literal["resource"]
    resource: str
    ports: int = Field(ge=0)
    input_ports: int = Field(ge=0)
    output_ports: int = Field(ge=0)
    incoming_connections: int = Field(ge=0)
    internal_connections: int = Field(ge=0)
    outgoing_connections: int = Field(ge=0)


class NamedEndpoint(Endpoint):
    node_name: str | None
    port_name: str | None


class ResourceWire(Model):
    kind: Literal["connection"]
    resource: str
    direction: Literal["incoming", "internal", "outgoing"]
    source: NamedEndpoint = Field(alias="from")
    to: NamedEndpoint
    resource_basis: Literal["source", "target", "both"]
    transfer_eligible: bool | None


class ResourceMapPage(AnalysisPage[Annotated[ResourceTotals | ResourceWire, Field(discriminator="kind")]]):
    mode: Literal["resources"]
    limits_hit: list[str]
    snapshot: Reference
    examined_nodes: int = Field(ge=0)
    examined_edges: int = Field(ge=0)
    unclassified_connections: int = Field(ge=0)


class QueryPage(RootModel[Annotated[GraphPage | ResourceMapPage, Field(discriminator="mode")]]):
    pass


class DifferencePage(AnalysisPage[ResultRecord]):
    before_id: str
    after_id: str
    counts: dict[str, int]


class Finding(Model):
    kind: Literal["finding"]
    rule: str
    severity: Literal["info", "warning"]
    node_id: str
    port_id: str | None
    resource: str | None
    evidence: dict
    calculation: str
    limitation: str
    verify_in_game: str


class Candidate(Upgrade):
    kind: Literal["candidate"]
    node_id: str
    goal: str
    nominal_gain: float | int
    constraint_effect: Literal["unverified"]
    limitation: str
    verify_in_game: str


class ProcessObservation(Model):
    kind: Literal["process_observation"]
    node_id: str
    observed_samples: int
    idle_samples: int
    processing_samples: int
    paused_samples: int


class StockObservation(Model):
    kind: Literal["stock_observation"]
    node_id: str
    port_id: str
    unit: str
    increased: int
    decreased: int
    unchanged: int


class DiagnosisCoverage(Model):
    selected_nodes: int = Field(ge=0)
    detailed_nodes: int = Field(ge=0)
    verified_process_inputs: int = Field(ge=0)
    eligible_process_inputs: int = Field(ge=0)
    testable_process_inputs: int = Field(ge=0)
    unsupported_process_inputs: int = Field(ge=0)
    unverified_input_ports: int = Field(ge=0)


DiagnosticRecord = Annotated[
    Finding | Candidate | ProcessObservation | StockObservation, Field(discriminator="kind")
]


class DiagnosisPage(AnalysisPage[DiagnosticRecord]):
    limits_hit: list[str]
    coverage: DiagnosisCoverage | None = None  # Snapshot diagnostics include rule applicability.


class ObservationInfo(Model):
    watch_id: str
    status: str
    samples: int
    missed: int


class Outcome(Model, Generic[T]):
    data: T | None = None
    error: ErrorInfo | None = None

    @model_validator(mode="after")
    def one_outcome(self):
        if (self.data is None) == (self.error is None):
            raise ValueError("Expected one success or error.")
        return self


class Fault(Model):
    error: ErrorInfo


class LegacyResult(RootModel[T | Fault], Generic[T]):
    # The 2025 tool schema requires an object root. Both alternatives are objects.
    model_config = ConfigDict(json_schema_extra={"type": "object"})
