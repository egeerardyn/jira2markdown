from __future__ import annotations

import argparse
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

from dotenv import load_dotenv


@dataclass(frozen=True)
class AppConfig:
    base_url: str
    project_key: str
    email: str
    api_token: str
    jql: Optional[str]
    max_issues: Optional[int]
    output_root: Path
    overwrite: bool
    merge: bool
    timeout_seconds: int
    log_level: str
    preflight_only: bool


class ConfigError(ValueError):
    pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jira2markdown",
        description="Export a Jira Cloud project to markdown artifacts.",
    )
    parser.add_argument("--base-url", help="Jira base URL, e.g. https://your.atlassian.net")
    parser.add_argument("--project", help="Jira project key, e.g. HOME")
    parser.add_argument("--email", help="Jira account email (optional if JIRA_EMAIL set)")
    parser.add_argument("--api-token", help="Jira API token (optional if JIRA_API_TOKEN set)")
    parser.add_argument("--jql", help="Optional JQL filter applied inside the selected project")
    parser.add_argument("--max-issues", type=int, help="Optional max number of issues to export")
    parser.add_argument("--output-root", default=".", help="Root directory for export output")
    parser.add_argument("--overwrite", action="store_true", help="Delete existing project output directory")
    parser.add_argument("--merge", action="store_true", help="Merge output into existing directory")
    parser.add_argument("--timeout", type=int, default=30, help="HTTP timeout in seconds")
    parser.add_argument("--log-level", default="INFO", help="Python logging level")
    parser.add_argument("--preflight", action="store_true", help="Check auth/project access and exit")
    return parser


def load_config(argv: Optional[list[str]] = None) -> AppConfig:
    load_dotenv()
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.overwrite and args.merge:
        raise ConfigError("Use either --overwrite or --merge, not both.")
    if args.max_issues is not None and args.max_issues <= 0:
        raise ConfigError("--max-issues must be a positive integer.")

    base_url = normalize_base_url(args.base_url or os.getenv("JIRA_BASE_URL"))
    project_key = (args.project or os.getenv("JIRA_PROJECT") or "").strip().upper()
    email = (args.email or os.getenv("JIRA_EMAIL") or "").strip()
    api_token = (args.api_token or os.getenv("JIRA_API_TOKEN") or "").strip()

    missing = []
    if not base_url:
        missing.append("JIRA_BASE_URL or --base-url")
    if not project_key:
        missing.append("JIRA_PROJECT or --project")
    if not email:
        missing.append("JIRA_EMAIL or --email")
    if not api_token:
        missing.append("JIRA_API_TOKEN or --api-token")
    if missing:
        raise ConfigError("Missing required configuration: " + ", ".join(missing))

    return AppConfig(
        base_url=base_url,
        project_key=project_key,
        email=email,
        api_token=api_token,
        jql=args.jql.strip() if args.jql else None,
        max_issues=args.max_issues,
        output_root=Path(args.output_root).resolve(),
        overwrite=args.overwrite,
        merge=args.merge,
        timeout_seconds=args.timeout,
        log_level=args.log_level.upper(),
        preflight_only=args.preflight,
    )


def normalize_base_url(raw: Optional[str]) -> str:
    if not raw:
        return ""
    text = raw.strip().rstrip("/")
    parsed = urlparse(text)
    if not parsed.scheme or not parsed.netloc:
        return ""
    # Accept values like https://instance.atlassian.net/jira and normalize to instance root.
    return f"{parsed.scheme}://{parsed.netloc}"
