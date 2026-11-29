"""
Interface commune que tous les backends caméra doivent respecter.

Cela permet de changer de matériel (digiCamControl sous Windows,
gphoto2 sous Linux, webcam pour les tests) sans toucher au reste de
l'application : l'UI n'appelle jamais Nikon/digiCamControl/gphoto2
directement, seulement ces méthodes.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Optional


class CameraError(Exception):
    """Erreur remontée quand la caméra ne répond pas / échoue."""


class CameraBackend(ABC):
    @abstractmethod
    def connect(self) -> None:
        """Vérifie/établit la connexion avec l'appareil photo."""

    @abstractmethod
    def is_connected(self) -> bool:
        ...

    @abstractmethod
    def capture(self, dest_path: str) -> str:
        """Déclenche une prise de vue et enregistre le JPEG dans dest_path.
        Retourne le chemin final du fichier (peut différer légèrement)."""

    def get_live_preview_frame(self):
        """Retourne une frame (bytes JPEG ou None) pour l'aperçu live.
        Optionnel : les backends qui ne le supportent pas retournent None,
        auquel cas l'UI affiche juste le décompte sans aperçu vidéo."""
        return None

    def start_live_view(self) -> bool:
        """Démarre l'aperçu en direct (peut prendre quelques secondes : à appeler hors du thread de l'interface).
        Renvoie True si les images arrivent. Optionnel : par défaut, pas d'aperçu."""
        return False

    def stop_live_view(self) -> None:
        """Arrête l'aperçu en direct (sans effet s'il n'était pas démarré)."""

    @property
    def live_view_running(self) -> bool:
        return False

    def disconnect(self) -> None:
        pass
