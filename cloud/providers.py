"""
Fournisseurs de stockage cloud.

- Nextcloud : connexion directe (WebDAV pour envoyer, API de partage « OCS »
  pour obtenir un lien public). Nécessite l'adresse du serveur, un utilisateur et
  un MOT DE PASSE D'APPLICATION (Nextcloud > Paramètres > Sécurité).
- rclone : outil libre qui parle à Google Drive, Dropbox, OneDrive, Box, Mega,
  pCloud… (voir rclone.org). On configure une fois un « remote » avec
  `rclone config`, puis on indique son nom ici, par ex. « gdrive:Photobooth ».
  Les liens publics ne sont possibles que sur les services qui ont une API de
  partage (Drive, Dropbox, OneDrive, Box, pCloud, Mega…) ; pour Nextcloud, utiliser
  le fournisseur Nextcloud ci-dessus.

Tous les chemins `rel` sont relatifs au dossier racine du fournisseur,
par ex. « Mariage Léa/photo_123.jpg ».
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import urllib.parse

import requests


class CloudError(Exception):
    pass


def _quote_path(rel: str) -> str:
    return "/".join(urllib.parse.quote(part) for part in rel.strip("/").split("/") if part)


# ----------------------------------------------------------------------
# Nextcloud
# ----------------------------------------------------------------------
class NextcloudProvider:
    TIMEOUT = 60

    def __init__(self, url: str, user: str, password: str, root_folder: str = "Photobooth"):
        if not url or not user or not password:
            raise CloudError("Nextcloud : renseignez l'adresse du serveur, l'utilisateur et le mot de passe d'application.")
        url = url.strip().rstrip("/")
        if not url.lower().startswith(("http://", "https://")):
            url = "https://" + url
        self.base, self.user = url, user.strip()
        self.auth = (self.user, password)
        self.root = root_folder.strip().strip("/")

    # -- utilitaires ---------------------------------------------------
    def _dav_url(self, rel: str = "") -> str:
        full = "/".join(p for p in (self.root, rel.strip("/")) if p)
        return f"{self.base}/remote.php/dav/files/{urllib.parse.quote(self.user)}/{_quote_path(full)}".rstrip("/")

    def _request(self, method: str, url: str, **kwargs):
        try:
            return requests.request(method, url, auth=self.auth, timeout=self.TIMEOUT, **kwargs)
        except requests.exceptions.SSLError as exc:
            raise CloudError(f"Certificat du serveur refusé ({exc.__class__.__name__}). Vérifiez l'adresse (https://…).") from exc
        except requests.exceptions.ConnectionError as exc:
            raise CloudError(f"Impossible de joindre {self.base} : vérifiez l'adresse et la connexion Internet.") from exc
        except requests.exceptions.Timeout as exc:
            raise CloudError("Le serveur Nextcloud ne répond pas (délai dépassé).") from exc

    @staticmethod
    def _check_auth(resp):
        if resp.status_code == 401:
            raise CloudError("Nextcloud : identifiant ou mot de passe refusé. Utilisez un MOT DE PASSE D'APPLICATION "
                             "(Paramètres > Sécurité > Créer un nouveau mot de passe d'application).")
        if resp.status_code == 403:
            raise CloudError("Nextcloud : accès refusé (403).")

    # -- API -------------------------------------------------------------
    def ensure_folder(self, rel: str):
        """Crée le dossier (et ses parents) s'il n'existe pas."""
        parts = [p for p in (self.root + "/" + rel.strip("/")).split("/") if p]
        for i in range(1, len(parts) + 1):
            url = f"{self.base}/remote.php/dav/files/{urllib.parse.quote(self.user)}/{_quote_path('/'.join(parts[:i]))}"
            resp = self._request("MKCOL", url)
            self._check_auth(resp)
            if resp.status_code not in (201, 405):          # 405 = existe déjà
                raise CloudError(f"Nextcloud : impossible de créer le dossier « {'/'.join(parts[:i])} » (code {resp.status_code}).")

    def upload(self, local_path: str, rel: str):
        folder = rel.rsplit("/", 1)[0] if "/" in rel else ""
        self.ensure_folder(folder)
        with open(local_path, "rb") as f:
            resp = self._request("PUT", self._dav_url(rel), data=f)
        self._check_auth(resp)
        if resp.status_code not in (201, 204):
            raise CloudError(f"Nextcloud : l'envoi de « {os.path.basename(local_path)} » a échoué (code {resp.status_code}).")

    def share_link(self, rel: str) -> str:
        path = "/" + "/".join(p for p in (self.root, rel.strip("/")) if p)
        resp = self._request(
            "POST", f"{self.base}/ocs/v2.php/apps/files_sharing/api/v1/shares",
            headers={"OCS-APIRequest": "true", "Accept": "application/json"},
            data={"path": path, "shareType": 3, "permissions": 1, "format": "json"})
        self._check_auth(resp)
        try:
            meta = resp.json()["ocs"]["meta"]
            data = resp.json()["ocs"]["data"]
        except (ValueError, KeyError) as exc:
            raise CloudError(f"Nextcloud : réponse inattendue du serveur (code {resp.status_code}). "
                             "Vérifiez que l'adresse est celle de Nextcloud.") from exc
        if meta.get("statuscode") not in (100, 200) or not isinstance(data, dict) or not data.get("url"):
            raise CloudError(f"Nextcloud : création du lien refusée ({meta.get('message') or resp.status_code}). "
                             "Le partage par lien public est peut-être désactivé sur ce serveur.")
        return data["url"]

    def test(self) -> str:
        resp = self._request("PROPFIND", f"{self.base}/remote.php/dav/files/{urllib.parse.quote(self.user)}/",
                             headers={"Depth": "0"})
        self._check_auth(resp)
        if resp.status_code != 207:
            raise CloudError(f"Nextcloud : réponse inattendue (code {resp.status_code}). Vérifiez l'adresse du serveur.")
        self.ensure_folder("")
        return f"Connexion réussie. Les photos iront dans « {self.root or '/'} » de {self.user}."


# ----------------------------------------------------------------------
# rclone (Google Drive, Dropbox, OneDrive, Box, Mega, pCloud…)
# ----------------------------------------------------------------------
class RcloneProvider:
    TIMEOUT = 180

    def __init__(self, remote: str, rclone_path: str = ""):
        if not remote or ":" not in remote:
            raise CloudError("rclone : indiquez le remote sous la forme « nom:dossier », par ex. « gdrive:Photobooth ».")
        self.remote = remote.strip().rstrip("/")
        self.exe = rclone_path.strip() or shutil.which("rclone") or ""
        if not self.exe:
            raise CloudError("rclone est introuvable. Installez-le (rclone.org/install) ou indiquez son chemin dans l'administration.")

    def _target(self, rel: str = "") -> str:
        rel = rel.strip("/")
        sep = "" if self.remote.endswith(":") else "/"
        return f"{self.remote}{sep}{rel}" if rel else self.remote

    def _run(self, *args: str) -> str:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        try:
            res = subprocess.run([self.exe, *args], capture_output=True, text=True, timeout=self.TIMEOUT, creationflags=flags)
        except subprocess.TimeoutExpired as exc:
            raise CloudError("rclone n'a pas répondu à temps (connexion Internet ?).") from exc
        except OSError as exc:
            raise CloudError(f"Impossible de lancer rclone : {exc}") from exc
        if res.returncode != 0:
            detail = (res.stderr or res.stdout).strip().splitlines()
            raise CloudError("rclone : " + (detail[-1] if detail else f"erreur (code {res.returncode})"))
        return res.stdout.strip()

    def ensure_folder(self, rel: str):
        self._run("mkdir", self._target(rel))

    def upload(self, local_path: str, rel: str):
        self._run("copyto", local_path, self._target(rel))

    def share_link(self, rel: str) -> str:
        out = self._run("link", self._target(rel))
        url = next((line.strip() for line in out.splitlines() if line.strip().startswith("http")), "")
        if not url:
            raise CloudError("rclone n'a pas renvoyé de lien public (ce service ne le permet peut-être pas).")
        return url

    def test(self) -> str:
        self._run("mkdir", self._target(""))
        return f"Connexion réussie. Les photos iront dans « {self.remote} »."


def make_provider(settings: dict):
    """Fournisseur configuré dans les réglages d'un événement."""
    if settings.get("cloud_provider") == "rclone":
        return RcloneProvider(settings.get("rclone_remote", ""), settings.get("rclone_path", ""))
    return NextcloudProvider(settings.get("nc_url", ""), settings.get("nc_user", ""),
                             settings.get("nc_password", ""), settings.get("nc_folder", "Photobooth"))
