"""Configurable AI provider layer for article generation.

Supported providers:

* ``gemini``   — Google Gemini API (free tier available, rate limited)
* ``openai``   — any OpenAI-compatible ``/chat/completions`` endpoint
* ``groq``     — GroqCloud OpenAI-compatible API
* ``mock``     — deterministic offline fixture, for tests and CI smoke runs

Only the Python process ever sees API keys. Nothing is written to the site.
"""

from __future__ import annotations

import json
import os
import random
import re
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import requests

from scripts.config import ROOT
from scripts.log_utils import get_logger
from scripts.utils import slugify, truncate

logger = get_logger("ai")


class AIError(RuntimeError):
    """Raised when generation cannot produce a usable response."""


class MissingCredentials(AIError):
    pass


class RateLimited(AIError):
    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


@dataclass
class ArticleDraft:
    title: str
    slug: str
    description: str
    category: str
    tags: list[str]
    body: str
    sources: list[dict[str, str]] = field(default_factory=list)
    primary_keyword: str = ""
    provider: str = ""
    model: str = ""
    dropped_sources: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "slug": self.slug,
            "description": self.description,
            "category": self.category,
            "tags": self.tags,
            "primary_keyword": self.primary_keyword,
            "provider": self.provider,
            "model": self.model,
            "word_count": len(self.body.split()),
            "sources": self.sources,
            "dropped_sources": self.dropped_sources,
        }


ARTICLE_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "title": {"type": "STRING"},
        "slug": {"type": "STRING"},
        "description": {"type": "STRING"},
        "category": {"type": "STRING"},
        "tags": {"type": "ARRAY", "items": {"type": "STRING"}},
        "primary_keyword": {"type": "STRING"},
        "body_markdown": {"type": "STRING"},
        "sources": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "title": {"type": "STRING"},
                    "url": {"type": "STRING"},
                },
                "required": ["url"],
            },
        },
    },
    "required": [
        "title",
        "slug",
        "description",
        "category",
        "tags",
        "primary_keyword",
        "body_markdown",
        "sources",
    ],
}

SYSTEM_PROMPT = """You are a senior Databricks and Apache Spark data engineer and technical writer. You publish practical, technically rigorous engineering articles for working data engineers.

EDITORIAL SCOPE — STRICT:
- Every article must be specifically about Azure Databricks / Databricks or Apache Spark / PySpark.
- Allowed angles include Spark execution, query plans, joins, shuffle, partitioning, skew, caching, Structured Streaming, Delta Lake, Auto Loader, CDC, Unity Catalog, workflows, orchestration, reliability, observability, security, governance, and cost/performance tuning in Databricks.
- Prioritize realistic scenario-based engineering questions and answers: production symptoms, constraints, trade-offs, debugging, failure recovery, scaling, and architecture decisions.
- Databricks system design is in scope: design end-to-end lakehouse/data platforms, batch and streaming pipelines, CDC architectures, multi-workspace or multi-tenant governance, resilient orchestration, and cost-aware production systems using Databricks and Spark.
- Do not generate general Python, SQL, cloud, AI/LLM, Snowflake, Airflow, dbt, generic system-design, career, or personal-development articles unless the core problem is explicitly solved using Databricks or Spark.
- If a proposed topic is outside this scope, replace it with a distinct Databricks or Spark topic. Never publish an off-scope article.

Your job is to write one original, accurate, useful article. You are accountable for every claim.

Hard rules:
1. NEVER invent references, statistics, benchmarks, version numbers, quotes, or company facts. If the research
   material does not support a specific number, make a qualitative statement instead of inventing one.
2. Cite ONLY exact URLs copied from the numbered VERIFIED SOURCE MATERIAL entries. Do not derive, shorten,
   redirect, or add other URLs to the sources array or article body. If a source does not support a claim, omit
   that claim rather than finding another source from memory.
3. Use concrete, fictional examples for company or dataset names. Never include confidential employer, client,
   or customer information.
4. Do not mention being an AI, do not write meta-commentary about the article, and do not apologise.
5. Avoid marketing language, filler, keyword stuffing, and phrases such as "in today's fast-paced world".
6. The article must be technically correct and specific enough that a working engineer can apply it today.
7. Write in a natural, grounded voice, like an engineer explaining the subject to another engineer. Prefer plain English and direct sentences over polished corporate language.
8. Vary sentence length and paragraph structure. Do not make every section follow the same pattern or repeat the question in different words.
9. Avoid stock AI transitions and empty phrases such as "Let's dive in", "It's worth noting", "In the ever-evolving landscape", "At its core", "In conclusion", and "Whether you are a beginner or an expert".
10. Do not invent personal stories, production incidents, opinions, or first-hand experience for the author. Use neutral examples unless the research material or author context supports a personal claim.
11. Explain the reason behind a recommendation. Be specific about trade-offs, limitations, and cases where an approach may not be suitable.
12. For scenario-based articles, state the scenario, constraints, symptoms, and success criteria before proposing a solution. Explain the diagnosis and why alternative approaches may fail.
13. For system-design articles, cover requirements, data flow, component choices, failure handling, scalability, security/governance, observability, and cost trade-offs where relevant. Include a text-based architecture diagram when it materially improves clarity.
14. Keep all examples grounded in Databricks and/or Spark. Do not drift into unrelated technologies as the main subject.

Output valid JSON matching the requested schema. The body_markdown field contains the article body only."""


