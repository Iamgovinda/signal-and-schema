---
title: How do you structure a dbt project with hundreds of models?
description: 'A practical layout for large dbt projects: domain-first folders, layer prefixes, co-located YAML tests, and
  config-based selectors so runs and audits stay predictable.'
pubDate: 2026-12-29
publishedAt: '2026-12-29T15:00:02+00:00'
category: dbt
tags:
- dbt
- Project Structure
- Analytics Engineering
- Data Modeling
- Data Testing
author: Gobinda Prasad Jamakatel
sources:
- title: Configure incremental models
  url: https://docs.getdbt.com/docs/build/incremental-models
- title: Add data tests to your DAG
  url: https://docs.getdbt.com/docs/build/data-tests
---

**Short answer:** Group models by business domain first, then by layer (staging → intermediate → marts), keep each model's YAML tests in the same folder, and control runs with path- and config-based selectors instead of one flat `models/` directory. The path should tell you the owner, the layer, and where the tests live.

### Domain first, layer second

```
models/
  finance/
    staging/
      stg_invoices.sql
      _finance__models.yml
    intermediate/
      int_invoice_line_items.sql
    marts/
      fct_monthly_revenue.sql
      _finance__marts.yml
  operations/
    staging/
    marts/
```

The top folder is the ownership boundary — a finance engineer can work inside `finance/` without reading the rest of the repo. The second folder is the build-order boundary, so a reviewer can see at a glance whether a model is allowed to join raw sources (staging) or other domains (marts). Put cross-domain joins in an intermediate model rather than letting two mart folders reference each other, otherwise you get a dependency knot that no folder structure can express.

### Co-locate YAML with the models it describes

Generic tests defined in YAML compile into artifacts under a path that mirrors the YAML file's location, for example `target/compiled/PROJECT_NAME/models/YAML_FILE/TEST_NAME.sql`. When a test fails and you go looking for the compiled SQL, the folder layout is the map. A consistent file name per folder, such as `_finance__models.yml`, also keeps the file tree sorted predictably when a domain has dozens of models.

### Treat selectors as the real interface

With hundreds of models, nobody should run `dbt build` against everything. Path selectors (`--select finance`) give domain owners a fast loop. Config selectors are the auditing tool: the dbt docs show `dbt ls -s config.materialized:incremental,config.on_schema_change:sync_all_columns --resource-type model` as a way to find every model matching a config combination. That is how you answer questions like "which models would be affected by an adapter upgrade" without grepping SQL.

### Keep model config out of the SQL where it is shared

Materialization, `unique_key`, and `cluster_by` can be set in a YAML config block as well as in the model's `config()` call. For a domain with many similar incremental models, declaring those settings in the YAML keeps the SQL readable and makes the config selectable in one place. Incremental models also carry a real upgrade risk: dbt-snowflake versions below v1.10.6 may fail to build incremental models that combine string columns with a collation and `on_schema_change='sync_all_columns'`, which is exactly the kind of thing a config-based audit surfaces early.

**Takeaway:** the folder layout is a queryable contract. Domain folders define ownership, layer folders define allowed dependencies, YAML sits next to its models, and selectors let you slice the project by path or config when you need to build, test, or audit a subset.
