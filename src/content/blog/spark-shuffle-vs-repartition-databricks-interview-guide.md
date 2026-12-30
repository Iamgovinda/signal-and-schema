---
title: Spark Shuffle vs Repartition: How to Balance Data Movement and Parallelism
description: A practical, interview-ready guide to Spark partitions, shuffling, repartition, coalesce, AQE, data skew, and how to optimize Databricks jobs with real examples.
pubDate: 2026-12-30
publishedAt: '2026-12-30T15:20:00+05:45'
category: data-engineering
tags:
- Apache Spark
- Databricks
- PySpark
- Performance Optimization
- Interview Preparation
author: Gobinda Prasad Jamakatel
---

When working with large datasets in Databricks, you will often hear two terms: **shuffle** and **repartition**. They are connected, but they do not mean the same thing. Understanding the difference helps you write faster Spark jobs and answer an important data engineering interview question with confidence.

Let's use a simple example: a healthcare system has 100 million claim records. We need to process the records, join them with pharmacy information, and calculate total claims by pharmacy.

The goal is not to eliminate every shuffle. Some operations need data to move between partitions. The goal is to avoid **unnecessary data movement** while keeping enough parallelism to use the cluster efficiently.

## 1. What is a partition?

A partition is a logical chunk of a Spark dataset. Spark can process different partitions in parallel.

Imagine dividing 100 million claim records into 10 partitions. If the records are evenly distributed, each partition contains around 10 million records.

![A dataset split into ten partitions for parallel processing](/signal-and-schema/images/spark-partitions.svg)

Spark schedules tasks to process partitions. A task processes one partition at a time. Executors run tasks using their available CPU cores.

A useful interview detail: **partitions are not the same as worker nodes**. A cluster with eight workers does not mean a dataset must have exactly eight partitions. Spark can process many partitions across the available cores, usually in multiple waves.

More partitions can create more parallelism, but too many tiny partitions add task scheduling and file-management overhead. Too few large partitions can leave resources idle and make individual tasks slow.

## 2. What is a shuffle?

Now imagine the claim records are spread across partitions, and you run:

```python
df.groupBy("pharmacy_id").sum("claim_amount")
```

The same pharmacy may have records in many different partitions. To calculate a correct total for each pharmacy, Spark needs to bring records with the same key together.

That redistribution is called a **shuffle**.

![Records moving between Spark partitions so matching keys are grouped](/signal-and-schema/images/spark-shuffle.svg)

A shuffle can involve:

- Writing intermediate shuffle data on the executors.
- Transferring data across the network.
- Reading the shuffled data in the next stage.
- Sorting or merging data, depending on the operation.

That is why a shuffle can be expensive. It uses network, disk, CPU, and memory resources.

But a shuffle is not automatically bad. Operations such as large joins, group-by aggregations, and distinct often need data redistribution. Spark may also perform partial aggregation before the shuffle, reducing how much data needs to move.

**Interview answer:** A shuffle is the redistribution of data across partitions, usually across executors, so that records can be processed together by key. It is expensive because it may involve network transfer and disk I/O.

## 3. What does repartition do?

Suppose the dataset currently has 10 partitions, but after checking the job you find that they are too large for the workload and the cluster has enough available parallelism.

You can request 100 partitions:

```python
df = df.repartition(100)
```

Spark redistributes the records into 100 partitions. This generally causes a full shuffle.

Think of it like taking papers from 10 desks and redistributing them across 100 desks. The work of moving the papers has a cost, but each desk may now have a smaller pile to process.

You can also repartition by a column:

```python
df = df.repartition(100, "pharmacy_id")
```

This uses the column to determine how records are distributed. Rows with the same key are assigned to the same hash partition, subject to Spark's partitioning behavior.

Use this only when the resulting distribution helps a later operation. Repartitioning by a highly skewed key does not magically remove skew: a very common key can still send a large amount of data to one partition.

## 4. What about coalesce?

If a transformation leaves you with 100 partitions but you want to reduce the count to 20, you could use:

```python
df = df.coalesce(20)
```

Unlike repartition, coalesce usually reduces partitions without a full shuffle. It combines existing partitions, so it can be cheaper.

There is a trade-off: the resulting partitions may be uneven. One task could receive much more data than another.

| Operation | Typical use | Data movement |
| --- | --- | --- |
| `repartition(n)` | Increase or decrease partition count | Full shuffle |
| `repartition(n, "key")` | Redistribute by a key | Full shuffle |
| `coalesce(n)` | Reduce partition count | Usually avoids a full shuffle |

A simple rule: use repartition when you need redistribution; consider coalesce when you only need fewer partitions and the existing distribution is acceptable.

## 5. How do you balance shuffle and repartition in a real job?

There is no universal best partition count. The right choice depends on data size, row width, cluster resources, the operation, and how evenly the data is distributed.

