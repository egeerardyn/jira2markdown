# jira2markdown

Export a Jira Cloud project into markdown, json, csv, and mermaid artifacts.

## Features
- Connect to configurable Jira Cloud instance and project key.
- Export all project issues or filter with optional JQL.
- Optional max issue limit for fast test runs.
- Per-issue artifacts:
  - `KEY SanitizedSummary.md` with YAML frontmatter and markdown sections
  - `raw/ISSUEKEY.json` raw issue payload
  - `history/ISSUEKEY.csv` changelog item history
  - `attachments/ISSUEKEY.zip` downloaded attachments
- Project artifacts:
  - `workflow.mermaid` transition graph
  - `project.json` project metadata
  - `export-summary.json` export counts and warnings

## Requirements
- Python 3.10+
- Jira Cloud account access
- API token

## Setup
```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
pip install -e .
```

## Credentials
Set in environment or `.env` file:

- `JIRA_EMAIL`
- `JIRA_API_TOKEN`

Optional:

- `JIRA_BASE_URL`
- `JIRA_PROJECT`

## Usage
```bash
jira2markdown \
  --base-url https://your-instance.atlassian.net \
  --project HOME
```

Optional flags:

- `--jql "statusCategory != Done"`
- `--max-issues 3`
- `--output-root ./exports`
- `--overwrite`
- `--merge`
- `--preflight`

## Notes
- Default behavior aborts if the output/{PROJECT} folder exists.
- `--overwrite` recreates output folder.
- `--merge` updates existing files without deleting stale artifacts.
- If Jira changelog appears truncated for an issue, that issue is skipped and logged as failed.
