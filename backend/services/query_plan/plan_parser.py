"""Neutral, non-executing SQL Server SHOWPLAN XML parser.

The parser owns no connection, capture, persistence, or authorization policy.
Raw XML and statement text in its return value are classified inputs and must
not be exposed by a public API without the consuming feature's privacy policy.
"""
from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from typing import Any

_KNOWN_SHOWPLAN_NAMESPACES = {
    "http://schemas.microsoft.com/sqlserver/2004/07/showplan",
}

_KNOWN_PHYSICAL_OPERATORS = {
    "Adaptive Join",
    "Assert",
    "Batch Hash Table Build",
    "Bitmap",
    "Clustered Index Delete",
    "Clustered Index Insert",
    "Clustered Index Merge",
    "Clustered Index Scan",
    "Clustered Index Seek",
    "Clustered Index Update",
    "Columnstore Index Delete",
    "Columnstore Index Insert",
    "Columnstore Index Merge",
    "Columnstore Index Scan",
    "Columnstore Index Update",
    "Compute Scalar",
    "Concatenation",
    "Constant Scan",
    "Deleted Scan",
    "Filter",
    "Hash Match",
    "Index Delete",
    "Index Insert",
    "Index Scan",
    "Index Seek",
    "Index Spool",
    "Index Update",
    "Inserted Scan",
    "Key Lookup",
    "Log Row Scan",
    "Merge Join",
    "Nested Loops",
    "Parallelism",
    "Parameter Table Scan",
    "Remote Delete",
    "Remote Insert",
    "Remote Query",
    "Remote Scan",
    "Remote Update",
    "RID Lookup",
    "Row Count Spool",
    "Segment",
    "Sequence",
    "Sequence Project",
    "Sort",
    "Split",
    "Stream Aggregate",
    "Switch",
    "Table Delete",
    "Table Insert",
    "Table Merge",
    "Table Scan",
    "Table Spool",
    "Table Update",
    "Table-valued function",
    "Top",
    "UDX",
    "Window Aggregate",
    "Window Spool",
    "XML Reader",
}

_SUPPORTED_ATTRIBUTES = {
    "ShowPlanXML": {"Version", "Build", "ClusteredMode"},
    "StmtSimple": {
        "StatementCompId",
        "StatementEstRows",
        "StatementId",
        "StatementOptmEarlyAbortReason",
        "StatementOptmLevel",
        "StatementSubTreeCost",
        "StatementText",
        "QueryHash",
        "QueryPlanHash",
        "CardinalityEstimationModelVersion",
        "RetrievedFromCache",
        "SecurityPolicyApplied",
    },
    "QueryPlan": {
        "CachedPlanSize",
        "CompileTime",
        "CompileCPU",
        "CompileMemory",
        "DegreeOfParallelism",
        "EffectiveDegreeOfParallelism",
        "MemoryGrant",
        "NonParallelPlanReason",
        "QueryPlanHash",
        "CardinalityEstimationModelVersion",
    },
    "RelOp": {
        "NodeId",
        "PhysicalOp",
        "LogicalOp",
        "EstimateRows",
        "EstimateRowsWithoutRowGoal",
        "EstimatedTotalSubtreeCost",
        "EstimateIO",
        "EstimateCPU",
        "EstimateRebinds",
        "EstimateRewinds",
        "EstimatedExecutionMode",
        "AvgRowSize",
        "Parallel",
        "TableCardinality",
    },
    "Object": {
        "Server",
        "Database",
        "Schema",
        "Table",
        "Index",
        "Alias",
        "IndexKind",
        "Storage",
        "TableReferenceId",
        "Filtered",
    },
    "MemoryGrantInfo": {
        "SerialRequiredMemory",
        "SerialDesiredMemory",
        "RequiredMemory",
        "DesiredMemory",
        "RequestedMemory",
        "GrantWaitTime",
        "GrantedMemory",
        "MaxUsedMemory",
        "MaxQueryMemory",
        "LastRequestedMemory",
        "IsMemoryGrantFeedbackAdjusted",
    },
}


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _namespace(tag: str) -> str:
    return tag[1:].split("}", 1)[0] if tag.startswith("{") else ""


def _number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def _integer(value: Any) -> int | None:
    number = _number(value)
    if number is None or not number.is_integer():
        return None
    return int(number)


