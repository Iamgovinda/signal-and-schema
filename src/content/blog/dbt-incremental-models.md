---
title: "Incremental Models in dbt: Strategies, Pitfalls, and a Test-First Approach"
description: "How dbt incremental models actually work, when each strategy is appropriate, and the late-arriving-data traps that make a 'working' model quietly wrong."
pubDate: 2026-12-09
category: "dbt"
tags: ["dbt", "Data Modeling", "SQL", "Testing"]
sources:
  - title: "dbt Docs — Incremental Models"
    url: "https://docs.getdbt.com/docs/build/incremental-models"
  - title: "dbt Docs — About Incremental Strategies"
    url: "https://docs.getdbt.com/docs/build/incremental-strategy"
  - title: "dbt Docs — Data Tests"
    url: "https://docs.getdbt.com/docs/build/data-tests"
---

Incremental models are the first real performance tool most analytics engineers reach for. Instead of rebuilding a two-billion-row table every morning, dbt processes only the new rows and merges them into the existing relation.

They also have a habit of being subtly wrong. The model runs, the tests pass, and the numbers are still off — because the source was late, the unique key was not unique, or the strategy silently replaced a partition.

This article covers how incremental models work, how to choose a strategy, and the testing approach that catches the failures a `unique` test will miss.

## What `is_incremental()` actually does

An incremental model is two queries in one file: a full build for the first run, and an incremental build for subsequent runs.

```sql
{{ config(
    materialized='incremental',
    unique_key='order_id',
    incremental_strategy='merge',
    on_schema_change='append_new_columns'
) }}

SELECT
    order_id,
    customer_id,
    order_date,
    status,
    amount,
    updated_at
FROM {{ ref('stg_orders') }}

{% if is_incremental() %}
WHERE updated_at > (SELECT COALESCE(MAX(updated_at), '1900-01-01') FROM {{ this }})
{% endif %}
```

`is_incremental()` returns `true` when all of the following hold: the target table already exists, the model is not in `--full-refresh` mode, and the model is configured as incremental. The `WHERE` clause is not magic — it is a filter that **you** must make correct.

The default filter above has a known weakness: if a source row arrives late with an older `updated_at`, it is never picked up. We will come back to that.

## Choosing a strategy

dbt supports several strategies, and the right one depends on the adapter and the shape of the data:

| Strategy | How it writes | Good for | Watch out for |
| --- | --- | --- | --- |
| `append` | Inserts new rows only | Immutable event logs | No deduplication; reruns duplicate rows |
| `merge` | Upsert by `unique_key` | Mutable entities, dimensions | Requires a unique key; cost grows with target size |
| `delete+insert` | Deletes matching keys, inserts | Large batches, simpler SQL | Two statements; needs a transaction to be safe |
| `insert_overwrite` | Replaces partitions | Partitioned tables, BigQuery/Spark | Wrong partition spec silently rewrites everything |
| `microbatch` | Processes bounded time batches | Very large time-series facts | Newer; adapter support varies |

Two rules of thumb:

- **Facts with immutable events:** `append` or `insert_overwrite` by date partition.
- **Dimensions or mutable state:** `merge` with a reliable `unique_key`, guarded by an `updated_at` comparison.

Do not choose `append` for a table that gets corrections. Rerunning yesterday's job will double the rows, and the fix requires a full refresh.

## The late-arriving data problem

The single most common incremental bug is the "high-water mark" filter:

```sql
WHERE order_date >= (SELECT MAX(order_date) FROM {{ this }})
```

This is wrong in three ways:

1. It assumes nothing older than the maximum will ever arrive.
2. It re-processes the entire maximum day, which may be fine or may be enormous.
3. It breaks if the target table is empty or the timestamp column is nullable.

A more robust pattern is a **lookback window**:

```sql
{% if is_incremental() %}
WHERE updated_at >= (
    SELECT DATEADD('day', -3, MAX(updated_at)) FROM {{ this }}
)
{% endif %}
```

Processing three extra days is cheap relative to the table size, and it catches most late-arriving corrections. The merge or delete+insert step makes re-processing idempotent. If your source can be late by more than three days, widen the window and document why.

For real correctness, pair the lookback with a source freshness check and a data quality test on the arrival lag. A lookback window is a mitigation, not a guarantee.

## Guarding against duplicate keys

`merge` assumes `unique_key` identifies at most one row in the source. If the source has duplicate keys, the merge behaviour depends on the adapter — some fail, some pick an arbitrary row. Either way, the result is not trustworthy.

Two defences:

**Deduplicate in the model.** Use a window function to keep the latest version per key:

