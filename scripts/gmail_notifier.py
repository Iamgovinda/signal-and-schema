"""Send publication and workflow-failure notices through Gmail SMTP."""

from __future__ import annotations

import argparse
import html
import json
import os
import smtplib
import sys
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import urlparse

from scripts.config import ROOT, load_config
from scripts.log_utils import configure_logging, get_logger

logger = get_logger("gmail")


def _safe_url(value: str) -> str:
    parsed = urlparse(value)
    return value if parsed.scheme in {"https", "http"} and parsed.netloc else ""


def _send(subject: str, text_body: str, html_body: str, config: dict) -> bool:
    settings = config.get("notifications", {}).get("email", {})
    if not settings.get("enabled", True):
        logger.info("Email notifications are disabled; skipping.")
        return False

    sender = os.getenv(settings.get("sender_env", "GMAIL_SENDER"), "").strip()
    password = os.getenv(settings.get("password_env", "GMAIL_APP_PASSWORD"), "").strip()
    recipient = os.getenv(settings.get("recipient_env", "GMAIL_RECIPIENT"), "").strip()
    missing = [name for name, value in (("GMAIL_SENDER", sender), ("GMAIL_APP_PASSWORD", password), ("GMAIL_RECIPIENT", recipient)) if not value]
    if missing:
        logger.warning("Email skipped because these GitHub Secrets are missing: %s", ", ".join(missing))
        return False

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = recipient
    # A stable identifier helps mail systems collapse delivery retries for one run.
    run_id = os.getenv("GITHUB_RUN_ID", "local")
    message["Message-ID"] = f"<signal-and-schema-{run_id}-{subject[:24].encode('utf-8').hex()}@github-actions>"
    message.set_content(text_body)
    message.add_alternative(html_body, subtype="html")

    try:
        with smtplib.SMTP_SSL(
            settings.get("smtp_host", "smtp.gmail.com"),
            int(settings.get("smtp_port", 465)),
            timeout=20,
        ) as smtp:
            smtp.login(sender, password)
            smtp.send_message(message)
    except (OSError, smtplib.SMTPException) as error:
        # Do not print server responses that could contain account details.
        logger.error("Gmail delivery failed (%s).", type(error).__name__)
        return False

    logger.info("Email delivered to the configured recipient.")
    return True


def send_success(config: dict, report: dict, commit_sha: str = "") -> bool:
    title = str(report.get("title") or "New article")
    category = str(report.get("category") or "Technical writing")
    description = str(report.get("description") or "")
    date = str(report.get("date") or datetime.now(timezone.utc).date().isoformat())
    reading = report.get("reading_time_minutes", report.get("reading_time", "—"))
    article_url = _safe_url(str(report.get("article_url", "")))
    site_url = _safe_url(str(report.get("site_url") or config["site"]["url"]))
    repository = os.getenv("GITHUB_REPOSITORY", "")
    sha = commit_sha or os.getenv("GITHUB_SHA", "")
    commit_url = f"https://github.com/{repository}/commit/{sha}" if repository and sha else ""
    subject = config.get("notifications", {}).get("email", {}).get(
        "subject_success", "[My AI Blog] New Article Published: {title}"
    ).format(title=title)
    fields = [f"Title: {title}", f"Category: {category}", f"Description: {description}", f"Publication date: {date}", f"Reading time: {reading} minutes"]
    if article_url:
        fields.append(f"Article: {article_url}")
    if commit_url:
        fields.append(f"Commit: {commit_url}")
    if site_url:
        fields.append(f"Website: {site_url}")
    items = "".join(f"<li><strong>{html.escape(line.split(':', 1)[0])}:</strong> {html.escape(line.split(':', 1)[1].strip())}</li>" for line in fields)
    links = "".join(f'<p><a href="{html.escape(url, quote=True)}">{label}</a></p>' for url, label in ((article_url, "Read the article"), (commit_url, "View the commit"), (site_url, "Visit the blog")) if url)
    html_body = f"<div style='font-family:Arial,sans-serif;max-width:640px;margin:auto;color:#1d2939'><h1 style='font-size:22px'>A new article is live</h1><ul>{items}</ul>{links}</div>"
    return _send(subject, "A new article is live.\n\n" + "\n".join(fields), html_body, config)