def _boolean(value: Any) -> bool | None:
    if value is None or value == "":
        return None
    normalized = str(value).strip().casefold()
    if normalized in {"1", "true"}:
        return True
    if normalized in {"0", "false"}:
        return False
    return None


def _sum_runtime(nodes: list[ET.Element], attribute: str) -> float | None:
    values = [_number(node.attrib.get(attribute)) for node in nodes]
    concrete = [value for value in values if value is not None]
    return sum(concrete) if concrete else None


def _max_runtime(nodes: list[ET.Element], attribute: str) -> float | None:
    values = [_number(node.attrib.get(attribute)) for node in nodes]
    concrete = [value for value in values if value is not None]
    return max(concrete) if concrete else None


def _operator_warnings(node: ET.Element) -> list[str]:
    warnings: list[str] = []
    for child in node.iter():
        tag = _local_name(child.tag)
        if tag in {
            "SpillToTempDb",
            "HashSpillDetails",
            "SortSpillDetails",
            "ColumnsWithNoStatistics",
            "PlanAffectingConvert",
        }:
            warnings.append(tag)
    return list(dict.fromkeys(warnings))


def _object_reference(node: ET.Element | None) -> dict[str, str | None] | None:
    if node is None:
        return None
    result = {
        key.casefold(): (
            str(node.attrib[key]).strip("[]") if node.attrib.get(key) else None
        )
        for key in ("Server", "Database", "Schema", "Table", "Index", "Alias")
    }
    return result if any(result.values()) else None


def _predicate_evidence(node: ET.Element) -> tuple[bool, list[str]]:
    predicate_tags = {
        "Predicate",
        "ProbeResidual",
        "Residual",
        "SeekPredicates",
        "SeekPredicate",
        "SeekPredicateNew",
    }
    predicate_roots = [
        child
        for child in node.iter()
        if _local_name(child.tag) in predicate_tags
    ]
    columns: list[str] = []
    for root in predicate_roots:
        for child in root.iter():
            if _local_name(child.tag) != "ColumnReference":
                continue
            parts = [
                str(child.attrib[key]).strip("[]")
                for key in ("Database", "Schema", "Table", "Alias", "Column")
                if child.attrib.get(key)
            ]
            if parts:
                columns.append(".".join(parts))
    return bool(predicate_roots), list(dict.fromkeys(columns))


def _unsupported_attributes(root: ET.Element) -> list[dict[str, str]]:
    unsupported: list[dict[str, str]] = []
    for node in root.iter():
        element = _local_name(node.tag)
        supported = _SUPPORTED_ATTRIBUTES.get(element)
        if supported is None:
            continue
        for attribute in node.attrib:
            if attribute not in supported:
                unsupported.append({
                    "element": element,
                    "attribute": attribute,
                })
                if len(unsupported) == 100:
                    return unsupported
    return unsupported


def _diagnostic(code: str, message: str) -> dict[str, str]:
    return {
        "code": code,
        "severity": "warning",
        "message": message,
    }


