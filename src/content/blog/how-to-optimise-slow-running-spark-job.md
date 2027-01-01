---
title: "How do you optimise a slow-running Spark job?"
description: "A practical Databricks interview guide to diagnosing slow Spark jobs with Spark UI, query plans, shuffle metrics, join strategies, partition tuning, and Delta Lake optimisation."
pubDate: 2027-01-01
publishedAt: '2027-01-01T08:53:00+05:45'
category: "Apache Spark & PySpark"
tags:
  - Databricks
  - Apache Spark
  - PySpark
  - Performance Optimization
  - Interview Preparation
author: Gobinda Prasad Jamakatel
sources:
  - title: "Apache Spark — Performance Tuning"
    url: "https://spark.apache.org/docs/latest/sql-performance-tuning.html"
  - title: "Apache Spark — Web UI"
    url: "https://spark.apache.org/docs/latest/web-ui.html"
  - title: "Databricks — Spark UI guide"
    url: "https://docs.databricks.com/aws/en/optimizations/spark-ui-guide"
  - title: "Databricks — Optimise data file layout"
    url: "https://docs.databricks.com/aws/en/delta/optimize"
---

A Spark job that used to finish in 15 minutes now takes 90 minutes. Should you increase the cluster size, add more partitions, or rewrite the transformations?

**Short answer:** Do not start by changing the cluster. First identify where the time is being spent. Use the Spark UI and the physical query plan to determine whether the bottleneck is data reading, shuffle, skew, spilling, an inefficient join, or writing small files. Then make one targeted change at a time and compare the results.

This is a strong Databricks Data Engineer interview question because it tests your ability to troubleshoot a distributed workload systematically, not just list Spark configuration settings.

## 1. Start with Spark UI, not guesswork

The Spark UI is the first place I would investigate. Open the completed or running job and inspect the Jobs, Stages, SQL, and Executors views.

Focus on these metrics:

| Metric | What it can reveal |
| --- | --- |
| Task duration | Whether a stage has a few unusually slow tasks |
| Shuffle read/write | How much data is being redistributed |
| Memory and disk spill | Whether intermediate data is exceeding available execution memory |
| Input size | Whether the job is reading more data than expected |
| GC time | Whether executors spend too much time cleaning up memory |
| Failed tasks | Whether resource pressure or data-specific errors are causing retries |
| Executor utilisation | Whether CPU and memory resources are being used effectively |

For example, imagine a stage has 200 tasks. Most finish in 10 seconds, but one takes five minutes. That pattern suggests a straggler task. Data skew is one possible cause, but I would verify it by comparing task input sizes, shuffle metrics, and the distribution of the relevant key. A slow task can also be caused by uneven file sizes, remote I/O, garbage collection, or executor contention.

Use the SQL tab to inspect the query details and the stage page to compare task-level metrics. Avoid assuming that every slow stage is a shuffle problem.

## 2. Inspect the physical execution plan

Before rewriting transformations, inspect what Spark intends to execute:

```python
df.explain("formatted")
```

Look for expensive or unexpected operators, such as:

- `Exchange`: data redistribution, commonly associated with shuffle.
- `SortMergeJoin`: a join strategy that generally requires both sides to be partitioned and sorted by the join key.
- `BroadcastHashJoin`: a join strategy that broadcasts one side to the executors.
- `Sort`: sorting work that may be expensive for large datasets.
- Repeated scans or exchanges: possible signs of duplicated work.

The plan helps explain *why* a query is expensive. The Spark UI then shows how that plan performed at runtime. Use both; neither gives the complete picture alone.

## 3. Reduce the amount of data read

One of the simplest optimisations is to avoid reading data that the job does not need.

**Apply filters early.** Filter on columns that allow partition pruning or data skipping, where applicable.

**Select only required columns.** Columnar formats such as Parquet and Delta allow Spark to read selected columns instead of loading every column.

**Use efficient storage formats.** For analytical workloads, prefer Parquet or Delta over repeatedly parsing raw CSV or JSON files.

Example:

```python
from pyspark.sql import functions as F

orders = (
    spark.read.format("delta")
    .table("sales.orders")
    .where(F.col("order_date") >= F.lit("2026-10-01"))
    .select("order_id", "customer_id", "order_date", "amount")
)
```

This reduces the rows and columns flowing into later transformations. Confirm that the filter matches the table's layout and that the query plan actually benefits from pruning.

## 4. Choose an efficient join strategy

Joins can be expensive when Spark has to shuffle large datasets across the cluster.

Suppose you have a 200 GB transaction table and a 5 MB customer dimension. A broadcast join may be more efficient than shuffling both sides:

```python
from pyspark.sql.functions import broadcast

result = transactions.join(
    broadcast(customers),
    on="customer_id",
    how="left"
)
```

Broadcasting sends the small relation to the executors so the large relation does not need to be shuffled for that join.

However, do not broadcast a table just because it has fewer rows. Check its actual size and whether it fits comfortably in executor memory. A broadcast hint can cause memory pressure or failures if the relation is larger than expected. When the size is uncertain, inspect the plan and let Spark's optimiser choose.

Also check whether the join keys have compatible types, whether the join condition is correct, and whether duplicate keys on the dimension side are multiplying rows unexpectedly.

## 5. Investigate data skew and shuffle

A shuffle redistributes data between partitions. Joins, aggregations, and distinct operations can trigger shuffles. They are sometimes necessary, but moving large amounts of data across executors adds network, disk, and CPU overhead.

Data skew occurs when a small number of keys account for a disproportionate share of the records. Those keys can create oversized partitions and a few very slow tasks.

How I would investigate it:

1. Compare median and maximum task duration in the slow stage.
2. Compare shuffle read and input size across tasks.
3. Identify whether a small number of keys dominate the data.
4. Check whether the physical plan contains an expensive exchange or join.

