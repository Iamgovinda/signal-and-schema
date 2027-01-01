---
title: Designing a Reliable CDC Pipeline from Database to Analytics
description: A practical system-design walkthrough for capturing database changes, handling retries and deletes, and serving trustworthy analytics at scale.
pubDate: 2027-01-01
publishedAt: '2027-01-01T10:00:00+05:45'
category: Data Engineering
tags:
  - System Design
  - Change Data Capture
  - Data Pipelines
  - Data Architecture
  - Reliability
author: Gobinda Prasad Jamakatel
sources:
  - title: Debezium Documentation
    url: https://debezium.io/documentation/reference/stable/
  - title: Apache Kafka Documentation
    url: https://kafka.apache.org/documentation/
  - title: Delta Lake Documentation
    url: https://docs.delta.io/
---

A pipeline can run every few minutes and still be unreliable. Maybe an update gets applied twice after a retry. Maybe a delete never reaches the warehouse. Or a schema change quietly breaks a downstream model.

That is why designing a data pipeline is about more than moving rows from one system to another. We need to think about how changes are captured, delivered, processed, recovered, and made useful to people who depend on the data.

Let's walk through a practical change data capture (CDC) design.

![Animated overview of a reliable CDC pipeline](/images/reliable-cdc-pipeline.svg)

## 1. Start with the requirements

Imagine an operational application backed by PostgreSQL. It handles customers, orders, and payments. The business wants updated reporting data within a few minutes, without putting heavy analytical queries on the production database.

Before choosing tools, make the requirements explicit:

- **Freshness:** new changes should be visible in analytics within a few minutes.
- **Correctness:** inserts, updates, and deletes must be reflected accurately.
- **Recovery:** a temporary outage should not mean losing changes.
- **Scale:** the pipeline should handle growth without requiring a redesign.
- **Traceability:** engineers should be able to identify what was processed and when.

These requirements influence the architecture more than the choice between one streaming framework and another.

## 2. A practical architecture

A useful starting point is:

`Operational DB → CDC connector → Durable event log → Processing → Lakehouse/Warehouse → BI`

Each part has a clear responsibility.

### Source database

The application continues writing to its operational database. We avoid running frequent full-table extracts against it because that adds load and can miss changes that happen between extraction windows.

### CDC connector

A CDC tool reads the database's transaction log and publishes change events. An event normally includes the affected table, operation, key, changed values, and source position or metadata.

This is different from polling a table using only an `updated_at` column. Log-based CDC can capture deletes and gives the pipeline a source position that can be used for recovery.

### Durable event log

A message broker such as Kafka gives downstream consumers a buffer. If processing is temporarily unavailable, events can remain in the log and be consumed later.

Partitioning by the record key is a common choice when changes for the same entity need to be processed in order. It is still important to understand the broker's ordering guarantees and how they apply across partitions.

### Processing and storage

A stream processor or micro-batch job validates and transforms events before writing them to durable storage.

A practical layout could be:

- **Raw / bronze:** retain the incoming events with source metadata. This is useful for replay and investigation.
- **Curated / silver:** apply deduplication, schema rules, delete handling, and merge logic to build the current state of each entity.
- **Serving / gold:** publish business-ready tables and aggregates for reporting.

The raw layer should preserve enough information to rebuild downstream tables when transformation logic changes.

## 3. The hard part: making retries safe

Distributed systems retry work. A consumer can write a batch successfully and fail before acknowledging its offset. When it starts again, it may receive the same events.

If the sink blindly appends every event, duplicates appear.

A safer approach is to make writes idempotent. For each entity, keep a stable key and a source ordering value such as a log sequence number, transaction position, or event version. When applying an event, only let a newer version replace the current state.

Conceptually:

`Apply event only when incoming_version > stored_version`

The exact comparison depends on the source and connector. A timestamp alone may not be a reliable ordering key if clocks differ or multiple changes share the same timestamp.

For a merge-based target, the logic is roughly:

