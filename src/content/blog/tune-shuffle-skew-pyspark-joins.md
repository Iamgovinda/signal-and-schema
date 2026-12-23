---
title: How do you tune shuffle partitions and handle data skew in PySpark joins?
description: Learn practical steps to adjust shuffle partition counts, enable Adaptive Query Execution, and mitigate skewed
  keys when joining DataFrames in PySpark.
pubDate: 2026-12-23
publishedAt: '2026-12-23T13:47:28+00:00'
category: Apache Spark & PySpark
tags:
- Shuffle Tuning
- Data Skew
- PySpark Joins
author: Gobinda Prasad Jamakatel
sources:
- title: Performance Tuning
  url: https://spark.apache.org/docs/latest/sql-performance-tuning.html
- title: RDD Programming Guide
  url: https://spark.apache.org/docs/latest/rdd-programming-guide.html
---

Short answer: Enable Adaptive Query Execution, let Spark coalesce or split shuffle partitions automatically, and apply skew‑handling hints or rebalance the data for hot keys.

**Enable AQE and let Spark pick the right number of partitions**

```python
spark.conf.set("spark.sql.adaptive.enabled", "true")
# Start with a large initial number; AQE will shrink it if possible
spark.conf.set("spark.sql.adaptive.coalescePartitions.enabled", "true")
spark.conf.set("spark.sql.adaptive.coalescePartitions.initialPartitionNum", "200")
```

When both flags are true, Spark examines map‑output statistics and merges small post‑shuffle partitions. You no longer need to guess the optimal `spark.sql.shuffle.partitions` value. This behaviour is described in the Spark performance‑tuning guide【1】.

**Detect and split skewed partitions**

If a key appears far more often than others, the shuffle will create a large partition that slows the join. AQE can split such partitions automatically:

```python
spark.conf.set("spark.sql.adaptive.skewJoin.enabled", "true")
```

The engine will create extra small tasks for the hot key, reducing the tail latency. The same guide notes the *splitting skewed shuffle partitions* feature as part of AQE【1】.

**Manual skew hints**

When AQE is not available (e.g., older Spark versions) you can add a hint to the join:

```python
left_df.join(
    broadcast(right_df), "id", "inner"
).hint("skew", "id")
```

The hint tells the planner to treat the `id` column as skewed and to use a map‑side join for that key.

**Re‑partition hot keys**

Another practical trick is to pre‑shuffle the hot key using a custom partitioner:

```python
from pyspark.sql.functions import col, spark_partition_id

# Add a random suffix to the hot key to spread it
balanced = df.withColumn(
    "skew_key", concat(col("id"), lit("_"), (rand()*10).cast("int"))
).repartition("skew_key")
```

After the join, you can drop the temporary column. This approach mirrors the classic RDD‑level shuffle discussion in the Spark RDD guide【2】.

**Practical takeaway**

Turn on Adaptive Query Execution, let Spark coalesce or split partitions, and use a skew hint or manual re‑partitioning for the few hot keys that still cause imbalance. This combination usually removes the need for manual `spark.sql.shuffle.partitions` tuning and keeps join latency predictable.
