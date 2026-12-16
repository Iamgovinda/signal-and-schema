"""Source gathering for article generation.

The pipeline does not trust the model to invent references. It fetches a small
set of pages from official documentation and Wikipedia, extracts the relevant
passages, and then allows the model to cite only those URLs.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote, urlparse

import requests
from bs4 import BeautifulSoup

from scripts.log_utils import get_logger

logger = get_logger("research")

WIKIPEDIA_API = "https://en.wikipedia.org/w/api.php"
WIKIPEDIA_SUMMARY = "https://en.wikipedia.org/api/rest_v1/page/summary/"


def _trusted_domain(host: str, trusted: list[str]) -> bool:
    host = host.lower().split(":", 1)[0].lstrip(".")
    return any(
        host == str(domain).lower().lstrip(".")
        or host.endswith("." + str(domain).lower().lstrip("."))
        for domain in trusted
    )


class ResearchError(RuntimeError):
    pass


@dataclass
class ResearchSource:
    title: str
    url: str
    excerpt: str
    kind: str = "web"

    @property
    def domain(self) -> str:
        return urlparse(self.url).netloc.lower()

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "url": self.url,
            "domain": self.domain,
            "excerpt": self.excerpt,
            "kind": self.kind,
        }


@dataclass
class ResearchBundle:
    topic_idea: str
    category: str
    sources: list[ResearchSource] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    grounding_brief: str = ""

    @property
    def allowed_urls(self) -> set[str]:
        return {source.url for source in self.sources}

    def brief(self) -> str:
        parts: list[str] = [
            f"TOPIC: {self.topic_idea}",
            f"CATEGORY: {self.category}",
            "",
            "VERIFIED SOURCE MATERIAL",
            "Only these URLs may be cited. Only make factual claims that are supported by the material below.",
            "",
        ]
        for index, source in enumerate(self.sources, start=1):
            parts.append(f"[{index}] {source.title}")
            parts.append(f"URL: {source.url}")
            parts.append(source.excerpt.strip())
            parts.append("")
        if self.grounding_brief:
            parts.append("ADDITIONAL RESEARCH NOTES (verify against the URLs above before citing):")
            parts.append(self.grounding_brief.strip())
            parts.append("")
        return "\n".join(parts).strip()

    def to_dict(self) -> dict[str, Any]:
        return {
            "topic": self.topic_idea,
            "category": self.category,
            "sources": [source.to_dict() for source in self.sources],
            "warnings": self.warnings,
            "allowed_urls": sorted(self.allowed_urls),
        }


def _headers(config: dict[str, Any]) -> dict[str, str]:
    return {
        "User-Agent": config["research"].get("user_agent", "signal-and-schema-bot/1.0"),
        "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.8",
    }


def _fetch(url: str, config: dict[str, Any], attempts: int = 2) -> requests.Response | None:
    timeout = int(config["research"].get("request_timeout_seconds", 25))
    last_error: Exception | None = None
    for attempt in range(attempts):
        try:
            response = requests.get(url, headers=_headers(config), timeout=timeout, allow_redirects=True)
            if response.status_code == 200:
                return response
            last_error = RuntimeError(f"HTTP {response.status_code}")
            if response.status_code in {429, 500, 502, 503, 504}:
                time.sleep(1.5 * (attempt + 1))
                continue
            break
        except requests.RequestException as error:  # pragma: no cover - network dependent
            last_error = error
            time.sleep(1.0 * (attempt + 1))
    if last_error:
        logger.warning("Fetch failed for %s: %s", url, last_error)
    return None


def _clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def _extract_html(response: requests.Response, max_chars: int, keywords: list[str]) -> tuple[str, str]:
    soup = BeautifulSoup(response.text, "html.parser")
    title = ""
    if soup.title and soup.title.string:
        title = _clean_text(soup.title.string)
    heading = soup.find("h1")
    if heading:
        title = _clean_text(heading.get_text(" ")) or title

    for tag in soup(["script", "style", "nav", "footer", "header", "aside", "form", "noscript"]):
        tag.decompose()

    container = soup.find("article") or soup.find("main") or soup.body or soup
    paragraphs = []
    for element in container.find_all(["p", "li", "pre", "code"]):
        text = _clean_text(element.get_text(" "))
        if len(text) >= 60:
            paragraphs.append(text)

    if not paragraphs:
        paragraphs = [_clean_text(container.get_text(" "))]

    lowered_keywords = [keyword.lower() for keyword in keywords if len(keyword) > 2]
    scored: list[tuple[int, int, str]] = []
    for index, paragraph in enumerate(paragraphs):
        haystack = paragraph.lower()
        score = sum(2 for keyword in lowered_keywords if keyword in haystack)
        if index < 3:
            score += 1
        scored.append((score, -index, paragraph))

    scored.sort(reverse=True)
    picked: list[str] = []
    total = 0
    for _, _, paragraph in scored:
        if total + len(paragraph) > max_chars and picked:
            break
        picked.append(paragraph)
        total += len(paragraph)
        if len(picked) >= 4:
            break

    return title, "\n\n".join(picked)[:max_chars]


def _wikipedia_sources(topic_queries: list[str], config: dict[str, Any], keywords: list[str]) -> list[ResearchSource]:
    if not config["research"].get("wikipedia_enabled", True):
        return []

    results: dict[str, str] = {}
    for query in topic_queries[:2]:
        url = (
            f"{WIKIPEDIA_API}?action=query&list=search&srsearch={quote(query)}"
            "&format=json&srlimit=2&utf8=1"
        )
        response = _fetch(url, config)
        if response is None:
            continue
        try:
            payload = response.json()
        except json.JSONDecodeError:
            continue
        for item in payload.get("query", {}).get("search", []):
            title = str(item.get("title", "")).strip()
            if title and title not in results:
                results[title] = title
        if len(results) >= 2:
            break

    sources: list[ResearchSource] = []
    for title in list(results)[:2]:
        summary_url = WIKIPEDIA_SUMMARY + quote(title.replace(" ", "_"))
        response = _fetch(summary_url, config)
        if response is None:
            continue
        try:
            payload = response.json()
        except json.JSONDecodeError:
            continue
        extract = _clean_text(str(payload.get("extract", "")))
        page_url = (
            payload.get("content_urls", {}).get("desktop", {}).get("page")
            or f"https://en.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}"
        )
        if len(extract) < 120:
            continue
        sources.append(
            ResearchSource(
                title=f"Wikipedia — {payload.get('title', title)}",
                url=str(page_url),
                excerpt=extract[: int(config["research"].get("max_chars_per_source", 5500))],
                kind="wikipedia",
            )
        )
    return sources


def gather_research(topic: Any, config: dict[str, Any]) -> ResearchBundle:
    bundle = ResearchBundle(topic_idea=topic.idea or topic.category_name, category=topic.category_name)
    if not config["research"].get("enabled", True):
        bundle.warnings.append("Research disabled by configuration; generation will be limited to sources explicitly provided.")
        return bundle

    max_sources = int(config["research"].get("max_sources", 6))
    max_chars = int(config["research"].get("max_chars_per_source", 5500))
    trusted_domains = config["research"].get("trusted_domains", [])

    seen: set[str] = set()
    for seed in topic.source_seeds:
        if len(bundle.sources) >= max_sources:
            break
        if seed in seen:
            continue
        seen.add(seed)
        response = _fetch(seed, config)
        if response is None:
            bundle.warnings.append(f"Could not fetch seed source: {seed}")
            continue
        content_type = response.headers.get("Content-Type", "")
        if "html" not in content_type and "xml" not in content_type:
            bundle.warnings.append(f"Skipped non-HTML seed source: {seed}")
            continue
        final_url = response.url if response.url.startswith("http") else seed
        if not _trusted_domain(urlparse(final_url).netloc, trusted_domains):
            bundle.warnings.append(f"Skipped source outside the trusted-domain list: {final_url}")
            continue
        title, excerpt = _extract_html(response, max_chars, topic.keywords)
        if len(excerpt) < 150:
            bundle.warnings.append(f"Seed source had too little extractable text: {seed}")
            continue
        bundle.sources.append(
            ResearchSource(
                title=title or urlparse(seed).netloc,
                url=final_url,
                excerpt=excerpt,
                kind="official-docs",
            )
        )

    for source in _wikipedia_sources(topic.research_queries, config, topic.keywords):
        if len(bundle.sources) >= max_sources:
            break
        if source.url in seen:
            continue
        seen.add(source.url)
        bundle.sources.append(source)

    if config["research"].get("use_gemini_grounding"):
        try:
            from scripts.ai_generator import gemini_grounding_brief

            brief, extra_sources = gemini_grounding_brief(topic, config)
            if brief:
                bundle.grounding_brief = brief
            for source in extra_sources:
                if len(bundle.sources) >= max_sources:
                    break
                if source.url not in seen:
                    seen.add(source.url)
                    bundle.sources.append(source)
        except Exception as error:  # noqa: BLE001 - optional feature, must not break publishing
            bundle.warnings.append(f"Gemini grounding unavailable: {error}")

    if not bundle.sources:
        raise ResearchError(
            "No research sources could be fetched. Refusing to generate without verifiable references."
        )

    logger.info(
        "Collected %d research sources for '%s' (%s)",
        len(bundle.sources),
        bundle.topic_idea,
        ", ".join(sorted({source.domain for source in bundle.sources})),
    )
    return bundle
