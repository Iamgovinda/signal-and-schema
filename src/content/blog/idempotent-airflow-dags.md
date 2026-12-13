---
title: "Idempotent Airflow DAGs: Designing Pipelines You Can Safely Re-run"
description: "Retries, backfills, and manual reruns only work if your tasks can run twice without corrupting data. Here is a practical blueprint for idempotent Airflow pipelines."
pubDate: 2026-12-11
category: "Apache Airflow"
tags: ["Airflow", "Data Engineering", "Idempotency", "Orchestration"]
sources:
  - title: "Apache Airflow — Best Practices"
    url: "https://airflow.apache.org/docs/apache-airflow/stable/best-practices.html"
  - title: "Apache Airflow — DAGs"
    url: "https://airflow.apache.org/docs/apache-airflow/stable/core-concepts/dags.html"
  - title: "Apache Airflow — Task Instances and Data Intervals"
    url: "https://airflow.apache.org/docs/apache-airflow/stable/core-concepts/taskinstance.html"
---

The first time a pipeline fails at 2 a.m., someone clicks "Clear" on the failed task and goes back to sleep. The next morning the table has twice as many rows as it should. The pipeline did not fail twice — the write was never safe to repeat.

Idempotency is the property that running the same task twice, for the same logical interval, produces the same final state. In Airflow it is the difference between a DAG you can operate and a DAG you are afraid to touch. This article is a working blueprint for getting there.

## Why "re-run" is the normal case, not the exception

Airflow's execution model assumes reruns will happen:

- **Retries** are built into every task (`retries`, `retry_delay`).
- **Backfills** replay historical intervals on purpose.
- **Clear and re-run** is the standard recovery action after a bug fix.
- **Catchup** processes every interval since the DAG's start date.

If a task writes data non-idempotently, every one of those features becomes a data corruption vector. The orchestrator cannot protect you; it only knows whether a task exited zero.

## An idempotency checklist for a task

Before writing the operator, answer four questions:

1. **What is the unit of work?** One data interval — usually a day or an hour — not "whatever is in the source right now".
2. **What is the target?** A partition, a table range, or a key set that the write fully replaces.
3. **How do I delete the old version?** `INSERT OVERWRITE`, `DELETE` + `INSERT`, or `MERGE`.
4. **How do I know it worked?** A row count or a checksum check that fails loudly if the write did not land.

If any answer is "the task just appends and we hope", the task is not idempotent.

## Pattern 1: Partition overwrite instead of append

The simplest safe write replaces exactly the partition that belongs to the run's logical date:

```python
from airflow.decorators import task
from airflow.models import DAG
from pendulum import datetime
import pandas as pd

with DAG(
    dag_id="daily_orders_snapshot",
    start_date=datetime(2026, 1, 1, tz="UTC"),
    schedule="@daily",
    catchup=True,
    max_active_runs=1,
    default_args={"retries": 2, "retry_delay": 300},
) as dag:

    @task
    def build_snapshot(ds: str, **context):
        logical_date = context["logical_date"]
        frame = extract_orders(logical_date)

        # The write is scoped to a single partition derived from the run.
        write_parquet(
            frame,
            path=f"s3://warehouse/orders/snapshot_date={ds}/",
            mode="overwrite",
        )

    build_snapshot()
```

Two details matter here. The partition comes from `ds` (the logical date), not from `datetime.now()`. And the write mode replaces the whole partition rather than appending to it. Running this task ten times leaves exactly one day's worth of data.

> If your target cannot overwrite a partition, make the task write to a staging location and swap it into place as a separate, atomic step. Never leave a half-written partition visible to readers.

## Pattern 2: MERGE for mutable dimensions

Not every table is append-only. Customer dimensions change, and a daily job may need to upsert the latest state. The safe operation is a keyed `MERGE`, with the source limited to the current interval:

```sql
MERGE INTO warehouse.dim_customer AS target
USING (
    SELECT
        customer_id,
        name,
        email,
        segment,
        updated_at
    FROM staging.customer_changes
    WHERE change_date = '{{ ds }}'
) AS source
ON target.customer_id = source.customer_id
WHEN MATCHED AND source.updated_at > target.updated_at THEN UPDATE SET
    name = source.name,
    email = source.email,
    segment = source.segment,
    updated_at = source.updated_at
WHEN NOT MATCHED THEN INSERT (
    customer_id, name, email, segment, updated_at
) VALUES (
    source.customer_id, source.name, source.email, source.segment, source.updated_at
);
```

