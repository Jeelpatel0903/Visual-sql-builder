"""Opt-in SQL Server ground truth for typed parameter describe/binding.

The disposable integration job supplies the connection string. Local source
runs skip these tests when that live fixture is unavailable.
"""
from __future__ import annotations

import os
import unittest

import pyodbc

from models.query_parameters import (
    QueryParameterDefinition,
    QueryParameterType,
    QueryParameterValue,
)
from services import (
    query_document_service,
    query_parameter_service,
    query_runner_service,
)


CONNECTION_STRING = os.getenv(
    "SCHEMA_EXPLORER_INTEGRATION_CONNECTION_STRING", ""
)


def _definition(
    name: str,
    sql_name: str,
    *,
    length: int | None = None,
    precision: int | None = None,
    scale: int | None = None,
    nullable: bool = False,
    is_list: bool = False,
) -> QueryParameterDefinition:
    return QueryParameterDefinition(
        id=name.casefold(),
        name=name,
        type=QueryParameterType(
            sql_name=sql_name,
            length=length,
            precision=precision,
            scale=scale,
        ),
        nullable=nullable,
        is_list=is_list,
    )


@unittest.skipUnless(
    CONNECTION_STRING,
    "SQL Server integration connection string is not configured",
)
class QueryParameterSqlServerIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.connection = pyodbc.connect(CONNECTION_STRING, timeout=10)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.connection.close()

    def test_sql_server_describes_declared_parameter_result_shape(self) -> None:
        definitions = [
            _definition("@CustomerId", "int"),
            _definition("@FromDate", "date"),
            _definition("@Status", "varchar", length=20),
        ]
        output = query_document_service._describe_first_result_set(
            self.connection,
            """
            SELECT o.OrderId, o.OrderDate, o.Status, o.Total
            FROM sales.Orders AS o
            WHERE o.CustomerId = @CustomerId
              AND o.OrderDate >= @FromDate
              AND o.Status = @Status
            """,
            query_parameter_service._declarations(definitions),
        )
        self.assertEqual(
            ["OrderId", "OrderDate", "Status", "Total"],
            [column.name for column in output],
        )
        self.assertEqual("bigint", output[0].data_type)
        self.assertEqual("decimal(18,2)", output[3].data_type)

    def test_converted_values_execute_only_as_odbc_bindings(self) -> None:
        definitions = {
            item.canonical_name: item
            for item in [
                _definition("@CustomerId", "int"),
                _definition("@FromDate", "date"),
            ]
        }
        values = query_parameter_service._canonical_values(
            {
                "@CustomerId": QueryParameterValue(
                    state="value", value="1"
                ),
                "@FromDate": QueryParameterValue(
                    state="value", value="2026-01-01"
                ),
            },
            definitions,
        )
        converted, _lengths = query_parameter_service._convert_values(
            definitions, values, require_values=True
        )
        result = query_runner_service.run_query(
            self.connection,
            """
            SELECT OrderId, Total
            FROM sales.Orders
            WHERE CustomerId = ? AND OrderDate >= ?
            ORDER BY OrderId
            """,
            read_only_verified=True,
            bound_values=[
                converted["customerid"][0],
                converted["fromdate"][0],
            ],
        )
        self.assertEqual(2, result["row_count"])
        self.assertEqual([1, 2], [row[0] for row in result["rows"]])

        hostile = "paid' OR 1=1 --"
        protected = query_runner_service.run_query(
            self.connection,
            "SELECT OrderId FROM sales.Orders WHERE Status = ?",
            read_only_verified=True,
            bound_values=[hostile],
        )
        self.assertEqual(0, protected["row_count"])

    def test_list_and_representative_scalar_driver_types_round_trip(
        self,
    ) -> None:
        list_definition = _definition(
            "@CustomerIds", "int", is_list=True
        )
        listed, lengths = query_parameter_service._convert_values(
            {list_definition.canonical_name: list_definition},
            {
                list_definition.canonical_name: QueryParameterValue(
                    state="value", value=[1, 2]
                )
            },
            require_values=True,
        )
        self.assertEqual(2, lengths["customerids"])
        list_result = query_runner_service.run_query(
            self.connection,
            """
            SELECT OrderId
            FROM sales.Orders
            WHERE CustomerId IN (?, ?)
            ORDER BY OrderId
            """,
            read_only_verified=True,
            bound_values=listed["customerids"],
        )
        self.assertEqual([1, 2, 3], [
            row[0] for row in list_result["rows"]
        ])

        definitions = [
            _definition(
                "@Amount", "decimal", precision=18, scale=2
            ),
            _definition("@OccurredAt", "datetime2"),
            _definition("@Token", "uniqueidentifier"),
            _definition("@Payload", "varbinary", length=8),
        ]
        mapped = {
            definition.canonical_name: definition
            for definition in definitions
        }
        values = {
            "amount": QueryParameterValue(state="value", value="125.50"),
            "occurredat": QueryParameterValue(
                state="value", value="2026-07-30T12:34:56.123"
            ),
            "token": QueryParameterValue(
                state="value",
                value="12345678-1234-5678-1234-567812345678",
            ),
            "payload": QueryParameterValue(
                state="value", value="0x0102A0FF"
            ),
        }
        converted, _ = query_parameter_service._convert_values(
            mapped, values, require_values=True
        )
        result = query_runner_service.run_query(
            self.connection,
            """
            SELECT
                CAST(? AS decimal(18,2)) AS Amount,
                CAST(? AS datetime2(3)) AS OccurredAt,
                CAST(? AS uniqueidentifier) AS Token,
                CAST(? AS varbinary(8)) AS Payload
            """,
            read_only_verified=True,
            bound_values=[
                converted["amount"][0],
                converted["occurredat"][0],
                converted["token"][0],
                converted["payload"][0],
            ],
        )
        self.assertEqual(
            ["125.50", "2026-07-30T12:34:56.123000",
             "12345678-1234-5678-1234-567812345678", "0102a0ff"],
            result["rows"][0],
        )


if __name__ == "__main__":
    unittest.main()
