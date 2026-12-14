---
title: How do you handle incremental models and tests when orchestrating dbt?
description: Learn how to manage incremental models, schema configurations, and data tests effectively when running your data
  transformations.
pubDate: 2026-12-14
publishedAt: '2026-12-14T17:24:48+00:00'
category: dbt
tags:
- Dbt
- Data Engineering
- SQL
- Data Modeling
author: Gobinda Prasad Jamakatel
sources:
- title: Configure incremental models
  url: https://docs.getdbt.com/docs/build/incremental-models
- title: Add data tests to your DAG
  url: https://docs.getdbt.com/docs/build/data-tests
---

**Short answer:** You configure incremental models using the `is_incremental()` macro to filter for new or updated records on subsequent runs, and you enforce data quality by running assertions that query for failing records. 

### Incremental Model Mechanics

Incremental models build as tables in your data warehouse. On the first run, dbt transforms all source data to build the full table. On subsequent runs, dbt transforms only the filtered rows, inserting them into the existing target table. This limits transformation scope, improves warehouse performance, and reduces compute costs. 

The `is_incremental()` macro powers this behavior. It returns true if the model already exists as a table, the full-refresh flag is not passed, and the model is configured with `materialized='incremental'`. 

```sql
{{ config(
    materialized='incremental',
    unique_key='id'
)
}}

select 
    id,
    event_time,
    my_column
from {{ ref('app_data_events') }}

{% if is_incremental() %}
where event_time >= (select coalesce(max(event_time), '1900-01-01') from {{ this }})
{% endif %}
```

### Managing Tests and Schema Changes

Data tests in dbt are assertions written as SQL select statements that search for failing records. If you assert that a column is unique, the test query searches for duplicates. If a test returns zero rows, it passes. 

When dealing with schema evolution, certain adapter configurations like `on_schema_change='sync_all_columns'` require careful version management, particularly across environments where column sizing rules or collations might shift. Always verify your adapter compatibility using list commands such as `dbt ls` before deploying schema-sync configurations to production.

### Practical Takeaway

Design your incremental filters to run against the target table using `{{ this }}` and place filtering logic early in your query structure to optimize warehouse performance on large datasets.
