"""
Configuration du photobooth, organisée en ÉVÉNEMENTS.

- Réglages COMMUNS à tous les événements (config.json) : code PIN admin,
  caméra (matériel), serveur du QR code, événement actuellement ouvert.
- Réglages PROPRES À CHAQUE ÉVÉNEMENT (events/<id>.json) : textes, couleurs,
  fond, template et cadrage, prise de vue, partage, e-mail, impression…
- Fichiers propres à chaque événement : template, logo, image de fond
  (assets/events/<id>/), photos finales (gallery/<nom de l'événement>/) et
  photos brutes (originals/<nom de l'événement>/).

L'objet `config` reste utilisable partout avec config.get(...) / config.update(...) :
il oriente automatiquement chaque clé vers les réglages communs ou vers
l'événement ouvert. Le dernier événement ouvert est rouvert au démarrage.
"""
from __future__ import annotations

import copy
import glob
import json
import os
import re
import shutil
import time
import uuid

from paths import DATA_DIR, RESOURCE_DIR

BASE_DIR = DATA_DIR                                  # tout ce qui est écrit vit ici (voir paths.py)
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
EVENTS_DIR = os.path.join(BASE_DIR, "events")
PHOTOS_DIR = os.path.join(BASE_DIR, "gallery")       # racine des photos finales (servies par le QR code)
RAW_DIR = os.path.join(BASE_DIR, "originals")        # racine des photos brutes, NON exposées sur le réseau
ASSETS_DIR = os.path.join(BASE_DIR, "assets", "events")
# Bibliothèque PARTAGÉE (visible dans Documents/Photobooth/library) : stickers et templates réutilisables d'un
# événement à l'autre. Chaque événement garde sa PROPRE copie de ce qu'il utilise (voir stickers_dir / assets_dir).
LIBRARY_DIR = os.path.join(BASE_DIR, "library")
LIBRARY_STICKERS = os.path.join(LIBRARY_DIR, "stickers")
LIBRARY_TEMPLATES = os.path.join(LIBRARY_DIR, "templates")
DEFAULT_STICKERS_DIR = os.path.join(RESOURCE_DIR, "stickers_default")   # livrés avec le logiciel
LEGACY_STICKERS_DIR = os.path.join(BASE_DIR, "stickers")                # anciennes versions : dossier commun à tous

# ----------------------------------------------------------------------
# Réglages communs à tous les événements
# ----------------------------------------------------------------------
GLOBAL_DEFAULTS = {
    "camera_backend": "webcam",       # "digicamcontrol" (Windows), "gphoto2" (Linux), "webcam" (test)
    "digicamcontrol_host": "http://127.0.0.1:5513",   # serveur web de digiCamControl
    "digicamcontrol_dir": "",                         # dossier d'installation (vide = détecté automatiquement)
    "digicamcontrol_autostart": True,                 # lancer digiCamControl tout seul avec la borne s'il est fermé
    "digicamcontrol_autofocus": True,                 # False : photo sans autofocus (objectif réglé en MF)
    "live_view_enabled": False,                       # aperçu en direct du Nikon (via le serveur web de digiCamControl)
    "live_view_rotation": 0,                          # 0 / 90 / 180 / 270 : si l'appareil est monté à la verticale
    "live_view_minimize": False,                      # réduire la fenêtre Live View de digiCamControl (si elle gêne)
    "live_view_keep_on_capture": True,                # photo prise SANS quitter le Live View (moins de bruits de miroir)
    "live_view_clean": True,                          # masquer le carré vert de mise au point et les incrustations
    "live_view_enhance": True,                        # agrandir et affiner l'image d'aperçu
    "live_view_keep_warm": False,                     # garder l'aperçu allumé entre deux invités (jusqu'à N min d'inactivité)
    "live_view_warm_minutes": 3,
    "camera_device_index": 0,         # backend webcam
    "gallery_enabled": True,
    "gallery_http_port": 8090,
    "admin_pin": "1234",
    "start_fullscreen": True,
    "current_event_id": "",
}

