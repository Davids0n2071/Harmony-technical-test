"""
SQL Optimization Exercises — Solution (v2)
============================================

Rewritten versions of the 5 queries, with explanations of each fix
inline as comments. See REVIEW.md in this same folder for the full
write-up and the list of recommended indexes.
"""

from typing import Any, List


# ---------------------------------------------------------------------------
# Query 1 — Active users and their order count
# ---------------------------------------------------------------------------

def query_1_get_active_users_with_orders(db: Any) -> List[dict]:
    """
    Original problem: N+1 queries — one query to fetch users, then ONE
    extra query per user to count their orders (10,000 users = 10,001
    queries). Also used SELECT * unnecessarily.

    Fix: a single query with JOIN + GROUP BY + COUNT. LEFT JOIN is used
    (not INNER JOIN) so active users with zero orders are still included,
    with order_count = 0, matching the original behaviour.
    """
    query = """
        SELECT
            u.id, u.email, u.name, u.status, u.created_at,
            COUNT(o.id) AS order_count
        FROM users u
        LEFT JOIN orders o ON o.user_id = u.id
        WHERE u.status = 'active'
        GROUP BY u.id, u.email, u.name, u.status, u.created_at
        ORDER BY order_count DESC
    """
    rows = db.execute(query).fetchall()
    return [dict(row) for row in rows]


# ---------------------------------------------------------------------------
# Query 2 — Top-selling products
# ---------------------------------------------------------------------------

def query_2_top_selling_products(db: Any) -> List[dict]:
    """
    Original problem: a correlated subquery re-executed once PER ROW of
    the outer query to compute total_revenue (same N+1 pattern as Query 1,
    but hidden inside a single SQL statement). Also had a pointless
    SELECT DISTINCT (with proper GROUP BY this is unnecessary).

    Fix: replace the correlated subquery with LEFT JOINs + GROUP BY, so
    the aggregation happens once, set-based, instead of row-by-row.
    """
    query = """
        SELECT
            p.id, p.name, p.price, p.description, p.stock,
            c.id AS category_id, c.name AS category_name, c.parent_id,
            COALESCE(SUM(oi.quantity * oi.unit_price), 0) AS total_revenue
        FROM products p
        INNER JOIN categories c ON p.category_id = c.id
        LEFT JOIN order_items oi ON oi.product_id = p.id
        LEFT JOIN orders o ON o.id = oi.order_id AND o.status = 'paid'
        GROUP BY p.id, p.name, p.price, p.description, p.stock,
                 c.id, c.name, c.parent_id
        ORDER BY total_revenue DESC
        LIMIT 10
    """
    rows = db.execute(query).fetchall()
    return [dict(row) for row in rows]


# ---------------------------------------------------------------------------
# Query 3 — Users who purchased from a specific category
# ---------------------------------------------------------------------------

def query_3_users_who_purchased_category(db: Any, category_name: str) -> List[dict]:
    """
    Original problem: 4 levels of nested `IN (SELECT ...)` subqueries,
    which most query planners execute inefficiently (materializing each
    inner result set). Also used an f-string to interpolate
    `category_name` directly into the SQL — a SQL injection
    vulnerability (e.g. category_name = "x' OR '1'='1").

    Fix: rewrite as a JOIN chain (equivalent semantics, but lets the
    query planner use indexes and choose an efficient join order), and
    use a parameterised query instead of string interpolation.
    """
    query = """
        SELECT DISTINCT u.email, u.name
        FROM users u
        INNER JOIN orders o ON o.user_id = u.id AND o.status = 'paid'
        INNER JOIN order_items oi ON oi.order_id = o.id
        INNER JOIN products p ON p.id = oi.product_id
        INNER JOIN categories c ON c.id = p.category_id
        WHERE u.status = 'active'
          AND c.name = %s
    """
    rows = db.execute(query, (category_name,)).fetchall()
    return [dict(row) for row in rows]


# ---------------------------------------------------------------------------
# Query 4 — Product keyword search
# ---------------------------------------------------------------------------

def query_4_search_products_by_keyword(db: Any, keyword: str) -> List[dict]:
    """
    Original problem: SELECT * (fetches unused columns), old-style comma
    join (`FROM products p, categories c`, error-prone if the WHERE join
    condition is ever forgotten — turns into an accidental cross join),
    f-string interpolation of `keyword` (SQL injection), and a leading
    wildcard `LIKE '%keyword%'` which cannot use a standard B-tree index
    (the DB has to scan every row).

    Fix: explicit INNER JOIN syntax, parameterised query, explicit
    column list. The leading-wildcard LIKE is kept because the exercise
    doesn't require full-text search infrastructure, but a full-text
    index is proposed below (see REVIEW.md) as the real production fix.
    """
    query = """
        SELECT
            p.id, p.name, p.description, p.price, p.stock,
            c.name AS category_name
        FROM products p
        INNER JOIN categories c ON p.category_id = c.id
        WHERE p.name LIKE %s OR p.description LIKE %s
        ORDER BY p.price ASC
    """
    pattern = f"%{keyword}%"
    rows = db.execute(query, (pattern, pattern)).fetchall()
    return [dict(row) for row in rows]


# ---------------------------------------------------------------------------
# Query 5 — Monthly revenue report
# ---------------------------------------------------------------------------

def query_5_monthly_revenue_report(db: Any, page: int = 1, page_size: int = 12) -> List[dict]:
    """
    Original problem: `page_size` and `offset` were interpolated directly
    into the SQL string via f-string — SQL injection risk if these ever
    come from untrusted input (e.g. an API query param) instead of a
    trusted internal caller.

    Fix: parameterise LIMIT/OFFSET. Note: since the WHERE clause already
    restricts to the last 12 months, OFFSET-based pagination is cheap
    here (small result set) — this is NOT the same problem as paginating
    a huge unbounded table, so we keep LIMIT/OFFSET instead of switching
    to cursor-based pagination, which would add complexity with no real
    benefit at this scale.
    """
    offset = (page - 1) * page_size

    query = """
        SELECT
            DATE_FORMAT(o.created_at, '%Y-%m') AS month,
            SUM(o.total) AS revenue
        FROM orders o
        WHERE o.status = 'paid'
          AND o.created_at >= DATE_SUB(NOW(), INTERVAL 12 MONTH)
        GROUP BY DATE_FORMAT(o.created_at, '%Y-%m')
        ORDER BY month DESC
        LIMIT %s OFFSET %s
    """
    rows = db.execute(query, (page_size, offset)).fetchall()
    return [dict(row) for row in rows]