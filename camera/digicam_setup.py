"""
Activation AUTOMATIQUE du serveur web de digiCamControl (celui dont dépendent l'aperçu en direct et la prise de
vue rapide), en modifiant ses réglages avant son lancement.

Au mieux : le fichier de réglages de digiCamControl n'est pas documenté. On cherche les fichiers XML de
%APPDATA%/%LOCALAPPDATA% (dossier digiCamControl) et on passe à « true » les options « UseWebserver » et
« AllowWebserverActions » SI elles y figurent. Sinon on ne touche à rien : digiCamControl reste utilisable
(mode « télécommande »), et l'option se coche à la main (Settings > Webserver). digiCamControl réécrit ses
réglages en se fermant : on ne modifie donc le fichier que lorsqu'il est FERMÉ.
"""
from __future__ import annotations

import glob
import os
import re

OPTIONS = ("UseWebserver", "AllowWebserverActions")


def settings_files() -> list[str]:
    files: list[str] = []
    for var in ("APPDATA", "LOCALAPPDATA"):
        base = os.environ.get(var)
        if base:
            files += glob.glob(os.path.join(base, "digiCamControl", "*.xml"))
            files += glob.glob(os.path.join(base, "digiCamControl", "**", "Settings*.xml"), recursive=True)
    return sorted(set(files))


def enable_web_server(files: list[str] | None = None) -> str:
    """Renvoie « enabled » (modifié), « already » (déjà actif) ou « unknown » (rien trouvé : à faire à la main)."""
    changed, seen = False, False
    for path in files if files is not None else settings_files():
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                text = f.read()
        except OSError:
            continue
        new = text
        for name in OPTIONS:
            pattern = re.compile(rf"(<{name}>)\s*(true|false)\s*(</{name}>)", re.IGNORECASE)
            if pattern.search(new):
                seen = True
                new = pattern.sub(lambda m: f"{m.group(1)}true{m.group(3)}", new)
        if new != text:
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(new)
                changed = True
            except OSError:
                continue
    return "enabled" if changed else ("already" if seen else "unknown")
