"""
Envoi des photos dans le cloud, en arrière-plan.

- Chaque photo enregistrée est mise en file d'attente et envoyée par un thread
  dédié : la borne ne ralentit jamais, même avec une connexion lente.
- Si Internet est coupé, l'envoi est retenté automatiquement (délai croissant) ;
  rien n'est perdu, et au prochain démarrage les photos en attente sont reprises.
- L'état de chaque photo (en attente / envoyée + lien / échec + raison) est
  conservé dans la base de données.
- Seule la version AVEC cadre reçoit un lien public (celui du QR code). La version
  sans cadre est envoyée dans le sous-dossier « Sans cadre » (pour l'organisateur).
"""
from __future__ import annotations

import os
import queue
import threading
import time

from config import config
from data import database
from .providers import CloudError, make_provider

PLAIN_SUBFOLDER = "Sans cadre"
RETRY_DELAYS = (20, 45, 90, 180, 300)      # secondes, puis 5 min ensuite


def plain_path_of(path: str) -> str:
    return path[:-4] + "_sans_cadre.jpg" if path.endswith(".jpg") else path


class CloudUploader:
    def __init__(self, provider_factory=make_provider):
        self._factory = provider_factory
        self._queue: "queue.Queue[int]" = queue.Queue()
        self._retry: dict[int, float] = {}               # photo_id -> instant du prochain essai
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="cloud-uploader")

    # -- cycle de vie ----------------------------------------------------
    def start(self):
        for photo_id in database.photos_to_upload():       # reprise après redémarrage
            self.enqueue(photo_id)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def enqueue(self, photo_id: int):
        database.set_cloud_result(photo_id, "pending")
        self._queue.put(photo_id)

    def retry_all_now(self):
        """Relance immédiatement les envois en attente ou en échec."""
        with self._lock:
            self._retry.clear()
        for photo_id in database.photos_to_upload():
            self._queue.put(photo_id)

    # -- lien pour le QR code ----------------------------------------------
    def wait_link(self, photo_id: int, timeout: float = 30.0) -> tuple[str | None, str | None]:
        """Attend le lien public de la photo. Renvoie (url, None) ou (None, raison de l'échec)."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            row = database.get_photo(photo_id)
            if row and row["cloud_status"] == "done" and row["cloud_url"]:
                return row["cloud_url"], None
            if row and row["cloud_status"] == "failed":
                return None, row["cloud_error"] or "envoi impossible"
            time.sleep(0.25)
        return None, "l'envoi est trop long (connexion lente ?)"

    # -- thread d'envoi ------------------------------------------------------
    def _loop(self):
        while not self._stop.is_set():
            try:
                photo_id = self._queue.get(timeout=1.0)
            except queue.Empty:
                self._requeue_due()
                continue
            self._process(photo_id)
            self._requeue_due()

    def _requeue_due(self):
        now = time.monotonic()
        with self._lock:
            due = [pid for pid, at in self._retry.items() if at <= now]
            for pid in due:
                del self._retry[pid]
        for pid in due:
            self._queue.put(pid)

    def _process(self, photo_id: int):
        row = database.get_photo(photo_id)
        if not row:
            return
        try:
            settings = config.event_settings(row["event_id"])
        except KeyError:
            database.set_cloud_result(photo_id, "failed", error="événement supprimé")
            return
        if not settings.get("cloud_enabled"):
            return                                           # désactivé depuis : on laisse en attente

        path = row["file_path"]
        try:
            if not os.path.exists(path):
                raise CloudError("fichier introuvable sur le disque")
            provider = self._factory(settings)
            folder = settings.get("cloud_folder") or settings.get("folder")
            rel = f"{folder}/{os.path.basename(path)}"
            provider.upload(path, rel)
            plain = plain_path_of(path)
            if settings.get("cloud_upload_plain") and os.path.exists(plain):
                provider.upload(plain, f"{folder}/{PLAIN_SUBFOLDER}/{os.path.basename(plain)}")
            url = provider.share_link(rel)
            database.set_cloud_result(photo_id, "done", url=url)
        except Exception as exc:                             # noqa: BLE001 (on ne doit JAMAIS faire tomber le thread)
            database.set_cloud_result(photo_id, "failed", error=str(exc) or exc.__class__.__name__)
            attempts = (database.get_photo(photo_id) or {}).get("cloud_attempts") or 1
            delay = RETRY_DELAYS[min(attempts - 1, len(RETRY_DELAYS) - 1)]
            with self._lock:
                self._retry[photo_id] = time.monotonic() + delay
