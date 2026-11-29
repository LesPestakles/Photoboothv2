"""
Emplacements des fichiers.

- RESOURCE_DIR : ressources livrées avec le logiciel (lecture seule : stickers par défaut…).
- DATA_DIR     : TOUT ce qui est écrit (réglages, événements, photos, bibliothèque, base de données).
    * installé (.exe) : Documents/Photobooth (dossier visible et facile à sauvegarder ; pas dans Program Files,
      où l'écriture est interdite aux utilisateurs)
    * développement   : le dossier du projet
    * variable d'environnement PHOTOBOOTH_DATA : pour forcer un autre dossier (clé USB, disque de données…)
"""
from __future__ import annotations

import os
import sys

FROZEN = bool(getattr(sys, "frozen", False))
RESOURCE_DIR = (getattr(sys, "_MEIPASS", None) if FROZEN else None) or os.path.dirname(os.path.abspath(__file__))


def _documents_dir() -> str:
    if sys.platform == "win32":
        try:                                  # le vrai dossier « Documents » (même redirigé vers OneDrive)
            import ctypes
            buf = ctypes.create_unicode_buffer(260)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0:      # CSIDL_PERSONAL
                return buf.value
        except Exception:                     # noqa: BLE001
            pass
    return os.path.join(os.path.expanduser("~"), "Documents")


def _data_dir() -> str:
    forced = os.environ.get("PHOTOBOOTH_DATA")
    if forced:
        return os.path.abspath(forced)
    if FROZEN:
        return os.path.join(_documents_dir(), "Photobooth")
    return RESOURCE_DIR


DATA_DIR = _data_dir()
