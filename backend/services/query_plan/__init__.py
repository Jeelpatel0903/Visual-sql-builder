"""Shared SQL Server execution-plan parsing primitives."""

from services.query_plan.plan_parser import parse_showplan_xml

__all__ = ["parse_showplan_xml"]
