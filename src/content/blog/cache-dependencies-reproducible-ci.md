---
title: How do you cache dependencies in CI/CD pipelines without breaking reproducibility?
description: Learn how to introduce a dependency cache in CI/CD while keeping builds fully reproducible, using declarative
  setup and isolated runners.
pubDate: 2026-12-18
publishedAt: '2026-12-18T12:44:31+00:00'
category: DevOps & CI/CD
tags:
- Caching
- CI/CD
- Reproducibility
- GitHub Actions
author: Gobinda Prasad Jamakatel
sources:
- title: GitHub Actions documentation
  url: https://docs.github.com/en/actions
- title: The Twelve-Factor App
  url: https://12factor.net/
---

Short answer: Use a declarative cache step that stores immutable artifact snapshots and always reinstall dependencies from a version‑pinned manifest on a fresh runner.

### 1. Keep the environment immutable
GitHub Actions runs each job on a fresh virtual machine ([GitHub Actions documentation](https://docs.github.com/en/actions)). Because the VM starts clean, any state left over from a previous run cannot affect the current build, which preserves reproducibility.

### 2. Declare the cache in code
The Twelve‑Factor App recommends *declarative formats for setup automation* to make onboarding and reproducibility easy ([The Twelve-Factor App](https://12factor.net/)). Store the cache configuration in the workflow YAML alongside the exact version list (e.g., `requirements.txt` or `package-lock.json`). This makes the cache definition part of the source code, not an ad‑hoc script.

```yaml
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v3
      - name: Restore dependency cache
        uses: actions/cache@v3
        with:
          path: ~/.cache/pip
          key: pip-${{ hashFiles('requirements.txt') }}
      - name: Install dependencies
        run: |
          pip install -r requirements.txt
      - name: Run tests
        run: pytest
```
* The `key` hashes the manifest file, so any change to the dependency list automatically creates a new cache entry.

### 3. Pin versions everywhere
Reproducibility breaks when a cache contains a mutable package version. Pin every library in the manifest (e.g., `numpy==1.24.2`). Because the cache is keyed on the manifest hash, a change in the lock file forces a fresh install, guaranteeing that the same binary versions are used.

### 4. Scope the cache to the runner type
Cache entries are stored per‑runner OS and architecture. By running on a specific `runs-on` label (e.g., `ubuntu-latest`), you avoid cross‑platform contamination, which could otherwise introduce subtle differences.

### 5. Verify cache integrity
Add a quick checksum step after restore:
```yaml
- name: Verify cache
  run: |
    pip check
    pip freeze > current.txt
    diff current.txt requirements.txt && echo "Cache matches lock file"
```
If the diff fails, the job falls back to a fresh install, preserving the reproducible guarantee.

**Practical takeaway:** Store a version‑pinned manifest in source control, declare a cache keyed on its hash, and always run on a clean VM. This pattern gives you fast builds without sacrificing the ability to reproduce any run exactly.