Possible solutions include:

- Enable and use Adaptive Query Execution (AQE).
- Use a broadcast join when one side is genuinely small.
- Filter or aggregate before the shuffle when the business logic allows it.
- Apply salting for a small number of known hot keys when AQE is insufficient.
- Revisit the join or aggregation design if the skew is caused by the data model.

Salting is not a universal fix. It adds complexity and can increase the size of the other side of a join, so use it only after measuring the skew.

## 6. Tune partitions and use AQE

Too few partitions can create large tasks and limit parallelism. Too many tiny partitions increase scheduling overhead and can produce many small output files.

There is no single ideal partition count for every workload. Consider input size, row width, available executor cores, shuffle volume, and task duration. Measure the result rather than relying on a fixed number.

Use `repartition()` when you need to redistribute data; it generally causes a shuffle. Use `coalesce()` when reducing the partition count without requiring a full redistribution is appropriate. Remember that coalescing can leave partitions uneven.

Adaptive Query Execution can improve Spark SQL plans using runtime statistics. Depending on the query and configuration, AQE can:

- Coalesce small shuffle partitions.
- Convert certain sort-merge joins to broadcast joins.
- Split skewed shuffle partitions for supported joins.

Check the effective configuration rather than assuming it is enabled:

```python
spark.conf.get("spark.sql.adaptive.enabled")
```

On modern Spark and Databricks runtimes, AQE is commonly enabled by default, but configuration and runtime behaviour can vary.

## 7. Check memory pressure, caching, and Python UDFs

If tasks spill heavily or executors spend substantial time in garbage collection, investigate memory pressure and partition sizes. Increasing memory may help in some cases, but first check whether a large aggregation, join, cache, or skewed partition is creating unnecessary pressure.

Cache a DataFrame only when it is reused across multiple actions and the saved recomputation cost justifies the memory use:

```python
reusable_df = transformed_df.persist()

# Reuse reusable_df in multiple downstream operations.

reusable_df.unpersist()
```

Avoid caching a one-time intermediate result without a clear benefit. It can compete with joins and aggregations for executor memory.

Prefer built-in Spark SQL functions over Python UDFs when possible. Built-in expressions can be optimised by Spark's engine and avoid some Python serialization and execution overhead. If a UDF is necessary, benchmark it with representative data.

## 8. Optimise Delta Lake reads and writes

A job can also spend significant time writing its output. Many tiny files increase file-listing and metadata overhead and can make downstream reads slower.

For a Delta table, consider:

- Using `OPTIMIZE` to compact small files.
- Using liquid clustering for supported workloads where query patterns and data layout benefit from it.
- Avoiding high-cardinality directory partitioning that creates many tiny partitions.
- Writing only the required data instead of repeatedly overwriting large tables.
- Checking whether the output partition count is appropriate for the write volume.

Example:

```sql
OPTIMIZE analytics.fact_orders;
```

For a table configured for liquid clustering, clustering columns are defined as part of the table design and file layout is maintained through supported optimisation operations. Do not combine liquid clustering and traditional partitioning as if they were interchangeable strategies; choose the layout supported by the table and workload.

## 9. A practical troubleshooting sequence

For a production job that has become slower, I would follow this order:

| Step | What I check | What I am trying to establish |
| --- | --- | --- |
| 1 | Input volume and file count | Did the workload or source layout change? |
| 2 | Spark UI and SQL query details | Which job, stage, or operator is slow? |
| 3 | Task-level metrics | Is the workload skewed or are tasks spilling? |
| 4 | Physical plan | Are there unnecessary scans, exchanges, or expensive joins? |
| 5 | Join and transformation logic | Can I reduce data or choose a better strategy? |
| 6 | Partitions and AQE | Is parallelism appropriate and is adaptive optimisation helping? |
| 7 | Delta write layout | Are small files or poor clustering slowing reads and writes? |
| 8 | Cluster metrics | Is there a genuine CPU, memory, or I/O capacity constraint? |

Change one thing at a time and compare execution time, shuffle volume, spill, task distribution, and cost. If the job is still resource-bound after query and data-layout issues are addressed, then test a different cluster size or instance type.

## 10. Interview-ready answer

**Interviewer: How do you optimise a slow-running Spark job?**

A concise answer could be:

"I start by analysing the Spark UI to identify the slow stages and inspect task duration, shuffle read and write, spill, input size, and executor utilisation. Then I inspect the physical execution plan using `explain('formatted')` to understand the joins, exchanges, and scans.

Based on the bottleneck, I optimise data reading through early filtering, column pruning, and partition pruning. I review join strategies and use broadcast joins when one side is sufficiently small. If I identify data skew, I consider AQE or salting for known hot keys. I also review partition counts, avoid unnecessary shuffles and Python UDFs, and optimise Delta file layout where small files are affecting performance.

Finally, I compare the job's execution time and resource metrics before and after each change. I increase cluster resources only when the evidence shows that the workload genuinely needs more capacity."

## Follow-up questions to practise

1. How do you identify data skew using Spark UI?
2. What is the difference between memory spill and disk spill?
3. How does AQE optimise a Spark job?
4. When can a broadcast join make performance worse?
5. What is the difference between repartition and coalesce?
6. How do you identify unnecessary shuffle operations?
7. Why are built-in Spark functions generally preferable to Python UDFs?
8. How do you troubleshoot executor out-of-memory errors?
9. What is the small-file problem in Delta Lake?
10. When would you scale up a cluster instead of changing the query?

## Final takeaway

The most important interview point is this: **performance optimisation starts with measurement, not configuration changes.** A good Spark engineer identifies the bottleneck, applies a targeted optimisation, and validates the improvement with runtime metrics.
