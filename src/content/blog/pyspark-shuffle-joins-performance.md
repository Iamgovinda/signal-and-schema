---
title: "Why Your PySpark Joins Get Slower Every Month (and How to Fix the Shuffle)"
description: "A practical guide to diagnosing and taming shuffle costs in PySpark: partition sizing, adaptive query execution, skew, and broadcast joins with real examples."
pubDate: 2026-12-12
category: "Apache Spark & PySpark"
tags: ["PySpark", "Performance", "Shuffle", "Data Engineering"]
featured: true
sources:
  - title: "Apache Spark — Performance Tuning"
    url: "https://spark.apache.org/docs/latest/sql-performance-tuning.html"
  - title: "Apache Spark — RDD Programming Guide: Shuffle Operations"
    url: "https://spark.apache.org/docs/latest/rdd-programming-guide.html#shuffle-operations"
  - title: "Apache Spark — SQL Adaptive Query Execution"
    url: "https://spark.apache.org/docs/latest/sql-performance-tuning.html#adaptive-query-execution"
---

A join that took four minutes in January takes twenty in June. Nothing in the code changed. What changed is the data: one dimension table grew from 40 MB to 600 MB, a new tenant arrived with 90% of the fact rows, and the cluster is now spending most of its time moving bytes between executors instead of doing useful work.

This is the most common performance story in Spark, and it is almost always about the **shuffle**. In this article I'll walk through what a shuffle actually costs, how to confirm that it is your bottleneck, and the four levers that fix the majority of real-world cases.

## What a shuffle really does

When Spark needs rows with the same key in the same place — for a `groupBy`, a `join`, a `distinct`, or a window function — it has to redistribute data across the cluster. That redistribution is the shuffle:

1. **Map side:** each task writes one file per reducer partition, spilling to local disk if the output does not fit in memory.
2. **Transfer:** reducers fetch their blocks over the network from every map task.
3. **Reduce side:** rows are merged, then handed to the aggregation or join operator.

Everything expensive about Spark lives in that sequence: disk I/O, serialization, network transfer, and a hard barrier where the whole stage must finish before the next one starts. A slow task in the map stage holds up every reducer waiting for it.

The Spark documentation is blunt about the cost: a shuffle "involves disk I/O, data serialization, and network I/O", and it is the main reason wide transformations are much more expensive than narrow ones.

```python
from pyspark.sql import functions as F

orders = spark.read.parquet("s3://lake/silver/orders/")
customers = spark.read.parquet("s3://lake/silver/customers/")

# This join forces both sides through a shuffle (by default).
enriched = orders.join(customers, on="customer_id", how="left")
```

The physical plan tells you exactly which exchange is happening:

```python
enriched.explain("formatted")

# == Physical Plan ==
# AdaptiveSparkPlan isFinalPlan=false
# +- SortMergeJoin [customer_id], [customer_id], LeftOuter
#    :- Sort [customer_id ASC NULLS FIRST], false, 0
#    :  +- Exchange hashpartitioning(customer_id, 200), ENSURE_REQUIREMENTS, ...
#    +- Sort [customer_id ASC NULLS FIRST], false, 0
#       +- Exchange hashpartitioning(customer_id, 200), ENSURE_REQUIREMENTS, ...
```

Two `Exchange` nodes: that is two shuffles. `SortMergeJoin` needs both sides partitioned by the join key, and sorts them. `BroadcastHashJoin` would have avoided the exchange on the large side entirely.

## Step 1: Confirm the shuffle is the problem

Before tuning, look at the evidence. Three places tell the truth:

- **Spark UI → SQL tab:** open the slow query and look for stages dominated by `Shuffle Read` and `Shuffle Write`. If one stage writes 200 GB and the next reads it, you have found the cost centre.
- **Stage detail → Summary Metrics:** compare the median task duration to the max. A max that is ten times the median means skew, not uniform slowness.
- **`explain()`:** count the `Exchange` operators and check the join strategy.

A useful rule of thumb for partition sizing: aim for shuffle partitions that produce roughly **100–200 MB of compressed data each**. Below that you pay scheduling overhead for tiny tasks; far above it you get long tasks, spilling, and expensive retries. Note this is a heuristic, not a guarantee — measure with your own data.

## Step 2: Let adaptive query execution do the obvious work

Adaptive Query Execution (AQE) is enabled by default in Spark 3.2 and later. It re-optimises the plan at runtime using the actual shuffle statistics, which fixes three classic problems automatically:

| Setting | Default | What it does |
| --- | --- | --- |
| `spark.sql.adaptive.enabled` | `true` | Turns AQE on |
| `spark.sql.adaptive.coalescePartitions.enabled` | `true` | Merges small post-shuffle partitions |
| `spark.sql.adaptive.skewJoin.enabled` | `true` | Splits oversized partitions during skew joins |
| `spark.sql.adaptive.advisoryPartitionSizeInBytes` | `64m` | Target size used when coalescing |

If `spark.sql.shuffle.partitions` is still set to the old default of 200 across a 5 TB dataset, AQE will usually coalesce it down to something sane. But AQE cannot rescue a genuinely skewed key, and it cannot turn a sort-merge join into a broadcast join after the fact for an already-materialised exchange.

Check whether AQE is actually active in your environment. Managed platforms and older cluster images sometimes disable it:

