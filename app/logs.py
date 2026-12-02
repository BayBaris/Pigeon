"""Dönen günlük dosyası; konsolsuz çalışan uygulamanın yakalanmamış hataları da buraya düşer."""

from __future__ import annotations

import logging
import os
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.store.db import default_data_dir

LOG_FILE_NAME = "pigeon.log"
MAX_BYTES = 1_000_000
BACKUP_COUNT = 5
FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
NOISY_LOGGERS = ("httpx", "httpcore")

log = logging.getLogger("pigeon")


def log_dir() -> Path:
    return default_data_dir() / "logs"


def setup(directory: Path | None = None) -> Path:
    """Kök günlüğü dosyaya bağlar ve yakalanmamış hataları yönlendirir; tekrar çağrılırsa eski dosya bağını bırakır.

    Düzey PIGEON_LOG_LEVEL ile değişir (varsayılan INFO).
    """
    directory = directory or log_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / LOG_FILE_NAME

    root = logging.getLogger()
    for handler in [h for h in root.handlers if getattr(h, "pigeon", False)]:
        root.removeHandler(handler)
        handler.close()

    handler = RotatingFileHandler(path, maxBytes=MAX_BYTES, backupCount=BACKUP_COUNT, encoding="utf-8")
    handler.setFormatter(logging.Formatter(FORMAT))
    handler.pigeon = True
    root.addHandler(handler)
    root.setLevel(os.environ.get("PIGEON_LOG_LEVEL", "INFO").upper())
    for name in NOISY_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)

    sys.excepthook = _log_uncaught
    threading.excepthook = lambda args: _log_uncaught(args.exc_type, args.exc_value, args.exc_traceback)
    return path


def _log_uncaught(exc_type, exc_value, traceback) -> None:
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc_value, traceback)
        return
    log.critical("Yakalanmamış hata", exc_info=(exc_type, exc_value, traceback))
