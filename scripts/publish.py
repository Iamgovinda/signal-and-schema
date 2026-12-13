"""Orchestrates one publishing run: pick topic, research, generate, validate, save.

Usage (from the repository root):

    python -m scripts.publish --mode dry-run --provider mock
    python -m scripts.publish --mode automatic
    python -m scripts.publish --approve some-draft-slug

The script never talks to git. Committing and deploying are the workflow's job.
It writes a machine-readable report that the notification job consumes.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import yaml

if __package__ in {None, ""}:  # allow `python scripts/publish.py`
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.ai_generator import (
    AIError,
    ArticleDraft,
    generate_article,
    get_provider_chain,
)
from scripts.config import (
    ROOT,
    apply_length_profile,
    category_by_slug,
    content_dir,
    draft_dir,
    load_config,
    report_path,
)
from scripts.content_validator import validate_article
from scripts.log_utils import configure_logging, get_logger
from scripts.research_agent import ResearchBundle, ResearchError, ResearchSource, gather_research
from scripts.topic_manager import (
    find_post_for_date,
    is_duplicate_topic,
    load_existing_posts,
    load_history,
    record_publication,
    save_history,
    select_topic,
)
from scripts.utils import write_json_atomic, write_text_atomic

logger = get_logger("publish")


class PublishError(RuntimeError):
    pass


def _nepal_date(config: dict[str, Any]) -> date:
    timezone_name = config["publishing"].get("timezone", "Asia/Kathmandu")
    return datetime.now(ZoneInfo(timezone_name)).date()


def _render_markdown(draft: ArticleDraft, config: dict[str, Any], target_date: date) -> str:
    metadata: dict[str, Any] = {
        "title": draft.title,
        "description": draft.description,
        "pubDate": target_date,
        "publishedAt": datetime.now(ZoneInfo("UTC")).replace(microsecond=0).isoformat(),
        "category": draft.category,
        "tags": draft.tags,
        "author": config["author"]["name"],
        "sources": draft.sources,
    }
    if config["publishing"].get("featured_latest") and not any(
        post.get("featured") for post in load_existing_posts(config)
    ):
        metadata["featured"] = True

    frontmatter = yaml.safe_dump(
        metadata,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
        width=120,
    )
    body = draft.body.strip()
    if body.startswith("---"):
        body = body.split("---", 2)[-1].strip()
    return f"---\n{frontmatter}---\n\n{body}\n"


def _article_url(config: dict[str, Any], slug: str) -> str:
    site = str(config["site"]["url"]).rstrip("/")
    base = str(config["site"].get("base_path", "")).strip("/")
    prefix = f"/{base}" if base else ""
    return f"{site}{prefix}/blog/{slug}/"


def _write_github_outputs(values: dict[str, Any]) -> None:
    output_path = os.environ.get("GITHUB_OUTPUT")
    if not output_path:
        return
    with open(output_path, "a", encoding="utf-8") as handle:
        for key, value in values.items():
            text = str(value).replace("\r", " ").replace("\n", " ").strip()
            handle.write(f"{key}={text}\n")


def _output_payload(
    *,
    status: str,
    config: dict[str, Any],
    target_date: date,
    draft: ArticleDraft | None,
    report: dict[str, Any] | None,
    article_path: Path | None,
    mode: str,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "status": status,
        "mode": mode,
        "date": target_date.isoformat(),
        "generated_at": datetime.now(ZoneInfo("UTC")).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "site_url": config["site"]["url"],
        "article_path": str(article_path.relative_to(ROOT)) if article_path else "",
    }
    if draft:
        payload.update(
            {
                "slug": draft.slug,
                "title": draft.title,
                "description": draft.description,
                "category": draft.category,
                "tags": draft.tags,
                "article_url": _article_url(config, draft.slug),
                "provider": draft.provider,
                "model": draft.model,
                "sources": draft.sources,
                "dropped_sources": draft.dropped_sources,
            }
        )
    if report:
        payload["validation"] = report
        payload["word_count"] = report.get("metrics", {}).get("word_count", 0)
        payload["reading_time_minutes"] = report.get("metrics", {}).get("reading_time_minutes", 0)
    if extra:
        payload.update(extra)
    return payload


def _stub_research(topic: Any) -> ResearchBundle:
    """Offline-only research context for the mock provider."""
    sources = [
        ResearchSource(
            title="Wikipedia — Data engineering (mock research context)",
            url="https://en.wikipedia.org/wiki/Data_engineering",
            excerpt=(
                "Data engineering is the practice of designing and building systems for collecting, storing, and "
                "analysing data at scale. This is a mock research excerpt used for offline pipeline tests only."
            ),
            kind="mock",
        ),
        ResearchSource(
            title="Apache Airflow documentation (mock research context)",
            url="https://airflow.apache.org/docs/apache-airflow/stable/best-practices.html",
            excerpt="Production data systems need repeatable, observable workflows. Mock excerpt for offline pipeline tests only.",
            kind="mock",
        ),
    ]
    return ResearchBundle(topic_idea=topic.idea, category=topic.category_name, sources=sources)


def run_pipeline(args: argparse.Namespace) -> int:
    config = apply_length_profile(load_config(args.config), args.length)
    mode = (args.mode or config["publishing"]["mode"]).lower()
    if mode not in {"automatic", "approval", "dry-run"}:
        raise PublishError(f"Unknown mode: {mode}")

    target_date = date.fromisoformat(args.date) if args.date else _nepal_date(config)
    started = time.monotonic()

    if mode != "dry-run" and not args.allow_same_day:
        existing_for_date = find_post_for_date(config, target_date)
        if existing_for_date:
            logger.info(
                "A post for %s already exists (%s). Nothing to do; refusing to duplicate.",
                target_date,
                existing_for_date.get("slug"),
            )
            payload = {
                "status": "already_published",
                "mode": mode,
                "date": target_date.isoformat(),
                "slug": existing_for_date.get("slug", ""),
                "title": existing_for_date.get("title", ""),
                "article_path": str(existing_for_date.get("path", "")),
            }
            _write_github_outputs(payload)
            print(json.dumps(payload, indent=2))
            return 0

    history = load_history(config)
    existing_posts = load_existing_posts(config)
    forced_category = args.category
    topic = select_topic(config, history, existing_posts, target_date, forced_category, args.topic_request)
    logger.info("Selected topic: %s (%s)", topic.idea or "<model-proposed>", topic.category_name)

    try:
        providers = get_provider_chain(config, args.provider)
    except AIError as error:
        logger.error("Provider configuration error: %s", error)
        _write_github_outputs({"status": "failed", "stage": "generation", "error": str(error)[:500]})
        return 5

    if len(providers) == 1 and providers[0].name == "mock" and mode != "dry-run" and not config["ai"].get("allow_mock_publish", False):
        logger.error("Refusing to publish mock content. Use --mode dry-run for mock testing.")
        return 5
    provider_index = 0

    research: ResearchBundle | None = None
    research_enabled = config["research"].get("enabled", True) and not args.no_research
    if research_enabled:
        try:
            research = gather_research(topic, config)
        except ResearchError as error:
            logger.error("Research failed: %s", error)
            _write_github_outputs({"status": "failed", "stage": "research", "error": str(error)[:500]})
            return 4
    else:
        if providers[0].name != "mock":
            logger.error("Research is required for real publishing. Remove --no-research or enable research.")
            _write_github_outputs({"status": "failed", "stage": "research", "error": "Research disabled"})
            return 4
        research = _stub_research(topic)

    if providers[0].name == "mock" and not research.sources:
        research = _stub_research(topic)

    attempts = max(1, int(config["ai"].get("generation_attempts", 2)))
    feedback: list[str] | None = None
    draft: ArticleDraft | None = None
    markdown = ""
    report_dict: dict[str, Any] | None = None
    validation_report = None

    for attempt in range(1, attempts + 1):
        if provider_index >= len(providers):
            break
        logger.info("Generation attempt %d/%d", attempt, attempts)
        draft = None
        while provider_index < len(providers):
            provider = providers[provider_index]
            try:
                draft = generate_article(
                    topic,
                    config,
                    research,
                    existing_posts,
                    target_date,
                    provider,
                    feedback=feedback,
                )
                break
            except AIError as error:
                logger.warning(
                    "Generation failed with %s (%s): %s",
                    provider.name,
                    provider.model,
                    error,
                )
                provider_index += 1
                if provider_index < len(providers):
                    logger.warning("Falling back to %s (%s).", providers[provider_index].name, providers[provider_index].model)

        if draft is None:
            if validation_report is not None:
                break
            message = "All configured AI providers failed to generate an article."
            logger.error(message)
            _write_github_outputs({"status": "failed", "stage": "generation", "error": message})
            return 5

        if is_duplicate_topic(draft.title, history, existing_posts):
            feedback = [
                f"The title '{draft.title}' duplicates an existing topic. Choose a clearly different topic and title."
            ]
            logger.warning("Duplicate topic detected; trying the next configured provider.")
            provider_index += 1
            continue

        markdown = _render_markdown(draft, config, target_date)
        validation_report = validate_article(
            markdown,
            filename=f"{draft.slug}.md",
            config=config,
            existing_posts=existing_posts,
            research_urls=research.allowed_urls,
            expected_category=topic.category_slug,
        )
        report_dict = validation_report.to_dict()
        if validation_report.ok:
            logger.info(
                "Validation passed: %s words, %s sections, %s sources",
                report_dict["metrics"].get("word_count"),
                report_dict["metrics"].get("h2_count"),
                len(draft.sources),
            )
            break

        logger.warning("Validation failed on attempt %d with %d error(s):", attempt, len(validation_report.errors))
        for error in validation_report.errors:
            logger.warning("  - %s", error)
        feedback = validation_report.errors
        provider_index += 1
        if provider_index < len(providers):
            logger.warning(
                "Trying the next provider (%s) with validation feedback.",
                providers[provider_index].name,
            )

    if draft is None or validation_report is None or not validation_report.ok:
        logger.error("Article did not pass validation; nothing was saved.")
        failure_payload = _output_payload(
            status="validation_failed",
            config=config,
            target_date=target_date,
            draft=draft,
            report=report_dict,
            article_path=None,
            mode=mode,
            extra={"stage": "validation", "error": "; ".join(validation_report.errors if validation_report else [])[:800]},
        )
        write_json_atomic(report_path(config), failure_payload)
        _write_github_outputs(
            {
                "status": "validation_failed",
                "stage": "validation",
                "error": "; ".join(validation_report.errors if validation_report else [])[:500],
            }
        )
        print(json.dumps(failure_payload, indent=2))
        return 3

    if mode == "dry-run":
        payload = _output_payload(
            status="validated",
            config=config,
            target_date=target_date,
            draft=draft,
            report=report_dict,
            article_path=None,
            mode=mode,
            extra={"research": research.to_dict(), "duration_seconds": round(time.monotonic() - started, 1)},
        )
        write_json_atomic(report_path(config), payload)
        _write_github_outputs({"status": "validated", "slug": draft.slug, "title": draft.title})
        print(json.dumps(payload, indent=2))
        logger.info("Dry run complete; no files were written to the content directory.")
        return 0

    target_dir = content_dir(config) if mode == "automatic" else draft_dir(config)
    article_path = target_dir / f"{draft.slug}.md"
    write_text_atomic(article_path, markdown)
    logger.info("Wrote %s (%s bytes)", article_path.relative_to(ROOT), len(markdown.encode("utf-8")))

    status = "published" if mode == "automatic" else "draft"
    record_publication(
        config,
        history,
        topic=topic,
        slug=draft.slug,
        title=draft.title,
        category=topic.category_slug,
        tags=draft.tags,
        word_count=int(report_dict["metrics"].get("word_count", 0)),
        status=status,
        target_date=target_date,
        provider=provider.name,
        model=provider.model,
    )

    payload = _output_payload(
        status=status,
        config=config,
        target_date=target_date,
        draft=draft,
        report=report_dict,
        article_path=article_path,
        mode=mode,
        extra={
            "topic": topic.to_dict(),
            "research": research.to_dict(),
            "duration_seconds": round(time.monotonic() - started, 1),
        },
    )
    write_json_atomic(report_path(config), payload)
    _write_github_outputs(
        {
            "status": status,
            "slug": draft.slug,
            "title": draft.title,
            "category": draft.category,
            "description": draft.description,
            "date": target_date.isoformat(),
            "article_path": str(article_path.relative_to(ROOT)),
            "article_url": _article_url(config, draft.slug),
            "word_count": report_dict["metrics"].get("word_count", 0),
            "reading_time": report_dict["metrics"].get("reading_time_minutes", 0),
            "provider": provider.name,
            "model": provider.model,
        }
    )

    print(json.dumps(payload, indent=2))
    return 0


def approve_draft(args: argparse.Namespace) -> int:
    config = apply_length_profile(load_config(args.config), args.length)
    slug = args.approve.strip()
    if not slug:
        raise PublishError("--approve requires a slug.")
    draft_path = draft_dir(config) / f"{slug}.md"
    if not draft_path.exists():
        logger.error("Draft not found: %s", draft_path)
        return 2
    if (content_dir(config) / f"{slug}.md").exists():
        logger.error("An article with this slug already exists in the content directory.")
        return 2

    text = draft_path.read_text(encoding="utf-8")
    target_date = date.fromisoformat(args.date) if args.date else _nepal_date(config)
    existing = [post for post in load_existing_posts(config) if post.get("slug") != slug]

    import frontmatter

    post = frontmatter.loads(text)
    if args.refresh_date:
        post.metadata["pubDate"] = target_date
    post.metadata["publishedAt"] = datetime.now(ZoneInfo("UTC")).replace(microsecond=0).isoformat()
    text = frontmatter.dumps(post) + "\n"

    report = validate_article(
        text,
        filename=f"{slug}.md",
        config=config,
        existing_posts=existing,
        research_urls=None,
        expected_category=None,
    )
    if not report.ok:
        logger.error("Draft failed re-validation: %s", "; ".join(report.errors))
        return 3

    destination = content_dir(config) / f"{slug}.md"
    write_text_atomic(destination, text)

    history = load_history(config)
    for entry in history.get("entries", []):
        if entry.get("slug") == slug and entry.get("status") == "draft":
            entry["status"] = "published"
            entry["date"] = str(post.metadata.get("pubDate", target_date))[:10]
            entry["approved_at"] = datetime.now(ZoneInfo("UTC")).replace(microsecond=0).isoformat()
    save_history(config, history)
    draft_path.unlink()

    title = str(post.metadata.get("title", ""))
    payload = {
        "status": "published",
        "mode": "approval",
        "slug": slug,
        "title": title,
        "category": str(post.metadata.get("category", "")),
        "description": str(post.metadata.get("description", "")),
        "date": str(post.metadata.get("pubDate", target_date))[:10],
        "article_path": str(destination.relative_to(ROOT)),
        "article_url": _article_url(config, slug),
        "validation": report.to_dict(),
        "word_count": report.metrics.get("word_count", 0),
        "reading_time": report.metrics.get("reading_time_minutes", 0),
    }
    write_json_atomic(report_path(config), payload)
    _write_github_outputs(
        {
            "status": "published",
            "slug": slug,
            "title": title,
            "category": payload["category"],
            "description": payload["description"],
            "date": payload["date"],
            "article_path": payload["article_path"],
            "article_url": payload["article_url"],
            "word_count": payload["word_count"],
            "reading_time": payload["reading_time"],
        }
    )
    logger.info("Promoted draft %s to %s", slug, destination.relative_to(ROOT))
    print(json.dumps(payload, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate and validate one blog article.")
    parser.add_argument("--config", default=None)
    parser.add_argument("--mode", choices=["automatic", "approval", "dry-run"], default=None)
    parser.add_argument("--provider", choices=["gemini", "groq", "openai", "mock"], default=None)
    parser.add_argument("--date", default=None, help="Override the publication date (YYYY-MM-DD)")
    parser.add_argument("--allow-same-day", action="store_true", help="Allow an additional manual article on a date that already has a post")
    parser.add_argument("--category", default=None, help="Force a category slug")
    parser.add_argument("--topic-request", default=None, help="Generate an article for this requested topic")
    parser.add_argument("--length", choices=["standard", "short"], default="standard", help="Article length profile")
    parser.add_argument("--no-research", action="store_true")
    parser.add_argument("--approve", default=None, help="Publish a previously generated draft by slug")
    parser.add_argument("--refresh-date", action="store_true", help="With --approve, set pubDate to today")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    configure_logging(args.verbose)

    if args.date:
        date.fromisoformat(args.date)  # fail fast on a malformed date

    try:
        if args.approve:
            return approve_draft(args)
        return run_pipeline(args)
    except PublishError as error:
        logger.error("%s", error)
        return 2
    except Exception as error:  # noqa: BLE001 - ensure the workflow gets a clean signal
        logger.exception("Unexpected pipeline error: %s", error)
        _write_github_outputs({"status": "failed", "stage": "pipeline", "error": str(error)[:500]})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
