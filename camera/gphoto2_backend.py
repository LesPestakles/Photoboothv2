"""
Backend caméra pour Linux, basé sur gphoto2 (paquet libre, préinstallable via
`sudo apt install gphoto2`). Compatible Nikon D5300 en USB.
"""
from __future__ import annotations

import os
import shutil
import subprocess

from .base import CameraBackend, CameraError


class GPhoto2Backend(CameraBackend):
    def __init__(self):
        self._connected = False

    def connect(self) -> None:
        if shutil.which("gphoto2") is None:
            raise CameraError(
                "gphoto2 n'est pas installé. Sous Debian/Ubuntu : "
                "sudo apt install gphoto2"
            )
        # --auto-detect vérifie qu'un appareil est bien branché/reconnu
        result = subprocess.run(
            ["gphoto2", "--auto-detect"], capture_output=True, text=True
        )
        if "usb:" not in result.stdout.lower():
            raise CameraError(
                "Aucun appareil détecté par gphoto2. Vérifie le branchement USB "
                "et que le Nikon est en mode PTP/tethering."
            )
        self._connected = True

    def is_connected(self) -> bool:
        return self._connected

    def capture(self, dest_path: str) -> str:
        if not self._connected:
            self.connect()

        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        cmd = [
            "gphoto2",
            "--capture-image-and-download",
            "--filename",
            dest_path,
            "--force-overwrite",
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
        if result.returncode != 0:
            raise CameraError(f"Échec de la capture gphoto2 : {result.stderr}")

        if not os.path.exists(dest_path):
            raise CameraError(f"Fichier attendu introuvable après capture : {dest_path}")

        return dest_path

    def disconnect(self) -> None:
        self._connected = False