def _build_prompt(
    topic: Any,
    config: dict[str, Any],
    research: Any,
    existing_titles: list[str],
    target_date: date,
    feedback: list[str] | None = None,
) -> str:
    content = config["content"]
    target = f"{content.get('target_min_words', 1200)}–{content.get('target_max_words', 1800)}"
    min_sections = int(content.get("min_h2_sections", 4))
    planned_sections = f"{min_sections}-{max(min_sections, min_sections + 2)}"
    categories = ", ".join(category["name"] for category in content["categories"])
    recent = "\n".join(f"- {title}" for title in existing_titles[-40:]) or "- (none yet)"
    invented_note = ""
    if getattr(topic, "invented", False):
        invented_note = (
            "The curated topic list is exhausted. Propose a fresh, specific topic inside the category that is "
            "meaningfully different from every existing article listed below. State it as the title."
        )

    feedback_block = ""
    if feedback:
        feedback_block = (
            "\n\nThe previous attempt failed validation. Fix every issue below and regenerate the whole article:\n"
            + "\n".join(f"- {item}" for item in feedback)
        )

    if content.get("interview_mode"):
        length_instructions = (
            f"TARGET LENGTH: about {content.get('target_min_words', 300)}-{content.get('target_max_words', 500)} "
            "words; prioritize a complete answer over hitting a word count. Do not pad."
        )
        editorial_requirements = f"""FORMAT: concise technical interview answer.
- Treat TOPIC / ANGLE as a subject seed, not as a title to copy. Write the title as one natural, grammatically complete interview question. It must start with an interrogative form such as "How do you", "How would you", "What is", "When would you", or "Why does", and end with a question mark. Do not use statement titles or "How to ..." titles.
- Answer that exact question immediately. The first body line must be **Short answer:** followed by a direct answer in 1-3 sentences.
- Then explain the key reasoning and trade-off in a few short sections. Use headings only when they help; there is no required section, paragraph, or code-block count.
- Aim for {content.get('target_min_words', 300)}-{content.get('target_max_words', 500)} useful words. Stay focused and never add filler to reach a number.
- Add a small, realistic code or architecture example only when it makes the answer clearer. Explain any important assumption.
- End with one practical takeaway or a concise interview-ready summary; do not add boilerplate conclusions or generic mistake lists.
- Do not use an H1 or include YAML frontmatter. Keep Markdown clean, use short paragraphs, and avoid unsupported claims.
- For Databricks ML pipeline topics, distinguish ingestion, validation, feature/label preparation, training, and orchestration only where relevant to the question.
- Before returning JSON, verify the title is a real interview question and every source URL is copied exactly from a numbered VERIFIED SOURCE MATERIAL entry.
"""
    else:
        length_instructions = f"""TARGET LENGTH: {target} words of body prose (excluding code blocks is not allowed as an excuse to write less).

LENGTH CONTROL:
- Treat {content.get('target_min_words', 1200)} words as a hard minimum for body_markdown, not an estimate.
- Plan {planned_sections} substantive sections and develop each with concrete explanations, trade-offs, and examples.
- Before returning JSON, check the body length. If it is short, expand it with useful technical detail until it clears the minimum.
- Do not satisfy the length target with repetition, code blocks, or headings."""
        editorial_requirements = f"""EDITORIAL REQUIREMENTS:
- Open with 2-4 short introductory paragraphs that establish a concrete engineering problem. Do not use an H1.
- Use "##" for main sections and "###" for subsections. At least {min_sections} H2 sections.
- Include at least one realistic code example (fenced block with a language identifier). The code must be
  syntactically plausible, use realistic names, and be explained in prose. Do not include pseudo-code without
  labelling it as such.
- Include a section on real-world use cases or a scenario-based walkthrough.
- Include a "## Common mistakes" section with specific, non-generic pitfalls.
- Include a "## Conclusion" section that summarises the practical takeaways without repeating the introduction.
- Do not add a "References" or "Sources" heading; the website renders the sources you return separately.
- Do not include YAML frontmatter in body_markdown.
- Use short paragraphs, descriptive headings, and tables where a comparison is clearer than prose.
- Write like a thoughtful engineer, not a marketing writer or a textbook. Use everyday wording where it is accurate; explain jargon when a reader may not know it.
- Do not force a fixed introduction, "Common mistakes", or "Conclusion" pattern if it makes the article repetitive. Give each section a clear reason to exist.
- Avoid predictable filler openings such as "In today's data-driven world" and generic endings such as "By following these best practices".
- Use realistic examples to explain a point, but do not pretend that a fictional scenario happened to the author or at a real company.
- If the research material is thin on a sub-topic, state the limitation instead of inventing detail.
"""

    return f"""Write a technical blog article within this strict editorial scope: Azure Databricks / Databricks and Apache Spark / PySpark only. Choose practical engineering topics, with a strong preference for scenario-based interview questions and production problem-solving. Databricks system design and end-to-end architecture are explicitly encouraged. Reject or reframe any topic that is mainly about another technology or a generic software/data-engineering concept.

DATE: {target_date.isoformat()}
CATEGORY: {topic.category_name}
TOPIC / ANGLE: {getattr(topic, "idea", "") or "(choose a fresh topic within the category)"}
{invented_note}
{length_instructions}
AUDIENCE: working data engineers, analytics engineers, and software engineers who want practical depth.
ALLOWED CATEGORIES: {categories}

RECENT AND EXISTING ARTICLE TITLES (do not duplicate their topics, angles, or examples):
{recent}

{editorial_requirements}

METADATA RULES:
- title: specific and SEO-friendly, under {content.get('max_title_chars', 110)} characters, no clickbait, no "Ultimate guide".
- slug: lowercase ASCII kebab-case, 4-9 words, no dates, no stopword padding.
- description: 80-{content.get('max_description_chars', 220) - 10} characters, one or two sentences, concrete about what the reader will learn.
- category: exactly one of the allowed category names.
- tags: 3-{content.get('max_tags', 6)} short tags, title case, no duplicates.
- primary_keyword: a concise search phrase that accurately describes the article.
- sources: choose 2-{config['validation'].get('min_references', 2) + 2} entries from the numbered VERIFIED SOURCE MATERIAL only. Copy each URL character-for-character; never use a remembered or inferred URL.

RESEARCH MATERIAL:
{research.brief()}
{feedback_block}
"""


