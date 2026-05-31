from __future__ import annotations

import logging
import sys

from .config import ConfigError, load_config
from .exporter import run_export
from .utils import setup_logging


def main(argv: list[str] | None = None) -> int:
    try:
        config = load_config(argv)
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 1

    setup_logging(config.log_level)
    logging.getLogger(__name__).info(
        "Starting export for project %s on %s", config.project_key, config.base_url
    )
    return run_export(config)