MERGE is idempotent only when the source is deterministic for the interval and the update condition is monotonic (`source.updated_at > target.updated_at`). Without that guard, replaying an old interval can overwrite newer data.

## Pattern 3: Delete-and-insert windows

Some warehouses handle `MERGE` poorly at high volume, or the transformation is easier to express as a full recomputation. In that case, wrap the delete and insert in a single transaction:

```python
@task
def rebuild_daily_aggregate(ds: str):
    with warehouse.transaction() as tx:
        tx.execute("DELETE FROM mart.sales_daily WHERE order_date = %s", (ds,))
        tx.execute(
            """
            INSERT INTO mart.sales_daily (order_date, region, orders, revenue)
            SELECT order_date, region, COUNT(*), SUM(amount)
            FROM silver.orders
            WHERE order_date = %s
            GROUP BY order_date, region
            """,
            (ds,),
        )
```

The transaction is the important part. A failure between the delete and the insert must roll back to the previous state, not leave the day empty.

## Pattern 4: A separate, idempotent publish step

A pattern that pays off in larger DAGs is to separate **compute** from **publish**:

- Compute writes a versioned artifact: `s3://staging/orders/2026-12-11/run_id=.../`.
- Publish validates the artifact and moves it into the serving path.
- A metadata table records the published version per partition.

The publish step can be retried independently, and readers only ever see complete artifacts. It also gives you a natural place to add a quality gate.

## Make the logical date the source of truth

The most common source of non-idempotency is `datetime.now()` inside a task. It makes the same task produce different results on every run, which breaks retries and backfills.

Use the Airflow context:

```python
@task
def extract(ds: str | None = None, logical_date=None):
    # `ds` is the logical date as YYYY-MM-DD
    target_day = ds or logical_date.date().isoformat()
    ...
```

For data interval semantics, Airflow 2.2+ exposes `data_interval_start` and `data_interval_end`, which are less ambiguous than `execution_date`:

```python
@task
def process(**context):
    start = context["data_interval_start"]
    end = context["data_interval_end"]
    # Process [start, end), never "today".
```

Prefer operators or decorators that inject these values; avoid reading the wall clock at all.

## Design DAGs so a rerun is cheap

Idempotency is easier when tasks are small and independent:

- **One task, one unit of work.** A task that loads five tables makes partial failure and partial retry much harder to reason about.
- **`max_active_runs=1`** for pipelines that touch the same partition. Concurrent runs racing on the same target is a classic source of duplicates.
- **Avoid cross-task state in XCom.** Passing a 2 GB DataFrame through XCom is an anti-pattern; pass a path or a key.
- **Put retries on transient failures, not logic errors.** Retrying a `KeyError` three times just delays the alert.
- **Use sensors with timeouts and `mode="reschedule"`.** A sensor holding a worker slot for six hours is a capacity problem, not an idempotency problem, but it will be the reason your run overlaps with the next one.

## Test idempotency explicitly

The test that catches most problems is embarrassingly simple: **run the task twice and compare the table.**

```python
def test_daily_load_is_idempotent(warehouse, ds="2026-12-11"):
    run_task("build_snapshot", ds=ds)
    first = warehouse.query("SELECT * FROM mart.sales_daily WHERE order_date = %s ORDER BY region", (ds,))

    run_task("build_snapshot", ds=ds)
    second = warehouse.query("SELECT * FROM mart.sales_daily WHERE order_date = %s ORDER BY region", (ds,))

    assert first == second
```

Add a second assertion for the adjacent partition to catch accidental "delete everything" writes. In CI, run this against a small, disposable schema.

## Common mistakes

- **Appending to a table with no partition key.** The first rerun creates duplicates and the table is now untrustworthy.
- **Using `INSERT OVERWRITE` on a whole table when you meant one partition.** On Hive-style tables this can wipe history.
- **Trusting `catchup=False` as a safety mechanism.** It only changes scheduling; manual clears still replay intervals.
- **Letting a task read uncommitted data from another run.** Use `depends_on_past` or dataset scheduling where the ordering genuinely matters.
- **Not recording what a run published.** A small `pipeline_runs` table with interval, run id, and row counts makes debugging and reconciliation far easier.

## Conclusion

Idempotency is not an Airflow feature you enable; it is a property of the write path you design. Scoped deletes, keyed merges, deterministic inputs, and a test that runs the task twice will prevent the majority of production incidents.

The payoff is operational confidence. When a task fails at 2 a.m., the fix should be "clear it and let it run again" — not "wake up the person who knows what the table looked like before".
