---
title: How do you define and enforce a data contract between a producer and its consumers?
description: Learn what a data contract should cover, how to enforce it in CI and at runtime, and why partitioned reads keep
  consumers safe from silent schema breaks.
pubDate: 2026-12-20
publishedAt: '2026-12-20T12:15:59+00:00'
category: Data Engineering
tags:
- Data Contracts
- Schema Evolution
- Data Quality
- CI/CD
- Airflow
author: Gobinda Prasad Jamakatel
sources:
- title: Wikipedia — Data contract
  url: https://en.wikipedia.org/wiki/Data_contract
- title: Best Practices
  url: https://airflow.apache.org/docs/apache-airflow/stable/best-practices.html
- title: What is dbt?
  url: https://docs.getdbt.com/docs/introduction
---

**Short answer:** A data contract is a written agreement between the team that produces a feed and the teams that read it. It fixes the schema, the quality rules, and the delivery SLA. You enforce it with automated checks that fail a build before any consumer sees a change.

## What the contract covers

A contract is more than a schema file. It should state:

- the fields, their types, and whether each may be null;
- quality rules, such as keys that must be unique;
- the SLA: when the feed lands, and how often it refreshes;
- behavior: how rows are added or updated over time.

The Wikipedia entry on data contracts matches this shape: a detailed schema plus metadata like quality rules, SLA, and behavior, with YAML as a common format. [3]

## Enforce it at two gates

Gate one is the producer's CI. When a pull request changes the emitting job, the pipeline validates the output against the contract file. A renamed field or a changed type fails the build. The fix is a reviewed pull request that bumps the contract version. Consumers see the change coming.

Gate two is runtime. Before each publish, a step checks the batch: row counts, null rates, allowed values. Bad batches get quarantined, not loaded.

```yaml
# contracts/orders_events.v2.yaml
owner: team-payments
sla: daily by 06:00 UTC
partition_by: order_date
schema:
  order_id:      {type: string,  required: true}
  amount_cents:  {type: integer, required: true}
  status:        {type: string,  required: true}
quality:
  - order_id is unique and never null
  - status in [pending, paid, refunded]
```

Assume the producer owns this file. A version bump, say v2 to v3, is itself a pull request that consumers review.

## Pin consumers to partitions

Behavior is the part teams skip, and it breaks quietly. The Apache Airflow best-practices guide says it plainly: read and write a specific partition, never the latest available. If someone updates the input between re-runs, you get different outputs. [2] The same guide says to treat tasks like transactions and never emit partial results. Put both rules in the contract. The producer publishes whole partitions; consumers read by key, such as a date.

## When the consumer is dbt

If your consumers build models in dbt, you already own half the tooling. A dbt project creates structured context: lineage, tests, and contracts. It runs under version control and CI/CD like any software project. [1] Point those tests at the upstream feed, and the contract stops being a document. It becomes a build that fails.

**Takeaway:** a contract is only real when a machine fails because of it. Start with one feed, one YAML file, one CI check, and grow from there.