def send_failure(config: dict, stage: str, summary: str, run_url: str, run_date: str) -> bool:
    settings = config.get("notifications", {}).get("email", {})
    if not settings.get("send_failure_emails", True):
        logger.info("Failure notifications are disabled; skipping.")
        return False
    run_url = _safe_url(run_url)
    subject = settings.get("subject_failure", "[My AI Blog] Daily Publishing Failed")
    suggestions = "Check the workflow log for the failing step, verify AI and Gmail secrets, then rerun the workflow after fixing the reported issue."
    lines = [f"Failed stage: {stage}", f"Error summary: {summary or 'See the workflow logs.'}", f"Workflow date: {run_date}", f"Workflow run: {run_url or 'Unavailable'}", f"Suggested steps: {suggestions}"]
    link = f'<p><a href="{html.escape(run_url, quote=True)}">Open the workflow run</a></p>' if run_url else ""
    html_body = f"<div style='font-family:Arial,sans-serif;max-width:640px;margin:auto;color:#1d2939'><h1 style='font-size:22px'>Daily publishing failed</h1><ul>{''.join(f'<li><strong>{html.escape(line.split(":",1)[0])}:</strong> {html.escape(line.split(":",1)[1].strip())}</li>' for line in lines)}</ul>{link}</div>"
    return _send(subject, "Daily publishing failed.\n\n" + "\n".join(lines), html_body, config)


def send_draft(config: dict, report: dict, run_url: str) -> bool:
    title = str(report.get("title") or "Draft ready for review")
    subject = f"[My AI Blog] Draft ready for review: {title}"
    lines = [
        f"Title: {title}",
        f"Category: {report.get('category', 'Technical writing')}",
        f"Description: {report.get('description', '')}",
        f"Draft file: {report.get('article_path', '')}",
        "This article is a draft and has not been published.",
    ]
    run_url = _safe_url(run_url)
    link = f'<p><a href="{html.escape(run_url, quote=True)}">Open this workflow run to review the draft</a></p>' if run_url else ""
    html_body = f"<div style='font-family:Arial,sans-serif;max-width:640px;margin:auto;color:#1d2939'><h1 style='font-size:22px'>Draft ready for review</h1><p>{html.escape(title)}</p><p>{html.escape(str(report.get('description', '')))}</p><p><code>{html.escape(str(report.get('article_path', '')))}</code></p>{link}<p>This article has not been published.</p></div>"
    return _send(subject, "Draft ready for review.\n\n" + "\n".join(lines) + (f"\nWorkflow: {run_url}" if run_url else ""), html_body, config)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("success", "draft", "failure"), required=True)
    parser.add_argument("--report", default="reports/generation.json")
    parser.add_argument("--commit-sha", default="")
    parser.add_argument("--stage", default=os.getenv("FAILED_STAGE", "unknown"))
    parser.add_argument("--error", default=os.getenv("FAILURE_SUMMARY", ""))
    parser.add_argument("--run-url", default=os.getenv("GITHUB_SERVER_URL", "https://github.com") + "/" + os.getenv("GITHUB_REPOSITORY", "") + "/actions/runs/" + os.getenv("GITHUB_RUN_ID", ""))
    parser.add_argument("--date", default=datetime.now(timezone.utc).date().isoformat())
    args = parser.parse_args()
    configure_logging()
    try:
        config = load_config()
        if args.mode in {"success", "draft"}:
            report_path = Path(args.report)
            if not report_path.is_absolute():
                report_path = ROOT / report_path
            report = json.loads(report_path.read_text(encoding="utf-8"))
            ok = send_success(config, report, args.commit_sha) if args.mode == "success" else send_draft(config, report, args.run_url)
        else:
            ok = send_failure(config, args.stage, args.error, args.run_url, args.date)
        # Notification failures should not cause the content workflow to publish twice.
        return 0 if ok else 0
    except Exception as error:  # noqa: BLE001
        logger.error("Notification could not be prepared (%s).", type(error).__name__)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
