"""
Petit serveur HTTP local : quand un invité scanne le QR code, son téléphone
(connecté au même réseau que la borne) ouvre une page web avec SA photo
(avec cadre, et sans cadre si cette option est activée) et des boutons
« Télécharger ». La page reprend les couleurs de l'événement.

Routes (seuls les fichiers photo_<nombre>[_sans_cadre].jpg des dossiers
d'événements sont accessibles ; pas de listing, donc personne ne peut voir
les photos des autres) :
    /p/<événement>/<fichier>          page web (photo + boutons)
    /photo/<événement>/<fichier>      l'image affichée dans la page
    /download/<événement>/<fichier>   l'image en téléchargement forcé
"""
from __future__ import annotations

import html
import http.server
import os
import re
import socket
import threading
import urllib.parse

from config import PHOTOS_DIR, config
from ui import theme

NAME_RE = re.compile(r"^photo_\d+(_sans_cadre)?\.jpg$")
MAIN_RE = re.compile(r"^photo_\d+\.jpg$")

PAGE = """<!doctype html>
<html lang="fr"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
  *{{box-sizing:border-box}}
  body{{margin:0;min-height:100vh;display:flex;justify-content:center;
       font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:{text};background:{bg};}}
  main{{width:100%;max-width:520px;padding:28px 20px 40px;text-align:center}}
  h1{{font-size:1.7rem;margin:6px 0 4px}}
  .sub{{margin:0 0 22px;opacity:.72}}
  h2{{font-size:1.05rem;font-weight:600;margin:34px 0 12px;opacity:.85}}
  .photo{{background:#fff;padding:10px;border-radius:12px;display:inline-block;max-width:100%;
         box-shadow:0 12px 40px rgba(0,0,0,.4)}}
  .photo img{{display:block;max-width:100%;height:auto;border-radius:4px}}
  .btn{{display:block;margin:22px auto 0;padding:18px 24px;border-radius:999px;text-decoration:none;
       color:{btn_text};font-weight:700;font-size:1.15rem;background:{accent};
       box-shadow:0 8px 24px rgba(0,0,0,.28)}}
  .btn:active{{transform:scale(.98)}}
  .hint{{margin-top:22px;font-size:.9rem;opacity:.65;line-height:1.4}}
</style></head>
<body><main>
  <h1>{title}</h1>
  <p class="sub">Votre photo souvenir</p>
  {blocks}
  <p class="hint">Sur iPhone : si le téléchargement va dans « Fichiers », maintenez le doigt
  appuyé sur la photo puis choisissez « Enregistrer dans Photos ».</p>
</main></body></html>
"""

BLOCK = """<div class="photo"><img src="{img}" alt="{alt}"></div>
  <a class="btn" href="{dl}" download="{filename}">⬇️&nbsp; {label}</a>"""


def get_local_ip() -> str:
    """Astuce classique pour trouver l'IP locale de la machine sans dépendance
    externe (ouvre un socket UDP vers une IP publique sans envoyer de paquet)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def _resolve(folder: str, name: str) -> str | None:
    """Chemin d'un fichier de photo, ou None. Refuse tout ce qui sortirait de la galerie."""
    if not NAME_RE.match(name) or folder in ("", ".", "..") or "/" in folder or "\\" in folder:
        return None
    root = os.path.realpath(PHOTOS_DIR)
    path = os.path.realpath(os.path.join(root, folder, name))
    if os.path.commonpath([root, path]) != root or not os.path.isfile(path):
        return None
    return path


