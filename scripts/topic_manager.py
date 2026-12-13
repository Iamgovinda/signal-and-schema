"""Topic history, category rotation, and duplicate-topic detection."""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import frontmatter

from scripts.config import content_dir, draft_dir, history_path
from scripts.utils import (
    jaccard,
    read_json,
    shingles,
    slugify,
    title_similarity,
    utc_iso,
    write_json_atomic,
)


@dataclass
class Topic:
    key: str
    idea: str
    category_slug: str
    category_name: str
    keywords: list[str] = field(default_factory=list)
    research_queries: list[str] = field(default_factory=list)
    source_seeds: list[str] = field(default_factory=list)
    invented: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "idea": self.idea,
            "category": self.category_slug,
            "category_name": self.category_name,
            "keywords": self.keywords,
            "research_queries": self.research_queries,
            "invented": self.invented,
        }


DEFAULT_HISTORY: dict[str, Any] = {
    "version": 1,
    "rotation_counter": 0,
    "entries": [],
}


def load_history(config: dict[str, Any]) -> dict[str, Any]:
    path = history_path(config)
    history = read_json(path, None)
    if not isinstance(history, dict):
        history = dict(DEFAULT_HISTORY)
    history.setdefault("version", 1)
    history.setdefault("rotation_counter", 0)
    history.setdefault("entries", [])
    return history


def save_history(config: dict[str, Any], history: dict[str, Any]) -> None:
    history["updated_at"] = utc_iso()
    write_json_atomic(history_path(config), history)


def history_keys(history: dict[str, Any]) -> set[str]:
    keys: set[str] = set()
    for entry in history.get("entries", []):
        for value in (entry.get("topic_key"), entry.get("slug")):
            if value:
                keys.add(str(value))
    return keys


def covered_titles(history: dict[str, Any]) -> list[str]:
    return [str(entry.get("title", "")) for entry in history.get("entries", []) if entry.get("title")]


def covered_categories(history: dict[str, Any]) -> dict[str, dict[str, Any]]:
    stats: dict[str, dict[str, Any]] = {}
    for entry in history.get("entries", []):
        slug = entry.get("category")
        if not slug:
            continue
        bucket = stats.setdefault(slug, {"count": 0, "last_date": "", "last_title": ""})
        bucket["count"] += 1
        entry_date = str(entry.get("date", ""))
        if entry_date >= bucket["last_date"]:
            bucket["last_date"] = entry_date
            bucket["last_title"] = str(entry.get("title", ""))
    return stats


def load_existing_posts(config: dict[str, Any]) -> list[dict[str, Any]]:
    """Read frontmatter from every published and draft article."""
    posts: list[dict[str, Any]] = []
    for directory in (content_dir(config), draft_dir(config)):
        if not directory.exists():
            continue
        for path in sorted(directory.glob("*.md")):
            try:
                post = frontmatter.load(path)
            except Exception:  # noqa: BLE001 - a broken file must not stop the pipeline
                continue
            posts.append(
                {
                    "path": str(path),
                    "slug": path.stem,
                    "title": str(post.get("title", "")),
                    "description": str(post.get("description", "")),
                    "category": str(post.get("category", "")),
                    "pub_date": post.get("pubDate") or post.get("date"),
                    "tags": [str(tag) for tag in (post.get("tags") or [])],
                    "body": post.content,
                }
            )
    return posts


def find_post_for_date(config: dict[str, Any], target: date) -> dict[str, Any] | None:
    for post in load_existing_posts(config):
        value = post.get("pub_date")
        if value is None:
            continue
        text = str(value)[:10]
        if text == target.isoformat():
            return post
    return None


def _keywords_for(idea: str, category_name: str, limit: int = 6) -> list[str]:
    from scripts.utils import STOPWORDS

    tokens = [t for t in re.findall(r"[a-zA-Z][a-zA-Z0-9+#.-]+", idea) if t.lower() not in STOPWORDS]
    keywords: list[str] = []
    for token in tokens:
        cleaned = token.strip(".,:;()").lower()
        if len(cleaned) > 2 and cleaned not in keywords:
            keywords.append(cleaned)
    keywords.append(category_name.lower())
    return keywords[:limit]


def select_category(config: dict[str, Any], history: dict[str, Any]) -> dict[str, Any]:
    """Least-recently-used category, avoiding an immediate repeat when possible."""
    categories = config["content"]["categories"]
    stats = covered_categories(history)
    counter = int(history.get("rotation_counter", 0))

    last_slug = ""
    last_date = ""
    for entry in history.get("entries", []):
        entry_date = str(entry.get("date", ""))
        if entry_date >= last_date:
            last_date = entry_date
            last_slug = str(entry.get("category", ""))

    ordered = list(categories)
    offset = counter % len(ordered)
    ordered = ordered[offset:] + ordered[:offset]

    def sort_key(category: dict[str, Any]) -> tuple[int, str, int]:
        slug = category["slug"]
        bucket = stats.get(slug, {"count": 0, "last_date": ""})
        immediate_repeat = 1 if slug == last_slug and len(ordered) > 1 else 0
        return (immediate_repeat, str(bucket.get("last_date", "")), int(bucket.get("count", 0)))

    return sorted(ordered, key=sort_key)[0]


