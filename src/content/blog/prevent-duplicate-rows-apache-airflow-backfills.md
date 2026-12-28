---
title: How do you prevent duplicate rows during Apache Airflow backfills?
description: Learn how to avoid duplicate rows during Apache Airflow pipeline backfills by replacing naive insertions with
  safe upsert operations.
pubDate: 2026-12-28
publishedAt: '2026-12-28T16:37:54+00:00'
category: Apache Airflow
tags:
- Apache Airflow
- Data Engineering
- Pipelines
- SQL
author: Gobinda Prasad Jamakatel
sources:
- title: Best Practices
  url: https://airflow.apache.org/docs/apache-airflow/stable/best-practices.html
- title: Dags
  url: https://airflow.apache.org/docs/apache-airflow/stable/core-concepts/dags.html
---

**Short answer:** You prevent duplicate rows during Apache Airflow backfills by ensuring tasks are completely idempotent, specifically by replacing standard `INSERT` statements with `UPSERT` operations during any task re-run. 

### The Risk of Standard Inserts in Backfills
When executing a backfill, Apache Airflow often triggers historical DAG runs across distributed workers using executors like Celery or Kubernetes. If a task fails midway, retries or manual re-runs can easily execute multiple times. If your code relies on an unconditional `INSERT` statement, each task re-run appends fresh rows to your target database or data warehouse, corrupting analytical datasets with exact duplicates.

### Implementing Idempotent Upserts
To guarantee safety across overlapping backfill windows and retries, modify your target table load logic. Instead of writing raw appends, design your database queries to handle duplicate primary or natural keys gracefully. As noted in the official guidance, you should avoid using `INSERT` during a task re-run because it might lead to duplicate rows in your database, and you should replace it with `UPSERT` [1].

### Practical Takeaway
Always structure your downstream database loading tasks to perform atomic updates or merge operations based on unique business keys rather than simple appends. This design ensures that running a backfill over an already processed historical time range will overwrite or update existing records cleanly instead of compounding duplication errors.
