"""
Téléchargement et installation de digiCamControl DEPUIS le logiciel, sur le PC de la borne.

Pourquoi : les binaires de digiCamControl ne sont que sur SourceForge, qui refuse (403) les serveurs de
construction comme GitHub Actions. Sur un PC normal, le téléchargement passe. Si SourceForge refuse aussi,
l'administration ouvre la page officielle de téléchargement dans le navigateur.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile

import requests

VERSION = "2.1.7.0"
DOWNLOAD_PAGE = "https://digicamcontrol.com/download"
URLS = [
    f"https://downloads.sourceforge.net/project/digicamcontrol/digiCamControlsetup_{VERSION}.exe",
    f"https://sourceforge.net/projects/digicamcontrol/files/digiCamControlsetup_{VERSION}.exe/download",
]
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "*/*",
    "Referer": "https://sourceforge.net/projects/digicamcontrol/files/",
}
MIN_SIZE = 40 * 1024 * 1024          # l'installeur fait ~86 Mo : en dessous, c'est une page d'erreur


class InstallError(Exception):
    pass


def download(dest: str | None = None, urls: list[str] | None = None, min_size: int = MIN_SIZE, progress=None) -> str:
    """Télécharge l'installeur ; vérifie que c'est bien un .exe (« MZ ») de taille plausible. Renvoie son chemin."""
    dest = dest or os.path.join(tempfile.gettempdir(), "digiCamControlsetup.exe")
    part = dest + ".part"
    errors = []
    for url in urls or URLS:
        try:
            with requests.get(url, headers=HEADERS, stream=True, timeout=(15, 60), allow_redirects=True) as resp:
                if resp.status_code != 200:
                    errors.append(f"{url} : refusé (code {resp.status_code})")
                    continue
                total, head, expected = 0, b"", int(resp.headers.get("Content-Length") or 0)
                with open(part, "wb") as f:
                    for chunk in resp.iter_content(256 * 1024):
                        if chunk:
                            head = (head + chunk)[:2] if len(head) < 2 else head
                            f.write(chunk)
                            total += len(chunk)
                            if progress:
                                progress(total, expected)
            if head != b"MZ" or total < min_size:
                os.remove(part)
                errors.append(f"{url} : fichier inattendu (page web au lieu de l'installeur ?)")
                continue
            os.replace(part, dest)
            return dest
        except requests.exceptions.RequestException as exc:
            errors.append(f"{url} : {exc.__class__.__name__}")
    if os.path.exists(part):
        os.remove(part)
    raise InstallError("Téléchargement impossible :\n" + "\n".join(errors))


def run_installer(path: str) -> bool:
    """Lance l'installeur en mode silencieux. Sous Windows : avec la demande d'autorisation (UAC)."""
    args = "/SILENT /SUPPRESSMSGBOXES /NORESTART"
    if sys.platform == "win32":
        import ctypes
        return ctypes.windll.shell32.ShellExecuteW(None, "runas", path, args, None, 1) > 32
    subprocess.Popen([path, *args.split()])
    return True
