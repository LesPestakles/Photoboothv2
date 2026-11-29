"""
Backend de test : utilise la webcam de l'ordinateur (via OpenCV) au lieu du
Nikon D5300.

Performances :
- sous Windows, on utilise DirectShow (CAP_DSHOW), beaucoup plus rapide à
  ouvrir que le backend par défaut (MSMF, qui peut prendre 10-30 s) ;
- les images sont lues en continu par un thread dédié : l'aperçu et la
  capture récupèrent toujours la DERNIÈRE image, sans jamais bloquer l'UI
  et sans image « périmée » en attente dans le tampon de la caméra.
"""
from __future__ import annotations

import os
import sys
import threading
import time

import cv2

from .base import CameraBackend, CameraError

PREVIEW_MAX_WIDTH = 960


class WebcamBackend(CameraBackend):
    def __init__(self, device_index: int = 0, width: int = 1920, height: int = 1080):
        self.device_index = device_index
        self.width, self.height = width, height
        self._cap = None
        self._latest = None
        self._lock = threading.Lock()
        self._running = False
        self._thread = None

    # -- connexion -----------------------------------------------------
    def connect(self) -> None:
        if self.is_connected():
            return
        if sys.platform == "win32":
            cap = cv2.VideoCapture(self.device_index, cv2.CAP_DSHOW)
        else:
            cap = cv2.VideoCapture(self.device_index)
        if not cap.isOpened():
            raise CameraError(f"Impossible d'ouvrir la webcam (index {self.device_index}).")

        cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))  # plus rapide en HD
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
        self._cap = cap
        self._running = True
        self._thread = threading.Thread(target=self._reader, daemon=True)
        self._thread.start()

    def _reader(self):
        while self._running and self._cap is not None:
            ok, frame = self._cap.read()
            if ok:
                with self._lock:
                    self._latest = frame
            else:
                time.sleep(0.05)

    def is_connected(self) -> bool:
        return self._cap is not None and self._cap.isOpened()

    # -- aperçu / capture -----------------------------------------------
    def _get_latest(self, wait: float = 0.0):
        deadline = time.time() + wait
        while True:
            with self._lock:
                frame = self._latest
            if frame is not None or time.time() >= deadline:
                return frame
            time.sleep(0.02)

    def get_live_preview_frame(self):
        frame = self._get_latest()
        if frame is None:
            return None
        h, w = frame.shape[:2]
        if w > PREVIEW_MAX_WIDTH:
            frame = cv2.resize(frame, (PREVIEW_MAX_WIDTH, int(h * PREVIEW_MAX_WIDTH / w)),
                               interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
        return buf.tobytes() if ok else None

    def capture(self, dest_path: str) -> str:
        if not self.is_connected():
            self.connect()
        frame = self._get_latest(wait=3.0)
        if frame is None:
            raise CameraError("Échec de la capture webcam (aucune image reçue).")
        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 95])
        if not ok:
            raise CameraError("Échec de l'encodage de la photo webcam.")
        with open(dest_path, "wb") as f:   # (évite les soucis de cv2.imwrite avec les accents)
            f.write(buf.tobytes())
        return dest_path

    def disconnect(self) -> None:
        self._running = False
        if self._thread is not None:
            self._thread.join(timeout=1.0)
        if self._cap is not None:
            self._cap.release()
        self._cap = None
        self._latest = None
