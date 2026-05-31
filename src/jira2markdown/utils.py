from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml


LOGGER = logging.getLogger(__name__)


def setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
    )


def sanitize_filename(name: str) -> str:
    sanitized = re.sub(r"[^A-Za-z0-9._-]", "_", name.strip())
    sanitized = re.sub(r"_+", "_", sanitized)
    return sanitized or "unnamed"


def format_jira_timestamp(value: str | None) -> str | None:
    if not value:
        return None
    # Jira timestamps include offset, e.g. 2024-01-01T12:34:56.789+0000.
    candidates = ["%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S%z"]
    for pattern in candidates:
        try:
            parsed = datetime.strptime(value, pattern)
            return parsed.isoformat()
        except ValueError:
            continue
    return value


def normalize_for_yaml(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): normalize_for_yaml(v) for k, v in value.items()}
    if isinstance(value, list):
        return [normalize_for_yaml(item) for item in value]
    if isinstance(value, tuple):
        return [normalize_for_yaml(item) for item in value]
    if isinstance(value, str):
        return value
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return str(value)


def write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=True), encoding="utf-8")


def yaml_frontmatter(payload: dict[str, Any]) -> str:
    data = yaml.safe_dump(
        normalize_for_yaml(payload),
        sort_keys=False,
        allow_unicode=False,
        default_flow_style=False,
    )
    return f"---\n{data}---\n"
