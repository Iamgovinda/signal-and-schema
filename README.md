# Gobinda Jamakatel | Portfolio & Signal & Schema

Gobinda Prasad Jamakatel's portfolio and personal engineering blog, built with Astro and hosted on GitHub Pages. The portfolio is the site homepage; writing and the full article archive live under `/blog/`. A Python pipeline researches a topic, generates and validates articles, records topic history, commits them, deploys the site, and can send Gmail notifications.

## Local development

Requirements: Node.js 22+, Python 3.10+, and npm.

```powershell
npm ci
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
npm run dev
```

Build the static site with `npm run build`; preview it with `npm run preview`. Set `SITE_URL` and `BASE_PATH` for your deployment target. The production site uses `https://gobinda.info.np` at the domain root (empty `BASE_PATH`).

## AI publishing pipeline

The default provider is Gemini (`gemini-3.5-flash-lite`) through Google's Interactions API. It tries `GEMINI_API_KEY_1`, then `GEMINI_API_KEY_2` if the first key fails; the legacy `GEMINI_API_KEY` and `GOOGLE_API_KEY` names remain supported. If Gemini fails, the pipeline tries Groq (`openai/gpt-oss-120b`), OpenRouter's free-model router, then Cloudflare Workers AI, skipping providers whose credentials are missing. Groq is accessed through its OpenAI-compatible API; its free tier has model-specific rate limits. OpenRouter is pinned to `openrouter/free`; the workflow does not fall through to paid models. Set the Gemini keys, `GROQ_API_KEY`, `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID`, and `OPENROUTER_API_KEY` as needed in local `.env` or GitHub Actions secrets. The Groq model can be configured under `ai.groq.model` and the Cloudflare model under `ai.cloudflare.model`. OpenAI-compatible providers can also be selected locally with `AI_PROVIDER=openai`, `AI_MODEL`, and `OPENAI_API_KEY`. `mock` uses a fixed fixture and is restricted to dry runs.

```powershell
python -m scripts.publish --mode dry-run --provider mock
python -m scripts.publish --mode automatic
python -m scripts.content_validator --length standard --all
```

The generator rotates through configured categories, avoids titles and topic keys already in `data/topic_history.json`, researches configured official documentation domains and Wikipedia, checks metadata, references, length, code, and repeated content, and writes a JSON run report under `reports/`. Failed validation stops before an article is written. A date with an existing post is treated as already published. Approval mode writes to `drafts/`; run `python -m scripts.publish --approve <slug>` to revalidate and promote a draft.

Research depends on source sites being reachable from the runner. The pipeline refuses a real publication when it cannot gather usable source material. Generated citations are restricted to fetched sources; automated checks reduce common errors but do not replace an engineering review of technical claims.

## GitHub Pages and scheduled publishing

The workflow at `.github/workflows/daily-blog.yml` runs daily at 12:00 Nepal Time (06:15 UTC) and supports manual runs. It serializes runs, generates and validates the article, commits content/history under Gobinda Jamakatel's GitHub identity, builds the site, deploys Pages, and sends a success notification only after deployment succeeds. Failures in generation, validation, commit, build, or deployment trigger a failure notification when Gmail secrets are available.

