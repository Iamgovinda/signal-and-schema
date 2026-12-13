---
title: 'Packaging Internal Data Libraries with pyproject.toml: A Practical Guide for Data Teams'
description: Learn how to structure, version, and publish reusable Python data libraries using pyproject.toml for internal
  package registries.
pubDate: 2026-12-13
publishedAt: 2026-12-13T10:04:46Z
category: Python Programming
tags:
- Python Packaging
- Data Engineering
- Pyproject.toml
- Internal Libraries
- CI/CD
author: Gobinda Prasad Jamakatel
sources:
- title: The Python Tutorial Â¶
  url: https://docs.python.org/3/tutorial/
- title: "typing â\x80\x94 Support for type hints Â¶"
  url: https://docs.python.org/3/library/typing.html
---

Sharing utility functions across data pipelines sounds simple until you try it. One team copies a date-parsing helper into three repositories. Another pins a vendored dependency that conflicts with the platform runtime. A third rewrites the same DataFrame validation logic because the original lives in a notebook nobody can import. The common thread is missing packaging discipline: code that should be a library remains a folder of scripts.

Internal Python packages solve this, but the tooling has shifted. setup.py and setup.cfg are legacy; pyproject.toml is now the standard configuration surface for build backends, dependency resolution, and metadata. Adopting it for internal libraries lets data engineers treat shared code with the same rigor as production services—versioned, tested, and installable from a private index.

This article walks through the decisions that turn a directory of helper modules into a maintainable internal package. We cover project layout, dependency modeling, version strategy, publishing automation, and the mistakes that cause downstream breakage.

## Why pyproject.toml for Internal Libraries

The Python packaging ecosystem converged on pyproject.toml because it separates *what* a project is from *how* it gets built. PEP 517 and PEP 621 define a contract: the file declares metadata, optional dependencies, and the build backend, while tools like pip, hatch, or poetry consume that contract without needing to execute arbitrary setup.py code.

For internal data libraries, three benefits matter most. First, reproducibility: a pyproject.toml locked to a backend such as hatchling or setuptools produces the same wheel on a developer laptop and in a CI runner. Second, optional dependency groups (extras) let consumers pull only what they need—say, a `pandas` extra for DataFrame utilities and a `pyspark` extra for distributed helpers—without bloating environments that use neither. Third, the file is declarative, so automated tooling can read and rewrite it safely during version bumps or dependency updates.

The trade-off is a learning curve. Teams accustomed to `pip install -e .` with a setup.py must understand build isolation, backend selection, and the distinction between build-time and runtime dependencies. The investment pays off when a library moves from "works on my machine" to "installs cleanly in the Airflow worker image."

## Project Structure and Minimal Configuration

A clean layout separates package code from tests, documentation, and build artifacts. The src-layout—placing the importable package under `src/<package_name>`—prevents accidental imports from the working directory and forces installation before the code is importable, mirroring the consumer experience.

```
internal-dq-lib/
├── pyproject.toml
├── README.md
├── src/
│   ├── internal_dq/
│   │     ├── __init__.py
│   │     ├── validators.py
│   │     ├── profiles.py
│   │     ├── expectations.py
│   │     ├── _compat.py
│   │     ├── pandas/
│   │     │     ├── __init__.py
│   │     │     ├── frame_checks.py
│   │     │     ├── series_checks.py
│   │     ├── pyspark/
│   │     │     ├── __init__.py
│   │     │     ├── dataframe_checks.py
├── tests/
│   ├── unit/
│   ├── integration/
├── docs/
├── .github/workflows/
```

A minimal pyproject.toml for this structure using the hatchling backend:

```toml
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "internal-dq-lib"
version = "0.1.0"
description = "Shared data quality validators for Acme Corp pipelines"
readme = "README.md"
license = {text = "Proprietary"}
requires-python = ">=3.10,<3.13"
authors = [
  {name = "Data Platform Team", email = "data-platform@acme.example"}
]
classifiers = [
  "Programming Language :: Python :: 3",
  "Programming Language :: Python :: 3.10",
  "Programming Language :: Python :: 3.11",
  "Programming Language :: Python :: 3.12",
  "Topic :: Software Development :: Libraries",
]
dependencies = [
  "pydantic>=2.5,<3",
  "pyyaml>=6.0",
]

[project.optional-dependencies]
pandas = ["pandas>=2.0,<3", "pandera>=0.18"]
pyspark = ["pyspark>=3.4,<4"]
dev = [
  "pytest>=7.4",
  "pytest-cov>=4.1",
  "ruff>=0.1",
  "mypy>=1.7",
]
docs = ["sphinx>=7.2", "furo>=2023"]

[project.urls]
Repository = "https://git.acme.example/data-platform/internal-dq-lib"
Issues = "https://git.acme.example/data-platform/internal-dq-lib/issues"

[tool.hatch.build.targets.wheel]
packages = ["src/internal_dq"]

[tool.hatch.version]
source = "regex"
regex = "^__version__ = \"(?<version>.+)\"$"
path = "src/internal_dq/__init__.py"

[tool.ruff]
target-version = "py310"
line-length = 100

[tool.mypy]
python_version = "3.10"
warn_return_any = true
warn_unused_ignores = true
disallow_untyped_defs = true
```