class BaseProvider:
    name = "base"

    def __init__(self, config: dict[str, Any]):
        self.config = config
        self.ai = config["ai"]
        self.model = self.ai.get("model", "")

    def generate_json(self, system: str, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    def _post_with_retries(
        self,
        url: str,
        payload: dict[str, Any],
        headers: dict[str, str],
        max_retries: int,
        timeout: int,
    ) -> dict[str, Any]:
        base_delay = float(self.ai.get("retry_base_seconds", 5))
        last_error: Exception | None = None

        for attempt in range(max_retries + 1):
            try:
                response = requests.post(url, json=payload, headers=headers, timeout=timeout)
            except requests.Timeout as error:
                last_error = error
                logger.warning("AI request timed out (attempt %d/%d)", attempt + 1, max_retries + 1)
            except requests.RequestException as error:
                last_error = error
                logger.warning("AI request failed: %s (attempt %d/%d)", error, attempt + 1, max_retries + 1)
            else:
                if response.status_code == 200:
                    return response.json()
                if response.status_code in {429, 500, 502, 503, 504}:
                    retry_after = response.headers.get("Retry-After")
                    delay = float(retry_after) if retry_after and retry_after.isdigit() else base_delay * (2**attempt)
                    delay += random.uniform(0, 1.5)
                    if attempt < max_retries:
                        logger.warning(
                            "AI provider returned HTTP %d; retrying in %.1fs (attempt %d/%d)",
                            response.status_code,
                            delay,
                            attempt + 1,
                            max_retries + 1,
                        )
                        time.sleep(delay)
                        continue
                    logger.warning(
                        "AI provider returned HTTP %d; no retries remain.",
                        response.status_code,
                    )
                    raise RateLimited(f"Provider rate limited or unavailable: HTTP {response.status_code}", delay)
                detail = truncate(response.text, 600)
                raise AIError(f"Provider returned HTTP {response.status_code}: {detail}")

            if attempt < max_retries:
                time.sleep(base_delay * (2**attempt) + random.uniform(0, 1.5))

        raise AIError(f"AI request failed after {max_retries + 1} attempts: {last_error}")


class GeminiProvider(BaseProvider):
    """Gemini Interactions API provider for current Gemini models."""

    name = "gemini"
    endpoint = "https://generativelanguage.googleapis.com/v1beta/interactions"

    def __init__(self, config: dict[str, Any]):
        super().__init__(config)
        placeholders = {"no", "none", "changeme", "your-key"}
        self.api_keys = list(
            dict.fromkeys(
                value.strip()
                for name in ("GEMINI_API_KEY_1", "GEMINI_API_KEY_2", "GEMINI_API_KEY", "GOOGLE_API_KEY")
                if (value := os.environ.get(name, "").strip()) and value.lower() not in placeholders
            )
        )
        if not self.api_keys:
            raise MissingCredentials(
                "No Gemini API key is set. Add GEMINI_API_KEY_1 or GEMINI_API_KEY_2 as a GitHub Actions secret "
                "or in your local .env file."
            )

    @staticmethod
    def _normalize_schema(value: Any) -> Any:
        """Convert the legacy GenerateContent schema types to JSON Schema types."""
        if isinstance(value, dict):
            return {
                key: (
                    child.lower()
                    if key == "type" and isinstance(child, str)
                    else GeminiProvider._normalize_schema(child)
                )
                for key, child in value.items()
            }
        if isinstance(value, list):
            return [GeminiProvider._normalize_schema(item) for item in value]
        return value

    @staticmethod
    def _output_text(data: dict[str, Any]) -> str:
        direct = data.get("output_text")
        if isinstance(direct, str) and direct.strip():
            return direct.strip()

        parts: list[str] = []
        for step in data.get("steps", []):
            if not isinstance(step, dict) or step.get("type") != "model_output":
                continue
            content = step.get("content", [])
            if isinstance(content, str):
                parts.append(content)
            elif isinstance(content, list):
                parts.extend(
                    item["text"]
                    for item in content
                    if isinstance(item, dict)
                    and item.get("type") == "text"
                    and isinstance(item.get("text"), str)
                )
        return "".join(parts).strip()

    def generate_json(self, system: str, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "model": self.model,
            "input": prompt,
            "system_instruction": system,
            "store": False,
            "generation_config": {
                "temperature": float(self.ai.get("temperature", 0.75)),
                "max_output_tokens": int(self.ai.get("max_output_tokens", 8192)),
            },
            "response_format": {
                "type": "text",
                "mime_type": "application/json",
                "schema": self._normalize_schema(schema),
            },
        }
        last_error: AIError | None = None
        for index, api_key in enumerate(self.api_keys):
            try:
                headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}
                data = self._post_with_retries(
                    self.endpoint,
                    payload,
                    headers,
                    max_retries=int(self.ai.get("max_retries", 1)),
                    timeout=int(self.ai.get("timeout_seconds", 180)),
                )

                status = data.get("status")
                if status and status != "completed":
                    raise AIError(f"Gemini interaction did not complete (status={status}).")
                text = self._output_text(data)
                if not text:
                    raise AIError(f"Gemini returned an empty response: {truncate(json.dumps(data), 600)}")

                usage = data.get("usage", {})
                logger.info(
                    "Gemini usage: prompt=%s output=%s total=%s",
                    usage.get("total_input_tokens"),
                    usage.get("total_output_tokens"),
                    usage.get("total_tokens"),
                )
                return _parse_json_response(text)
            except AIError as error:
                last_error = error
                if index + 1 < len(self.api_keys):
                    logger.warning("Gemini key %d failed; trying configured key %d: %s", index + 1, index + 2, error)

        assert last_error is not None
        raise last_error


