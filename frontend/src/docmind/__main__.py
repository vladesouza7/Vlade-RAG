"""Entry point: ``docmind`` (or ``python -m docmind``)."""

from __future__ import annotations

import logging
import sys

import uvicorn

from docmind.app import create_app
from docmind.config import ConfigError, load


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    try:
        cfg = load()
    except ConfigError as e:
        print(f"docmind: {e}", file=sys.stderr)
        raise SystemExit(2) from e
    uvicorn.run(
        create_app(cfg),
        host=cfg.host,
        port=cfg.port,
        log_level="warning",
        proxy_headers=False,
    )


if __name__ == "__main__":
    main()
