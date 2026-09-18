"""Machine-checked conformance between the read API's OpenAPI schema and the SillySportsDash
research-section TypeScript DTO declarations.

Why this exists
---------------
`api/openapi.json` is generated from the live FastAPI app and `docs/API_CONTRACT.md` is the
human-readable contract, but the EV dashboard declares its own TypeScript DTOs in another
repository. Nothing today stops either side from drifting: the backend can rename a field and
the frontend will silently render `undefined` (`docs/PERSISTENCE_AND_API_SPEC.md` section 6
says to diff the types field by field rather than rename backend fields).

This tool is that diff, and it fails closed in both directions:

* a frontend field the backend cannot serve is DRIFT unless a reviewer has recorded it in
  `KNOWN_DIVERGENCES` with an explicit classification (ACCEPT / CLIENT-DERIVED / REPLACE /
  DEFER);
* a recorded divergence that no longer exists is a STALE_EXCEPTION, so the reviewed list
  cannot rot into a rubber stamp.

It reads local files only: no network, no database, no import of the frontend's code.

Usage::

    .venv/bin/python research/contract_conformance.py                 # check, text report
    .venv/bin/python research/contract_conformance.py --json          # machine-readable
    .venv/bin/python research/contract_conformance.py --frontend-types <path>

Exit codes: 0 conformant (every divergence explained), 1 drift found, 2 unverifiable
(a required input is missing or cannot be parsed) - never "silently fine".
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, replace
from dataclasses import field as dataclass_field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OPENAPI = ROOT / "api" / "openapi.json"
DEFAULT_FRONTEND_TYPES = Path(
    os.environ.get(
        "SILLY_SPORTS_DASH_TYPES",
        "/home/james-brady/projects/silly-sports-dash/Sports-app-dash/lib/research/types.ts",
    )
)

EXIT_OK = 0
EXIT_DRIFT = 1
EXIT_UNVERIFIED = 2

CLASSIFICATIONS = ("ACCEPT", "CLIENT-DERIVED", "REPLACE", "DEFER")

# Frontend interface -> backend OpenAPI schema that must satisfy it.
INTERFACE_TO_SCHEMA: dict[str, str] = {
    "EventDto": "EventSummary",
    "MarketDto": "MarketSummary",
    "ObservationDto": "ObservationDTO",
    "ObservationListItemDto": "ObservationListItem",
    "OpportunityDto": "OpportunityDTO",
    "DemoTradeDto": "TradeDTO",
    "PerformanceSummaryDto": "PerformanceSummaryDTO",
    "PerformancePointDto": "PerformancePointDTO",
    "HealthDto": "HealthDTO",
    # Operational monitoring surface (additive to v1): runner health, budget and paper record.
    "MonitoringDto": "MonitoringDTO",
    "RunnerHealthDto": "RunnerHealth",
    "ProspectiveSummaryDto": "ProspectiveSummary",
    "ProspectiveDecisionDto": "ProspectiveDecision",
    "BudgetStatusDto": "BudgetStatus",
}

# The generic list envelope is satisfied by every page schema (same four fields).
LIST_ENVELOPE_INTERFACE = "ListEnvelope"
LIST_ENVELOPE_SCHEMAS = ("OpportunityPage", "ObservationPage", "TradePage")

# Declarations in the frontend types module that are deliberately not API DTOs.
NON_CONTRACT_INTERFACES = {
    "ObservationView": "frontend view model, rendered by components",
    "OpportunityView": "frontend view model, rendered by components",
    "TradeView": "frontend view model, rendered by components",
    "PerformancePointView": "frontend view model, rendered by components",
    "PerformanceView": "frontend view model, rendered by components",
    "HealthView": "frontend view model, rendered by components",
    "OpportunityFilters": "frontend-only filter state",
    "MonitoringView": "frontend view model, rendered by components",
    "BudgetRowView": "frontend view model, rendered by components",
    "ObservationListItemView": "frontend view model, rendered by components",
    "ProspectiveDecisionView": "frontend view model, rendered by components",
}

# Local type aliases (string unions etc.) that may appear as field types.
LOCAL_TYPE_ALIASES = {
    "DataEnvironment",
    "OpportunityStatus",
    "MarketType",
    "DemoTradeStatus",
    "ResearchDataSource",
    "OpportunitySortKey",
}


@dataclass(frozen=True)
class Divergence:
    """A reviewed, classified difference between the frontend DTOs and the v1 contract."""

    interface: str
    field: str
    classification: str
    resolution: str
    evidence: str
    backend_field: str | None = None


# Reviewed on 2026-09-18 against the mounted SillySportsDash research section. Every entry is
# a frontend declaration the frozen v1 contract does not (or does not literally) provide.
# The frontend is read-only for this project: each entry states what the frontend must do.
KNOWN_DIVERGENCES: tuple[Divergence, ...] = (
    # Resolved 2026-09-18: the frontend adopted the frozen backend names for
    # current_status -> status and every performance/returns field, so the former REPLACE
    # entries were dropped rather than left to rot as stale exceptions.
    Divergence(
        interface="OpportunityDto",
        field="event_id",
        classification="CLIENT-DERIVED",
        backend_field=None,
        resolution="read `event.event_id`; the row carries the nested summary (R-1 accepted)",
        evidence="api/openapi.json OpportunityDTO.event; docs/API_CONTRACT.md R-1",
    ),
    Divergence(
        interface="OpportunityDto",
        field="market_id",
        classification="CLIENT-DERIVED",
        backend_field=None,
        resolution="read `market.market_id`; the row carries the nested summary (R-1 accepted)",
        evidence="api/openapi.json OpportunityDTO.market; docs/API_CONTRACT.md R-1",
    ),
    Divergence(
        interface="OpportunityDto",
        field="observations",
        classification="DEFER",
        backend_field=None,
        resolution=(
            "history stays on GET /opportunities/{id}/observations; the detail DTO carries "
            "latest_observation plus observation_count, and a future expand= parameter can "
            "embed the page if the detail view needs one round trip"
        ),
        evidence="docs/PERSISTENCE_AND_API_SPEC.md:6 endpoints; api/openapi.json ObservationPage",
    ),
)


@dataclass(frozen=True)
class TypeSpec:
    """A parsed TypeScript or JSON-Schema type, reduced to comparable kinds."""

    kinds: frozenset[str]
    refs: tuple[str, ...] = ()
    item: TypeSpec | None = None
    value: TypeSpec | None = None
    fields: tuple[tuple[str, TypeSpec], ...] = ()
    # String-literal members, when the type is an enum or a union of literals.
    values: frozenset[str] = dataclass_field(default_factory=frozenset)


@dataclass
class FrontendField:
    name: str
    optional: bool
    type_line: str
    spec: TypeSpec


@dataclass
class FrontendInterface:
    name: str
    extends: list[str] = dataclass_field(default_factory=list)
    fields: dict[str, FrontendField] = dataclass_field(default_factory=dict)


@dataclass
class BackendField:
    name: str
    required: bool
    spec: TypeSpec


@dataclass
class BackendSchema:
    name: str
    fields: dict[str, BackendField] = dataclass_field(default_factory=dict)


@dataclass
class FieldResult:
    interface: str
    field: str
    status: str  # MATCH | KNOWN | DRIFT | RISK
    detail: str
    classification: str | None = None
    backend_field: str | None = None


@dataclass
class ConformanceReport:
    openapi_path: str
    frontend_types_path: str
    results: list[FieldResult]
    stale_exceptions: list[FieldResult]
    unmapped: list[str]
    backend_only: dict[str, list[str]]

    @property
    def drift(self) -> list[FieldResult]:
        return [result for result in self.results if result.status == "DRIFT"]

    @property
    def risks(self) -> list[FieldResult]:
        return [result for result in self.results if result.status == "RISK"]

    @property
    def known(self) -> list[FieldResult]:
        return [result for result in self.results if result.status == "KNOWN"]

    @property
    def matched(self) -> list[FieldResult]:
        return [result for result in self.results if result.status == "MATCH"]

    @property
    def conformant(self) -> bool:
        return not self.drift and not self.stale_exceptions and not self.unmapped


# --------------------------------------------------------------------------------------
# TypeScript parsing (deliberately dependency-free: a small subset of TS, no eval)
# --------------------------------------------------------------------------------------


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.DOTALL)
    return re.sub(r"//[^\n]*", "", text)


def _split_top_level(text: str, separator: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    current: list[str] = []
    for character in text:
        if character in "([{<":
            depth += 1
        elif character in ")]}>":
            depth -= 1
        if character == separator and depth == 0:
            parts.append("".join(current))
            current = []
            continue
        current.append(character)
    parts.append("".join(current))
    return parts


def parse_ts_type(text: str) -> TypeSpec:
    """Reduce a TypeScript type expression to comparable kinds."""

    raw = text.strip().rstrip(";").strip()
    if not raw:
        return TypeSpec(frozenset({"unknown"}))

    members = [member.strip() for member in _split_top_level(raw, "|") if member.strip()]
    if len(members) > 1:
        kinds: set[str] = set()
        refs: list[str] = []
        values: set[str] = set()
        for member in members:
            spec = parse_ts_type(member)
            kinds |= set(spec.kinds)
            refs.extend(spec.refs)
            values |= set(spec.values)
        return TypeSpec(frozenset(kinds), tuple(sorted(set(refs))), values=frozenset(values))

    if raw.startswith("{") and raw.endswith("}"):
        fields: list[tuple[str, TypeSpec]] = []
        for member in _split_top_level(raw[1:-1], ";"):
            member = member.strip()
            if not member:
                continue
            name, _, value = member.partition(":")
            fields.append((name.strip().rstrip("?"), parse_ts_type(value)))
        return TypeSpec(frozenset({"object"}), fields=tuple(fields))

    if raw.endswith("[]"):
        return TypeSpec(frozenset({"array"}), item=parse_ts_type(raw[:-2]))

    generic = re.match(r"^Array<(.+)>$", raw)
    if generic:
        return TypeSpec(frozenset({"array"}), item=parse_ts_type(generic.group(1)))

    record = re.match(r"^Record<\s*string\s*,\s*(.+)>$", raw)
    if record:
        return TypeSpec(frozenset({"object"}), value=parse_ts_type(record.group(1)))

    lowered = raw.lower()
    if lowered in {"string", "number", "boolean", "null"}:
        return TypeSpec(frozenset({lowered}))
    if lowered in {"any", "unknown"}:
        return TypeSpec(frozenset({"unknown"}))
    if raw.startswith(('"', "'")):
        return TypeSpec(frozenset({"string"}), values=frozenset({raw.strip("\"'")}))
    if re.fullmatch(r"[A-Za-z_$][\w$]*(<.*>)?", raw):
        return TypeSpec(frozenset({"ref"}), refs=(raw,))
    return TypeSpec(frozenset({"unknown"}))


def parse_ts_aliases(text: str) -> dict[str, TypeSpec]:
    """`export type X = "a" | "b";` and friends, so field refs resolve to their union."""
    cleaned = _strip_comments(text)
    aliases: dict[str, TypeSpec] = {}
    for match in re.finditer(r"export\s+type\s+(\w+)\s*=\s*([^;]+);", cleaned):
        aliases[match.group(1)] = parse_ts_type(match.group(2))
    return aliases


def resolve_ts_aliases(
    interfaces: dict[str, FrontendInterface], aliases: dict[str, TypeSpec]
) -> dict[str, FrontendInterface]:
    """Merge interface inheritance and replace local aliases with their type specs."""

    def inherited_fields(name: str, seen: set[str]) -> dict[str, FrontendField]:
        interface = interfaces[name]
        if name in seen:
            return {}
        merged: dict[str, FrontendField] = {}
        for parent in interface.extends:
            if parent in interfaces:
                merged.update(inherited_fields(parent, seen | {name}))
        merged.update(interface.fields)
        return merged

    resolved: dict[str, FrontendInterface] = {}
    for name, interface in interfaces.items():
        fields: dict[str, FrontendField] = {}
        for field_name, field in inherited_fields(name, set()).items():
            spec = field.spec
            if spec is not None and spec.kinds == {"ref"} and spec.refs and spec.refs[0] in aliases:
                spec = aliases[spec.refs[0]]
            fields[field_name] = replace(field, spec=spec)
        resolved[name] = FrontendInterface(
            name=interface.name, extends=list(interface.extends), fields=fields
        )
    return resolved


def parse_typescript_interfaces(text: str) -> dict[str, FrontendInterface]:
    """Parse `export interface X { ... }` declarations from the DTO module."""

    cleaned = _strip_comments(text)
    interfaces: dict[str, FrontendInterface] = {}
    for match in re.finditer(r"export\s+interface\s+(\w+)(?:\s+extends\s+([^{]+))?", cleaned):
        name = match.group(1)
        parents = [token.strip() for token in (match.group(2) or "").split(",") if token.strip()]
        start = cleaned.find("{", match.end())
        if start == -1:
            continue
        depth = 0
        end = -1
        for index in range(start, len(cleaned)):
            character = cleaned[index]
            if character == "{":
                depth += 1
            elif character == "}":
                depth -= 1
                if depth == 0:
                    end = index
                    break
        if end == -1:
            continue
        body = cleaned[start + 1 : end]
        interface = FrontendInterface(name=name, extends=parents)
        for member in _split_top_level(body, ";"):
            member = member.strip()
            if not member:
                continue
            field_name, separator, field_type = member.partition(":")
            if not separator:
                continue
            field_name = field_name.strip()
            optional = field_name.endswith("?")
            field_name = field_name.rstrip("?").strip()
            interface.fields[field_name] = FrontendField(
                name=field_name,
                optional=optional,
                type_line=field_type.strip(),
                spec=parse_ts_type(field_type),
            )
        interfaces[name] = interface
    return interfaces


# --------------------------------------------------------------------------------------
# OpenAPI parsing
# --------------------------------------------------------------------------------------


def _openapi_type(node: dict, schemas: dict[str, dict]) -> TypeSpec:
    if not isinstance(node, dict):
        return TypeSpec(frozenset({"unknown"}))
    if "$ref" in node:
        return TypeSpec(frozenset({"ref"}), refs=(node["$ref"].rsplit("/", 1)[-1],))
    for combinator in ("anyOf", "oneOf", "allOf"):
        if combinator in node:
            kinds: set[str] = set()
            refs: list[str] = []
            item: TypeSpec | None = None
            value: TypeSpec | None = None
            for member in node[combinator]:
                spec = _openapi_type(member, schemas)
                kinds |= set(spec.kinds)
                refs.extend(spec.refs)
                item = item or spec.item
                value = value or spec.value
            return TypeSpec(frozenset(kinds), tuple(sorted(set(refs))), item=item, value=value)
    node_type = node.get("type")
    if node_type == "integer":
        node_type = "number"
    if node_type == "array":
        return TypeSpec(frozenset({"array"}), item=_openapi_type(node.get("items", {}), schemas))
    if node_type == "object" or "properties" in node:
        additional = node.get("additionalProperties")
        value = _openapi_type(additional, schemas) if isinstance(additional, dict) else None
        return TypeSpec(frozenset({"object"}), value=value)
    if node_type in {"string", "number", "boolean", "null"}:
        members = node.get("enum")
        return TypeSpec(
            frozenset({node_type}),
            values=frozenset(str(member) for member in members) if members else frozenset(),
        )
    return TypeSpec(frozenset({"unknown"}))


def load_openapi_schemas(payload: dict) -> dict[str, BackendSchema]:
    schemas = payload.get("components", {}).get("schemas", {})
    loaded: dict[str, BackendSchema] = {}
    for name, body in schemas.items():
        if not isinstance(body, dict) or "properties" not in body:
            continue
        required = set(body.get("required") or [])
        schema = BackendSchema(name=name)
        for field_name, field_body in body["properties"].items():
            schema.fields[field_name] = BackendField(
                name=field_name,
                required=field_name in required,
                spec=_openapi_type(field_body, schemas),
            )
        loaded[name] = schema
    return loaded


# --------------------------------------------------------------------------------------
# Comparison
# --------------------------------------------------------------------------------------


def _kinds_cover(frontend: TypeSpec, backend: TypeSpec) -> tuple[bool, str]:
    unknown = frontend.kinds & {"unknown", "any"}
    if unknown:
        return True, "frontend type is unconstrained"
    missing = set(backend.kinds) - set(frontend.kinds)
    if missing:
        return (
            False,
            f"backend can return {sorted(missing)}, frontend declares {sorted(frontend.kinds)}",
        )
    return True, "kinds match"


def _compare(
    interface_name: str,
    frontend: FrontendField,
    backend: BackendField,
    schemas: dict[str, BackendSchema],
) -> tuple[bool, bool, str]:
    """Return (kind_ok, nullable_risk, detail)."""

    backend_spec = backend.spec
    frontend_spec = frontend.spec
    nullable_risk = False

    # Enum members: the frontend type must accept every literal the backend can serve.
    if backend_spec.values and frontend_spec.values:
        missing = backend_spec.values - frontend_spec.values
        if missing:
            return (
                False,
                False,
                "frontend enum is missing backend members: " + ", ".join(sorted(missing)),
            )

    if "ref" in backend_spec.kinds and "ref" in frontend_spec.kinds:
        backend_ref = backend_spec.refs[0]
        frontend_ref = frontend_spec.refs[0]
        expected = INTERFACE_TO_SCHEMA.get(frontend_ref) or frontend_ref
        if expected != backend_ref:
            return (
                False,
                False,
                f"frontend {frontend_ref} maps to {expected}, backend serves {backend_ref}",
            )
        return True, False, "nested schema matches"

    if "ref" in backend_spec.kinds and "ref" not in frontend_spec.kinds:
        nested = schemas.get(backend_spec.refs[0])
        if nested is None:
            return False, False, f"backend ref {backend_spec.refs[0]} is unknown"
        return (
            False,
            False,
            (
                f"backend returns object {backend_spec.refs[0]}, "
                f"frontend declares {sorted(frontend_spec.kinds)}"
            ),
        )

    if "null" in backend_spec.kinds and "null" not in frontend_spec.kinds:
        nullable_risk = not frontend.optional

    kind_ok, detail = _kinds_cover(
        TypeSpec(frontend_spec.kinds - {"null"}), TypeSpec(backend_spec.kinds - {"null"})
    )
    if (
        kind_ok
        and "object" in backend_spec.kinds
        and backend_spec.value is not None
        and frontend_spec.value is not None
    ):
        value_ok, value_detail = _kinds_cover(frontend_spec.value, backend_spec.value)
        kind_ok = kind_ok and value_ok
        detail = value_detail
    if (
        kind_ok
        and "array" in backend_spec.kinds
        and backend_spec.item is not None
        and frontend_spec.item is not None
    ):
        item_ok, item_detail = _kinds_cover(frontend_spec.item, backend_spec.item)
        kind_ok = kind_ok and item_ok
        detail = item_detail
    return kind_ok, nullable_risk, detail


def check_conformance(
    openapi_payload: dict,
    frontend_source: str,
    *,
    openapi_path: str = str(DEFAULT_OPENAPI),
    frontend_types_path: str = str(DEFAULT_FRONTEND_TYPES),
) -> ConformanceReport:
    schemas = load_openapi_schemas(openapi_payload)
    interfaces = resolve_ts_aliases(
        parse_typescript_interfaces(frontend_source), parse_ts_aliases(frontend_source)
    )

    results: list[FieldResult] = []
    unmapped: list[str] = []
    used_exceptions: set[tuple[str, str]] = set()

    for interface_name, interface in sorted(interfaces.items()):
        if interface_name in NON_CONTRACT_INTERFACES or interface_name in LOCAL_TYPE_ALIASES:
            continue
        if interface_name == LIST_ENVELOPE_INTERFACE:
            schema_names = list(LIST_ENVELOPE_SCHEMAS)
        else:
            schema_name = INTERFACE_TO_SCHEMA.get(interface_name)
            if schema_name is None:
                unmapped.append(
                    f"{interface_name}: no OpenAPI schema mapping and not listed as a "
                    "view model; add a mapping or record why it is not a DTO"
                )
                continue
            schema_names = [schema_name]

        for schema_name in schema_names:
            schema = schemas.get(schema_name)
            if schema is None:
                unmapped.append(f"{interface_name}: OpenAPI has no schema {schema_name}")
                continue
            for field_name, frontend_field in sorted(interface.fields.items()):
                backend_field = schema.fields.get(field_name)
                if backend_field is None:
                    exception = _exception_for(interface_name, field_name)
                    if exception is None:
                        results.append(
                            FieldResult(
                                interface=interface_name,
                                field=field_name,
                                status="DRIFT",
                                detail=(
                                    f"{schema_name} has no field {field_name!r}; the frontend "
                                    "would read undefined"
                                ),
                            )
                        )
                        continue
                    used_exceptions.add((interface_name, field_name))
                    results.append(
                        FieldResult(
                            interface=interface_name,
                            field=field_name,
                            status="KNOWN",
                            detail=exception.resolution,
                            classification=exception.classification,
                            backend_field=exception.backend_field,
                        )
                    )
                    continue
                kind_ok, nullable_risk, detail = _compare(
                    interface_name, frontend_field, backend_field, schemas
                )
                if not kind_ok:
                    results.append(
                        FieldResult(
                            interface=interface_name,
                            field=field_name,
                            status="DRIFT",
                            detail=f"type mismatch: {detail}",
                        )
                    )
                elif nullable_risk:
                    results.append(
                        FieldResult(
                            interface=interface_name,
                            field=field_name,
                            status="RISK",
                            detail=(
                                f"{schema_name}.{field_name} can be null/absent but the "
                                "frontend declares it required and non-null"
                            ),
                        )
                    )
                else:
                    results.append(
                        FieldResult(
                            interface=interface_name,
                            field=field_name,
                            status="MATCH",
                            detail=detail,
                        )
                    )

    stale = [
        FieldResult(
            interface=exception.interface,
            field=exception.field,
            status="STALE_EXCEPTION",
            detail=(
                "recorded divergence no longer exists; the contract now satisfies it - "
                "drop the exception and update the frontend"
            ),
            classification=exception.classification,
            backend_field=exception.backend_field,
        )
        for exception in KNOWN_DIVERGENCES
        if (exception.interface, exception.field) not in used_exceptions
    ]

    backend_only: dict[str, list[str]] = {}
    for interface_name, schema_name in INTERFACE_TO_SCHEMA.items():
        interface = interfaces.get(interface_name)
        schema = schemas.get(schema_name)
        if interface is None or schema is None:
            continue
        extra = sorted(set(schema.fields) - set(interface.fields) - {"identity_key"})
        if extra:
            backend_only[f"{interface_name} <- {schema_name}"] = extra

    return ConformanceReport(
        openapi_path=openapi_path,
        frontend_types_path=frontend_types_path,
        results=results,
        stale_exceptions=stale,
        unmapped=unmapped,
        backend_only=backend_only,
    )


def _exception_for(interface: str, field: str) -> Divergence | None:
    for exception in KNOWN_DIVERGENCES:
        if exception.interface == interface and exception.field == field:
            return exception
    return None


def render_text(report: ConformanceReport) -> str:
    lines = [
        "contract conformance: api/openapi.json vs frontend DTO declarations",
        f"  openapi:  {report.openapi_path}",
        f"  frontend: {report.frontend_types_path}",
        "",
        f"matched fields:      {len(report.matched)}",
        f"known divergences:   {len(report.known)} (reviewed, classified)",
        f"drift:               {len(report.drift)}",
        f"nullability risks:   {len(report.risks)}",
        f"stale exceptions:    {len(report.stale_exceptions)}",
        f"unmapped interfaces: {len(report.unmapped)}",
        "",
    ]
    for title, entries in (
        ("DRIFT", report.drift),
        ("STALE EXCEPTIONS", report.stale_exceptions),
    ):
        if entries:
            lines.append(f"{title}:")
            for entry in entries:
                lines.append(f"  - {entry.interface}.{entry.field}: {entry.detail}")
            lines.append("")
    if report.unmapped:
        lines.append("UNMAPPED DECLARATIONS:")
        lines.extend(f"  - {entry}" for entry in report.unmapped)
        lines.append("")
    if report.risks:
        lines.append("RISKS (not drift; the frontend must tolerate them):")
        lines.extend(
            f"  - {entry.interface}.{entry.field}: {entry.detail}" for entry in report.risks
        )
        lines.append("")
    if report.known:
        lines.append("REVIEWED DIVERGENCES:")
        for entry in report.known:
            backend = f" -> {entry.backend_field}" if entry.backend_field else ""
            lines.append(
                f"  - {entry.interface}.{entry.field}{backend} [{entry.classification}]: "
                f"{entry.detail}"
            )
        lines.append("")
    if report.backend_only:
        lines.append("BACKEND-ONLY FIELDS (informational; clients may ignore them):")
        for key, fields in sorted(report.backend_only.items()):
            lines.append(f"  - {key}: {', '.join(fields)}")
        lines.append("")
    lines.append("STATUS: CONFORMANT" if report.conformant else "STATUS: DRIFT")
    return "\n".join(lines) + "\n"


def report_payload(report: ConformanceReport) -> dict:
    def entry(result: FieldResult) -> dict:
        return {
            "interface": result.interface,
            "field": result.field,
            "status": result.status,
            "detail": result.detail,
            "classification": result.classification,
            "backend_field": result.backend_field,
        }

    return {
        "openapi": report.openapi_path,
        "frontend_types": report.frontend_types_path,
        "conformant": report.conformant,
        "matched": [entry(result) for result in report.matched],
        "known": [entry(result) for result in report.known],
        "drift": [entry(result) for result in report.drift],
        "risks": [entry(result) for result in report.risks],
        "stale_exceptions": [entry(result) for result in report.stale_exceptions],
        "unmapped": report.unmapped,
        "backend_only": report.backend_only,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--openapi", type=Path, default=DEFAULT_OPENAPI)
    parser.add_argument("--frontend-types", type=Path, default=DEFAULT_FRONTEND_TYPES)
    parser.add_argument("--json", action="store_true", help="emit the report as JSON")
    args = parser.parse_args(argv)

    if not args.openapi.exists():
        print(f"UNVERIFIED: {args.openapi} does not exist", file=sys.stderr)
        return EXIT_UNVERIFIED
    if not args.frontend_types.exists():
        print(
            "UNVERIFIED: frontend DTO declarations not found at "
            f"{args.frontend_types}; nothing can be proven, so this fails closed "
            "(set SILLY_SPORTS_DASH_TYPES or pass --frontend-types)",
            file=sys.stderr,
        )
        return EXIT_UNVERIFIED

    try:
        payload = json.loads(args.openapi.read_text())
    except json.JSONDecodeError as error:
        print(f"UNVERIFIED: {args.openapi} is not valid JSON: {error}", file=sys.stderr)
        return EXIT_UNVERIFIED

    report = check_conformance(
        payload,
        args.frontend_types.read_text(),
        openapi_path=str(args.openapi),
        frontend_types_path=str(args.frontend_types),
    )
    if args.json:
        print(json.dumps(report_payload(report), indent=2, sort_keys=True))
    else:
        print(render_text(report), end="")
    return EXIT_OK if report.conformant else EXIT_DRIFT


if __name__ == "__main__":  # pragma: no cover - process entry point
    raise SystemExit(main())
