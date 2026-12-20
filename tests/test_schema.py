import sqlite3

from database.schema import CATEGORIES, CATEGORY_PREFIXES, TABLES, create_tables, seed


def test_create_tables_creates_every_expected_table():
    conn = sqlite3.connect(":memory:")
    create_tables(conn)
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
    ).fetchall()
    names = {row[0] for row in rows}
    assert names == set(TABLES)


def test_products_table_uses_northwind_column_names():
    conn = sqlite3.connect(":memory:")
    create_tables(conn)
    cols = {row[1] for row in conn.execute("PRAGMA table_info(Products)")}
    assert {"ProductID", "ProductName", "CategoryID", "UnitPrice"} <= cols


def test_create_tables_is_idempotent():
    conn = sqlite3.connect(":memory:")
    create_tables(conn)
    create_tables(conn)
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    ).fetchall()
    assert len(rows) == len(TABLES)


def _seeded():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    create_tables(conn)
    seed(conn)
    return conn


def _count(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def test_seed_fills_every_table():
    conn = _seeded()
    for table in TABLES:
        assert _count(conn, table) > 0, f"{table} is empty"


def test_seed_row_counts_match_the_spec():
    conn = _seeded()
    assert _count(conn, "Categories") == 10
    assert _count(conn, "Region") == 5
    assert _count(conn, "Territories") == 26
    assert _count(conn, "Employees") == 13
    assert _count(conn, "Customers") == 120
    assert _count(conn, "Products") == 60
    assert _count(conn, "Orders") == 3600


def test_category_names_are_plain_language():
    conn = _seeded()
    names = {r["CategoryName"] for r in conn.execute("SELECT CategoryName FROM Categories")}
    assert "Weight Management" in names
    assert "Diabetes Care" in names
    assert "Heart Health" in names


def test_seed_is_deterministic():
    first = _seeded().execute(
        "SELECT ProductName FROM Products ORDER BY ProductID"
    ).fetchall()
    second = _seeded().execute(
        "SELECT ProductName FROM Products ORDER BY ProductID"
    ).fetchall()
    assert [r[0] for r in first] == [r[0] for r in second]


def test_every_order_has_at_least_one_line_item():
    conn = _seeded()
    orphans = conn.execute(
        "SELECT COUNT(*) FROM Orders o "
        "WHERE NOT EXISTS (SELECT 1 FROM OrderDetails d WHERE d.OrderID = o.OrderID)"
    ).fetchone()[0]
    assert orphans == 0


def test_foreign_keys_are_intact():
    conn = _seeded()
    conn.execute("PRAGMA foreign_keys = ON")
    violations = conn.execute("PRAGMA foreign_key_check").fetchall()
    assert violations == []


def test_orders_span_twenty_four_months():
    conn = _seeded()
    lo, hi = conn.execute("SELECT MIN(OrderDate), MAX(OrderDate) FROM Orders").fetchone()
    assert lo < hi
    assert lo.startswith("2024-")
    assert hi.startswith("2026-")


def test_india_customers_sit_in_the_india_region():
    conn = _seeded()
    rows = conn.execute(
        "SELECT cu.Country, r.RegionDescription, COUNT(*) AS n FROM Customers cu "
        "JOIN Territories t ON t.TerritoryID = cu.TerritoryID "
        "JOIN Region r ON r.RegionID = t.RegionID "
        "GROUP BY cu.Country, r.RegionDescription"
    ).fetchall()
    india = [(r["RegionDescription"], r["n"]) for r in rows if r["Country"] == "India"]
    assert india == [("India", 30)]
    assert all(r["RegionDescription"] != "India" for r in rows if r["Country"] == "USA")


def test_india_has_orders_handled_by_india_reps():
    conn = _seeded()
    rows = conn.execute(
        "SELECT DISTINCT e.LastName FROM Orders o "
        "JOIN Customers cu ON cu.CustomerID = o.CustomerID "
        "JOIN Employees e ON e.EmployeeID = o.EmployeeID "
        "WHERE cu.Country = 'India'"
    ).fetchall()
    assert {r["LastName"] for r in rows} == {"Sharma", "Iyer", "Reddy"}


def test_every_territory_has_exactly_one_rep():
    conn = _seeded()
    uncovered = conn.execute(
        "SELECT t.TerritoryID FROM Territories t "
        "LEFT JOIN EmployeeTerritories et ON et.TerritoryID = t.TerritoryID "
        "GROUP BY t.TerritoryID HAVING COUNT(et.EmployeeID) != 1"
    ).fetchall()
    assert uncovered == []


def test_every_product_is_named_after_its_therapy_area():
    conn = _seeded()
    rows = conn.execute(
        "SELECT p.ProductName, c.CategoryName FROM Products p "
        "JOIN Categories c ON c.CategoryID = p.CategoryID"
    ).fetchall()
    prefix_for = {name: CATEGORY_PREFIXES[i] for i, (name, _) in enumerate(CATEGORIES)}
    for product, category in rows:
        assert product.startswith(prefix_for[category]), (product, category)


def test_product_names_are_unique():
    conn = _seeded()
    names = [r[0] for r in conn.execute("SELECT ProductName FROM Products")]
    assert len(names) == len(set(names)) == 60