def _idea_key(idea: str) -> str:
    return slugify(idea, max_length=70)


def is_duplicate_topic(
    title: str,
    history: dict[str, Any],
    existing_posts: list[dict[str, Any]],
    threshold: float = 0.72,
) -> bool:
    candidates = covered_titles(history) + [post["title"] for post in existing_posts if post.get("title")]
    best = 0.0
    for candidate in candidates:
        if not candidate:
            continue
        best = max(best, title_similarity(title, candidate))
    return best >= threshold


def select_topic(
    config: dict[str, Any],
    history: dict[str, Any],
    existing_posts: list[dict[str, Any]],
    target_date: date,
    forced_category: str | None = None,
    topic_request: str | None = None,
) -> Topic:
    if forced_category:
        from scripts.config import category_by_slug

        category = category_by_slug(config, forced_category)
        if category is None:
            raise ValueError(f"Unknown category: {forced_category}")
    elif topic_request and topic_request.strip():
        words = set(re.findall(r"[a-z0-9]+", topic_request.lower()))
        ranked = []
        for candidate in config["content"]["categories"]:
            category_words = set(re.findall(r"[a-z0-9]+", f"{candidate['name']} {candidate['slug']}".lower()))
            ranked.append((len(words & category_words), candidate))
        best_score = max(score for score, _ in ranked)
        category = next(item for score, item in ranked if score == best_score) if best_score else select_category(config, history)
    else:
        category = select_category(config, history)

    if topic_request and topic_request.strip():
        idea = topic_request.strip()
        key = _idea_key(idea)
        if key in history_keys(history):
            raise ValueError(f"This requested topic has already been published: {idea}")
        similarity = max(
            (title_similarity(idea, title) for title in covered_titles(history) + [p["title"] for p in existing_posts if p.get("title")]),
            default=0.0,
        )
        if similarity >= 0.8:
            raise ValueError(f"This requested topic is too similar to an article already published: {idea}")
        return Topic(
            key=key,
            idea=idea,
            category_slug=category["slug"],
            category_name=category["name"],
            keywords=_keywords_for(idea, category["name"]),
            research_queries=[idea, f"{idea} official documentation", f"{idea} best practices"],
            source_seeds=[str(url) for url in category.get("sources", [])],
        )

    ideas: list[str] = [str(idea) for idea in category.get("ideas", [])]
    used_keys = history_keys(history)
    used_titles = covered_titles(history)
    existing_titles = [post["title"] for post in existing_posts if post.get("title")]

    candidates: list[tuple[float, str]] = []
    for idea in ideas:
        key = _idea_key(idea)
        if key in used_keys:
            continue
        similarity = 0.0
        for title in used_titles + existing_titles:
            similarity = max(similarity, title_similarity(idea, title))
        if similarity >= 0.8:
            continue
        candidates.append((similarity, idea))

    if not candidates:
        # Every curated idea has been covered: ask the model for a fresh one.
        return Topic(
            key="",
            idea="",
            category_slug=category["slug"],
            category_name=category["name"],
            keywords=[category["name"].lower()],
            research_queries=[category["name"]],
            source_seeds=[str(url) for url in category.get("sources", [])],
            invented=True,
        )

    candidates.sort(key=lambda item: item[0])
    rng = random.Random(f"{target_date.isoformat()}:{category['slug']}:{len(history.get('entries', []))}")
    shortlist = candidates[: min(3, len(candidates))]
    similarity, idea = rng.choice(shortlist)

    return Topic(
        key=_idea_key(idea),
        idea=idea,
        category_slug=category["slug"],
        category_name=category["name"],
        keywords=_keywords_for(idea, category["name"]),
        research_queries=[
            idea,
            f"{idea} documentation",
            f"{idea} best practices",
            category["name"],
        ],
        source_seeds=[str(url) for url in category.get("sources", [])],
        invented=False,
    )


def body_similarity(body: str, existing_posts: list[dict[str, Any]]) -> tuple[float, str]:
    current = shingles(body)
    best = 0.0
    best_slug = ""
    for post in existing_posts:
        score = jaccard(current, shingles(str(post.get("body", ""))))
        if score > best:
            best = score
            best_slug = str(post.get("slug", ""))
    return best, best_slug


def record_publication(
    config: dict[str, Any],
    history: dict[str, Any],
    *,
    topic: Topic,
    slug: str,
    title: str,
    category: str,
    tags: list[str],
    word_count: int,
    status: str,
    target_date: date,
    provider: str,
    model: str,
) -> None:
    history.setdefault("entries", []).append(
        {
            "date": target_date.isoformat(),
            "title": title,
            "slug": slug,
            "topic_key": topic.key or _idea_key(title),
            "category": category,
            "tags": tags,
            "keywords": topic.keywords,
            "word_count": word_count,
            "status": status,
            "provider": provider,
            "model": model,
            "created_at": utc_iso(),
        }
    )
    history["rotation_counter"] = int(history.get("rotation_counter", 0)) + 1
    save_history(config, history)


def history_summary(history: dict[str, Any], limit: int = 40) -> list[str]:
    lines: list[str] = []
    for entry in history.get("entries", [])[-limit:]:
        lines.append(f"- {entry.get('date', '')}: {entry.get('title', '')} ({entry.get('category', '')})")
    return lines
