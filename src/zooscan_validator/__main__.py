from __future__ import annotations

import sys
import traceback
from datetime import datetime
from pathlib import Path


def _log_unhandled_exception(exc_type, exc_value, exc_tb) -> None:
    """Write frozen-app startup failures somewhere visible on macOS."""
    try:
        log_dir = Path.home() / "Library" / "Logs" / "ZooScan Validator"
        log_dir.mkdir(parents=True, exist_ok=True)
        log_file = log_dir / "startup.log"
        with log_file.open("a", encoding="utf-8") as handle:
            handle.write(f"\n--- {datetime.now().isoformat(timespec='seconds')} ---\n")
            traceback.print_exception(exc_type, exc_value, exc_tb, file=handle)
    finally:
        sys.__excepthook__(exc_type, exc_value, exc_tb)


def main() -> None:
    sys.excepthook = _log_unhandled_exception
    # Absolute import is required when PyInstaller analyzes this file directly.
    from zooscan_validator.ui import run_app

    run_app()


if __name__ == "__main__":
    main()