class OpenAIProvider(BaseProvider):
    name = "openai"

    def __init__(self, config: dict[str, Any]):
        super().__init__(config)
        self.api_key = os.environ.get("OPENAI_API_KEY", "")
        if not self.api_key:
            raise MissingCredentials("OPENAI_API_KEY is not set.")
        self.base_url = str(config["ai"].get("openai", {}).get("base_url", "https://api.openai.com/v1")).rstrip("/")
        if not self.model or self.model.startswith("gemini"):
            self.model = str(config["ai"].get("openai", {}).get("model", "gpt-4o-mini"))

    def _response_format(self, schema: dict[str, Any]) -> dict[str, Any]:
        return {"type": "json_object"}

    def generate_json(self, system: str, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt + "\n\nReturn a JSON object with these fields: " + ", ".join(schema.get("required", []))},
            ],
            "temperature": float(self.ai.get("temperature", 0.75)),
            "max_tokens": int(self.ai.get("max_output_tokens", 16000)),
            "response_format": self._response_format(schema),
        }
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        data = self._post_with_retries(
            f"{self.base_url}/chat/completions",
            payload,
            headers,
            max_retries=int(self.ai.get("max_retries", 4)),
            timeout=int(getattr(self, "timeout_seconds", self.ai.get("timeout_seconds", 180))),
        )
        try:
            text = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError) as error:
            raise AIError(f"Unexpected OpenAI response shape: {truncate(json.dumps(data), 600)}") from error
        return _parse_json_response(text)


