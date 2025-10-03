"""Utility to load configuration for scraping scripts."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict

import yaml

logger = logging.getLogger(__name__)

DEFAULT_CONFIG: Dict[str, Any] = {
    "scraping": {
        "review_search_limit": 5,
        "max_total_reviews_per_item": 5,
    }
}


def _load_yaml_config(config_path: Path) -> Dict[str, Any]:
    with config_path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def load_config(config_path: Path | None = None) -> Dict[str, Any]:
    """Load scraping configuration from a YAML or JSON file.

    Args:
        config_path: Optional path to a configuration file. When not provided,
            this function looks for ``configs/scraping_config.yaml`` relative to
            the project root.

    Returns:
        Dictionary containing configuration values. If the configuration file
        cannot be located or parsed, sensible defaults are returned.
    """

    if config_path is None:
        project_root = Path(__file__).resolve().parents[3]
        candidate_paths = [
            project_root / "configs" / "scraping_config.yaml",
            project_root / "configs" / "scraping_config.yml",
            project_root / "configs" / "scraping_config.json",
        ]
    else:
        candidate_paths = [config_path]

    for path in candidate_paths:
        if not path.exists():
            continue

        try:
            if path.suffix.lower() in {".yaml", ".yml"}:
                config = _load_yaml_config(path)
            elif path.suffix.lower() == ".json":
                with path.open("r", encoding="utf-8") as fh:
                    config = json.load(fh)
            else:
                logger.warning("Unsupported config file extension: %s", path.suffix)
                continue

            if isinstance(config, dict):
                return config
            logger.warning("Config file %s did not contain a dictionary", path)
        except Exception as exc:  # pylint: disable=broad-except
            logger.error("Failed to load config file %s: %s", path, exc, exc_info=True)

    logger.info("Using default scraping configuration")
    return DEFAULT_CONFIG.copy()


__all__ = ["load_config"]
