---
title: How do you design caching layers and invalidation for analytics pipelines?
description: Learn practical patterns for adding multi‑layer caches to analytics workloads and how to keep them consistent
  when source data changes.
pubDate: 2026-12-16
publishedAt: '2026-12-16T15:42:30+00:00'
category: System Design
tags:
- Caching
- Analytics
- System Design
- Invalidation
- Data Engineering
author: Gobinda Prasad Jamakatel
sources:
- title: Hello!
  url: https://martin.kleppmann.com/
- title: Builders Library
  url: https://builder.aws.com/learn/topics/builders-library
---

Short answer: Use a hierarchical cache (e.g., edge → in‑memory → distributed) with versioned keys or timestamps, and trigger invalidation on source updates via change data capture (CDC) or explicit purge messages.

### Why a multi‑layer cache?
* **Latency tiering** – an edge CDN or reverse‑proxy can serve static aggregates in milliseconds, while a fast in‑process store (e.g., LRU cache) handles hot query fragments. A distributed cache like Redis or DynamoDB then backs the less‑frequent but larger result sets.
* **Cost efficiency** – keeping only the hottest slices in the cheapest layer reduces load on the data warehouse and avoids expensive recomputation.

### Invalidation strategies
1. **Time‑based TTL** – simple but can serve stale data until expiration. Suitable for metrics that tolerate a few minutes of lag.
2. **Versioned keys** – embed a monotonically increasing version or a watermark timestamp in the cache key (e.g., `sales:2023-09:v42`). When the upstream pipeline writes a new batch, it increments the version, making old keys unreachable without explicit delete.
3. **Event‑driven purge** – emit a lightweight message (Kafka, SQS) containing the affected key pattern whenever source tables are updated via CDC. Consumers call `DEL`/`UNLINK` on the distributed cache and optionally send an HTTP purge to the edge layer.

### Sample architecture diagram (textual)
```
[Source DB] → [CDC Stream] → [Orchestrator (Airflow/dbt)] →
    ├─► [Warehouse] (materialized view)
    └─► [Cache Invalidation Service] ──► [Redis Cluster] ──► [Edge CDN]
```
The orchestrator recomputes the view; once the job succeeds it publishes an invalidation event containing the view name and new version.

### Code sketch (Python + Redis)
```python
import redis, json
r = redis.Redis(host="cache.example.com", port=6379)

def get_sales(region, date, version):
    key = f"sales:{region}:{date}:v{version}"
    cached = r.get(key)
    if cached:
        return json.loads(cached)
    # fallback to warehouse query (pseudo)
    result = query_warehouse(region, date)
    r.setex(key, 300, json.dumps(result))  # 5‑minute TTL as safety net
    return result

# Invalidation handler triggered by CDC event
def invalidate_sales(view_name, new_version):
    pattern = f"sales:*:v*"  # simplistic; in practice store previous version
    for k in r.scan_iter(match=pattern):
        r.delete(k)
    # optional: pre‑warm new version
```
The handler deletes all stale versions; the next request will populate the cache with the fresh view.

### Trade‑offs
* **Staleness vs. freshness** – tighter TTLs reduce stale reads but increase recompute load.
* **Complexity** – versioned keys add bookkeeping but avoid race conditions where a write and a read overlap.
* **Cache warm‑up** – a purge can cause a short spike in warehouse queries; pre‑warming or lazy‑loading mitigates this.

**Practical takeaway:** Combine a fast in‑memory cache for hot slices with a distributed cache that uses versioned keys, and drive invalidation from CDC events. This keeps analytics results fresh without overwhelming the warehouse.
