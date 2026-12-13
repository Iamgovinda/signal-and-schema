---
title: "Gaps and Islands in SQL: Finding Streaks Without a Cursor"
description: "A practical tour of the gaps-and-islands technique using window functions: consecutive logins, subscription periods, and sensor runs, with PostgreSQL examples."
pubDate: 2026-12-10
category: "SQL & Database Engineering"
tags: ["SQL", "PostgreSQL", "Window Functions", "Data Modeling"]
sources:
  - title: "PostgreSQL — Window Functions"
    url: "https://www.postgresql.org/docs/current/functions-window.html"
  - title: "PostgreSQL — Window Function Tutorial"
    url: "https://www.postgresql.org/docs/current/tutorial-window.html"
  - title: "PostgreSQL — SELECT Documentation"
    url: "https://www.postgresql.org/docs/current/sql-select.html"
---

Some questions do not fit comfortably into `GROUP BY`. How many consecutive days did each user log in? When did a subscription lapse and restart? Which machines reported sensor readings without a gap for six hours straight?

These are **gaps and islands** problems: finding runs of consecutive rows where some value stays constant, or finding the boundaries where it changes. They come up constantly in analytics and are usually solved with a self-join loop, a cursor, or a Python script. All three are slower and harder to review than the window-function approach.

This article builds the technique from scratch, then applies it to three realistic cases.

## The core trick: number the rows, then subtract

The insight is simple. If you order rows by date and assign a row number, then subtract that row number from the date, consecutive dates produce the same result.

| login_date | row_number | date − row_number |
| --- | --- | --- |
| 2026-11-01 | 1 | 2026-10-31 |
| 2026-11-02 | 2 | 2026-10-31 |
| 2026-11-03 | 3 | 2026-10-31 |
| 2026-11-07 | 4 | 2026-11-03 |
| 2026-11-08 | 5 | 2026-11-03 |

Every consecutive run collapses to a single constant. That constant becomes a **group key**: `GROUP BY user_id, group_key` gives you each run, its start, its end, and its length.

PostgreSQL lets you subtract an integer from a `date` directly, which keeps the query readable. On other engines, use `DATEADD`, `DATE_SUB`, or a numeric day index.

```sql
WITH numbered AS (
    SELECT
        user_id,
        login_date,
        ROW_NUMBER() OVER (PARTITION BY user_id ORDER BY login_date) AS rn
    FROM user_logins
)
SELECT
    user_id,
    MIN(login_date) AS streak_start,
    MAX(login_date) AS streak_end,
    COUNT(*) AS streak_days
FROM (
    SELECT
        user_id,
        login_date,
        login_date - rn::int AS island_key
    FROM numbered
) AS keyed
GROUP BY user_id, island_key
ORDER BY user_id, streak_start;
```

`login_date - rn::int` yields a date. Two consecutive logins one day apart produce the same shifted date, so they share a group. A gap breaks the sequence and starts a new group.

## Case 1: Duplicate days must be removed first

Real login tables usually have one row per session, not one row per day. If a user logs in three times on Tuesday, the row numbering shifts and the streak logic breaks.

Deduplicate to one row per user per day before numbering:

```sql
WITH daily AS (
    SELECT DISTINCT user_id, login_date::date AS login_date
    FROM user_logins
    WHERE login_date >= DATE '2026-01-01'
),
numbered AS (
    SELECT
        user_id,
        login_date,
        ROW_NUMBER() OVER (PARTITION BY user_id ORDER BY login_date) AS rn
    FROM daily
)
SELECT
    user_id,
    MIN(login_date) AS streak_start,
    MAX(login_date) AS streak_end,
    COUNT(*) AS streak_days
FROM (
    SELECT user_id, login_date, login_date - rn::int AS island_key
    FROM numbered
) AS keyed
GROUP BY user_id, island_key
HAVING COUNT(*) >= 3
ORDER BY streak_days DESC;
```

`DISTINCT` is the cheapest correct fix here. If the table is large, deduplicating with a `GROUP BY user_id, login_date` or a `DISTINCT ON` can be faster depending on indexes.

## Case 2: Islands with a tolerance window

Some systems consider a two-day gap "still active". Now the definition of consecutive changes: rows belong to the same island if the gap from the previous row is at most `N` days.

The trick is to flag a new island only when the gap exceeds the tolerance, then run a cumulative sum over that flag:

```sql
WITH ordered AS (
    SELECT
        account_id,
        activity_date,
        activity_date
          - LAG(activity_date) OVER (PARTITION BY account_id ORDER BY activity_date) AS gap_days
    FROM account_activity
),
flagged AS (
    SELECT
        account_id,
        activity_date,
        CASE
            WHEN gap_days IS NULL OR gap_days > 2 THEN 1
            ELSE 0
        END AS starts_new_island
    FROM ordered
),
grouped AS (
    SELECT
        account_id,
        activity_date,
        SUM(starts_new_island) OVER (
            PARTITION BY account_id
            ORDER BY activity_date
            ROWS UNBOUNDED PRECEDING
        ) AS island_id
    FROM flagged
)
SELECT
    account_id,
    island_id,
    MIN(activity_date) AS active_from,
    MAX(activity_date) AS active_to,
    COUNT(*) AS active_days,
    MAX(activity_date) - MIN(activity_date) + 1 AS span_days
FROM grouped
GROUP BY account_id, island_id
ORDER BY account_id, active_from;
```

