"""
Exécution de tâches longues (capture, traitement d'image, mail, impression)
en arrière-plan, pour que l'écran ne se fige jamais.

    run_async(lambda: camera.capture(path), on_done=..., on_error=...)

`on_done(résultat)` et `on_error(message)` sont toujours appelés dans le
thread de l'interface, donc on peut y toucher aux widgets sans risque.
"""
from __future__ import annotations

import traceback
from functools import partial

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot


class _Dispatcher(QObject):
    """Vit dans le thread de l'interface ; ré-exécute les callbacks dans ce thread."""
    call = Signal(object)

    def __init__(self):
        super().__init__()
        self.call.connect(self._invoke)

    @Slot(object)
    def _invoke(self, fn):
        fn()


_dispatcher: _Dispatcher | None = None


def _get_dispatcher() -> _Dispatcher:
    global _dispatcher
    if _dispatcher is None:
        _dispatcher = _Dispatcher()
    return _dispatcher


class _Task(QRunnable):
    def __init__(self, fn, on_done, on_error, dispatcher):
        super().__init__()
        self.fn, self.on_done, self.on_error, self.dispatcher = fn, on_done, on_error, dispatcher

    def run(self):
        try:
            result = self.fn()
        except Exception as exc:                      # noqa: BLE001
            traceback.print_exc()
            if self.on_error:
                self.dispatcher.call.emit(partial(self.on_error, str(exc) or exc.__class__.__name__))
            return
        if self.on_done:
            self.dispatcher.call.emit(partial(self.on_done, result))


def run_async(fn, on_done=None, on_error=None) -> None:
    """À appeler depuis le thread de l'interface."""
    QThreadPool.globalInstance().start(_Task(fn, on_done, on_error, _get_dispatcher()))