1. Push this repository to GitHub and set the repository's Pages source to **GitHub Actions**.
2. Create Gemini API keys in [Google AI Studio](https://aistudio.google.com/apikey) and add them in **Settings → Secrets and variables → Actions** as `GEMINI_API_KEY_1` and `GEMINI_API_KEY_2`. The second key is used when the first fails. You can set one or both. Do not link Cloud Billing or add paid credits if you want to keep usage at $0. Never commit keys or paste them into chat. The legacy secret name `GEMINI_API_KEY` is still supported.
3. Optional fallback: create an [OpenRouter API key](https://openrouter.ai/settings/keys) and add it as `OPENROUTER_API_KEY`. The pipeline uses only its free router.
4. Optional fallback: create a [Groq API key](https://console.groq.com/keys) and add it as `GROQ_API_KEY`. The free tier is rate-limited; check Groq's [current model limits](https://console.groq.com/docs/rate-limits).
5. Optional fallback: create a Cloudflare API token with **Account → Workers AI → Read** permission, and add it plus your Cloudflare account ID as `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID`. Keep the account on the Free plan to stop when the free daily allocation is exhausted.
6. Add `GMAIL_SENDER`, `GMAIL_APP_PASSWORD`, and `GMAIL_RECIPIENT` as secrets to enable email.
7. The `pages.yml` and `daily-blog.yml` workflows build the production site for `https://gobinda.info.np` at the domain root; no Actions variables are required for the normal deployment.
8. Enable Actions and run **Daily AI blog → Run workflow** once with automatic mode to verify the setup.

Publication remains limited to one post per Nepal date. Manual **Daily AI blog → Run workflow** dispatches allow an additional post on the same Nepal date by default. Topic history, existing titles, and similarity validation prevent publishing a previously used topic. Turn off **Allow a manual run to publish another article today** to keep the one-post-per-day guard for a particular manual run.

Short interview answers are now the default for scheduled and manual publishing. Titles are phrased as interview questions, and each article begins with a direct **Short answer** before explaining the reasoning and trade-offs. The short profile aims for 300–500 words, but word count and section count are advisory; Markdown/frontmatter, references, links, and code-fence balance remain validated. Use **Standard** under **Article length** for a long-form guide. Topic seeds now include distributed data pipeline design and Databricks ML pipelines. Leave **Topic request** blank to let the pipeline choose an unused question, or enter a specific question such as `How do you handle shuffle in Spark?`.

The workflow requires repository Actions permissions to write contents and Pages deployment permissions. It does not require a personal access token: `GITHUB_TOKEN` is used with the workflow's scoped permissions. The schedule runs from the repository's default branch. For human review, manually run the workflow in `approval` mode; it stores and emails a draft without deploying. To publish that draft, run it again in `approve` mode and enter the draft slug.

## Gmail App Password

Enable 2-Step Verification on the Gmail account, create an App Password in Google Account security settings, and store that value as `GMAIL_APP_PASSWORD`. Do not use your normal account password or commit credentials. The sender and recipient addresses belong in `GMAIL_SENDER` and `GMAIL_RECIPIENT`. When credentials are missing, notifications are skipped with a log message and do not change publication status. SMTP delivery uses TLS on port 465. Delivery failures are logged without exposing credentials and do not trigger a second publication.

## Cost and limits

- GitHub Pages and GitHub Actions are available at no charge for eligible public repositories, subject to GitHub's current usage and storage limits.
- Gemini 3.5 Flash-Lite input and output are listed as free of charge on Google's free tier. The account/project must be eligible and must remain unlinked from Cloud Billing; free-tier quotas still apply. With no billing attached, over-quota requests fail instead of switching to paid usage. See [Gemini API pricing](https://ai.google.dev/gemini-api/docs/pricing) and [API key setup](https://ai.google.dev/gemini-api/docs/get-started).
- The workflow caps output at 8,192 tokens, makes one request per provider before failing over, uses shorter timeouts for the fallback APIs, switches providers when validation fails, and allows up to two validation rewrites. It fetches source pages directly and does not enable Gemini Search grounding. Free-tier availability, quotas, model access, and data-use terms can change; verify the project remains on the free tier. Google's pricing page says free-tier content may be used to improve its products.
- OpenRouter free models are limited to 50 requests per day; free-model availability can vary. Cloudflare Workers AI has a 10,000-Neuron daily free allocation; over-limit requests fail on the Free plan. These quotas and provider terms can change.
- GitHub Actions minutes, private repository limits, and API provider charges depend on the account and current plan. Disable the schedule if usage or costs exceed your limits.
- Gmail SMTP with an App Password has no separate per-email fee, but is subject to Google account and sending limits.

## Troubleshooting

- **Missing AI credentials:** Add the provider key as an Actions secret and check `AI_PROVIDER`/`AI_MODEL` in `config/blog.config.json`.
- **Research failed:** Check the failed workflow log and source-site availability. The generator will not publish without usable research.
- **Validation failed:** Read the validation errors in the run log; no article is committed when validation fails.
- **Pages deployment failed:** Confirm Pages is configured to use GitHub Actions and the workflow has `pages: write` plus `id-token: write` permissions.
- **No email arrived:** Confirm the three Gmail secrets, App Password, sender address, spam folder, and Gmail account limits. A skipped or failed email does not cause the article to be published again.
- **A retry finds today's article:** The date-level guard is intentional. Correct the article or rerun on a new date instead of creating a duplicate.

## Project structure

- `src/`: Astro pages, components, styles, and Markdown posts.
- `scripts/`: topic management, source research, generation, validation, and Gmail notifications.
- `config/blog.config.json`: site, author, provider, category, research, and publishing settings.
- `data/topic_history.json`: persistent category rotation and duplicate-prevention history.
- `.github/workflows/daily-blog.yml`: scheduled publication and GitHub Pages deployment.
