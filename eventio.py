"""
Export / import d'un événement : un seul fichier « .photobooth » (une archive zip).

Contenu : réglages (event.json), template, logo, image de fond ET stickers de l'événement (assets/…).
Les photos prises ne sont pas incluses. Les mots de passe (e-mail, cloud) ne sont inclus que sur demande.
Permet de préparer un événement sur un PC personnel puis de le transférer (clé USB…) sur la borne.
"""
from __future__ import annotations

import json
import os
import time
import zipfile

from config import ASSETS_DIR, META_KEYS, PATH_KEYS, config
from version import __version__

FORMAT = "photobooth-event"
FORMAT_VERSION = 1
SECRET_KEYS = ("smtp_password", "nc_password")
MAX_UNCOMPRESSED = 2 * 1024 ** 3                    # 2 Go : refuse les archives « bombes »
EXTENSION = ".photobooth"


class EventIOError(Exception):
    pass


def export_event(event_id: str, dest: str, include_secrets: bool = False) -> str:
    settings = config.event_settings(event_id)
    assets = os.path.abspath(os.path.join(ASSETS_DIR, event_id))
    data = {k: v for k, v in settings.items() if k not in META_KEYS}
    data["name"] = settings["name"]
    data["cloud_folder"] = ""                       # l'événement importé aura son propre dossier dans le cloud
    if not include_secrets:
        for key in SECRET_KEYS:
            data[key] = ""
    if not dest.lower().endswith(EXTENSION):
        dest += EXTENSION

    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        if os.path.isdir(assets):
            for root, dirs, names in os.walk(assets):
                rel_root = os.path.relpath(root, assets).replace(os.sep, "/")
                z.writestr(("assets/" if rel_root == "." else f"assets/{rel_root}/").rstrip("/") + "/", "")   # garde les dossiers vides
                for n in names:
                    z.write(os.path.join(root, n), "assets/" + (n if rel_root == "." else f"{rel_root}/{n}"))
        for key in PATH_KEYS:                       # chemins absolus -> relatifs à l'archive
            value = data.get(key)
            if value and os.path.exists(value):
                absolute = os.path.abspath(value)
                if absolute.startswith(assets + os.sep):
                    data[key] = "assets/" + os.path.relpath(absolute, assets).replace(os.sep, "/")
                else:                               # fichier hors du dossier de l'événement : on l'embarque quand même
                    data[key] = "assets/external/" + os.path.basename(value)
                    z.write(value, data[key])
            else:
                data[key] = ""
        z.writestr("event.json", json.dumps(data, ensure_ascii=False, indent=2))
        z.writestr("manifest.json", json.dumps({
            "format": FORMAT, "version": FORMAT_VERSION, "app_version": __version__, "name": settings["name"],
            "exported_at": time.strftime("%Y-%m-%d %H:%M:%S"), "includes_secrets": include_secrets}, ensure_ascii=False, indent=2))
    return dest


def _check_entry(name: str):
    parts = name.replace("\\", "/").split("/")
    if name.startswith(("/", "\\")) or ".." in parts or (len(name) > 1 and name[1] == ":"):
        raise EventIOError(f"Fichier refusé : chemin dangereux dans l'archive ({name}).")


def import_event(path: str) -> str:
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise EventIOError("Ce fichier n'est pas un événement Photobooth valide.") from exc
    with z:
        try:
            manifest = json.loads(z.read("manifest.json"))
            data = json.loads(z.read("event.json"))
        except (KeyError, ValueError) as exc:
            raise EventIOError("Ce fichier n'est pas un événement Photobooth valide.") from exc
        if manifest.get("format") != FORMAT:
            raise EventIOError("Ce fichier n'est pas un événement Photobooth.")
        if int(manifest.get("version", 0)) > FORMAT_VERSION:
            raise EventIOError("Cet événement a été créé avec une version plus récente de Photobooth : mettez le logiciel à jour.")
        if sum(i.file_size for i in z.infolist()) > MAX_UNCOMPRESSED:
            raise EventIOError("Archive trop volumineuse.")
        for info in z.infolist():
            _check_entry(info.filename)

        name = (data.get("name") or manifest.get("name") or "Événement importé").strip()
        if name.lower() in {e["name"].lower() for e in config.events()}:
            name += " (importé)"
        eid = config.create_event(name, {k: v for k, v in data.items() if k not in META_KEYS}, seed=False)
        dest = os.path.abspath(config.assets_dir(eid))
        try:
            for info in z.infolist():
                if not info.filename.startswith("assets/") or info.filename == "assets/":
                    continue
                target = os.path.abspath(os.path.join(dest, *info.filename[len("assets/"):].split("/")))
                if target != dest and not target.startswith(dest + os.sep):
                    raise EventIOError("Fichier refusé : chemin dangereux dans l'archive.")
                if info.is_dir():
                    os.makedirs(target, exist_ok=True)
                else:
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    with z.open(info) as src, open(target, "wb") as out:
                        out.write(src.read())
        except Exception:                           # noqa: BLE001 : on ne laisse pas d'événement à moitié importé
            if len(config.events()) > 1:
                config.delete_event(eid)
            raise

    updates = {}
    for key in PATH_KEYS:                           # chemins relatifs -> absolus, dans le dossier du nouvel événement
        value = data.get(key) or ""
        full = os.path.join(dest, *value[len("assets/"):].split("/")) if value.startswith("assets/") else ""
        updates[key] = full if full and os.path.exists(full) else ""
    config.update_event(eid, cloud_folder="", **updates)
    config.stickers_dir(eid)                        # (crée le dossier s'il manquait ; un export en contient toujours un)
    return eid