```sql
MERGE INTO silver_orders AS target
USING staged_order_changes AS source
ON target.order_id = source.order_id

WHEN MATCHED
  AND source.source_version > target.source_version
  AND source.operation = 'DELETE'
  THEN DELETE

WHEN MATCHED
  AND source.source_version > target.source_version
  THEN UPDATE SET
    status = source.status,
    amount = source.amount,
    source_version = source.source_version

WHEN NOT MATCHED
  AND source.operation <> 'DELETE'
  THEN INSERT (
    order_id, status, amount, source_version
  )
  VALUES (
    source.order_id, source.status, source.amount,
    source.source_version
  );
```

This is illustrative SQL; actual syntax and supported merge semantics vary by platform. In a production implementation, stage and deduplicate each batch first, and make sure the source version is deterministic.

## 4. Deletes need first-class treatment

A delete is not just a missing row. If the source removes an order but the pipeline only processes inserts and updates, the old order can remain in the reporting table forever.

CDC systems commonly represent deletes as events or tombstones. The pipeline needs an explicit policy:

1. Identify the delete event and its key.
2. Preserve it in the raw history.
3. Apply the delete to the curated current-state table.
4. Decide whether downstream aggregates need recalculation.

For audit-heavy domains, a soft-delete or historical record may be more appropriate than physically removing the row. The business requirement should decide that policy.

## 5. Plan for schema changes

Operational applications evolve. A new nullable column may be harmless, while a renamed or retyped field can break consumers.

A reliable pipeline should:

- Detect and record schema changes.
- Define which additive changes can pass automatically.
- Quarantine incompatible events instead of silently dropping them.
- Version transformation logic and test it against representative events.
- Keep raw events so affected data can be replayed after a fix.

Automatic schema evolution is useful, but it should not mean accepting every change without review.

## 6. Recovery and replay

Assume the processing job is down for 30 minutes. The event log should retain the unprocessed events long enough for the consumer to catch up.

A recovery plan should answer:

- How long are events retained?
- Where is the consumer's committed position stored?
- Can a batch be safely replayed?
- How do we rebuild a damaged curated table?
- What happens if the source log position is no longer available?

Keep raw data and processing checkpoints in durable storage. Test recovery deliberately; a pipeline that has never been restarted under failure conditions is not proven reliable.

## 7. Monitor the whole path, not only job status

A green job status does not guarantee fresh or correct data. Track signals at each stage:

| Area | What to monitor |
| --- | --- |
| Capture | Source log lag, connector health, failed events |
| Event log | Consumer lag, broker availability, retention |
| Processing | Batch duration, retries, rejected records |
| Data quality | Duplicate keys, null rates, reconciliation counts |
| Serving | Latest successful update time, query latency |

One particularly useful metric is end-to-end freshness: the time between a change occurring in the source and becoming visible in the serving layer. Alert on that metric, not just whether a scheduled job completed.

## 8. What I would keep simple at first

It is easy to add too many components to a system-design diagram. Start with one source, one CDC path, one durable event log, and one curated target.

Add more complexity only when a requirement justifies it:

- Add a separate stream-processing layer when transformations or throughput demand it.
- Add a dead-letter path when bad events need isolation and later repair.
- Add multiple serving models when different consumers need different shapes of data.
- Add orchestration for dependencies, backfills, and operational workflows.

The goal is not to use every tool. It is to make the data path understandable and recoverable.

## Final thoughts

A dependable CDC pipeline is built around a few clear ideas: capture changes from a reliable source, buffer them durably, process them with idempotent logic, handle deletes and schema changes explicitly, and monitor data freshness end to end.

The technology will vary with the workload. The design principles remain useful whether the implementation uses Kafka and Debezium, a managed cloud CDC service, Spark, or a lakehouse platform.

When reviewing a pipeline design, I would ask one question before anything else: **if the consumer stops halfway through a batch and starts again, can the system recover without losing or duplicating business data?** If that answer is clear, the architecture is on a much stronger foundation.