```sql
WITH source AS (
    SELECT * FROM {{ ref('stg_orders') }}
),
deduped AS (
    SELECT *
    FROM source
    QUALIFY ROW_NUMBER() OVER (
        PARTITION BY order_id
        ORDER BY updated_at DESC
    ) = 1
)
SELECT * FROM deduped
{% if is_incremental() %}
WHERE updated_at >= (SELECT DATEADD('day', -3, MAX(updated_at)) FROM {{ this }})
{% endif %}
```

`QUALIFY` is available in Snowflake, BigQuery, Databricks, and DuckDB. On engines without it, wrap the window in a subquery and filter on `rn = 1`.

**Add a test that fails loudly.**

```yaml
models:
  - name: fct_orders
    config:
      materialized: incremental
    columns:
      - name: order_id
        tests:
          - unique
          - not_null
```

That test runs after the model, which is better than nothing but late. If duplicates are possible, also test the staging model before the merge.

## Schema drift

Sources change. A new column appears, a type widens, a column is renamed. Incremental models do not automatically adapt, and the failure mode can be silent.

`on_schema_change` controls the behaviour:

- `ignore` (default): new source columns are dropped, removed columns stay null.
- `append_new_columns`: new columns are added to the target.
- `sync_all_columns`: adds and removes columns to match the model.
- `fail`: the run fails when schemas differ.

For most teams, `append_new_columns` is a reasonable default, with `sync_all_columns` for models where the schema is stable and controlled. `fail` is underrated in regulated environments: a loud failure beats a quiet column mismatch.

Separately, contract your important models:

```yaml
models:
  - name: fct_orders
    config:
      contract:
        enforced: true
    columns:
      - name: order_id
        data_type: string
        constraints:
          - type: not_null
```

A contract makes column additions a deliberate decision rather than an accident.

## Test-first incremental development

Here is the workflow I use, and it has caught more bugs than any amount of code review:

1. **Build the full model first.** Run `dbt run --full-refresh` against a small sample.
2. **Capture a baseline.** Save the row count and a checksum per partition for a few days.
3. **Run incrementally.** Execute the model twice with no source changes. The result must be identical. If it changed, the model is not idempotent.
4. **Insert a late-arriving row.** Backdate an `updated_at` inside the lookback window and rerun. The row should be picked up once, not duplicated.
5. **Delete a source row.** Decide explicitly whether the target should keep it (facts) or remove it (dimensions). Test whichever behaviour you chose.

The comparison can be a simple audit query:

```sql
-- Run before and after the incremental run; the results must match.
SELECT
    order_date,
    COUNT(*) AS rows,
    SUM(amount) AS total_amount,
    COUNT(DISTINCT order_id) AS distinct_orders
FROM {{ ref('fct_orders') }}
WHERE order_date >= DATEADD('day', -7, CURRENT_DATE)
GROUP BY order_date
ORDER BY order_date;
```

For a stronger check, hash the sorted rows per partition. A checksum catches changes that row counts hide.

## Cost and warehouse behaviour

Incremental models are not automatically cheaper. A `merge` on a huge table with a non-clustered key can scan and rewrite more data than a well-partitioned full rebuild.

- **Cluster or partition on the key used by the merge.** Snowflake `cluster_by`, BigQuery `partition_by`, Databricks `liquid_clustered_by`.
- **Prefer partition replacement for facts.** `insert_overwrite` on a date partition is usually the cheapest correct strategy.
- **Watch the `--full-refresh` cost.** It is your recovery path; make sure it finishes before the next scheduled run.
- **Set a sensible `on_schema_change`** so a harmless source change does not force a full refresh at 3 a.m.

Also be explicit about resources in the model config where the adapter supports it (Snowflake `snowflake_warehouse`, BigQuery `partition_by`), so a heavy incremental run does not use the same warehouse as a dashboard query.

## Common mistakes

- **Using `created_at` as the incremental filter for a mutable table.** Updates are invisible; use `updated_at` and a lookback.
- **A `unique_key` that is not actually unique.** Test it at the source, not only on the final model.
- **Filtering the full-refresh branch too.** The `is_incremental()` guard must wrap the filter, or the first build silently loads a partial history.
- **Assuming `append` is idempotent.** It is not. Reruns duplicate; recover with a full refresh or a delete window.
- **Forgetting that tests run after the write.** If a test fails, the bad data is already in the table. Use `store_failures` and a post-run gate for critical models.
- **Never running a full refresh in CI.** The path you rely on during an incident is the path you test least.

## Conclusion

Incremental models are a contract between you and the warehouse: "only these rows changed, and the write can be repeated safely." The strategy, the filter, and the tests are the three parts of that contract.

Get the unique key right, use a lookback window for late data, test idempotency explicitly, and choose the strategy based on whether the data is an immutable event or a mutable entity. Do that, and incremental models become a reliable performance tool instead of a source of quiet inconsistencies.