This "flag then cumulative sum" pattern is more flexible than date arithmetic, because the tolerance can be any rule: a gap in days, a gap in sequence numbers, or a difference in a metric.

## Case 3: State changes in a sensor log

The second classic shape is **runs of identical values**, not runs of consecutive dates. A sensor reports `status` every minute; you want the periods where it stayed `on`, then `off`, then `on` again.

Detect where the value changes using `LAG`, then cumulative-sum the change flags:

```sql
WITH readings AS (
    SELECT
        sensor_id,
        reading_at,
        status,
        LAG(status) OVER (PARTITION BY sensor_id ORDER BY reading_at) AS previous_status
    FROM sensor_readings
),
boundaries AS (
    SELECT
        sensor_id,
        reading_at,
        status,
        CASE WHEN status IS DISTINCT FROM previous_status THEN 1 ELSE 0 END AS is_new_run
    FROM readings
),
runs AS (
    SELECT
        sensor_id,
        reading_at,
        status,
        SUM(is_new_run) OVER (
            PARTITION BY sensor_id
            ORDER BY reading_at
            ROWS UNBOUNDED PRECEDING
        ) AS run_id
    FROM boundaries
)
SELECT
    sensor_id,
    status,
    run_id,
    MIN(reading_at) AS started_at,
    MAX(reading_at) AS ended_at,
    COUNT(*) AS readings
FROM runs
GROUP BY sensor_id, run_id, status
HAVING COUNT(*) >= 5
ORDER BY sensor_id, started_at;
```

`IS DISTINCT FROM` handles `NULL`s correctly, which `<>` does not. That matters when a sensor can report "unknown" instead of on/off.

## Which window frame?

Three frames show up in this family of queries, and mixing them up produces subtle bugs:

- **`ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW`** — cumulative over physical rows. This is what you want for the island counter.
- **`RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW`** — cumulative over the ordering value. With duplicate dates, all peers are included at once; that can be right for running totals by day, wrong for numbering.
- **`ROWS BETWEEN 1 PRECEDING AND CURRENT ROW`** — a sliding pair; useful for comparisons but not for island keys.

`ROW_NUMBER()` is unaffected by frame (it always numbers rows), but `SUM(...) OVER (...)` is. Be explicit about `ROWS` whenever the result must be deterministic.

## Performance notes

Window functions need to sort the data by the partition and order keys. That has real cost, but it is usually far cheaper than a correlated subquery per row:

- **Index the partition and order keys** where the planner can use them: `(user_id, login_date)` covers most of the examples above.
- **Filter before windowing.** Restrict to the date range or account set you actually need. A window function over the full history is a full sort.
- **Avoid computing the same window twice.** A CTE or subquery that materialises `rn` once is easier for the planner than repeating the `OVER` clause in several expressions.
- **Look at the plan.** `EXPLAIN (ANALYZE, BUFFERS)` should show a `WindowAgg` over a `Sort`. If you see a nested loop with a subquery instead, the query was rewritten somewhere along the way.

One caution about CTEs: in PostgreSQL 12 and later, CTEs are inlined by default unless they are recursive or marked `MATERIALIZED`. That is usually good for performance, but if a CTE is referenced multiple times and expensive, `WITH x AS MATERIALIZED (...)` can help. Measure both.

## Common mistakes

- **Forgetting duplicates.** A "streak" that counts sessions instead of days is the most common wrong answer.
- **`DENSE_RANK()` where `ROW_NUMBER()` is needed.** Dense rank does not advance on ties, so the date arithmetic no longer collapses consecutive days.
- **Using `<>` with nullable columns.** `NULL <> 'on'` is `NULL`, so the change flag silently becomes `NULL` and the cumulative sum misbehaves.
- **Ordering by a non-unique timestamp.** Two rows with the same timestamp produce a non-deterministic order. Add a tiebreaker column.
- **Grouping by the wrong key.** Always include the entity (`user_id`, `account_id`, `sensor_id`) in both the partition and the final `GROUP BY`; otherwise streaks from different entities merge.

## When not to use this

If the dataset is tiny or the question is one-off, a Python script over a sorted list is perfectly fine. The window-function approach earns its keep when the data is large, the query must run on a schedule, or the logic needs to live next to the rest of the warehouse SQL.

It is also worth checking whether your warehouse has a built-in function for this. Some platforms ship sessionisation or streak helpers, and a native implementation may be faster. The technique is still worth knowing, because most platforms do not.

## Conclusion

Gaps and islands look intimidating until you see the two-step pattern: **number or flag**, then **cumulatively group**. Date arithmetic handles consecutive days; a tolerance flag handles irregular gaps; a change flag handles state runs.

The results are compact, reviewable SQL — and they run on any engine with window functions, from PostgreSQL to Snowflake to Spark SQL.
