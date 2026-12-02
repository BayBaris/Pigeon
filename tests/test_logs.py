import logging
import sys
import threading

import pytest

from app import logs


@pytest.fixture
def log_file(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    root = logging.getLogger()
    level = root.level
    path = logs.setup(tmp_path)
    yield path
    for handler in [h for h in root.handlers if getattr(h, "pigeon", False)]:
        root.removeHandler(handler)
        handler.close()
    root.setLevel(level)


def read(path) -> str:
    for handler in logging.getLogger().handlers:
        handler.flush()
    return path.read_text(encoding="utf-8")


def testMessagesReachTheFile(log_file):
    logging.getLogger("pigeon.test").info("Bülten hazır")

    assert "INFO    pigeon.test: Bülten hazır" in read(log_file)


def testSecondSetupDoesNotDuplicateLines(log_file):
    logs.setup(log_file.parent)
    logging.getLogger("pigeon.test").info("bir kez")

    assert read(log_file).count("bir kez") == 1


def testFileRotatesAtSizeLimit(log_file):
    [handler] = [h for h in logging.getLogger().handlers if getattr(h, "pigeon", False)]

    assert (handler.maxBytes, handler.backupCount) == (logs.MAX_BYTES, logs.BACKUP_COUNT)


def testThreadCrashIsLogged(log_file):
    worker = threading.Thread(target=lambda: 1 / 0)
    worker.start()
    worker.join()

    text = read(log_file)
    assert "CRITICAL pigeon: Yakalanmamış hata" in text
    assert "ZeroDivisionError" in text


def testHttpRequestsStayQuiet(log_file):
    logging.getLogger("httpx").info("HTTP Request: GET https://example.com")

    assert "HTTP Request" not in read(log_file)


def testLevelComesFromEnvironment(tmp_path, monkeypatch, log_file):
    monkeypatch.setenv("PIGEON_LOG_LEVEL", "debug")
    logs.setup(tmp_path)

    assert logging.getLogger().level == logging.DEBUG
