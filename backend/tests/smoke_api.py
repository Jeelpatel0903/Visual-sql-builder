"""DB-free API smoke tests run against a live local server."""
import json
import urllib.request

BASE = "http://127.0.0.1:8000"


def post(path: str, payload: dict) -> tuple[int, dict]:
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


def check(label: str, ok: bool, extra: str = "") -> None:
    print(("PASS" if ok else "FAIL"), label, extra)
    if not ok:
        raise SystemExit(1)


# 1. generate-sql: two tables joined with filters/group/order
canvas = {
    "canvas": {
        "nodes": [
            {"id": "n1", "type": "table", "schema": "dbo", "table": "Orders", "alias": "o"},
            {"id": "n2", "type": "table", "schema": "dbo", "table": "Customers", "alias": "c"},
        ],
        "joins": [
            {
                "id": "j1", "source_node": "n1", "target_node": "n2",
                "join_type": "LEFT", "source_column": "CustomerId", "target_column": "Id",
            }
        ],
        "columns": [
            {"node_id": "n2", "column": "Name"},
            {"node_id": "n1", "column": "Id", "aggregate": "COUNT", "alias": "OrderCount"},
        ],
        "filters": [
            {"node_id": "n1", "column": "Status", "operator": "=", "value": "shipped"},
        ],
        "group_by": [{"node_id": "n2", "column": "Name"}],
        "order_by": [{"node_id": "n2", "column": "Name", "direction": "ASC"}],
        "top": 100,
    }
}
status, body = post("/api/generate-sql", canvas)
check("generate-sql status 200", status == 200, f"got {status}: {body}")
sql = body.get("sql", "")
check("generate-sql has SELECT", "SELECT" in sql.upper(), sql)
check("generate-sql has LEFT JOIN", "LEFT JOIN" in sql.upper(), sql)
check("generate-sql has GROUP BY", "GROUP BY" in sql.upper(), sql)
print("--- generated SQL ---")
print(sql)

# 2. generate-sql with a CTE node
cte_canvas = {
    "canvas": {
        "nodes": [
            {
                "id": "cte1", "type": "cte", "table": "RecentOrders",
                "body_sql": "SELECT Id, CustomerId FROM dbo.Orders WHERE OrderDate > '2026-01-01'",
            },
            {"id": "n2", "type": "table", "schema": "dbo", "table": "Customers", "alias": "c"},
        ],
        "joins": [
            {
                "id": "j1", "source_node": "cte1", "target_node": "n2",
                "join_type": "INNER", "source_column": "CustomerId", "target_column": "Id",
            }
        ],
        "columns": [{"node_id": "n2", "column": "Name"}],
    }
}
status, body = post("/api/generate-sql", cte_canvas)
check("generate-sql CTE status 200", status == 200, f"got {status}: {body}")
check("generate-sql has WITH", "WITH" in body.get("sql", "").upper(), body.get("sql", ""))
print("--- CTE SQL ---")
print(body["sql"])

# 3. parse-sp from raw source
sp_source = """
CREATE PROCEDURE dbo.usp_ProcessOrders
    @CustomerId INT,
    @FromDate DATETIME = NULL,
    @Total MONEY OUTPUT
AS
BEGIN
    SET NOCOUNT ON;

    CREATE TABLE #Recent (OrderId INT, Amount MONEY);

    INSERT INTO #Recent (OrderId, Amount)
    SELECT Id, Amount FROM dbo.Orders WHERE CustomerId = @CustomerId;

    IF @FromDate IS NOT NULL
    BEGIN
        DELETE FROM #Recent WHERE OrderId IN (SELECT Id FROM dbo.Orders WHERE OrderDate < @FromDate);
    END

    ;WITH Totals AS (
        SELECT SUM(Amount) AS Total FROM #Recent
    )
    SELECT @Total = Total FROM Totals;

    UPDATE dbo.Customers SET LastProcessed = GETDATE() WHERE Id = @CustomerId;

    EXEC dbo.usp_LogActivity @CustomerId, 'processed';
END
"""
status, body = post("/api/parse-sp", {"source": sp_source, "name": "dbo.usp_ProcessOrders"})
check("parse-sp status 200", status == 200, f"got {status}: {body}")
check("parse-sp found params", len(body.get("params", [])) == 3, str(body.get("params")))
node_types = {n["type"] for n in body.get("nodes", [])}
check("parse-sp has nodes", len(body.get("nodes", [])) > 3, str(node_types))
check("parse-sp has edges", len(body.get("edges", [])) > 2, str(len(body.get("edges", []))))
print("--- SP flow node types:", sorted(node_types))
print("--- SP params:", [p["name"] for p in body["params"]])

# 4. parse-sp validation error path
status, body = post("/api/parse-sp", {})
check("parse-sp empty -> 422", status == 422, f"got {status}")

# 5. run-query without session -> 404
status, body = post("/api/run-query", {"session_id": "nope", "sql": "SELECT 1"})
check("run-query bad session -> 404", status == 404, f"got {status}")

print("\nALL SMOKE TESTS PASSED")