# ----------------------------------------------------------------------
# Réglages propres à chaque événement
# ----------------------------------------------------------------------
EVENT_DEFAULTS = {
    # ---- Template et cadrage de la caméra ----
    "template_path": "",
    "template_photo_box": [0, 0, 1200, 1800],   # zone [x, y, l, h] de la photo, dans le repère du template
    "template_photo_boxes": [],                 # format multiphotos : une zone par photo (vide = une seule zone)
    "multi_arrangement": "vertical",            # disposition automatique : "vertical" | "horizontal" | "grid"
    "photo_ratio": "2:3",                       # format de la zone photo (voir ui/template_editor.py)
    "photo_orientation": "portrait",            # "portrait" | "landscape"
    "photo_ratio_custom": [4, 3],
    "photo_ratio_lock": True,

    # ---- Prise de vue ----
    "countdown_seconds": 3,
    "shots_per_session": 1,
    "collage_layout": "single",                 # "single" | "multi" (plusieurs photos sous le même template)
    "filters_enabled": ["none", "bw", "sepia"],

    # ---- Partage ----
    "export_plain_enabled": False,              # PARTAGER aussi la version sans cadre (mail, QR local). Les 2 versions sont toujours enregistrées en local.
    "printing_enabled": True,
    "printer_name": "",                         # vide = imprimante par défaut du système
    "print_copies_default": 1,
    "email_enabled": True,
    "qrcode_enabled": True,
    "qr_countdown_enabled": True,
    "qr_countdown_seconds": 30,
    "idle_timeout_seconds": 90,                 # retour à l'accueil si plus personne ne touche l'écran (0 = jamais)
    "thanks_seconds": 5,
    "thanks_home_button": False,                # bouton « Revenir à l'accueil » sur la page de remerciement
    "stickers_enabled": True,                   # page « Stickers » après le choix des effets
    "qr_source": "local",                       # "local" (même Wi-Fi) | "cloud" (partout) | "both"

    # ---- E-mail ----
    "smtp_host": "",
    "smtp_port": 587,
    "smtp_use_tls": True,
    "smtp_security": "auto",                    # "auto" | "starttls" (587) | "ssl" (465) | "none"
    "smtp_user": "",
    "smtp_password": "",
    "smtp_from_name": "Photobooth",
    "mail_subject": "Votre photo souvenir !",
    "mail_body": "Bonjour,\n\nMerci d'avoir participé à {evenement} ! Voici votre photo souvenir en pièce jointe.\n\nÀ bientôt !",
    "mail_legal_enabled": False,
    "mail_legal_text": "",
    "mail_ad_enabled": False,
    "mail_ad_text": "",

    # ---- Cloud (Nextcloud, ou Google Drive/Dropbox/OneDrive… via rclone) ----
    "cloud_enabled": False,
    "cloud_provider": "nextcloud",              # "nextcloud" | "rclone"
    "nc_url": "",
    "nc_user": "",
    "nc_password": "",                          # mot de passe d'application Nextcloud
    "nc_folder": "Photobooth",                  # dossier racine dans le cloud
    "rclone_remote": "",                        # ex. « gdrive:Photobooth »
    "rclone_path": "",                          # vide = rclone trouvé dans le PATH
    "cloud_upload_plain": True,                 # envoyer aussi la version sans cadre (dossier « Sans cadre »)
    "cloud_folder": "",                         # nom du dossier de l'événement dans le cloud (figé au 1er envoi)

    # ---- Textes de l'interface ----
    "welcome_title": "Bienvenue !",
    "welcome_subtitle": "Touchez l'écran pour commencer",
    "welcome_button": "📸   Commencer",
    "welcome_footer": "",
    "logo_path": "",
    "txt_capture_ready": "Placez-vous dans le cadre !",
    "txt_capture_smile": "Souriez !",
    "txt_effects_title": "Choisissez votre style",
    "txt_next": "Suivant",
    "txt_share_title": "Votre photo est prête !",
    "txt_email_title": "Votre adresse e-mail",
    "txt_qr_title": "Scannez pour récupérer votre photo",
    "txt_qr_hint": "Ouvrez l'appareil photo de votre téléphone et visez le code",
    "txt_thanks_title": "Merci !",
    "txt_thanks_subtitle": "À très bientôt",
    "txt_home_button": "Revenir à l'accueil",
    "txt_stickers_title": "Ajoutez des stickers !",
    "txt_stickers_hint": "Touchez un sticker pour l'ajouter. Déplacez-le du doigt, puis tirez la poignée ronde pour l'agrandir et le faire tourner.",
    "txt_qr_local_caption": "Sur place (Wi-Fi de la borne)",
    "txt_qr_cloud_caption": "Où que vous soyez",

    # ---- Apparence ----
    "bg_mode": "gradient",                      # "gradient" | "solid" | "image"
    "bg_color1": "#1c1038",
    "bg_color2": "#0b1c33",
    "bg_gradient_direction": "diagonal",        # "diagonal" | "vertical" | "horizontal"
    "bg_image": "",
    "bg_image_dim": 35,                         # assombrissement de la photo de fond (%), pour garder les textes lisibles
    "accent_color": "#ff5f7e",
    "accent_color2": "#ff9a5c",
    "text_color": "#f4f4f8",
}