def parse_showplan_xml(
    xml: str,
    *,
    plan_id: str,
    max_plan_bytes: int,
    max_operators: int | None = None,
    retain_xml: bool = True,
    retain_statement_text: bool = True,
) -> dict[str, Any]:
    """Parse one bounded SHOWPLAN document without executing or rewriting SQL."""
    size_bytes = len(xml.encode("utf-8"))
    result: dict[str, Any] = {
        "status": "oversized" if size_bytes > max_plan_bytes else "invalid",
        "complete": False,
        "size_bytes": size_bytes,
        "statement_text": "",
        "xml": "",
        "namespace": "",
        "statement": None,
        "memory_grant": None,
        "missing_indexes": [],
        "operators": [],
        "total_operator_count": 0,
        "operator_truncated": False,
        "unsupported_operators": [],
        "unsupported_attributes": [],
        "diagnostics": [],
    }
    if size_bytes > max_plan_bytes:
        result["diagnostics"].append(
            _diagnostic(
                "SHOWPLAN_XML_OVERSIZED",
                "The plan exceeds the configured byte ceiling and was not parsed.",
            )
        )
        return result

    try:
        root = ET.fromstring(xml)
        if retain_xml:
            result["xml"] = xml
        namespace = _namespace(root.tag)
        result["namespace"] = namespace
        if _local_name(root.tag) != "ShowPlanXML":
            result["diagnostics"].append(
                _diagnostic(
                    "SHOWPLAN_ROOT_UNSUPPORTED",
                    "The XML root is not the expected ShowPlanXML element.",
                )
            )
        document_namespaces = {
            _namespace(node.tag) for node in root.iter()
        }
        if (
            not namespace
            or document_namespaces - _KNOWN_SHOWPLAN_NAMESPACES
        ):
            result["diagnostics"].append(
                _diagnostic(
                    "SHOWPLAN_NAMESPACE_UNSUPPORTED",
                    "One or more SHOWPLAN namespaces are not in the tested parser set.",
                )
            )

        statement_node = next(
            (
                node
                for node in root.iter()
                if _local_name(node.tag).startswith("Stmt")
                and node.attrib.get("StatementText")
            ),
            None,
        )
        result["statement_text"] = (
            statement_node.attrib.get("StatementText", "")
            if statement_node is not None and retain_statement_text
            else ""
        )
        if statement_node is None:
            result["diagnostics"].append(
                _diagnostic(
                    "SHOWPLAN_STATEMENT_UNMAPPED",
                    "No statement text was available for source mapping.",
                )
            )
        else:
            result["statement"] = {
                "statement_type": _local_name(statement_node.tag),
                "statement_id": _integer(
                    statement_node.attrib.get("StatementId")
                ),
                "estimated_rows": _number(
                    statement_node.attrib.get("StatementEstRows")
                ),
                "estimated_subtree_cost": _number(
                    statement_node.attrib.get("StatementSubTreeCost")
                ),
                "optimization_level": (
                    statement_node.attrib.get("StatementOptmLevel") or None
                ),
                "early_abort_reason": (
                    statement_node.attrib.get(
                        "StatementOptmEarlyAbortReason"
                    )
                    or None
                ),
            }

        all_relops = [
            node for node in root.iter() if _local_name(node.tag) == "RelOp"
        ]
        result["total_operator_count"] = len(all_relops)
        operator_ceiling = (
            len(all_relops)
            if max_operators is None
            else max(1, max_operators)
        )
        relops = all_relops[:operator_ceiling]
        if len(all_relops) > operator_ceiling:
            result["operator_truncated"] = True
            result["diagnostics"].append(
                _diagnostic(
                    "SHOWPLAN_OPERATOR_LIMIT_EXCEEDED",
                    "The plan exceeded the configured operator ceiling; only the bounded prefix was normalized.",
                )
            )
        result["unsupported_operators"] = list(dict.fromkeys(
            str(node.attrib.get("PhysicalOp") or "")
            for node in all_relops
            if (
                node.attrib.get("PhysicalOp")
                and node.attrib.get("PhysicalOp")
                not in _KNOWN_PHYSICAL_OPERATORS
            )
        ))[:100]
        if result["unsupported_operators"]:
            result["diagnostics"].append(
                _diagnostic(
                    "SHOWPLAN_OPERATOR_UNSUPPORTED",
                    "The plan contains operator names outside the tested normalization set; their text remains visible.",
                )
            )
        parent_map = {
            child: parent for parent in root.iter() for child in parent
        }
        for group in (
            node
            for node in root.iter()
            if _local_name(node.tag) == "MissingIndexGroup"
        ):
            impact = _number(group.attrib.get("Impact"))
            for missing in (
                node
                for node in group.iter()
                if _local_name(node.tag) == "MissingIndex"
            ):
                object_name = ".".join(
                    value.strip("[]")
                    for key in ("Database", "Schema", "Table")
                    if (value := missing.attrib.get(key))
                )
                columns: dict[str, list[str]] = {}
                for column_group in (
                    node
                    for node in missing
                    if _local_name(node.tag) == "ColumnGroup"
                ):
                    usage = str(column_group.attrib.get("Usage") or "UNKNOWN")
                    columns[usage] = [
                        str(column.attrib.get("Name") or "").strip("[]")
                        for column in column_group
                        if _local_name(column.tag) == "Column"
                    ]
                result["missing_indexes"].append({
                    "object_name": object_name or None,
                    "impact": impact,
                    "columns": columns,
                })

        memory_node = next(
            (
                node
                for node in root.iter()
                if _local_name(node.tag) == "MemoryGrantInfo"
            ),
            None,
        )
        query_plan_node = next(
            (
                node
                for node in root.iter()
                if _local_name(node.tag) == "QueryPlan"
            ),
            None,
        )
        if memory_node is not None or query_plan_node is not None:
            result["memory_grant"] = {
                "serial_required_kb": _number(
                    memory_node.attrib.get("SerialRequiredMemory")
                ) if memory_node is not None else None,
                "serial_desired_kb": _number(
                    memory_node.attrib.get("SerialDesiredMemory")
                ) if memory_node is not None else None,
                "requested_kb": _number(
                    memory_node.attrib.get("RequestedMemory")
                ) if memory_node is not None else None,
                "granted_kb": _number(
                    memory_node.attrib.get("GrantedMemory")
                ) if memory_node is not None else None,
                "max_used_kb": _number(
                    memory_node.attrib.get("MaxUsedMemory")
                ) if memory_node is not None else None,
                "degree_of_parallelism": _integer(
                    query_plan_node.attrib.get("DegreeOfParallelism")
                ) if query_plan_node is not None else None,
            }

        result["unsupported_attributes"] = _unsupported_attributes(root)
        if result["unsupported_attributes"]:
            result["diagnostics"].append(
                _diagnostic(
                    "SHOWPLAN_ATTRIBUTES_UNSUPPORTED",
                    "The plan contains bounded attribute names outside the tested normalization set.",
                )
            )

        node_to_id: dict[ET.Element, str] = {
            node: f"operator-{plan_id}-{node.attrib.get('NodeId', index)}"
            for index, node in enumerate(relops)
        }
        for index, node in enumerate(relops):
            runtime = [
                child
                for child in node.iter()
                if _local_name(child.tag) == "RunTimeCountersPerThread"
            ]
            parent = parent_map.get(node)
            while parent is not None and parent not in node_to_id:
                parent = parent_map.get(parent)
            object_node = next(
                (
                    child
                    for child in node.iter()
                    if _local_name(child.tag) == "Object"
                ),
                None,
            )
            object_reference = _object_reference(object_node)
            object_name = ""
            if object_reference is not None:
                object_name = ".".join(
                    str(object_reference[key])
                    for key in ("database", "schema", "table", "index")
                    if object_reference.get(key)
                )
            predicate_present, predicate_columns = _predicate_evidence(node)
            warnings = _operator_warnings(node)
            result["operators"].append({
                "id": node_to_id[node],
                "parent_id": node_to_id.get(parent),
                "node_id": int(node.attrib.get("NodeId", index)),
                "physical_op": node.attrib.get("PhysicalOp", ""),
                "logical_op": node.attrib.get("LogicalOp", ""),
                "object_name": object_name or None,
                "object": object_reference,
                "estimated_rows": _number(node.attrib.get("EstimateRows")),
                "actual_rows": _sum_runtime(runtime, "ActualRows"),
                "actual_executions": _sum_runtime(
                    runtime, "ActualExecutions"
                ),
                "estimated_cost": _number(
                    node.attrib.get("EstimatedTotalSubtreeCost")
                ),
                "estimated_io": _number(node.attrib.get("EstimateIO")),
                "estimated_cpu": _number(node.attrib.get("EstimateCPU")),
                "estimate_rebinds": _number(
                    node.attrib.get("EstimateRebinds")
                ),
                "estimate_rewinds": _number(
                    node.attrib.get("EstimateRewinds")
                ),
                "parallel": _boolean(node.attrib.get("Parallel")),
                "predicate_present": predicate_present,
                "predicate_columns": predicate_columns,
                "elapsed_ms": _max_runtime(runtime, "ActualElapsedms"),
                "cpu_ms": _sum_runtime(runtime, "ActualCPUms"),
                "logical_reads": _sum_runtime(
                    runtime, "ActualLogicalReads"
                ),
                "physical_reads": _sum_runtime(
                    runtime, "ActualPhysicalReads"
                ),
                "writes": _sum_runtime(runtime, "ActualWrites"),
                "warning": ", ".join(warnings) or None,
                "warnings": warnings,
            })
        result["status"] = "parsed"
        result["complete"] = not result["diagnostics"]
    except (ET.ParseError, ValueError):
        # Preserve any safely parsed structural fields for internal diagnosis,
        # but never retain malformed raw XML.
        result["status"] = "invalid"
        result["complete"] = False
        result["xml"] = ""
        result["diagnostics"].append(
            _diagnostic(
                "SHOWPLAN_XML_INVALID",
                "The plan XML is malformed or contains an invalid numeric identity.",
            )
        )
    return result