Key points in this configuration:

- **build-system** pins hatchling, a modern backend that reads the rest of the file and produces wheels without executing arbitrary code.
- **project.dependencies** lists only what every consumer needs (pydantic for config models, pyyaml for rule files). Heavy frameworks live in extras.
- **project.optional-dependencies** defines named groups. A pipeline using only pandas validators runs `pip install 'internal-dq-lib[pandas]'` and avoids pulling pyspark.
- **tool.hatch.build.targets.wheel.packages** tells the backend where to find the importable package under src-layout.
- **tool.hatch.version** reads the version from a single source of truth in `src/internal_dq/__init__.py`, avoiding drift between pyproject.toml and the package.

## Defining Dependencies and Optional Extras

Internal data libraries often sit between conflicting constraints: the platform team pins pandas 2.1, the ML team needs 2.2 for a new API, and the legacy ETL job cannot upgrade past 1.5. Extras are the primary lever for managing this.

Model extras around *capability*, not *framework version*. A `pandas` extra should work across a reasonable version range, declared with a lower bound that matches the oldest supported feature and an upper bound that excludes known breaking releases. Use the caret or tilde operators sparingly; explicit ranges like `"pandas>=2.0,<3"` communicate intent more clearly to both humans and dependency resolvers.

Avoid putting test or lint tools in extras that consumers might install. Keep `dev`, `test`, `lint`, and `docs` groups separate and document that they are for contributors only. A common mistake is exposing a `test` extra that pulls in pytest-mock; a downstream job that installs it inherits test fixtures and monkeypatches that leak into production runs.

When a capability requires mutually exclusive frameworks—say, a Great Expectations adapter and a custom pandera backend—split them into distinct extras (`great-expectations`, `pandera`) and document the incompatibility. Do not try to express mutual exclusion in pyproject.toml; the packaging metadata has no mechanism for it. Enforce the rule in CI by testing each extra in isolation.

## Versioning and Publishing to Internal Registries

Semantic versioning works for internal libraries, but the *release cadence* differs from open source. Data platforms often prefer calendar versioning (CalVer) for platform-aligned libraries: `YY.MM.MICRO` signals when the library was cut relative to the platform release train. Choose one scheme and enforce it in automation.

Automate the version bump, changelog entry, and publish step. A GitHub Actions workflow triggered on a `release/v*` tag can:

1. Read the version from the tag.
2. Update `src/internal_dq/__init__.py` and pyproject.toml (if not using dynamic versioning).
3. Run the full test matrix across supported Python versions and extras.
4. Build the wheel and sdist with `hatch build` or `pip wheel . --no-deps`.
5. Publish to the internal index (Artifactory, Nexus, or a cloud-hosted PyPI proxy) using `twine upload --repository internal-index dist/*`.
6. Tag the commit with the exact version and push a GitHub Release with the generated changelog.

Protect the internal index with scoped tokens: the CI service account gets write access to `internal-dq-lib/*` only. Developers get read access via a `.pypirc` or keyring entry configured once per machine. Never bake credentials into Docker images; use the build-time secret injection your CI platform provides.

## Real-World Scenario: Packaging a Data Quality Library

Acme Corp's data platform team maintains `internal-dq-lib`, a shared validator suite used by three downstream systems:

- **Batch ETL** (Airflow + pandas) runs nightly and validates landing-zone CSVs before loading to Snowflake.
- **Streaming ingestion** (Structured Streaming on Databricks) validates JSON events in micro-batches.
- **ML feature store** (custom Python service) validates feature vectors at write time.

Each system has different runtime constraints. The batch job runs on Python 3.10 with pandas 2.1 pinned by the platform image. The streaming job uses Databricks Runtime 14.3 LTS, which ships Python 3.11 and pyspark 3.4. The feature store runs in a container the ML team controls, currently on Python 3.12 with pandas 2.2.