PATH_KEYS = ("template_path", "logo_path", "bg_image")
META_KEYS = ("id", "name", "folder", "created_at")


def safe_folder(name: str) -> str:
    """Nom de dossier valide (Windows/Linux) à partir du nom d'un événement."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip().strip(".")
    return cleaned or "Evenement"


class Config:
    def __init__(self):
        self._global = dict(GLOBAL_DEFAULTS)
        self._events: dict[str, dict] = {}
        self.load()

    # ------------------------------------------------------------------
    # Chargement / sauvegarde
    # ------------------------------------------------------------------
    def load(self):
        for d in (EVENTS_DIR, PHOTOS_DIR, RAW_DIR, ASSETS_DIR, LIBRARY_STICKERS, LIBRARY_TEMPLATES):
            os.makedirs(d, exist_ok=True)
        self._ensure_library()

        raw = {}
        if os.path.exists(CONFIG_PATH):
            try:
                with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                    raw = json.load(f)
            except (json.JSONDecodeError, OSError):
                raw = {}
        self._global = {k: raw.get(k, v) for k, v in GLOBAL_DEFAULTS.items()}

        self._events = {}
        for path in sorted(glob.glob(os.path.join(EVENTS_DIR, "*.json"))):
            try:
                self._load_event_file(path)
            except (json.JSONDecodeError, OSError):
                continue

        if not self._events:
            # Première utilisation, ou ancienne version (réglages d'événement dans config.json)
            legacy = {k: v for k, v in raw.items() if k in EVENT_DEFAULTS}
            name = raw.get("current_event_name") or "Événement"
            eid = self.create_event(name, legacy)
            self._adopt_legacy_photos(eid)

        if self._global["current_event_id"] not in self._events:
            self._global["current_event_id"] = self.events()[0]["id"]
        self.save()

    def _load_event_file(self, path: str):
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        eid = os.path.splitext(os.path.basename(path))[0]
        ev = copy.deepcopy(EVENT_DEFAULTS)
        ev.update(data)
        ev["id"] = eid
        ev.setdefault("name", "Événement")
        if not ev.get("folder"):
            ev["folder"] = self._unique_folder(ev["name"], exclude_id=eid)
        ev.setdefault("created_at", time.time())
        if ev.get("collage_layout") in ("strip3", "grid2x2"):          # anciennes versions
            ev["multi_arrangement"] = "grid" if ev["collage_layout"] == "grid2x2" else "vertical"
            ev["collage_layout"] = "multi"
            ev["shots_per_session"] = 4 if ev["multi_arrangement"] == "grid" else max(2, int(ev.get("shots_per_session", 3)))
        # Dossier déplacé ? on retrouve les fichiers de l'événement dans assets/events/<id>/
        for key in PATH_KEYS:
            value = ev.get(key)
            if value and not os.path.exists(value):
                candidate = os.path.join(ASSETS_DIR, eid, os.path.basename(value))
                if os.path.exists(candidate):
                    ev[key] = candidate
        self._events[eid] = ev
        if not os.path.isdir(os.path.join(ASSETS_DIR, eid, "stickers")):      # événement créé avant « stickers par événement »
            self._seed_stickers(eid, legacy=True)

    def save(self):
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(self._global, f, ensure_ascii=False, indent=2)

    def _save_event(self, eid: str):
        data = {k: v for k, v in self._events[eid].items() if k != "id"}
        with open(os.path.join(EVENTS_DIR, f"{eid}.json"), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    # ------------------------------------------------------------------
    # Lecture / écriture des réglages (oriente vers « communs » ou « événement »)
    # ------------------------------------------------------------------
    def _event(self) -> dict:
        return self._events[self._global["current_event_id"]]

    def get(self, key, default=None):
        if key in GLOBAL_DEFAULTS:
            return self._global.get(key, default)
        return self._event().get(key, EVENT_DEFAULTS.get(key, default))

    def set(self, key, value):
        (self._global if key in GLOBAL_DEFAULTS else self._event())[key] = value

    def update(self, **kwargs):
        for key, value in kwargs.items():
            self.set(key, value)
        self.save()
        self._save_event(self._global["current_event_id"])

    def event_settings(self, eid: str) -> dict:
        """Tous les réglages d'un événement (par défaut, l'actuel)."""
        return dict(self._events[eid])

    # ------------------------------------------------------------------
    # Événements
    # ------------------------------------------------------------------
    @property
    def event_id(self) -> str:
        return self._global["current_event_id"]

    @property
    def event_name(self) -> str:
        return self._event()["name"]

    @property
    def event_folder(self) -> str:
        return self._event()["folder"]

    def events(self) -> list[dict]:
        evs = sorted(self._events.values(), key=lambda e: e.get("created_at", 0))
        return [{"id": e["id"], "name": e["name"], "folder": e["folder"]} for e in evs]

    def event_by_folder(self, folder: str) -> str | None:
        for e in self._events.values():
            if e["folder"] == folder:
                return e["id"]
        return None

    def open_event(self, eid: str):
        if eid not in self._events:
            raise KeyError(eid)
        self._global["current_event_id"] = eid
        self.save()

    def _unique_folder(self, name: str, exclude_id: str | None = None) -> str:
        base = safe_folder(name)
        taken = {e["folder"].lower() for i, e in self._events.items() if i != exclude_id}
        candidate, n = base, 2
        while candidate.lower() in taken:
            candidate, n = f"{base} ({n})", n + 1
        return candidate

    def create_event(self, name: str, settings: dict | None = None, seed: bool = True) -> str:
        eid = uuid.uuid4().hex[:8]
        ev = copy.deepcopy(EVENT_DEFAULTS)
        if settings:
            ev.update({k: copy.deepcopy(v) for k, v in settings.items() if k not in META_KEYS})
        ev["id"] = eid
        ev["name"] = (name or "").strip() or "Événement"
        ev["folder"] = self._unique_folder(ev["name"])
        ev["created_at"] = time.time()
        self._events[eid] = ev
        self._save_event(eid)
        os.makedirs(os.path.join(PHOTOS_DIR, ev["folder"]), exist_ok=True)
        if seed:
            self._seed_stickers(eid)
        return eid

    def duplicate_event(self, eid: str, new_name: str) -> str:
        """Copie TOUS les réglages et fichiers (template, logo, fond) ; pas les photos."""
        src = self._events[eid]
        new_id = self.create_event(new_name, {k: v for k, v in src.items() if k not in META_KEYS}, seed=False)
        self._events[new_id]["cloud_folder"] = ""        # la copie aura son propre dossier dans le cloud
        src_dir, dst_dir = os.path.join(ASSETS_DIR, eid), os.path.join(ASSETS_DIR, new_id)
        if os.path.isdir(src_dir):
            shutil.copytree(src_dir, dst_dir, dirs_exist_ok=True)
            for key in PATH_KEYS:
                value = self._events[new_id].get(key)
                if value and os.path.abspath(value).startswith(os.path.abspath(src_dir)):
                    self._events[new_id][key] = os.path.join(dst_dir, os.path.relpath(value, src_dir))
        self._save_event(new_id)
        return new_id

    def rename_event(self, eid: str, new_name: str):
        """Renomme l'événement ET son dossier de photos."""
        ev = self._events[eid]
        new_name = (new_name or "").strip()
        if not new_name:
            return
        old_folder, new_folder = ev["folder"], self._unique_folder(new_name, exclude_id=eid)
        if new_folder != old_folder:
            from data import database
            for root in (PHOTOS_DIR, RAW_DIR):
                old, new = os.path.join(root, old_folder), os.path.join(root, new_folder)
                if os.path.isdir(old):
                    os.rename(old, new)
            database.rename_event_paths(eid, os.path.join(PHOTOS_DIR, old_folder), os.path.join(PHOTOS_DIR, new_folder))
            ev["folder"] = new_folder
        ev["name"] = new_name
        self._save_event(eid)

    def delete_event(self, eid: str):
        """Supprime les réglages de l'événement. Ses photos restent sur le disque (sécurité)."""
        if len(self._events) <= 1:
            raise ValueError("Il faut garder au moins un événement.")
        self._events.pop(eid)
        try:
            os.remove(os.path.join(EVENTS_DIR, f"{eid}.json"))
        except OSError:
            pass
        shutil.rmtree(os.path.join(ASSETS_DIR, eid), ignore_errors=True)
        if self._global["current_event_id"] == eid:
            self._global["current_event_id"] = self.events()[0]["id"]
        self.save()

    # ------------------------------------------------------------------
    # Dossiers de l'événement ouvert
    # ------------------------------------------------------------------
    def photos_dir(self, eid: str | None = None) -> str:
        path = os.path.join(PHOTOS_DIR, self._events[eid or self.event_id]["folder"])
        os.makedirs(path, exist_ok=True)
        return path

    def raw_dir(self, eid: str | None = None) -> str:
        path = os.path.join(RAW_DIR, self._events[eid or self.event_id]["folder"])
        os.makedirs(path, exist_ok=True)
        return path

    def update_event(self, eid: str, **kwargs):
        """Modifie les réglages d'un événement précis (pas forcément l'événement ouvert)."""
        self._events[eid].update(kwargs)
        self._save_event(eid)

    def stickers_dir(self, eid: str | None = None) -> str:
        """Stickers de l'événement (propres à lui : exportés, copiés et supprimés avec lui)."""
        eid = eid or self.event_id
        path = os.path.join(ASSETS_DIR, eid, "stickers")
        if not os.path.isdir(path):
            self._seed_stickers(eid)
        return path

    def _seed_stickers(self, eid: str, legacy: bool = False):
        """Nouvel événement : stickers par défaut. Événement d'une ancienne version : on lui donne les stickers
        qu'il utilisait (dossier commun d'avant, personnalisations comprises)."""
        src = LEGACY_STICKERS_DIR if (legacy and os.path.isdir(LEGACY_STICKERS_DIR)) else DEFAULT_STICKERS_DIR
        dst = os.path.join(ASSETS_DIR, eid, "stickers")
        os.makedirs(dst, exist_ok=True)
        if os.path.isdir(src):
            for name in os.listdir(src):
                if name.lower().endswith((".png", ".svg")) and not name.startswith("."):
                    shutil.copy2(os.path.join(src, name), os.path.join(dst, name))

    def _ensure_library(self):
        """La bibliothèque partagée contient toujours les stickers par défaut + ceux de l'ancien dossier commun."""
        for src in (DEFAULT_STICKERS_DIR, LEGACY_STICKERS_DIR):
            if os.path.isdir(src):
                for name in os.listdir(src):
                    target = os.path.join(LIBRARY_STICKERS, name)
                    if name.lower().endswith((".png", ".svg")) and not os.path.exists(target):
                        shutil.copy2(os.path.join(src, name), target)

    def assets_dir(self, eid: str | None = None) -> str:
        path = os.path.join(ASSETS_DIR, eid or self.event_id)
        os.makedirs(path, exist_ok=True)
        return path

    # ------------------------------------------------------------------
    def _adopt_legacy_photos(self, eid: str):
        """Anciennes versions : photos à plat dans gallery/ et originals/ -> dossier du 1er événement."""
        try:
            from data import database
            for root, getter in ((PHOTOS_DIR, self.photos_dir), (RAW_DIR, self.raw_dir)):
                for path in glob.glob(os.path.join(root, "*.jpg")):
                    shutil.move(path, os.path.join(getter(eid), os.path.basename(path)))
            database.adopt_legacy_photos(eid, self._events[eid]["name"], self.photos_dir(eid))
        except Exception as exc:                     # noqa: BLE001
            print(f"[migration] photos non déplacées : {exc}")


# Instance unique partagée par toute l'application
config = Config()