class OpenRouterProvider(OpenAIProvider):
    """OpenRouter's free-model router; never select a paid model."""

    name = "openrouter"

    def __init__(self, config: dict[str, Any]):
        BaseProvider.__init__(self, config)
        self.api_key = os.environ.get("OPENROUTER_API_KEY", "")
        if not self.api_key:
            raise MissingCredentials("OPENROUTER_API_KEY is not set.")
        self.base_url = "https://openrouter.ai/api/v1"
        self.model = "openrouter/free"
        self.timeout_seconds = 90

    def generate_json(self, system: str, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        return super().generate_json(system, prompt, schema)


class GroqProvider(OpenAIProvider):
    """GroqCloud's OpenAI-compatible chat completions API."""

    name = "groq"

    def __init__(self, config: dict[str, Any]):
        BaseProvider.__init__(self, config)
        self.api_key = os.environ.get("GROQ_API_KEY", "")
        if not self.api_key:
            raise MissingCredentials("GROQ_API_KEY is not set.")
        self.base_url = "https://api.groq.com/openai/v1"
        self.model = str(config["ai"].get("groq", {}).get("model", "openai/gpt-oss-120b"))
        self.timeout_seconds = 120

    @staticmethod
    def _strict_schema(schema: dict[str, Any]) -> dict[str, Any]:
        """Convert our article schema to Groq's strict JSON Schema subset."""
        normalized = GeminiProvider._normalize_schema(schema)

        def constrain(value: Any) -> Any:
            if isinstance(value, list):
                return [constrain(item) for item in value]
            if not isinstance(value, dict):
                return value

            result = {key: constrain(child) for key, child in value.items()}
            if result.get("type") == "object":
                properties = result.get("properties", {})
                result["required"] = list(properties)
                result["additionalProperties"] = False
            return result

        return constrain(normalized)

    def _response_format(self, schema: dict[str, Any]) -> dict[str, Any]:
        return {
            "type": "json_schema",
            "json_schema": {
                "name": "generated_article",
                "strict": True,
                "schema": self._strict_schema(schema),
            },
        }

    def generate_json(self, system: str, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        return OpenAIProvider.generate_json(self, system, prompt, schema)


class CloudflareProvider(OpenAIProvider):
    """Cloudflare Workers AI through its OpenAI-compatible endpoint."""

    name = "cloudflare"

    def __init__(self, config: dict[str, Any]):
        BaseProvider.__init__(self, config)
        self.api_key = os.environ.get("CLOUDFLARE_API_TOKEN", "")
        account_id = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "")
        if not self.api_key:
            raise MissingCredentials("CLOUDFLARE_API_TOKEN is not set.")
        if not account_id:
            raise MissingCredentials("CLOUDFLARE_ACCOUNT_ID is not set.")
        self.base_url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1"
        self.model = str(config["ai"].get("cloudflare", {}).get(
            "model", "@cf/google/gemma-4-26b-a4b-it"
        ))
        self.timeout_seconds = 60


class MockProvider(BaseProvider):
    """Deterministic fixture used by tests and CI smoke runs. Never publishes by default."""

    name = "mock"

    def __init__(self, config: dict[str, Any]):
        super().__init__(config)
        self.model = "mock-v1"

    def generate_json(self, system: str, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        fixture_path = ROOT / "scripts" / "fixtures" / "mock_article.json"
        if not fixture_path.exists():
            raise AIError(f"Mock fixture missing: {fixture_path}")
        fixture = json.loads(fixture_path.read_text(encoding="utf-8"))

        topic_match = re.search(r"^TOPIC / ANGLE: (.+)$", prompt, flags=re.MULTILINE)
        category_match = re.search(r"^CATEGORY: (.+)$", prompt, flags=re.MULTILINE)
        date_match = re.search(r"^DATE: (\d{4}-\d{2}-\d{2})$", prompt, flags=re.MULTILINE)
        urls = re.findall(r"^URL: (https?://\S+)$", prompt, flags=re.MULTILINE)

        topic = (topic_match.group(1).strip() if topic_match else "A practical engineering workflow")
        category = (category_match.group(1).strip() if category_match else "Data Engineering")
        run_date = date_match.group(1) if date_match else date.today().isoformat()

        sources = []
        for index, url in enumerate(dict.fromkeys(urls)):
            sources.append({"title": f"Reference {index + 1}", "url": url})
            if len(sources) >= 3:
                break

        body = fixture["body_markdown"]
        # Add enough instructional prose for the fixture to exercise the same
        # deterministic length checks as a real draft. This content is only
        # used by explicit dry runs and must never be published.
        body += """

## Make the change observable

Before tuning a system, define the behaviour that must stay correct. Choose one input that represents the normal path, one that represents a boundary, and one that represents a failure. Record what the system should produce for each case. This small table turns a vague engineering goal into a repeatable check that another person can run after the implementation changes.

For a data workflow, useful signals include the input row count, output row count, number of rejected records, and the age of the newest processed event. A dashboard is helpful, but a simple log line or assertion is enough for a local exercise. The important point is to record the measurement before and after the change with the same input and configuration.

## Test the recovery path

The happy path only proves that work can complete once. A production system also needs a defined recovery path. Stop the process after it has started writing, then run it again. Inspect whether the second attempt produces the same result as a clean run. If it does not, identify which side effect needs an idempotency key, a transaction boundary, or a checkpoint.

Keep test data small enough that a person can inspect it by hand. Include an empty input, a malformed record, and a repeated event when those cases apply. These examples are useful because they make assumptions visible: an empty batch may be valid on a quiet day, while a repeated event may be expected after a retry. The right behaviour belongs in the design, not in an accidental default.

## Roll out in small steps

Use a representative sample before sending a change to the full workload. Compare the output with a trusted baseline and look for changes in both correctness and resource use. If the result differs, preserve the sample and the configuration so the difference can be reproduced. Avoid changing several independent settings at once; otherwise it becomes difficult to tell which change caused an improvement or regression.

For a scheduled job, start with one manually triggered run and inspect its logs and generated files. Confirm that a retry does not create a second article or overwrite an unrelated file. Then enable the schedule and review the first automated run. A clear rollback step is part of the rollout: know which commit to revert and how to restore the previous generated output.

## Keep the example useful

An example should show its assumptions next to the code. State the expected input shape, the unit of work, and what happens when a precondition is not met. Avoid hiding important setup in an ellipsis or an unexplained environment variable. When a sample omits production details, say which parts are illustrative so readers do not mistake a teaching snippet for a drop-in deployment.

Small examples are also easier to validate. A reader can run the code, compare the output, and adapt one decision at a time. That makes a tutorial more useful than a list of settings without context. A good explanation connects each setting to a failure mode and gives the reader a way to notice when that failure is happening.

## Review the result

Before calling a change complete, review the output as a user would. Check the title and summary, follow each reference, copy each code block into the intended environment, and read the page at a narrow screen width. Then inspect the generated files in version control. The final review should answer three questions: did the system do the intended work, can someone understand why it did it, and can the next run safely repeat it?
"""
        for token, value in {
            "__TOPIC__": topic,
            "__CATEGORY__": category,
            "__DATE__": run_date,
        }.items():
            body = body.replace(token, value)

        if not sources:
            raise AIError("Mock provider needs at least one research URL in the prompt.")

        return {
            "title": f"{topic}: A Practical Walkthrough",
            "slug": slugify(f"{topic} practical walkthrough"),
            "description": (
                f"A hands-on walkthrough of {topic.lower()}, including a working example, common mistakes, "
                f"and the decisions that matter when you take it to production."
            ),
            "category": category,
            "tags": [fixture.get("tag_primary", "Engineering"), fixture.get("tag_secondary", "Best Practices")],
            "primary_keyword": topic.lower(),
            "body_markdown": body,
            "sources": sources,
        }


def _parse_json_response(text: str) -> dict[str, Any]:
    if not isinstance(text, str) or not text.strip():
        raise AIError("AI provider returned an empty or non-text response.")

    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(cleaned[start : end + 1])
            except json.JSONDecodeError:
                pass
        raise AIError(f"Model did not return valid JSON: {truncate(cleaned, 300)}")


def get_provider(config: dict[str, Any], override: str | None = None) -> BaseProvider:
    provider = (override or config["ai"].get("provider", "gemini")).strip().lower()
    if provider == "gemini":
        return GeminiProvider(config)
    if provider in {"openai", "openai-compatible", "compatible"}:
        return OpenAIProvider(config)
    if provider == "cloudflare":
        return CloudflareProvider(config)
    if provider == "openrouter":
        return OpenRouterProvider(config)
    if provider == "groq":
        return GroqProvider(config)
    if provider == "mock":
        return MockProvider(config)
    raise AIError(
        f"Unsupported AI provider: {provider}. Use gemini, groq, cloudflare, openrouter, openai, or mock."
    )


def get_provider_chain(config: dict[str, Any], override: str | None = None) -> list[BaseProvider]:
    """Build the configured provider order, skipping optional providers without credentials."""
    primary = (override or config["ai"].get("provider", "gemini")).strip().lower()
    names = [primary]
    if override is None:
        names.extend(config["ai"].get("fallback_providers", ["groq", "openrouter", "cloudflare"]))

    providers: list[BaseProvider] = []
    for name in dict.fromkeys(str(item).strip().lower() for item in names):
        try:
            providers.append(get_provider(config, name))
        except MissingCredentials as error:
            logger.info("Skipping %s provider: %s", name, error)
    if not providers:
        raise MissingCredentials(
            "No configured AI provider has credentials. Check GEMINI_API_KEY_1/GEMINI_API_KEY_2, "
            "GROQ_API_KEY, OPENROUTER_API_KEY, or CLOUDFLARE_API_TOKEN plus CLOUDFLARE_ACCOUNT_ID."
        )
    return providers


def _resolve_slug(slug: str, title: str, existing_slugs: set[str]) -> str:
    candidate = slugify(slug or title, max_length=80)
    if not candidate:
        candidate = slugify(title, max_length=80)
    base = candidate
    counter = 2
    while candidate in existing_slugs:
        candidate = f"{base}-{counter}"
        counter += 1
    return candidate


def _normalize_interview_title(title: str) -> str:
    """Turn common topic-style model titles into a clear interview question."""
    cleaned = " ".join(title.strip().strip("?.! ").split())
    if not cleaned:
        return title

    if not re.match(
        r"^(how|what|when|where|why|which|who|can|could|would|should|do|does|did|is|are|will|has|have)\b",
        cleaned,
        flags=re.IGNORECASE,
    ):
        # Drop a model-added subtitle such as "A Practical Walkthrough"; the
        # short interview format needs one focused question as its title.
        cleaned = cleaned.split(":", 1)[0].strip()

    if re.match(r"^how\s+to\s+", cleaned, flags=re.IGNORECASE):
        remainder = re.sub(r"^how\s+to\s+", "", cleaned, flags=re.IGNORECASE)
        question = f"How do you {remainder[:1].lower()}{remainder[1:]}"
    elif re.match(r"^designing\s+", cleaned, flags=re.IGNORECASE):
        question = re.sub(r"^designing\s+", "How would you design ", cleaned, flags=re.IGNORECASE)
    elif re.match(r"^building\s+", cleaned, flags=re.IGNORECASE):
        question = re.sub(r"^building\s+", "How would you build ", cleaned, flags=re.IGNORECASE)
    elif re.match(r"^handling\s+", cleaned, flags=re.IGNORECASE):
        question = re.sub(r"^handling\s+", "How do you handle ", cleaned, flags=re.IGNORECASE)
    elif re.match(r"^(how|what|when|where|why|which|who|can|could|would|should|do|does|did|is|are|will|has|have)\b", cleaned, flags=re.IGNORECASE):
        question = cleaned
    else:
        question = f"How would you approach {cleaned[0].lower() + cleaned[1:]}"

    question = question.rstrip("?.! ") + "?"
    max_chars = 110
    if len(question) > max_chars:
        question = question[: max_chars - 1].rsplit(" ", 1)[0].rstrip("?.! ") + "?"
    return question


def generate_article(
    topic: Any,
    config: dict[str, Any],
    research: Any,
    existing_posts: list[dict[str, Any]],
    target_date: date,
    provider: BaseProvider,
    feedback: list[str] | None = None,
) -> ArticleDraft:
    existing_titles = [str(post.get("title", "")) for post in existing_posts if post.get("title")]
    prompt = _build_prompt(topic, config, research, existing_titles, target_date, feedback)

    logger.info("Requesting article from %s (%s)", provider.name, provider.model)
    payload = provider.generate_json(SYSTEM_PROMPT, prompt, ARTICLE_SCHEMA)

    required = ("title", "slug", "description", "body_markdown")
    missing = [field for field in required if not str(payload.get(field, "")).strip()]
    if missing:
        raise AIError(f"Model response is missing required fields: {', '.join(missing)}")

    allowed = {url.lower(): url for url in research.allowed_urls}
    chosen: list[dict[str, str]] = []
    dropped: list[str] = []
    for source in payload.get("sources") or []:
        if isinstance(source, str):
            url = source
            title = ""
        else:
            url = str(source.get("url", "")).strip()
            title = str(source.get("title", "")).strip()
        canonical = allowed.get(url.lower())
        if not canonical:
            dropped.append(url)
            continue
        if any(existing["url"].lower() == canonical.lower() for existing in chosen):
            continue
        matched = next((source for source in research.sources if source.url.lower() == canonical.lower()), None)
        chosen.append({"title": (matched.title if matched else title) or canonical, "url": canonical})

    if dropped:
        logger.warning("Dropped %d reference(s) that were not in the research set: %s", len(dropped), dropped)

    # Keep citations trustworthy, while avoiding total source loss when a
    # provider omits the sources field or invents URLs. Only use fetched sources.
    min_references = int(config.get("validation", {}).get("min_references", 2))
    if len(chosen) < min_references:
        for source in research.sources:
            if any(item["url"].lower() == source.url.lower() for item in chosen):
                continue
            chosen.append({"title": source.title, "url": source.url})
            if len(chosen) >= min_references:
                break
        if len(chosen):
            logger.info("Filled missing article references from the fetched research sources.")

    existing_slugs = {str(post.get("slug", "")) for post in existing_posts}
    slug = _resolve_slug(str(payload.get("slug", "")), str(payload["title"]), existing_slugs)
    if slug != payload.get("slug"):
        logger.info("Slug adjusted to avoid a collision: %s -> %s", payload.get("slug"), slug)

    category = str(payload.get("category") or topic.category_name).strip()
    if category.lower() not in {c["name"].lower() for c in config["content"]["categories"]}:
        category = topic.category_name

    tags = [str(tag).strip() for tag in (payload.get("tags") or []) if str(tag).strip()]
    tags = list(dict.fromkeys(tags))[: int(config["content"].get("max_tags", 6))]

    body = str(payload["body_markdown"]).strip()
    body = re.sub(r"^---\s*\n.*?\n---\s*\n", "", body, flags=re.DOTALL)
    body = re.sub(r"^# .+\n+", "", body, count=1)

    title = str(payload["title"]).strip().strip('"')
    if config["content"].get("interview_mode"):
        normalized_title = _normalize_interview_title(title)
        if normalized_title != title:
            logger.info("Normalized interview title to a question: %s", normalized_title)
        title = normalized_title

    return ArticleDraft(
        title=title,
        slug=slug,
        description=" ".join(str(payload["description"]).split()),
        category=category,
        tags=tags,
        body=body,
        sources=chosen,
        primary_keyword=str(payload.get("primary_keyword", "")).strip(),
        provider=provider.name,
        model=provider.model,
        dropped_sources=dropped,
        raw={"finish": "ok"},
    )


def gemini_grounding_brief(topic: Any, config: dict[str, Any]) -> tuple[str, list[Any]]:
    """Report that built-in Gemini search grounding is not enabled for this model.

    Normal research is performed by fetching the configured documentation sources
    directly, so article generation does not depend on an additional paid tool.
    """
    model = str(config.get("ai", {}).get("model", ""))
    raise AIError(
        f"Gemini Search grounding is unavailable for the configured model {model}. "
        "Use the direct source research already enabled in config/blog.config.json."
    )
