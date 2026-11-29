"""
Point d'entrée du photobooth.

Lancement :
    python main.py

Au premier lancement, config.json est créé automatiquement avec des valeurs
par défaut (backend caméra "webcam" pour pouvoir tester sans le Nikon).
Administration : cadenas 🔒 en haut à droite de l'écran d'accueil (code PIN 1234 par défaut).
"""
import os
import sys
import time

import paths
from version import __version__


def setup_logging() -> None:
    """Application installée = pas de console : tout (messages, erreurs) va dans Documents/Photobooth/logs."""
    if not paths.FROZEN:
        return
    log_dir = os.path.join(paths.DATA_DIR, "logs")
    os.makedirs(log_dir, exist_ok=True)
    path = os.path.join(log_dir, "photobooth.log")
    if os.path.exists(path) and os.path.getsize(path) > 5_000_000:      # on garde l'ancien journal à part
        os.replace(path, path + ".1")
    log = open(path, "a", buffering=1, encoding="utf-8")
    sys.stdout = sys.stderr = log
    print(f"\n=== Photobooth {__version__} - {time.strftime('%Y-%m-%d %H:%M:%S')} ===")
    import faulthandler
    faulthandler.enable(log)


setup_logging()

if "--selftest" in sys.argv:                  # vérification d'une version installée/gelée (voir selftest.py)
    import selftest
    sys.exit(selftest.run())

from PySide6.QtWidgets import QApplication

from config import config
from cloud import CloudUploader
from gallery_server import GalleryServer
from ui import theme


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Photobooth")
    app.setApplicationVersion(__version__)
    theme.set_scale(theme.scale_for_screen(app.primaryScreen()))
    app.setStyleSheet(theme.admin_stylesheet())     # thème fixe de l'administration ; la borne applique celui de l'événement

    from ui.kiosk_window import KioskWindow   # après set_scale : les tailles en dépendent

    gallery_server = None
    if config.get("gallery_enabled"):
        try:
            gallery_server = GalleryServer(config.get("gallery_http_port"))
            gallery_server.start()
        except OSError as exc:
            print(f"[galerie] Serveur non démarré (port occupé ?) : {exc}")
            gallery_server = None

    uploader = CloudUploader()           # envoi des photos dans le cloud, en arrière-plan (si activé pour l'événement)
    uploader.start()

    window = KioskWindow(gallery_server=gallery_server, uploader=uploader)
    window.show()

    exit_code = app.exec()
    uploader.stop()
    if gallery_server:
        gallery_server.stop()
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