A sensible approach is:

1. **Start without extra repartition calls.** Spark already creates partitions when it reads data and plans operations.
2. **Identify the expensive stage.** Use the Spark UI to inspect task duration, shuffle read/write, spill, and partition sizes.
3. **Check for skew.** If a few tasks take much longer than the rest, investigate whether some keys contain far more records.
4. **Choose the right join strategy.** If one side is small enough, a broadcast join may avoid shuffling the large side.
5. **Let AQE help.** Adaptive Query Execution can coalesce small shuffle partitions and handle some skewed joins based on runtime statistics.
6. **Repartition only when measurements support it.** A repartition that adds one shuffle but improves a later stage may help; an unnecessary one simply adds work.
7. **Check the physical plan.** Use `explain("formatted")` and look for exchanges and join strategies.

For example:

```python
# Inspect the plan before changing partition counts
df.explain("formatted")

# Only after measuring and identifying a need:
balanced_df = df.repartition(100, "pharmacy_id")
```

Do not assume that repartitioning both sides of a join will remove the join shuffle. Spark's optimizer chooses the physical plan, and whether existing partitioning can be reused depends on the plan, expressions, and partitioning compatibility.

## 6. Understand AQE before manually tuning everything

Databricks uses Spark SQL optimizations, including Adaptive Query Execution (AQE). AQE can revise parts of a query plan while the query is running, using runtime statistics.

Depending on the operation and configuration, AQE can:

- Coalesce small shuffle partitions.
- Change certain sort-merge joins to broadcast joins.
- Optimize skewed sort-merge joins by splitting skewed partitions.

This means a manually selected shuffle partition count may not be the final partition count used by the adaptive plan.

AQE is helpful, but it is not a replacement for understanding the workload. It cannot make every skewed key disappear, and it cannot rescue a poor data model or an unnecessarily expensive transformation.

## 7. Do not confuse Spark partitions with Delta table partitions

This distinction is especially important in Databricks interviews.

These two operations are different:

```python
# Execution-time repartitioning in Spark
df = df.repartition(100)

# Directory/file partitioning when writing a table
df.write.format("delta").partitionBy("business_date").save(path)
```

The first controls how Spark distributes data for processing. The second organizes data into partition directories by column values to support data skipping and query pruning.

A table partition column should usually have a sensible number of distinct values. Partitioning a table by a highly unique field, such as claim_id, can create a large number of tiny directories and files.

Also, calling `repartition(100)` does not guarantee exactly 100 output files. File counts depend on the write plan, partition columns, task behavior, and other settings.

## 8. A quick interview scenario

**Interviewer:** You have 100 million records in 10 partitions. Your cluster has eight worker nodes. Would you immediately call `repartition(100)`?

**A strong answer:**

"No, I would first inspect the workload. Ten partitions may be too few, but the number of worker nodes alone does not tell me the correct partition count. I would check task parallelism, partition sizes, CPU utilization, shuffle metrics, and whether some partitions are skewed. If the tasks are too large and the cluster is underutilized, I could test repartitioning to increase parallelism. But repartition itself causes a shuffle, so I would compare the execution time and shuffle cost before keeping the change. I would also check whether AQE can coalesce or optimize shuffle partitions automatically."

### More interview questions to practise

**Q: Is shuffle always bad?**

No. It is often necessary for joins and aggregations. The goal is to reduce unnecessary shuffle, not remove all shuffle.

**Q: What is the difference between repartition and coalesce?**

Repartition redistributes data and generally causes a full shuffle. Coalesce usually reduces partitions without a full shuffle, but can create uneven partition sizes.

**Q: How do you identify a shuffle in Spark?**

Inspect the physical plan with `explain("formatted")` and use the Spark UI. Operators such as `Exchange` indicate data redistribution. The Spark UI shows shuffle read/write, spill, and task-level timing.

**Q: What is data skew?**

Data skew happens when some partitions contain much more data than others. A few tasks then take much longer, delaying the whole stage. Possible solutions include AQE skew-join handling, better key distribution, salting in suitable cases, or changing the join strategy.

**Q: Does increasing partitions always improve performance?**

No. It can increase parallelism, but too many small partitions add scheduling and I/O overhead. The best number should be measured for the workload.

## Final takeaway

Remember these three ideas:

- **Partitioning** divides data into chunks that Spark can process in parallel.
- **Shuffling** moves records between partitions so related data can be processed together.
- **Repartitioning** deliberately redistributes data and generally triggers a shuffle.

The best Spark engineer is not the one who adds `repartition()` everywhere. It is the one who understands where data moves, why it moves, and whether that movement is worth its cost.

For interviews, explain the trade-off clearly: **parallelism can improve performance, but creating parallelism through a shuffle also has a cost. Measure the job, inspect the plan, and tune only where the evidence points.**
