"""Shared SHOWPLAN parser corpus and SP Profiler compatibility coverage."""
from __future__ import annotations

import unittest

from services.query_plan import parse_showplan_xml
from services.sp_profiler.sqlserver_provider import normalize_capture


_PLAN_XML = """<ShowPlanXML xmlns="http://schemas.microsoft.com/sqlserver/2004/07/showplan">
  <BatchSequence><Batch><Statements>
    <StmtSimple StatementText="SELECT o.Id FROM sales.Orders AS o">
      <QueryPlan>
        <MissingIndexes>
          <MissingIndexGroup Impact="72.5">
            <MissingIndex Database="[Sales]" Schema="[sales]" Table="[Orders]">
              <ColumnGroup Usage="EQUALITY">
                <Column Name="[CustomerId]" />
              </ColumnGroup>
              <ColumnGroup Usage="INCLUDE">
                <Column Name="[Amount]" />
              </ColumnGroup>
            </MissingIndex>
          </MissingIndexGroup>
        </MissingIndexes>
        <RelOp NodeId="0" PhysicalOp="Nested Loops" LogicalOp="Inner Join"
          EstimateRows="2" EstimatedTotalSubtreeCost="0.25">
          <RunTimeInformation>
            <RunTimeCountersPerThread ActualRows="3" ActualExecutions="1"
              ActualElapsedms="8" ActualCPUms="3" ActualLogicalReads="10"
              ActualPhysicalReads="1" ActualWrites="0" />
            <RunTimeCountersPerThread ActualRows="4" ActualExecutions="1"
              ActualElapsedms="9" ActualCPUms="2" ActualLogicalReads="12"
              ActualPhysicalReads="0" ActualWrites="0" />
          </RunTimeInformation>
          <RelOp NodeId="1" PhysicalOp="Index Scan" LogicalOp="Index Scan"
            EstimateRows="7" EstimatedTotalSubtreeCost="0.1">
            <IndexScan>
              <Object Database="[Sales]" Schema="[sales]" Table="[Orders]"
                Index="[IX_Orders]" />
              <Warnings>
                <PlanAffectingConvert />
                <SpillToTempDb />
                <PlanAffectingConvert />
              </Warnings>
            </IndexScan>
          </RelOp>
        </RelOp>
      </QueryPlan>
    </StmtSimple>
  </Statements></Batch></BatchSequence>
</ShowPlanXML>"""


