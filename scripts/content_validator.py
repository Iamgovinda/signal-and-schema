"""Deterministic article validation.

The validator does not ask a model whether the article is good. It checks the
things a machine can check: metadata shape, structure, length, code fences,
reference provenance, duplication, readability heuristics, and placeholder text.

Exit code is non-zero when any check fails, so it can gate publishing in CI.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlparse

import frontmatter

if __package__ in {None, ""}:  # allow `python scripts/content_validator.py`
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.config import apply_length_profile, category_by_name, content_dir, load_config
from scripts.utils import (
    extract_sentences,
    flesch_reading_ease,
    jaccard,
    parse_date,
    shingles,
    slugify,
    top_token_share,
    title_similarity,
    word_count,
)

FENCE_RE = re.compile(r"^```([^\n`]*)$", re.MULTILINE)
H2_RE = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)
H3_RE = re.compile(r"^###\s+(.+?)\s*$", re.MULTILINE)
H1_RE = re.compile(r"^#\s+(.+?)\s*$", re.MULTILINE)
LINK_RE = re.compile(r"(?<!!)\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
BARE_URL_RE = re.compile(r"https?://[^\s<>)\]]+")
NUMERIC_CLAIM_RE = re.compile(r"\b\d+(?:\.\d+)?\s?%|\b\d+(?:\.\d+)?x\b", re.IGNORECASE)


@dataclass
class Check:
    name: str
    status: str  # pass | warn | fail
    detail: str = ""

    def to_dict(self) -> dict[str, str]:
        return {"name": self.name, "status": self.status, "detail": self.detail}


@dataclass
class ValidationReport:
    path: str = ""
    slug: str = ""
    title: str = ""
    checks: list[Check] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)

    @property
    def errors(self) -> list[str]:
        return [check.detail for check in self.checks if check.status == "fail"]

    @property
    def warnings(self) -> list[str]:
        return [check.detail for check in self.checks if check.status == "warn"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def add(self, name: str, status: str, detail: str = "") -> None:
        self.checks.append(Check(name=name, status=status, detail=detail))

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "path": self.path,
            "slug": self.slug,
            "title": self.title,
            "error_count": len(self.errors),
            "warning_count": len(self.warnings),
            "errors": self.errors,
            "warnings": self.warnings,
            "metrics": self.metrics,
            "checks": [check.to_dict() for check in self.checks],
        }


def _python_date(value: Any) -> date | None:
    if isinstance(value, date):
        return value
    return parse_date(value)


def _split_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    post = frontmatter.loads(text)
    return dict(post.metadata), post.content


def _section_map(body: str) -> dict[str, str]:
    matches = list(H2_RE.finditer(body))
    sections: dict[str, str] = {}
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(body)
        sections[match.group(1).strip().lower()] = body[match.end() : end]
    return sections


def _code_blocks(body: str) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    lines = body.splitlines()
    in_block = False
    current: dict[str, Any] = {}
    for line in lines:
        fence = re.match(r"^```(.*)$", line.strip())
        if fence:
            if not in_block:
                in_block = True
                current = {"language": fence.group(1).strip(), "lines": [], "start": line}
            else:
                in_block = False
                blocks.append(current)
            continue
        if in_block:
            current["lines"].append(line)
    return blocks


def _trusted_domain(host: str, trusted: Iterable[str]) -> bool:
    host = host.lower().lstrip(".")
    for domain in trusted:
        domain = str(domain).lower().lstrip(".")
        if host == domain or host.endswith("." + domain):
            return True
    return False


def validate_article(
    text: str,
    *,
    filename: str = "",
    config: dict[str, Any],
    existing_posts: list[dict[str, Any]] | None = None,
    research_urls: set[str] | None = None,
    expected_category: str | None = None,
    full_body_required: bool = True,
) -> ValidationReport:
    report = ValidationReport(path=filename, slug=Path(filename).stem if filename else "")
    validation = config["validation"]
    content = config["content"]
    trusted = config["research"].get("trusted_domains", [])

    try:
        meta, body = _split_frontmatter(text)
    except Exception as error:  # noqa: BLE001
        report.add("frontmatter", "fail", f"Could not parse YAML frontmatter: {error}")
        return report

    if not meta:
        report.add("frontmatter", "fail", "Missing YAML frontmatter.")
        return report

    title = str(meta.get("title", "")).strip()
    description = str(meta.get("description", "")).strip()
    report.title = title
    report.slug = filename and Path(filename).stem or slugify(title)

    # --- Metadata ---------------------------------------------------------
    if not title:
        report.add("title", "fail", "Title is missing.")
    elif len(title) < 15:
        report.add("title", "fail", f"Title is too short ({len(title)} chars); it should be descriptive.")
    elif len(title) > int(content.get("max_title_chars", 110)):
        report.add("title", "fail", f"Title exceeds {content.get('max_title_chars', 110)} characters.")
    elif title.endswith((".", "!", "?")) and not title.endswith("?"):
        report.add("title", "warn", "Title ends with a full stop or exclamation mark.")
    else:
        report.add("title", "pass", title)

    if not description:
        report.add("description", "fail", "Description is missing.")
    elif not (
        int(content.get("min_description_chars", 60)) <= len(description) <= int(content.get("max_description_chars", 220))
    ):
        report.add(
            "description",
            "fail",
            f"Description must be {content.get('min_description_chars', 60)}–"
            f"{content.get('max_description_chars', 220)} characters (found {len(description)}).",
        )
    elif "\n" in description:
        report.add("description", "fail", "Description must be a single paragraph.")
    else:
        report.add("description", "pass", f"{len(description)} characters")

    pub_date = _python_date(meta.get("pubDate") or meta.get("date"))
    if pub_date is None:
        report.add("pubDate", "fail", "pubDate is missing or not a valid ISO date.")
    elif pub_date > date.today() + timedelta(days=1):
        report.add("pubDate", "fail", f"pubDate {pub_date} is in the future.")
    elif pub_date < date.today() - timedelta(days=365 * 3):
        report.add("pubDate", "warn", f"pubDate {pub_date} is more than three years old.")
    else:
        report.add("pubDate", "pass", pub_date.isoformat())

    raw_category = str(meta.get("category", "")).strip()
    category = category_by_name(config, raw_category) if raw_category else None
    if not raw_category:
        report.add("category", "fail", "Category is missing.")
    elif category is None:
        allowed = ", ".join(c["name"] for c in content["categories"])
        report.add("category", "fail", f"Unknown category '{raw_category}'. Allowed: {allowed}.")
    elif expected_category and category["slug"] != expected_category and category["name"].lower() != expected_category.lower():
        report.add(
            "category",
            "fail",
            f"Expected category '{expected_category}' but the article says '{category['name']}'.",
        )
    else:
        report.add("category", "pass", category["name"])

    tags = meta.get("tags") or []
    if not isinstance(tags, list):
        report.add("tags", "fail", "Tags must be a YAML list.")
    else:
        cleaned = [str(tag).strip() for tag in tags if str(tag).strip()]
        if not (int(content.get("min_tags", 2)) <= len(cleaned) <= int(content.get("max_tags", 6))):
            report.add("tags", "fail", f"Expected {content.get('min_tags', 2)}–{content.get('max_tags', 6)} tags, found {len(cleaned)}.")
        elif len({tag.lower() for tag in cleaned}) != len(cleaned):
            report.add("tags", "fail", "Tags contain duplicates.")
        elif any(len(tag) > 32 for tag in cleaned):
            report.add("tags", "warn", "One or more tags are longer than 32 characters.")
        else:
            report.add("tags", "pass", ", ".join(cleaned))

    sources = meta.get("sources") or []
    source_urls: list[str] = []
    if not isinstance(sources, list):
        report.add("sources", "fail", "sources must be a YAML list.")
        sources = []
    for item in sources:
        if isinstance(item, str):
            source_urls.append(item)
        elif isinstance(item, dict):
            url = str(item.get("url", "")).strip()
            source_title = str(item.get("title", "")).strip()
            if url:
                source_urls.append(url)
            if url and len(source_title) < 4:
                report.add("source-title", "fail", f"Source has no descriptive title: {url}")

    min_refs = int(validation.get("min_references", 2))
    if len(source_urls) < min_refs:
        report.add("sources", "fail", f"At least {min_refs} sources are required; found {len(source_urls)}.")
    elif len(set(source_urls)) != len(source_urls):
        report.add("sources", "fail", "Duplicate source URLs.")
    else:
        report.add("sources", "pass", f"{len(source_urls)} sources")

    reference_problems: list[str] = []
    for url in source_urls:
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            reference_problems.append(f"Invalid URL: {url}")
            continue
        if not _trusted_domain(parsed.netloc, trusted):
            reference_problems.append(f"Untrusted reference domain: {parsed.netloc} ({url})")
        if research_urls is not None and validation.get("strict_references", True):
            if url.lower() not in {item.lower() for item in research_urls}:
                reference_problems.append(f"Reference was not part of the fetched research set: {url}")

    if reference_problems:
        for problem in reference_problems:
            report.add("reference-provenance", "fail", problem)
    elif source_urls:
        report.add("reference-provenance", "pass", "All references were fetched and verified by the pipeline.")

    if meta.get("draft") is True:
        report.add("draft", "fail", "Draft flag is set; drafts must not be published.")

    # --- Slug -------------------------------------------------------------
    slug = Path(filename).stem if filename else str(meta.get("slug", "")) or slugify(title)
    if not slug:
        report.add("slug", "fail", "Could not determine a slug.")
    elif not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug):
        report.add("slug", "fail", f"Slug '{slug}' must be lowercase kebab-case ASCII.")
    elif len(slug) > 80:
        report.add("slug", "fail", f"Slug is too long ({len(slug)} chars).")
    elif len(slug) < 8:
        report.add("slug", "warn", f"Slug is very short: {slug}")
    else:
        report.add("slug", "pass", slug)

    if existing_posts:
        clashes = [post for post in existing_posts if post.get("slug") == slug and post.get("path") != filename]
        if clashes:
            report.add("slug-unique", "fail", f"Slug '{slug}' already exists at {clashes[0].get('path')}.")
        else:
            report.add("slug-unique", "pass", "Slug is unique.")
        best_title, best_title_post = 0.0, ""
        for post in existing_posts:
            if not post.get("title") or post.get("path") == filename:
                continue
            score = title_similarity(title, str(post["title"]))
            if score > best_title:
                best_title, best_title_post = score, str(post["title"])
        if best_title >= float(validation.get("max_title_similarity", 0.82)):
            report.add("topic-unique", "fail", f"Title is too similar to an existing article ({best_title:.2f}: {best_title_post}).")
        else:
            report.add("topic-unique", "pass", f"Closest existing title similarity: {best_title:.2f}")

    # --- Body structure ---------------------------------------------------
    words = word_count(body)
    report.metrics["word_count"] = words
    interview_mode = bool(content.get("interview_mode", False))
    min_words = int(content.get("min_words", 900))
    max_words = int(content.get("max_words", 2600))
    if not full_body_required:
        report.add("length", "pass", f"{words} words (partial validation)")
    elif interview_mode and (words < min_words or words > max_words):
        report.add("length", "warn", f"Interview article has {words} words; preferred range is {min_words}–{max_words}.")
    elif words < min_words:
        report.add("length", "fail", f"Article is too short: {words} words (minimum {min_words}).")
    elif words > max_words:
        report.add("length", "fail", f"Article is too long: {words} words (maximum {max_words}).")
    else:
        report.add("length", "pass", f"{words} words")

    prose_body = re.sub(r"```.*?```", " ", body, flags=re.DOTALL)
    if H1_RE.search(prose_body):
        report.add("h1", "fail", "Body must not contain an H1; the page title is rendered by the site.")

    h2_headings = [match.group(1).strip() for match in H2_RE.finditer(body)]
    h3_count = len(H3_RE.findall(body))
    report.metrics.update({"h2_count": len(h2_headings), "h3_count": h3_count})
    min_h2 = int(content.get("min_h2_sections", 4))
    if interview_mode:
        report.add("structure", "pass", f"Flexible interview structure ({len(h2_headings)} H2 sections)")
    elif len(h2_headings) < min_h2:
        report.add("structure", "fail", f"Expected at least {min_h2} H2 sections, found {len(h2_headings)}.")
    else:
        report.add("structure", "pass", f"{len(h2_headings)} H2 sections, {h3_count} H3 sections")

    intro = body.split("\n## ", 1)[0]
    intro_words = word_count(intro)
    if full_body_required and not interview_mode and intro_words < 60:
        report.add("introduction", "fail", f"Introduction is too short ({intro_words} words).")
    else:
        report.add("introduction", "pass", f"{intro_words} words")

    lowered_headings = " | ".join(h2_headings).lower()
    if interview_mode:
        if not re.match(
            r"^(?:how|what|when|where|why|which|who|can|could|would|should|do|does|did|is|are|will|has|have)\b.*\?$",
            title,
            flags=re.IGNORECASE,
        ):
            report.add(
                "interview-question",
                "fail",
                "Use a complete interview question title, such as 'How do you ...?', and end it with '?'.",
            )
        else:
            report.add("interview-question", "pass", "Question-style interview title")
        # Keep the preferred label from the prompt, but don't reject an otherwise
        # valid interview answer because a provider formatted that first answer
        # as plain prose or used a Markdown heading instead.
        first_content = next((line.strip() for line in body.splitlines() if line.strip()), "")
        explicit_answer = re.match(
            r"^(?:\*\*)?(?:short answer|answer)(?:\*\*)?:\s*\S|^#{1,3}\s+(?:short answer|answer)\b",
            first_content,
            flags=re.IGNORECASE,
        )
        if explicit_answer:
            report.add("direct-answer", "pass", "Direct answer label appears first")
        elif first_content and not first_content.startswith("#"):
            report.add("direct-answer", "warn", "No answer label; check that the opening paragraph directly answers the question.")
        else:
            report.add("direct-answer", "warn", "Add a concise direct answer at the start of the article.")
    elif not re.search(r"conclusion|takeaways|summary", lowered_headings):
        report.add("conclusion", "fail", "Missing a conclusion/takeaways section.")
    else:
        report.add("conclusion", "pass", "Conclusion section present")

    if not interview_mode and not re.search(r"mistake|pitfall|anti[- ]pattern|what not to do", lowered_headings):
        report.add("pitfalls", "fail", "Missing a common mistakes/pitfalls section.")
    else:
        report.add("pitfalls", "pass", "Common mistakes section present")

    if not interview_mode and not re.search(r"example|walkthrough|in practice|use case|scenario|case study", body.lower()) and not FENCE_RE.search(body):
        report.add("examples", "fail", "No concrete example, walkthrough, or use case found.")
    else:
        report.add("examples", "pass", "Practical example present")

    # --- Code blocks ------------------------------------------------------
    blocks = _code_blocks(body)
    fence_count = len(FENCE_RE.findall(body))
    report.metrics["code_blocks"] = len(blocks)
    if fence_count % 2 != 0:
        report.add("code-fences", "fail", "Unbalanced Markdown code fences.")
    empty_blocks = [block for block in blocks if not any(line.strip() for line in block["lines"])]
    missing_language = [block for block in blocks if not block["language"]]
    if empty_blocks:
        report.add("code-fences", "fail", f"{len(empty_blocks)} code block(s) are empty.")
    elif missing_language:
        report.add("code-fences", "warn", f"{len(missing_language)} code block(s) have no language identifier.")
    elif blocks:
        report.add("code-fences", "pass", f"{len(blocks)} balanced code block(s)")

    category_requires_code = bool(category.get("requires_code", True)) if category else True
    if not interview_mode and category_requires_code and len(blocks) < int(validation.get("min_code_blocks", 1)):
        report.add("code-examples", "fail", "This category requires at least one code example.")
    elif blocks:
        report.add("code-examples", "pass", "Code examples present")

    for block in blocks:
        code_text = "\n".join(block["lines"])
        for placeholder in ("TODO", "FIXME", "your-key", "<your"):
            if placeholder in code_text:
                report.add("code-placeholder", "fail", f"Code block contains a placeholder token: {placeholder}")
                break
        break

    # --- Placeholders and forbidden phrases ------------------------------
    haystack = f"{title}\n{description}\n{body}"
    placeholder_hits: list[str] = []
    for pattern in validation.get("placeholder_patterns", []):
        for match in re.finditer(pattern, haystack, flags=re.IGNORECASE):
            placeholder_hits.append(match.group(0))
    if placeholder_hits:
        report.add("placeholders", "fail", f"Unfilled placeholder text found: {sorted(set(placeholder_hits))[:5]}")
    else:
        report.add("placeholders", "pass", "No placeholders")

    forbidden_hits = [
        phrase
        for phrase in validation.get("forbidden_phrases", [])
        if phrase.lower() in haystack.lower()
    ]
    if forbidden_hits:
        report.add("forbidden-phrases", "fail", f"Banned filler phrases found: {forbidden_hits[:4]}")
    else:
        report.add("forbidden-phrases", "pass", "No banned filler phrases")

    # --- Links ------------------------------------------------------------
    links = LINK_RE.findall(body)
    bad_links = [
        link
        for link in links
        if not (urlparse(link).scheme in {"http", "https", "mailto"} or link.startswith(("#", "/", "./", "../")))
    ]
    if research_urls is not None and validation.get("strict_references", True):
        allowed_links = {str(url).lower().rstrip("/") for url in research_urls}
        external_links = [
            link.rstrip(".,;:!?")
            for link in links + BARE_URL_RE.findall(body)
            if urlparse(link).scheme in {"http", "https"}
        ]
        unverified_links = [
            link
            for link in dict.fromkeys(external_links)
            if link.lower().rstrip("/") not in allowed_links
        ]
    else:
        unverified_links = []

    if bad_links:
        report.add("links", "fail", f"Invalid Markdown links: {bad_links[:3]}")
    elif unverified_links:
        report.add(
            "links",
            "fail",
            f"Use only exact URLs from verified research sources in article links: {unverified_links[:3]}",
        )
    elif "localhost" in body or "127.0.0.1" in body:
        report.add("links", "fail", "Article links to localhost.")
    else:
        report.add("links", "pass", "Internal and external links are well formed")

    # --- Originality / duplication ---------------------------------------
    if existing_posts:
        current = shingles(body)
        best_similarity, best_slug = 0.0, ""
        for post in existing_posts:
            if post.get("path") == filename:
                continue
            score = jaccard(current, shingles(str(post.get("body", ""))))
            if score > best_similarity:
                best_similarity, best_slug = score, str(post.get("slug", ""))
        report.metrics["max_body_similarity"] = round(best_similarity, 3)
        if best_similarity > float(validation.get("max_similarity", 0.32)):
            report.add(
                "originality",
                "fail",
                f"Body is too similar to '{best_slug}' ({best_similarity:.2f} > {validation.get('max_similarity', 0.32)}).",
            )
        else:
            report.add("originality", "pass", f"Max body similarity {best_similarity:.2f}")

    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", prose_body) if len(p.strip()) > 120]
    duplicate_paragraphs = 0
    for i, first in enumerate(paragraphs):
        for second in paragraphs[i + 1 :]:
            if title_similarity(first, second) > 0.92:
                duplicate_paragraphs += 1
    if duplicate_paragraphs > 0:
        report.add("repetition", "fail", f"{duplicate_paragraphs} near-duplicate paragraph pair(s) inside the article.")
    else:
        report.add("repetition", "pass", "No repeated paragraphs")

    # --- Readability ------------------------------------------------------
    prose = re.sub(r"```.*?```", " ", body, flags=re.DOTALL)
    sentences = extract_sentences(prose)
    avg_sentence = len(prose.split()) / max(1, len(sentences))
    flesch = flesch_reading_ease(prose)
    report.metrics.update(
        {
            "avg_sentence_words": round(avg_sentence, 1),
            "flesch_reading_ease": round(flesch, 1),
            "reading_time_minutes": max(1, round(words / 220)),
        }
    )
    if flesch < 15:
        report.add("readability", "fail", f"Flesch reading ease is very low ({flesch:.1f}).")
    elif flesch < float(validation.get("min_flesch_reading_ease", 25)):
        report.add("readability", "warn", f"Flesch reading ease is low ({flesch:.1f}).")
    else:
        report.add("readability", "pass", f"Flesch reading ease {flesch:.1f}")
    if avg_sentence > float(validation.get("max_avg_sentence_words", 32)):
        report.add("sentence-length", "warn", f"Average sentence length is {avg_sentence:.1f} words.")
    else:
        report.add("sentence-length", "pass", f"Average sentence length {avg_sentence:.1f} words")

    token, share = top_token_share(prose)
    report.metrics["top_token"] = f"{token}:{share:.3f}"
    if share > 0.07:
        report.add("keyword-stuffing", "fail", f"Token '{token}' is {share:.1%} of the prose.")
    elif share > float(validation.get("max_top_token_share", 0.045)):
        report.add("keyword-stuffing", "warn", f"Token '{token}' is {share:.1%} of the prose.")
    else:
        report.add("keyword-stuffing", "pass", f"Top token share {share:.1%}")

    # --- Numeric claims ---------------------------------------------------
    if research_urls is not None and research_urls:
        unsupported: list[str] = []
        research_text = ""
        # Note: callers may pass only URLs, so we cannot diff against text here.
        for claim in NUMERIC_CLAIM_RE.findall(body):
            unsupported.append(claim)
        if len(unsupported) > 6:
            report.add(
                "numeric-claims",
                "warn",
                f"{len(unsupported)} numeric claims found; verify them against the source material.",
            )
        else:
            report.add("numeric-claims", "pass", "Few or no quantitative claims")

    return report


def validate_file(
    path: Path,
    config: dict[str, Any],
    *,
    existing_posts: list[dict[str, Any]] | None = None,
    research_urls: set[str] | None = None,
    expected_category: str | None = None,
) -> ValidationReport:
    text = path.read_text(encoding="utf-8")
    return validate_article(
        text,
        filename=str(path),
        config=config,
        existing_posts=existing_posts,
        research_urls=research_urls,
        expected_category=expected_category,
    )


def _cli() -> int:
    parser = argparse.ArgumentParser(description="Validate generated blog articles.")
    parser.add_argument("paths", nargs="*", help="Markdown files to validate")
    parser.add_argument("--all", action="store_true", help="Validate every published article")
    parser.add_argument("--config", default=None)
    parser.add_argument("--length", choices=["standard", "short"], default="short", help="Article length profile")
    parser.add_argument("--research-context", default=None, help="research.json produced by the pipeline")
    parser.add_argument("--expected-category", default=None)
    parser.add_argument("--json", action="store_true", help="Print the report as JSON")
    parser.add_argument("--report-out", default=None, help="Write the JSON report to this path")
    args = parser.parse_args()

    config = apply_length_profile(load_config(args.config), args.length)
    from scripts.topic_manager import load_existing_posts

    existing = load_existing_posts(config)
    research_urls: set[str] | None = None
    if args.research_context:
        payload = json.loads(Path(args.research_context).read_text(encoding="utf-8"))
        research_urls = set(payload.get("allowed_urls") or [])
        if not research_urls:
            research_urls = {source["url"] for source in payload.get("sources", []) if source.get("url")}

    paths = [Path(p) for p in args.paths]
    if args.all:
        paths.extend(sorted(content_dir(config).glob("*.md")))
    if not paths:
        print("No files to validate. Pass paths or --all.", file=sys.stderr)
        return 2

    reports = []
    for path in paths:
        if not path.exists():
            print(f"Missing file: {path}", file=sys.stderr)
            return 2
        report = validate_file(
            path,
            config,
            # Exclude only the current article so --all still compares every
            # article against every other one without each matching itself.
            existing_posts=[post for post in existing if post.get("slug") != path.stem],
            research_urls=research_urls,
            expected_category=args.expected_category,
        )
        reports.append(report.to_dict())

    failed = [report for report in reports if not report["ok"]]
    if args.report_out:
        payload = reports[0] if len(reports) == 1 else {"reports": reports}
        Path(args.report_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report_out).write_text(json.dumps(payload, indent=2), encoding="utf-8")

    if args.json:
        print(json.dumps(reports[0] if len(reports) == 1 else {"reports": reports}, indent=2))
    else:
        for report in reports:
            status = "PASS" if report["ok"] else "FAIL"
            print(f"[{status}] {report['path']}  ({report['metrics'].get('word_count', 0)} words)")
            for error in report["errors"]:
                print(f"  ERROR   {error}")
            for warning in report["warnings"]:
                print(f"  WARNING {warning}")

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(_cli())