```python
spark.conf.get("spark.sql.adaptive.enabled")
# 'true'
```

## Step 3: Fix skew, the silent killer

Skew is the case where one key has millions of rows and the rest have hundreds. Hashing sends all rows for that key to a single partition, so one task does 90% of the work while the rest finish in seconds. The stage takes as long as its slowest task.

Two patterns work well.

**Salting the hot key.** Add a random suffix to the large side and replicate the small side across the salt range:

```python
SALT_BUCKETS = 16

skewed = (
    orders
    .withColumn("salt", (F.rand() * SALT_BUCKETS).cast("int"))
    .withColumn("customer_id_salted", F.concat_ws("_", "customer_id", "salt"))
)

# Replicate the dimension table once per salt value.
dim = spark.range(SALT_BUCKETS).withColumnRenamed("id", "salt")
dim = customers.crossJoin(dim).withColumn(
    "customer_id_salted", F.concat_ws("_", "customer_id", "salt")
)

result = skewed.join(dim, on="customer_id_salted", how="left").drop("salt", "customer_id_salted")
```

This multiplies the small side by the salt factor, which is cheap when the dimension table is small. Do not use salting on two large tables; it will multiply both sides and make things worse.

**Isolating the hot keys.** If a handful of customer IDs dominate, split the query: process normal keys with a regular join and hot keys with a broadcast or a dedicated job. It is less elegant, but it is predictable and easy to explain to whoever is on call.

**Let AQE split them.** For sort-merge joins, `spark.sql.adaptive.skewJoin.enabled` detects partitions that are much larger than the median and splits them into sub-partitions. It is the least invasive option and worth trying before hand-rolled salting.

## Step 4: Broadcast the small side

If one side fits comfortably in executor memory, a broadcast join eliminates the shuffle on the large side entirely. Spark's default threshold is 10 MB (`spark.sql.autoBroadcastJoinThreshold`), which is conservative for modern clusters reading Parquet.

```python
spark.conf.set("spark.sql.autoBroadcastJoinThreshold", str(64 * 1024 * 1024))

# Or be explicit when you know the table is small:
from pyspark.sql.functions import broadcast

enriched = orders.join(broadcast(customers), on="customer_id", how="left")
```

A broadcast hint says "ship this table to every executor". If the table is not actually small, you get driver out-of-memory errors or miserable task startup times. Treat the hint as a statement of fact that the optimizer cannot verify, and verify it yourself:

```python
customers.count()  # row count
spark.read.parquet("s3://lake/silver/customers/").inputFiles()  # file sizes
```

Also watch for the dimension table that *used to* be small. Growth in a supposedly tiny table is the single most common cause of the "it got slower every month" pattern.

## Step 5: Reduce data before you shuffle

The cheapest shuffle is the one that never happens. Push filters down and aggregate before joins whenever the semantics allow it:

```python
# Instead of joining all orders, join only what you need.
recent = (
    orders
    .where(F.col("order_date") >= F.lit("2026-01-01"))
    .select("customer_id", "order_id", "amount")
)
```

A few habits that pay for themselves:

- **Select early.** Dropping unused columns before a join reduces shuffle bytes proportionally. Wide schemas with nested structs are especially expensive to serialize.
- **Filter on partition columns.** If the table is partitioned by `order_date`, a filter lets Spark skip files entirely instead of reading and discarding rows.
- **Avoid `distinct()` as a cleanup tool.** It triggers a full shuffle. If duplicates came from a bad join, fix the join.
- **Cache deliberately.** If the same shuffled DataFrame feeds several actions, persist it once and unpersist it when finished. Caching a DataFrame that is used once just steals memory from the shuffle.

## A diagnostic workflow that scales

When a job is slow, I run the same five checks in order:

1. **Read the plan.** Count exchanges, identify join strategies, look for `CartesianProduct` and unexpected `Sort`.
2. **Look at stage metrics.** Shuffle read/write bytes, spill (memory and disk), and the median-vs-max task duration.
3. **Check partition counts.** Post-shuffle partitions should be roughly 100–200 MB each, and task counts should be a small multiple of available cores.
4. **Check data distribution.** `groupBy(key).count().orderBy(desc("count")).show(20)` on the join key tells you whether skew is structural.
5. **Change one thing.** Re-measure. Spark tuning is full of interactions; two simultaneous changes teach you nothing.

## Common mistakes

- **Hard-coding `spark.sql.shuffle.partitions=200` forever.** It was a reasonable default for a 2016 cluster. Size it from data volume, or let AQE coalesce.
- **Broadcasting without checking size.** A 2 GB "small" table will make your job fail in a confusing way.
- **Blaming Spark for a bad file layout.** Ten thousand tiny Parquet files per partition will make any engine slow. Compact them.
- **Ignoring spill.** Spill metrics are the clearest signal that partitions are too large or the aggregation state does not fit.
- **Tuning before measuring.** The fix for a shuffle-bound job and a CPU-bound job is different. Confirm which one you have.

## Conclusion

Shuffle is where Spark spends most of its money, and most slow joins are one of four things: too many partitions, too few, skew, or a needless shuffle on a table that could have been broadcast. Start with the physical plan and the stage metrics, let AQE handle the routine cases, and only reach for salting when the data distribution demands it.

The habit that matters most is measurement. A twenty-minute job that you understand is easier to improve than a five-minute job you are guessing about.