class SharedPlanParserTests(unittest.TestCase):
    def test_parses_structure_runtime_metrics_warnings_and_missing_indexes(
        self,
    ) -> None:
        result = parse_showplan_xml(
            _PLAN_XML,
            plan_id="plan-test",
            max_plan_bytes=1_000_000,
        )

        self.assertEqual("parsed", result["status"])
        self.assertTrue(result["complete"])
        self.assertEqual(
            "SELECT o.Id FROM sales.Orders AS o",
            result["statement_text"],
        )
        self.assertEqual(2, len(result["operators"]))
        parent, child = result["operators"]
        self.assertIsNone(parent["parent_id"])
        self.assertEqual(parent["id"], child["parent_id"])
        self.assertEqual(7, parent["actual_rows"])
        self.assertEqual(2, parent["actual_executions"])
        self.assertEqual(9, parent["elapsed_ms"])
        self.assertEqual(5, parent["cpu_ms"])
        self.assertEqual(22, parent["logical_reads"])
        self.assertEqual(
            "Sales.sales.Orders.IX_Orders", child["object_name"]
        )
        self.assertEqual(
            "PlanAffectingConvert, SpillToTempDb", child["warning"]
        )
        self.assertEqual(
            {
                "object_name": "Sales.sales.Orders",
                "impact": 72.5,
                "columns": {
                    "EQUALITY": ["CustomerId"],
                    "INCLUDE": ["Amount"],
                },
            },
            result["missing_indexes"][0],
        )

    def test_estimated_plan_keeps_missing_runtime_metrics_unavailable(self) -> None:
        xml = """<ShowPlanXML xmlns="http://schemas.microsoft.com/sqlserver/2004/07/showplan">
          <BatchSequence><Batch><Statements><StmtSimple StatementText="SELECT 1">
            <QueryPlan><RelOp NodeId="0" PhysicalOp="Constant Scan"
              LogicalOp="Constant Scan" EstimateRows="1"
              EstimatedTotalSubtreeCost="0.0001" /></QueryPlan>
          </StmtSimple></Statements></Batch></BatchSequence>
        </ShowPlanXML>"""

        operator = parse_showplan_xml(
            xml, plan_id="estimated", max_plan_bytes=100_000
        )["operators"][0]

        self.assertEqual(1, operator["estimated_rows"])
        self.assertIsNone(operator["actual_rows"])
        self.assertIsNone(operator["elapsed_ms"])
        self.assertIsNone(operator["logical_reads"])

    def test_estimated_plan_extracts_bounded_literal_free_evidence(self) -> None:
        xml = """<ShowPlanXML xmlns="http://schemas.microsoft.com/sqlserver/2004/07/showplan">
          <BatchSequence><Batch><Statements>
            <StmtSimple StatementText="SELECT * FROM dbo.T WHERE Secret = 'classified'"
              StatementId="1" StatementEstRows="4" StatementSubTreeCost="0.2"
              StatementOptmLevel="FULL">
              <QueryPlan DegreeOfParallelism="2">
                <MemoryGrantInfo SerialRequiredMemory="64"
                  SerialDesiredMemory="128" />
                <RelOp NodeId="0" PhysicalOp="Index Seek"
                  LogicalOp="Index Seek" EstimateRows="4"
                  EstimatedTotalSubtreeCost="0.2" EstimateIO="0.1"
                  EstimateCPU="0.01" Parallel="1">
                  <IndexScan>
                    <Object Database="[Db]" Schema="[dbo]" Table="[T]"
                      Index="[IX_T]" />
                    <Predicate><ScalarOperator ScalarString="[Secret]=('classified')">
                      <Compare><ScalarOperator>
                        <Identifier><ColumnReference Database="[Db]"
                          Schema="[dbo]" Table="[T]" Column="[Secret]" />
                        </Identifier>
                      </ScalarOperator><ScalarOperator>
                        <Const ConstValue="'classified'" />
                      </ScalarOperator></Compare>
                    </ScalarOperator></Predicate>
                  </IndexScan>
                </RelOp>
              </QueryPlan>
            </StmtSimple>
          </Statements></Batch></BatchSequence>
        </ShowPlanXML>"""

        result = parse_showplan_xml(
            xml,
            plan_id="estimated-detail",
            max_plan_bytes=100_000,
            retain_xml=False,
            retain_statement_text=False,
        )

        self.assertEqual("", result["xml"])
        self.assertEqual("", result["statement_text"])
        self.assertEqual(4, result["statement"]["estimated_rows"])
        self.assertEqual(64, result["memory_grant"]["serial_required_kb"])
        operator = result["operators"][0]
        self.assertEqual(0.1, operator["estimated_io"])
        self.assertTrue(operator["parallel"])
        self.assertTrue(operator["predicate_present"])
        self.assertEqual(
            ["Db.dbo.T.Secret"], operator["predicate_columns"]
        )
        self.assertNotIn("classified", repr(operator))

    def test_operator_ceiling_returns_bounded_partial_plan(self) -> None:
        xml = """<ShowPlanXML xmlns="http://schemas.microsoft.com/sqlserver/2004/07/showplan">
          <BatchSequence><Batch><Statements><StmtSimple StatementText="SELECT 1">
            <QueryPlan>
              <RelOp NodeId="0" PhysicalOp="Nested Loops" LogicalOp="Inner Join">
                <RelOp NodeId="1" PhysicalOp="Constant Scan" LogicalOp="Constant Scan" />
                <RelOp NodeId="2" PhysicalOp="Constant Scan" LogicalOp="Constant Scan" />
              </RelOp>
            </QueryPlan>
          </StmtSimple></Statements></Batch></BatchSequence>
        </ShowPlanXML>"""

        result = parse_showplan_xml(
            xml,
            plan_id="bounded",
            max_plan_bytes=100_000,
            max_operators=2,
        )

        self.assertEqual(3, result["total_operator_count"])
        self.assertEqual(2, len(result["operators"]))
        self.assertTrue(result["operator_truncated"])
        self.assertFalse(result["complete"])
        self.assertIn(
            "SHOWPLAN_OPERATOR_LIMIT_EXCEEDED",
            {item["code"] for item in result["diagnostics"]},
        )

    def test_unknown_namespace_and_operator_remain_visible_but_incomplete(
        self,
    ) -> None:
        xml = """<ShowPlanXML xmlns="urn:future-showplan">
          <BatchSequence><Batch><Statements><StmtSimple StatementText="SELECT 1">
            <QueryPlan><RelOp NodeId="44" PhysicalOp="Future Scan"
              LogicalOp="Future Access" /></QueryPlan>
          </StmtSimple></Statements></Batch></BatchSequence>
        </ShowPlanXML>"""

        result = parse_showplan_xml(
            xml, plan_id="future", max_plan_bytes=100_000
        )

        self.assertEqual("parsed", result["status"])
        self.assertFalse(result["complete"])
        self.assertEqual("Future Scan", result["operators"][0]["physical_op"])
        self.assertIn(
            "SHOWPLAN_NAMESPACE_UNSUPPORTED",
            {item["code"] for item in result["diagnostics"]},
        )

    def test_unknown_operator_in_known_namespace_is_explicitly_partial(
        self,
    ) -> None:
        xml = """<ShowPlanXML xmlns="http://schemas.microsoft.com/sqlserver/2004/07/showplan">
          <BatchSequence><Batch><Statements><StmtSimple StatementText="SELECT 1">
            <QueryPlan><RelOp NodeId="44" PhysicalOp="Future Scan"
              LogicalOp="Future Access" /></QueryPlan>
          </StmtSimple></Statements></Batch></BatchSequence>
        </ShowPlanXML>"""

        result = parse_showplan_xml(
            xml, plan_id="future-known-namespace", max_plan_bytes=100_000
        )

        self.assertFalse(result["complete"])
        self.assertEqual(["Future Scan"], result["unsupported_operators"])
        self.assertIn(
            "SHOWPLAN_OPERATOR_UNSUPPORTED",
            {item["code"] for item in result["diagnostics"]},
        )

    def test_oversized_xml_is_rejected_before_parsing_or_retention(self) -> None:
        result = parse_showplan_xml(
            _PLAN_XML,
            plan_id="oversized",
            max_plan_bytes=64,
        )

        self.assertEqual("oversized", result["status"])
        self.assertEqual("", result["xml"])
        self.assertEqual([], result["operators"])
        self.assertEqual(
            "SHOWPLAN_XML_OVERSIZED", result["diagnostics"][0]["code"]
        )

    def test_malformed_xml_is_partial_and_raw_payload_is_discarded(self) -> None:
        result = parse_showplan_xml(
            "<ShowPlanXML><RelOp>",
            plan_id="invalid",
            max_plan_bytes=100_000,
        )

        self.assertEqual("invalid", result["status"])
        self.assertFalse(result["complete"])
        self.assertEqual("", result["xml"])
        self.assertEqual("SHOWPLAN_XML_INVALID", result["diagnostics"][0]["code"])

    def test_sp_profiler_normalization_preserves_shared_parser_semantics(
        self,
    ) -> None:
        shared = parse_showplan_xml(
            _PLAN_XML,
            plan_id="shared",
            max_plan_bytes=1_000_000,
        )
        normalized = normalize_capture(
            plans=[_PLAN_XML],
            xe_events=[],
            statements=[{
                "id": "stmt-1",
                "parent_id": None,
                "kind": "query",
                "label": "SELECT",
                "text": "SELECT o.Id FROM sales.Orders AS o",
                "span": None,
            }],
            total_ms=12,
            max_plan_bytes=1_000_000,
            max_statements=100,
        )
        profiler_plan = normalized["plans"][0]

        self.assertFalse(profiler_plan["oversized"])
        self.assertEqual("stmt-1", profiler_plan["statement_id"])
        self.assertEqual(shared["size_bytes"], profiler_plan["size_bytes"])
        self.assertEqual(
            shared["statement_text"], profiler_plan["statement_text"]
        )
        self.assertEqual(
            shared["missing_indexes"], profiler_plan["missing_indexes"]
        )
        self.assertEqual(
            [
                {
                    key: value
                    for key, value in operator.items()
                    if key not in {"id", "parent_id"}
                }
                for operator in shared["operators"]
            ],
            [
                {
                    key: value
                    for key, value in operator.items()
                    if key not in {"id", "parent_id"}
                }
                for operator in profiler_plan["operators"]
            ],
        )
        self.assertEqual(
            [item["parent_id"] is None for item in shared["operators"]],
            [
                item["parent_id"] is None
                for item in profiler_plan["operators"]
            ],
        )


if __name__ == "__main__":
    unittest.main()
