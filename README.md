# MySQL Index Lab

[![CI](https://github.com/pierovillanuevagx18-lab/mysql-index-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/pierovillanuevagx18-lab/mysql-index-lab/actions/workflows/ci.yml)

One report, one million orders, five ways to index them. **A single composite index answered the report about 200 times faster than three separate indexes, and took half the space.**

## The query

```sql
SELECT DATE(created_at) AS day, COUNT(*), SUM(total_cents)
FROM orders
WHERE store_id = ? AND status = 'paid'
  AND created_at >= ? AND created_at < ?
GROUP BY day;
```

It filters by three columns, so a common first idea is to index each of them.

## Results

| Strategy | Median | p95 | Pages read | Index size | Insert 5,000 rows |
|---|--:|--:|--:|--:|--:|
| No index | 158.57 ms | 160.11 ms | 8,031 | 0 MB | 28.4 ms |
| Three single-column indexes | 55.13 ms | 62.15 ms | 31,462 | 54.6 MB | 113.8 ms |
| Composite, range first | 10.49 ms | 11.10 ms | 494 | 24.6 MB | 53.7 ms |
| Composite, equality first | 0.95 ms | 1.35 ms | 374 | 24.6 MB | 67.6 ms |
| **Composite, covering** | **0.27 ms** | **0.29 ms** | **10** | 28.6 MB | 65.4 ms |

With 20 concurrent users in Locust, for 15 seconds:

| Strategy | Queries per second | Median |
|---|--:|--:|
| Three single-column indexes | 27 | 710 ms |
| Composite, covering | 8,249 | 2 ms |

Measured on MySQL 8.0.46 with 2 CPU cores, the default 128 MB buffer pool and warm caches. Your times will differ, but the ranking should not.

## What it shows

- **More indexes can mean more work.** With three separate indexes, MySQL intersects two of them and reads *more* pages than a full scan.
- **Column order matters.** Equality columns go first (`store_id`, `status`) and the range goes last (`created_at`). The reverse order is 11 times slower with the same columns and size.
- **A covering index avoids the table.** Adding `total_cents` lets MySQL answer from the index alone: 10 pages instead of 374.
- **Every index has a price.** All of them slow down inserts. Three indexes cost the most and help the least.

**When not to use it:** a composite index only helps queries that filter by its leading columns. This one does nothing for a search by date alone.

## Run it

```bash
docker compose up -d
pip install -r requirements.txt
export MYSQL_PASSWORD=lab

python lab.py --rows 1000000
locust --headless --users 20 --spawn-rate 20 --run-time 15s
```

`lab.py` **drops and recreates the `orders` table** in the `lab` database. Locust uses whichever indexes the table has, which after `lab.py` is the covering one.

## How it avoids fooling itself

- **Every strategy must return the same rows,** or the run fails.
- **It counts pages, not rows.** With index condition pushdown, MySQL leaves discarded index entries out of its row counters, so they looked better than they were.
- **The data is repeatable but not correlated.** The first version used `RAND(seed)` with consecutive seeds. The columns came out correlated and almost no order matched the filter. Hashing fixed it.
- **CI compares pages, not milliseconds,** because shared runners have noisy clocks.

## AI-assisted development

I built this lab with Claude as a coding agent. The idea comes from a case where an AI assistant kept suggesting more indexes, and one composite index solved it.

## Resumen en español

Compara cinco formas de indexar un reporte sobre un millón de órdenes. Un índice compuesto fue unas 200 veces más rápido que tres índices sueltos y ocupó la mitad. También mide lo que cuesta cada índice al insertar.
