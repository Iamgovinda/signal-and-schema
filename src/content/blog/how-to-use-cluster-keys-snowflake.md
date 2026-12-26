---
title: How do you decide when to use clustering keys in Snowflake?
description: Learn practical criteria for adding a clustering key to a Snowflake table, see cost trade‑offs, and get a concise
  example of a well‑chosen key.
pubDate: 2026-12-26
publishedAt: '2026-12-26T13:00:40+00:00'
category: Snowflake
tags:
- Snowflake
- Clustering Keys
- Performance
- Data Modeling
author: Gobinda Prasad Jamakatel
sources:
- title: Clustering Keys & Clustered Tables ¶
  url: https://docs.snowflake.com/en/user-guide/tables-clustering-keys
- title: Overview of warehouses ¶
  url: https://docs.snowflake.com/en/user-guide/warehouses-overview
---

Short answer: Add a clustering key when query predicates repeatedly filter on a high‑cardinality column and the benefit of reduced scan size outweighs the extra compute cost of maintaining the key.

### When it makes sense
* **Selective predicates** – Queries that filter on a column (or expression) that narrows rows to a small fraction of the table. The key lets Snowflake prune micro‑partitions, cutting the amount of data scanned.
* **Stable cardinality** – The chosen column should have enough distinct values to spread rows across many micro‑partitions. If the first N characters are identical for all rows, consider using a substring that starts after the common prefix.
* **Low write churn** – Adding a key incurs compute when loading or updating data because Snowflake must reorganize micro‑partitions. Tables that are primarily read‑only or receive bulk loads at off‑peak times are better candidates.

### When to avoid it
* **Broad scans** – If most queries read the whole table, the pruning benefit is negligible, but the maintenance cost remains.
* **Very small tables** – The overhead of reorganizing a few hundred megabytes rarely pays off.
* **High‑frequency inserts/updates** – Continuous streaming workloads can cause the key to be constantly re‑clustered, driving up credit consumption.

### Choosing the right expression
Snowflake limits the total size of a key to 1 KB across all columns (Optima clustering) or 5 bytes per column (Classic). A common pattern is to cluster on a substring of a long identifier:

```sql
CREATE OR REPLACE TABLE orders (
    order_id VARCHAR,
    order_date DATE,
    customer_id VARCHAR
) CLUSTER BY (SUBSTRING(customer_id, 4, 6));
```
The example skips the first three characters that are the same for every row, then uses six characters that provide good cardinality.

### Cost considerations
Each time the key is rebuilt Snowflake consumes additional compute credits. Credit usage roughly scales with the size of the table and the frequency of data modifications. Multi‑cluster warehouses can absorb the extra load, but they also increase hourly credit spend. Evaluate the net gain by comparing the reduction in scanned bytes (visible in the query profile) against the extra credits shown in the warehouse usage logs.

**Practical takeaway:** Define a key only on columns that frequently appear in selective filters, ensure the expression yields high cardinality, and monitor credit impact after the first few days; if the cost outweighs the performance gain, drop the key.
