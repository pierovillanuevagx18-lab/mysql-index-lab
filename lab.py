"""Measures one report query under different indexing strategies.

Usage: python lab.py [--rows 1000000] [--runs 30] [--json results.json]
Connection: MYSQL_HOST, MYSQL_PORT, MYSQL_USER, MYSQL_PASSWORD, MYSQL_DATABASE.
"""

import argparse
import json
import os
import statistics
import time
from pathlib import Path

import pymysql

STORES = 200

QUERY = """
SELECT DATE(created_at) AS day, COUNT(*) AS orders, SUM(total_cents) AS total
FROM orders
WHERE store_id = %s AND status = 'paid'
  AND created_at >= %s AND created_at < %s
GROUP BY day
"""

# Each strategy starts from a table with no secondary indexes.
STRATEGIES = {
    "no index": [],
    "three single-column indexes": [
        "ADD INDEX idx_store (store_id)",
        "ADD INDEX idx_status (status)",
        "ADD INDEX idx_created (created_at)",
    ],
    "composite, range first": [
        "ADD INDEX idx_range_first (created_at, store_id, status)"
    ],
    "composite, equality first": [
        "ADD INDEX idx_report (store_id, status, created_at)"
    ],
    "composite, covering": [
        "ADD INDEX idx_report_cover (store_id, status, created_at, total_cents)"
    ],
}


def connect():
    return pymysql.connect(
        host=os.getenv("MYSQL_HOST", "127.0.0.1"),
        port=int(os.getenv("MYSQL_PORT", "3306")),
        user=os.getenv("MYSQL_USER", "root"),
        password=os.getenv("MYSQL_PASSWORD", ""),
        database=os.getenv("MYSQL_DATABASE", "lab"),
        autocommit=True,
    )


def pick(salt: str, options: int) -> str:
    """SQL for a repeatable value in [0, options), independent for each salt.

    RAND(seed) looks simpler, but close seeds produce correlated sequences.
    """
    return f"CONV(LEFT(MD5(CONCAT(n + @start, '{salt}')), 8), 16, 10) % {options}"


def seed(cursor, rows: int) -> None:
    cursor.execute("SET SESSION cte_max_recursion_depth = 1000000")
    for start in range(0, rows, 100_000):
        size = min(100_000, rows - start)
        cursor.execute("SET @start = %s", (start,))
        cursor.execute(
            f"""
            INSERT INTO orders (store_id, status, created_at, total_cents, notes)
            WITH RECURSIVE seq (n) AS (
              SELECT 1 UNION ALL SELECT n + 1 FROM seq WHERE n < {size}
            )
            SELECT 1 + {pick("store", STORES)},
                   ELT(1 + {pick("status", 4)},
                       'pending', 'paid', 'shipped', 'cancelled'),
                   '2026-01-01' + INTERVAL {pick("date", 31_536_000)} SECOND,
                   500 + {pick("total", 100_000)},
                   REPEAT('x', 80)
            FROM seq
            """
        )


def drop_indexes(cursor) -> None:
    cursor.execute(
        "SELECT DISTINCT index_name FROM information_schema.statistics "
        "WHERE table_schema = DATABASE() AND table_name = 'orders' "
        "AND index_name <> 'PRIMARY'"
    )
    drops = [f"DROP INDEX {name}" for (name,) in cursor.fetchall()]
    if drops:
        cursor.execute("ALTER TABLE orders " + ", ".join(drops))


def index_megabytes(cursor) -> float:
    cursor.execute(
        "SELECT COALESCE(SUM(stat_value), 0) * @@innodb_page_size / 1048576 "
        "FROM mysql.innodb_index_stats WHERE database_name = DATABASE() "
        "AND table_name = 'orders' AND stat_name = 'size' AND index_name <> 'PRIMARY'"
    )
    return round(float(cursor.fetchone()[0]), 1)


