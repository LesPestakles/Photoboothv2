"""
Autotest : « Photobooth.exe --selftest ». Vérifie qu'une version installée/gelée est complète (modules chargés à
la demande, plugins Qt, ressources livrées, dossier de données, rendu SVG, multiphotos, QR code, export/import).
Code retour 0 = tout va bien. Utilisé par packaging/build_windows.ps1 avant de fabriquer l'installeur.
"""
from __future__ import annotations

import os
import sys
import tempfile
import traceback


def run() -> int:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")      # pas besoin d'écran
    failures: list[str] = []

    def step(name, fn):
        try:
            fn()
            print(f"OK      {name}")
        except Exception:                                     # noqa: BLE001
            failures.append(name)
            traceback.print_exc()
            print(f"ÉCHEC   {name}")

    import paths
    from version import __version__
    print(f"Photobooth {__version__} - gelé : {paths.FROZEN} - données : {paths.DATA_DIR}")

    def imports():
        import PIL, qrcode, requests                          # noqa: F401,E401
        from PySide6 import QtSvg                             # noqa: F401
        import camera.digicamcontrol, camera.gphoto2_backend, camera.webcam_dummy      # noqa: F401,E401
        import cloud.providers, cloud.uploader, mailer.emailer, printing.printer, gallery_server   # noqa: F401,E401
        import ui.kiosk_window, ui.admin_window, ui.template_editor, ui.stickers       # noqa: F401,E401

    def data_dir():
        from config import config
        os.makedirs(paths.DATA_DIR, exist_ok=True)
        probe = os.path.join(paths.DATA_DIR, ".selftest")
        with open(probe, "w") as f:
            f.write("ok")
        os.remove(probe)
        assert config.events(), "aucun événement"

    def stickers():
        from config import DEFAULT_STICKERS_DIR, LIBRARY_STICKERS, config
        assert len(os.listdir(DEFAULT_STICKERS_DIR)) >= 10, f"stickers livrés introuvables : {DEFAULT_STICKERS_DIR}"
        assert len(os.listdir(LIBRARY_STICKERS)) >= 10, "bibliothèque non initialisée"
        assert len(os.listdir(config.stickers_dir())) >= 1, "stickers de l'événement absents"

    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841

    def svg_and_multi():
        from PIL import Image
        from imaging import compositor
        tmp = tempfile.mkdtemp()
        zones = [[20, 20, 160, 160], [20, 220, 160, 160]]
        svg = os.path.join(tmp, "t.svg")
        with open(svg, "w") as f:
            f.write('<svg xmlns="http://www.w3.org/2000/svg" width="200" height="400"><path fill-rule="evenodd" fill="#f55" '
                    'd="M0 0H200V400H0Z M20 20h160v160h-160Z M20 220h160v160h-160Z"/></svg>')
        photos = []
        for i, col in enumerate(((200, 30, 30), (30, 160, 60))):
            p = os.path.join(tmp, f"p{i}.jpg")
            Image.new("RGB", (600, 400), col).save(p)
            photos.append(p)
        img = compositor.render_session(photos, svg, zones, "none", "multi", 1.0)
        assert img.size == (200, 400)
        assert compositor.render_session_plain(photos, svg, zones, "none", "multi", 1.0).size == (200, 400)
        from config import DEFAULT_STICKERS_DIR
        sticker = os.path.join(DEFAULT_STICKERS_DIR, sorted(os.listdir(DEFAULT_STICKERS_DIR))[0])
        out = compositor.apply_stickers(img, [{"path": sticker, "cx": .5, "cy": .5, "w": .3, "rot": 20, "flip": False}])
        assert out.size == img.size

    def qr():
        from imaging.qrcode_gen import make_qrcode_image
        assert make_qrcode_image("http://192.168.1.2:8090/p/x/photo_1.jpg", box_size=4).size[0] > 50

    def export_import():
        import eventio
        from config import config
        tmp = os.path.join(tempfile.mkdtemp(), "t.photobooth")
        eventio.export_event(config.event_id, tmp)
        new = eventio.import_event(tmp)
        assert os.path.isdir(config.stickers_dir(new))
        config.delete_event(new)

    def database():
        from data import database
        assert database.get_stats()["total_photos"] >= 0

    for name, fn in (("modules (caméras, cloud, mail, impression, interface)", imports), ("dossier de données", data_dir),
                     ("stickers livrés + bibliothèque", stickers), ("SVG, multiphotos, stickers", svg_and_multi),
                     ("QR code", qr), ("export / import d'événement", export_import), ("base de données", database)):
        step(name, fn)
    print("AUTOTEST " + ("RÉUSSI" if not failures else "ÉCHOUÉ : " + ", ".join(failures)))
    return 0 if not failures else 1
