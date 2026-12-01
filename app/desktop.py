"""Masaüstüyle ilgili küçük yardımcılar: tam ekran algılama ve tek instance."""

from __future__ import annotations

import ctypes
import getpass
import sys
from collections.abc import Callable

from PySide6.QtCore import QObject
from PySide6.QtNetwork import QLocalServer, QLocalSocket

# SHQueryUserNotificationState: 2 tam ekran uygulama, 3 tam ekran Direct3D (oyun), 4 sunum modu.
_BUSY_STATES = frozenset({2, 3, 4})

SHOW_MESSAGE = b"show"
CONNECT_TIMEOUT_MS = 300
HANDSHAKE_TIMEOUT_MS = 1000


def is_fullscreen_busy() -> bool:
    """Tam ekran uygulama, oyun ya da sunum açıksa True; Windows dışında hep False."""
    if sys.platform != "win32":
        return False
    state = ctypes.c_int()
    if ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state)) != 0:
        return False
    return state.value in _BUSY_STATES


def server_name() -> str:
    return f"pigeon-{getpass.getuser()}"


def notify_running_instance(name: str | None = None) -> bool:
    """Çalışan bir kopya varsa ona bülteni göstermesini söyler ve True döndürür."""
    socket = QLocalSocket()
    socket.connectToServer(name or server_name())
    if not socket.waitForConnected(CONNECT_TIMEOUT_MS):
        return False
    socket.write(SHOW_MESSAGE)
    socket.waitForBytesWritten(HANDSHAKE_TIMEOUT_MS)
    # Windows'ta yazma, karşı taraf okuyana kadar sürebilir; erken kapanırsak mesaj kaybolur.
    # Sunucu okuyunca bağlantıyı kapatır, o ana kadar beklenir.
    socket.waitForDisconnected(HANDSHAKE_TIMEOUT_MS)
    return True


class InstanceServer(QObject):
    """İkinci açılışlardan gelen göster isteğini dinler."""

    def __init__(self, on_show: Callable[[], None], name: str | None = None) -> None:
        super().__init__()
        self._on_show = on_show
        self._server = QLocalServer(self)
        self._server.newConnection.connect(self._accept)
        if not self._server.listen(name or server_name()):
            raise RuntimeError(f"Tek instance sunucusu açılamadı: {self._server.errorString()}")

    def close(self) -> None:
        self._server.close()

    def _accept(self) -> None:
        while socket := self._server.nextPendingConnection():
            socket.readyRead.connect(lambda s=socket: self._read(s))
            socket.disconnected.connect(socket.deleteLater)
            # İkinci kopya yazıp hemen kapandıysa veri bağlantı kabul edilmeden önce gelmiş olur;
            # readyRead bir daha tetiklenmez.
            if socket.bytesAvailable():
                self._read(socket)

    def _read(self, socket: QLocalSocket) -> None:
        message = bytes(socket.readAll()).strip()
        socket.disconnectFromServer()
        if message == SHOW_MESSAGE:
            self._on_show()