def pages_read(cursor, params) -> int:
    """Counts the 16 KB pages InnoDB touched, from memory or disk.

    Row counters are misleading here: with index condition pushdown, MySQL does not
    count the index entries it discards. The server must be idle, as this is global.
    """

    def counter() -> int:
        cursor.execute("SHOW GLOBAL STATUS LIKE 'Innodb_buffer_pool_read_requests'")
        return int(cursor.fetchone()[1])

    before = counter()
    cursor.execute(QUERY, params)
    cursor.fetchall()
    return counter() - before


def insert_milliseconds(cursor) -> float:
    """Every index has to be updated on every write. This is its price."""
    values = ",".join(
        f"({i % STORES + 1},'paid','2026-06-01' + INTERVAL {i * 997 % 9999999} SECOND,"
        "1000,'write')"
        for i in range(5_000)
    )
    started = time.perf_counter()
    cursor.execute(
        "INSERT INTO orders (store_id, status, created_at, total_cents, notes) VALUES "
        + values
    )
    elapsed = (time.perf_counter() - started) * 1000
    cursor.execute("DELETE FROM orders WHERE notes = 'write'")
    return round(elapsed, 1)


def measure(cursor, runs: int) -> dict:
    # Different stores each time, so one lucky set of cached pages does not decide.
    params = [(i % STORES + 1, "2026-06-01", "2026-07-01") for i in range(runs)]
    for values in params:
        cursor.execute(QUERY, values)
        cursor.fetchall()
    times = []
    for values in params:
        started = time.perf_counter()
        cursor.execute(QUERY, values)
        cursor.fetchall()
        times.append((time.perf_counter() - started) * 1000)
    cursor.execute("EXPLAIN " + QUERY, params[0])
    columns = [column[0] for column in cursor.description]
    plan = dict(zip(columns, cursor.fetchone(), strict=True))
    return {
        "median_ms": round(statistics.median(times), 2),
        "p95_ms": round(sorted(times)[max(0, int(len(times) * 0.95) - 1)], 2),
        "pages_read": pages_read(cursor, params[0]),
        "index_used": plan["key"] or "none",
        "extra": plan["Extra"],
    }


def run(rows: int, runs: int) -> dict:
    connection = connect()
    results = {}
    with connection.cursor() as cursor:
        for statement in Path(__file__).with_name("schema.sql").read_text().split(";"):
            if statement.strip():
                cursor.execute(statement)
        seed(cursor, rows)
        answers = set()
        for name, changes in STRATEGIES.items():
            drop_indexes(cursor)
            if changes:
                cursor.execute("ALTER TABLE orders " + ", ".join(changes))
            cursor.execute("ANALYZE TABLE orders")
            cursor.fetchall()
            size = index_megabytes(cursor)
            results[name] = measure(cursor, runs) | {"index_mb": size}
            cursor.execute(QUERY, (1, "2026-06-01", "2026-07-01"))
            answers.add(tuple(sorted(cursor.fetchall())))
            results[name]["insert_5k_ms"] = insert_milliseconds(cursor)
        # An index may change the speed, never the answer.
        assert all(len(answer) > 20 for answer in answers), "the test data is too thin"
        assert len(answers) == 1, "strategies returned different results"
    connection.close()
    return results


def table(results: dict) -> str:
    lines = [
        "| Strategy | Median | p95 | Pages read | Index size | Insert 5,000 rows | Index chosen |",
        "|---|--:|--:|--:|--:|--:|---|",
    ]
    for name, r in results.items():
        lines.append(
            f"| {name} | {r['median_ms']} ms | {r['p95_ms']} ms | {r['pages_read']:,} "
            f"| {r['index_mb']} MB | {r['insert_5k_ms']} ms | `{r['index_used']}` |"
        )
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rows", type=int, default=1_000_000)
    parser.add_argument("--runs", type=int, default=30)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    outcome = run(args.rows, args.runs)
    print(table(outcome))
    if args.json:
        args.json.write_text(json.dumps(outcome, indent=2) + "\n")
