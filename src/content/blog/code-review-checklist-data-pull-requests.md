---
title: What should be on a code review checklist for data pull requests?
description: Learn a practical checklist for reviewing data‑focused pull requests, covering schema contracts, test coverage,
  performance impact, and operational safety.
pubDate: 2026-12-15
publishedAt: '2026-12-15T09:48:21+00:00'
category: Software Engineering
tags:
- Code Review
- Data Engineering
- Pull Requests
author: Gobinda Prasad Jamakatel
sources:
- title: The Twelve-Factor App
  url: https://12factor.net/
- title: Wikipedia — Maneuvering Characteristics Augmentation System
  url: https://en.wikipedia.org/wiki/Maneuvering_Characteristics_Augmentation_System
---

Short answer: A data pull‑request checklist should verify schema contracts, test adequacy, performance impact, and operational safety before merging.

**Schema & Contracts**
- Ensure the change declares its data schema declaratively (e.g., using dbt `schema.yml` or protobuf definitions) so that new developers can reproduce the environment automatically. This aligns with the Twelve‑Factor principle of using declarative formats for setup automation【1】.
- Confirm that downstream models or queries are updated to reflect the new columns, data types, or partitioning strategy. A mismatch can cause runtime failures that are hard to trace.

**Test Coverage & CI**
- Verify unit tests for transformations (e.g., `dbt test` or pytest fixtures) cover edge cases such as null handling and type coercion.
- Check that integration tests exercise the full pipeline, including source extraction, transformation, and load, preferably in an isolated environment.
- Make sure the CI pipeline fails fast on test regressions; if tests are missing, add them before approval.

**Performance & Cost**
- Review any added joins, aggregations, or window functions for potential shuffle or scan cost increases. For Spark or Snowflake, look at the query plan and estimate resource usage.
- If the change introduces new materialized views or incremental loads, confirm that they respect partition pruning and do not trigger full table rewrites.

**Operational Safety**
- Validate that the code respects the clean‑contract principle with the OS and backing services, avoiding hard‑coded credentials or environment‑specific paths【1】.
- Consider failure modes: does the change include retry logic, idempotency, or graceful degradation? The MCAS incident shows how missing safety checks can cascade into catastrophic outcomes【2】.

**Example**
```sql
-- dbt model example with schema test
{{ config(materialized='incremental', unique_key='order_id') }}
SELECT
  order_id,
  customer_id,
  amount_usd,
  order_date
FROM {{ source('raw', 'orders') }}
WHERE order_date >= '{{ var('start_date') }}'
{% if is_incremental() %}
  AND order_date > (SELECT max(order_date) FROM {{ this }})
{% endif %}
```
The snippet demonstrates declarative materialization, a unique key for idempotency, and a variable‑driven date filter that can be reproduced in any environment.

**Takeaway**
Treat a data PR like a contract: confirm the schema, enforce comprehensive tests, assess performance impact, and verify safety mechanisms before merging. This systematic approach reduces runtime errors and keeps pipelines reliable.