def _page_html(folder: str, name: str) -> bytes:
    eid = config.event_by_folder(folder)
    ev = config.event_settings(eid) if eid else {}
    c1 = theme.safe_hex(ev.get("bg_color1"), "#1c1038")
    c2 = theme.safe_hex(ev.get("bg_color2"), "#0b1c33")
    a1 = theme.safe_hex(ev.get("accent_color"), "#ff5f7e")
    a2 = theme.safe_hex(ev.get("accent_color2"), "#ff9a5c")
    text = theme.safe_hex(ev.get("text_color"), "#f4f4f8")
    if ev.get("bg_mode") == "solid":
        bg = c1
    else:
        angle = {"vertical": "180deg", "horizontal": "90deg"}.get(ev.get("bg_gradient_direction"), "135deg")
        bg = f"linear-gradient({angle},{c1},{c2})"

    q = urllib.parse.quote(folder)
    plain_name = name.replace(".jpg", "_sans_cadre.jpg")
    has_plain = bool(ev.get("export_plain_enabled")) and _resolve(folder, plain_name) is not None

    def block(file, label, filename, alt):
        return BLOCK.format(img=f"/photo/{q}/{file}", dl=f"/download/{q}/{file}",
                            label=label, filename=filename, alt=alt)

    if has_plain:
        blocks = (block(name, "Télécharger avec le cadre", "photobooth.jpg", "Photo avec cadre")
                  + "\n  <h2>Sans le cadre</h2>\n  "
                  + block(plain_name, "Télécharger sans le cadre", "photobooth_sans_cadre.jpg", "Photo sans cadre"))
    else:
        blocks = block(name, "Télécharger ma photo", "photobooth.jpg", "Votre photo")

    return PAGE.format(
        title=html.escape(ev.get("welcome_title") or "Photobooth"), text=text, bg=bg,
        accent=f"linear-gradient(90deg,{a1},{a2})", btn_text=theme.on_color(a1), blocks=blocks,
    ).encode("utf-8")


class _Handler(http.server.BaseHTTPRequestHandler):
    server_version = "Photobooth"

    def log_message(self, format, *args):
        pass  # logs par défaut trop verbeux pour une borne

    def do_GET(self):
        self._handle(head=False)

    def do_HEAD(self):
        self._handle(head=True)

    def _handle(self, head: bool):
        path = urllib.parse.unquote(self.path.split("?", 1)[0])
        parts = path.strip("/").split("/")
        if len(parts) == 3 and parts[0] in ("p", "photo", "download"):
            kind, folder, name = parts
            file_path = _resolve(folder, name)
            if file_path and "_sans_cadre" in name:              # toujours enregistrée en local, mais pas forcément partagée
                eid = config.event_by_folder(folder)
                if not (eid and config.event_settings(eid).get("export_plain_enabled")):
                    file_path = None
            if file_path and (kind != "p" or MAIN_RE.match(name)):
                if kind == "p":
                    self._send(_page_html(folder, name), "text/html; charset=utf-8", head)
                else:
                    with open(file_path, "rb") as f:
                        data = f.read()
                    extra = {}
                    if kind == "download":
                        filename = "photobooth_sans_cadre.jpg" if "_sans_cadre" in name else "photobooth.jpg"
                        extra["Content-Disposition"] = f'attachment; filename="{filename}"'
                    self._send(data, "image/jpeg", head, extra)
                return
        self._send(b"Not found", "text/plain; charset=utf-8", head, status=404)

    def _send(self, body: bytes, content_type: str, head: bool, extra: dict | None = None, status: int = 200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store" if content_type.startswith("text/") else "public, max-age=3600")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if not head:
            self.wfile.write(body)


class GalleryServer:
    def __init__(self, port: int = 8090):
        self.port = port
        self._httpd = None
        self._thread = None

    def start(self):
        self._httpd = http.server.ThreadingHTTPServer(("0.0.0.0", self.port), _Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def stop(self):
        if self._httpd:
            self._httpd.shutdown()
            self._httpd.server_close()

    def url_for(self, folder: str, filename: str) -> str:
        """URL de la PAGE (photo + boutons) encodée dans le QR code."""
        return f"http://{get_local_ip()}:{self.port}/p/{urllib.parse.quote(folder)}/{filename}"