The library structure reflects this:

- Core validators (`validators.py`, `profiles.py`, `expectations.py`) depend only on pydantic and pyyaml. Every consumer gets them.
- `internal_dq.pandas` provides `DataFrameValidator` and `SeriesValidator` classes that wrap pandera schemas. The `pandas` extra declares `"pandas>=2.0,<3", "pandera>=0.18"`.
- `internal_dq.pyspark` provides `SparkDataFrameValidator` that uses native Spark SQL functions for zero-shuffle checks. The `pyspark` extra declares `"pyspark>=3.4,<4"`.

A batch DAG installs `internal-dq-lib[pandas]==2024.11.3`. The streaming job installs `internal-dq-lib[pyspark]==2024.11.3`. The feature store installs `internal-dq-lib[pandas]==2024.11.3` but with a newer pandas version allowed by the extra's upper bound. When the platform team upgrades the base image to pandas 2.2, they update the extra's lower bound to `>=2.1`, cut a patch release `2024.11.4`, and the batch DAG picks it up on the next scheduled run.

The team enforces compatibility with a CI matrix that tests each extra against the minimum and maximum declared versions:

| Extra      | Python | pandas / pyspark | Test Command                          |
|------------|--------|------------------|---------------------------------------|
| core       | 3.10   | -                | `pytest -m "not pandas and not pyspark"` |
| core       | 3.11   | -                | `pytest -m "not pandas and not pyspark"` |
| core       | 3.12   | -                | `pytest -m "not pandas and not pyspark"` |
| pandas     | 3.10   | pandas 2.0       | `pytest -m pandas`                    |
| pandas     | 3.11   | pandas 2.2       | `pytest -m pandas`                    |
| pyspark    | 3.11   | pyspark 3.4      | `pytest -m pyspark`                   |

This matrix catches version-specific regressions before a release reaches the internal index.

## Common Mistakes

**1. Mixing build and runtime dependencies in `project.dependencies`.**
Tools like `ruff`, `mypy`, `pytest`, and `sphinx` belong in optional dependency groups (`dev`, `lint`, `docs`) or in a separate `requirements-dev.txt` consumed only by the CI environment. Putting them in `project.dependencies` forces every downstream consumer to install the entire dev toolchain.

**2. Omitting `requires-python` or setting it too broadly.**
If the library uses `typing.Self` (Python 3.11+) or `tomllib` (3.11+), declare `requires-python = ">=3.11"`. A broad `>=3.8` lets pip install the package on an unsupported interpreter, producing runtime `ImportError` or `SyntaxError` that could have been caught at resolution time.

**3. Forgetting to pin the build backend version.**
`requires = ["hatchling"]` without a version constraint means the next backend release could change wheel metadata behavior. Pin to a compatible range: `"hatchling>=1.18,<2"`. Update the pin deliberately when you want new backend features.

**4. Shipping tests and docs in the wheel.**
Without explicit `tool.hatch.build.targets.wheel.packages` (or equivalent for setuptools/flit), the backend may include the `tests/` and `docs/` directories as installable packages. This bloats the wheel and pollutes the consumer's namespace. Always restrict the wheel to the importable package under `src/`.

**5. Using dynamic versioning without a single source of truth.**
If `version = {file = "VERSION.txt"}` in pyproject.toml but the package also defines `__version__` in `__init__.py`, the two drift. Choose one: either a static version in pyproject.toml read by the package at runtime via `importlib.metadata`, or a dynamic version read from a single `__init__.py` regex as shown in the example.

**6. Publishing without a provenance trail.**
A wheel uploaded to the internal index should be traceable to a git commit, a CI run, and a signed tag. Configure the publish workflow to fail if the tag does not match the version in the built artifact, and require signed commits for release tags.

## Conclusion

Packaging internal data libraries with pyproject.toml moves shared code from "copy-paste utility" to "managed dependency." The src-layout, declarative metadata, optional extras, and automated publish pipeline give data teams the same guarantees application engineers expect: reproducible builds, explicit dependency contracts, and safe upgrades.

Start with a minimal pyproject.toml that declares the build backend, core dependencies, and capability-based extras. Adopt a version scheme aligned with your platform release cadence. Gate every release through a CI matrix that tests each extra against its declared version bounds. Protect the internal index with scoped credentials and require provenance for every published artifact.

The upfront investment is a few hours of workflow configuration. The payoff is measured in eliminated version conflicts, faster onboarding for new pipelines, and the confidence that a validator fix reaches every consumer through a standard `pip install --upgrade`.
