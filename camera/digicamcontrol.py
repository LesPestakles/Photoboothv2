"""
Backend caméra pour Windows, basé sur digiCamControl (logiciel libre, digicamcontrol.com),
qui prend en charge les Nikon dont le D5300 en tethering USB.

À installer : « digiCamControl Stable Version » (digicamcontrol.com/download).
(« digiCamControl Virtual Webcam » est un autre outil : il transforme un reflex en webcam
pour Zoom/Skype, il n'est pas nécessaire ici.)

Trois façons de piloter digiCamControl, choisies AUTOMATIQUEMENT à la connexion :

1. « web »  (la meilleure : rapide, appareil toujours connecté)
   digiCamControl est ouvert ET son serveur web est activé
   (menu en haut à droite > Settings > Webserver > « Use web server » et
   « Allow interaction via web server », puis redémarrer digiCamControl).
   Commande : http://127.0.0.1:5513/?slc=capture&param1=<fichier>
2. « remote » : digiCamControl est ouvert, serveur web non activé.
   Commande : CameraControlRemoteCmd.exe /c capture <fichier>
   (cet utilitaire parle à un digiCamControl DÉJÀ OUVERT : sans lui, il n'a personne à qui parler)
3. « standalone » : digiCamControl est fermé.
   Commande : CameraControlCmd.exe /filename <fichier> /capture
   Fonctionne, mais lentement (l'appareil est initialisé à chaque photo), et ne peut pas
   être utilisé pendant que digiCamControl est ouvert, même réduit.

Source des syntaxes : documentation officielle (digicamcontrol.com/doc/userguide :
« Command Line Utility », « Remote Utility », « Web Interface »).
"""
from __future__ import annotations

import glob
import io
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse

import requests

from .base import CameraBackend, CameraError

DEFAULT_HOST = "http://127.0.0.1:5513"
# Commandes du serveur web de digiCamControl (documentation officielle, « Web Interface »)
LIVE_START = "/?CMD=LiveViewWnd_Show"
LIVE_STOP = "/?CMD=LiveViewWnd_Hide"
LIVE_MINIMIZE = "/?CMD=All_Minimize"
LIVE_FRAME = "/liveview.jpg"                     # image courante (« seulement si le live view est démarré »)
LIVE_CAPTURE = "CMD=LiveView_Capture"            # « Capture in live view » : photo SANS quitter le Live View (pas de bruits de miroir en plus)
RAW_EXTENSIONS = (".nef", ".nrw", ".cr2", ".cr3", ".arw", ".dng", ".raf", ".orf", ".rw2")

NOT_INSTALLED = ("digiCamControl est introuvable. Administration > Général > « Télécharger et installer digiCamControl » "
                 "(ou digicamcontrol.com/download), ou indiquez son dossier d'installation.")
NO_ANSWER = ("digiCamControl ne répond pas. Vérifiez qu'il est ouvert (vous pouvez le réduire), que l'appareil est "
             "allumé et relié en USB, et qu'aucun autre logiciel (Nikon Transfer, ViewNX…) ne l'utilise. "
             "Détail : Administration > Général > Tester l'appareil photo.")
NO_FILE = ("digiCamControl n'a pas livré la photo. Vérifiez : appareil réglé en JPEG (pas RAW seul) ; transfert de "
           "digiCamControl sur « PC » (pas « appareil seulement ») ; mise au point possible (sinon décochez "
           "l'autofocus dans Administration > Général).")


def _no_window() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


class DigiCamControlBackend(CameraBackend):
    def __init__(self, host: str = DEFAULT_HOST, install_dir: str = "", autofocus: bool = True,
                 web_timeout: float = 25.0, cmd_timeout: float = 40.0, file_timeout: float = 20.0,
                 live_view: bool = False, minimize_live_view: bool = False,
                 live_start_timeout: float = 8.0, live_stop_delay: float = 0.6,
                 live_capture: bool = True, live_clean: bool = True, live_enhance: bool = True,
                 live_capture_timeout: float = 10.0, autostart: bool = False, launch_timeout: float = 30.0):
        self.host = (host or DEFAULT_HOST).strip().rstrip("/")
        self.install_dir = (install_dir or "").strip()
        self.autofocus = autofocus
        self.web_timeout, self.cmd_timeout, self.file_timeout = web_timeout, cmd_timeout, file_timeout
        self.mode: str | None = None                      # "web" | "remote" | "standalone"
        self.live_view = live_view                        # aperçu en direct demandé (mode web uniquement)
        self.minimize_live_view = minimize_live_view
        self.live_start_timeout, self.live_stop_delay = live_start_timeout, live_stop_delay
        self.live_error = ""                              # raison du dernier échec de l'aperçu
        self.live_capture = live_capture                  # photo prise sans quitter le Live View (repli automatique sinon)
        self.live_clean = live_clean                      # masquer le carré vert de mise au point et les incrustations
        self.live_enhance = live_enhance                  # agrandir et affiner l'image d'aperçu
        self.live_capture_timeout = live_capture_timeout
        self.autostart = autostart                        # lancer digiCamControl tout seul s'il est fermé
        self.launch_timeout = launch_timeout
        self.live_notes: list[str] = []                   # résultat de la mise au propre de l'affichage (diagnostic)
        self.live_props_raw = ""                          # liste brute des réglages Live View reçue de digiCamControl
        self.last_capture_method = ""                     # "live" (sans quitter l'aperçu) ou "normal"
        self._live_capture_broken = False
        self._live_lock = threading.RLock()
        self._live_running = threading.Event()
        self._live_frame: bytes | None = None
        self._live_time = 0.0
        self._live_thread: threading.Thread | None = None

    # ------------------------------------------------------------------
    # Détection
    # ------------------------------------------------------------------
    def _install_dirs(self) -> list[str]:
        dirs = []
        if self.install_dir:
            dirs.append(os.path.dirname(self.install_dir) if self.install_dir.lower().endswith(".exe") else self.install_dir)
        for var in ("ProgramFiles(x86)", "ProgramFiles", "ProgramW6432"):
            base = os.environ.get(var)
            if base:
                dirs.append(os.path.join(base, "digiCamControl"))
        dirs += [r"C:\Program Files (x86)\digiCamControl", r"C:\Program Files\digiCamControl"]
        return dirs

    def _find_exe(self, name: str) -> str | None:
        for d in self._install_dirs():
            path = os.path.join(d, name)
            if os.path.exists(path):
                return path
        return None

    @staticmethod
    def _is_running() -> bool | None:
        """digiCamControl (CameraControl.exe) est-il ouvert ? None si on ne peut pas le savoir."""
        if sys.platform != "win32":
            return None
        try:
            out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq CameraControl.exe", "/FO", "CSV", "/NH"],
                                 capture_output=True, text=True, timeout=8, creationflags=_no_window()).stdout
        except (OSError, subprocess.SubprocessError):
            return None
        return "cameracontrol.exe" in out.lower()

    def _probe_web(self) -> str | None:
        """None si le serveur web de digiCamControl répond, sinon la raison."""
        try:
            resp = requests.get(f"{self.host}/session.json", timeout=3)
        except requests.exceptions.ConnectionError:
            return "ne répond pas"
        except requests.exceptions.RequestException as exc:
            return f"erreur ({exc.__class__.__name__})"
        return None if resp.status_code == 200 else f"code {resp.status_code}"

    def detect(self) -> dict:
        return {"web_reason": self._probe_web(), "running": self._is_running(),
                "remote_exe": self._find_exe("CameraControlRemoteCmd.exe"), "cmd_exe": self._find_exe("CameraControlCmd.exe")}

    def _launch_app(self) -> bool:
        """Lance digiCamControl (activation du serveur web au préalable, si possible) et attend qu'il soit prêt."""
        exe = self._find_exe("CameraControl.exe")
        if not exe:
            return False
        try:
            from .digicam_setup import enable_web_server
            enable_web_server()                           # digiCamControl est fermé : on peut modifier ses réglages
        except Exception:                                 # noqa: BLE001
            pass
        flags = (getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)) if sys.platform == "win32" else 0
        try:
            subprocess.Popen([exe], cwd=os.path.dirname(exe), creationflags=flags, close_fds=True)
        except OSError:
            return False
        deadline = time.time() + self.launch_timeout
        while time.time() < deadline:
            if self._probe_web() is None:
                return True
            time.sleep(0.5)
        return bool(self._is_running())                   # ouvert, mais sans serveur web : mode « télécommande »

    def connect(self) -> None:
        self._live_capture_broken = False
        info = self.detect()
        if self.autostart and info["web_reason"] is not None and not info["running"] and self._find_exe("CameraControl.exe"):
            self._launch_app()
            info = self.detect()
        if info["web_reason"] is None:
            self.mode = "web"
        elif info["running"] and info["remote_exe"]:
            self.mode = "remote"                           # ouvert, mais serveur web non activé
        elif info["running"]:
            raise CameraError("digiCamControl est ouvert mais son utilitaire de télécommande est introuvable. "
                              "Activez son serveur web (Settings > Webserver) ou réinstallez-le.")
        elif info["cmd_exe"]:
            self.mode = "standalone"                       # fermé : lent mais ça marche
        elif info["remote_exe"]:
            raise CameraError("digiCamControl n'est pas ouvert. Lancez-le (et laissez-le ouvert, vous pouvez le réduire).")
        else:
            raise CameraError(NOT_INSTALLED)

    def is_connected(self) -> bool:
        return self.mode is not None

    def status_report(self) -> list[str]:
        """Diagnostic lisible, pour le bouton « Tester l'appareil photo »."""
        info = self.detect()
        lines = [f"digiCamControl installé : " + (os.path.dirname(info["cmd_exe"] or info["remote_exe"])
                                                    if (info["cmd_exe"] or info["remote_exe"]) else "NON TROUVÉ"),
                 "digiCamControl ouvert : " + {True: "oui", False: "NON", None: "inconnu"}[info["running"]],
                 f"Serveur web ({self.host}) : " + ("répond" if info["web_reason"] is None else f"{info['web_reason']}")]
        label = {"web": "serveur web (rapide)", "remote": "télécommande (serveur web non activé)",
                 "standalone": "autonome (digiCamControl fermé : LENT)", None: "aucun"}
        if info["web_reason"] is None:
            chosen = "web"
        elif info["running"] and info["remote_exe"]:
            chosen = "remote"
        elif not info["running"] and info["cmd_exe"]:
            chosen = "standalone"
        else:
            chosen = None
        lines.append("Mode qui sera utilisé : " + label[chosen])
        if chosen in ("remote", "standalone"):
            lines.append("Conseil : activez le serveur web (Settings > Webserver) et gardez digiCamControl ouvert pour des "
                         "photos plus rapides et plus fiables.")
        return lines

    # ------------------------------------------------------------------
    # Capture
    # ------------------------------------------------------------------
    def capture(self, dest_path: str) -> str:
        if self.mode is None:
            self.connect()
        os.makedirs(os.path.dirname(dest_path), exist_ok=True)
        if os.path.exists(dest_path):                        # un fichier périmé ne doit jamais passer pour la photo
            try:
                os.remove(dest_path)
            except OSError:
                pass
        verb = "capture" if self.autofocus else "capturenoaf"
        if self.live_view_running:
            if self.live_capture and self.mode == "web" and not self._live_capture_broken:
                if self._capture_in_live_view(dest_path):    # photo SANS quitter l'aperçu : le miroir ne bouge pas
                    self.last_capture_method = "live"
                    return dest_path
                self._live_capture_broken = True             # cet appareil ne sait pas : on ne perd plus de temps à chaque photo
            self.stop_live_view()                            # repli : on coupe le Live View AVANT de déclencher
            time.sleep(self.live_stop_delay)
        self.last_capture_method = "normal"
        if self.mode == "web":
            output = self._capture_web(dest_path, verb)
        else:
            output = self._capture_cli(dest_path, verb)
        return self._await_file(dest_path, output)

    def _web_cmd(self, query: str, timeout: float | None = None) -> str:
        resp = requests.get(f"{self.host}/?{query}", timeout=timeout or self.web_timeout)
        return resp.text.strip()

    def _capture_in_live_view(self, dest_path: str) -> bool:
        """Prend la photo avec le Live View allumé (commande LiveView_Capture de digiCamControl). Le fichier est
        écrit dans le dossier de session : on le règle d'abord sur la destination voulue. False si rien n'arrive."""
        folder, name = os.path.split(dest_path)
        stem = os.path.splitext(name)[0]
        try:
            self._web_cmd("slc=set&param1=session.folder&param2=" + urllib.parse.quote(folder, safe=""))
            self._web_cmd("slc=set&param1=session.filenametemplate&param2=" + urllib.parse.quote(stem, safe=""))
            self._web_cmd(LIVE_CAPTURE)
        except requests.exceptions.RequestException:
            return False
        if self._wait_for_complete_file(dest_path, self.live_capture_timeout):
            return True
        self.live_error = ("La photo en Live View n'a pas fonctionné avec cet appareil : l'aperçu est coupé avant chaque "
                           "photo (bruits de miroir supplémentaires).")
        return False

    def _capture_web(self, dest_path: str, verb: str) -> str:
        url = f"{self.host}/?slc={verb}&param1={urllib.parse.quote(dest_path, safe='')}&param2="
        try:
            resp = requests.get(url, timeout=self.web_timeout)
        except requests.exceptions.ConnectionError:
            self.mode = None                                # re-détection à la prochaine photo
            raise CameraError("digiCamControl a été fermé ou son serveur web est arrêté. Relancez-le.")
        except requests.exceptions.Timeout:
            raise CameraError(NO_ANSWER)
        if resp.status_code != 200:
            raise CameraError(f"digiCamControl a refusé la commande (code {resp.status_code}).")
        return resp.text.strip()

    def _capture_cli(self, dest_path: str, verb: str) -> str:
        if self.mode == "remote":
            exe = self._find_exe("CameraControlRemoteCmd.exe")
            cmd = [exe, "/c", verb, dest_path]               # syntaxe de l'utilitaire de télécommande
        else:
            exe = self._find_exe("CameraControlCmd.exe")
            cmd = [exe, "/filename", dest_path, f"/{verb}"]  # syntaxe de l'utilitaire autonome
        if not exe:
            self.mode = None
            raise CameraError(NOT_INSTALLED)
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=self.cmd_timeout, creationflags=_no_window())
        except subprocess.TimeoutExpired:
            raise CameraError(NO_ANSWER)
        except OSError as exc:
            raise CameraError(f"Impossible de lancer digiCamControl : {exc}")
        if res.returncode != 0:
            raise CameraError(f"Échec de la capture digiCamControl : {(res.stderr or res.stdout).strip()[:200]}")
        return (res.stdout or "").strip()

    def _await_file(self, dest_path: str, server_text: str) -> str:
        """digiCamControl écrit le fichier de façon asynchrone : on attend qu'il existe ET que sa taille ait
        cessé de changer (sinon on pourrait lire un JPEG à moitié écrit)."""
        said_ok = (not server_text) or server_text.upper().startswith("OK")
        if self._wait_for_complete_file(dest_path, self.file_timeout if said_ok else 6.0):
            return dest_path
        stem = os.path.splitext(dest_path)[0]
        if any(p.lower().endswith(RAW_EXTENSIONS) for p in glob.glob(stem + ".*")):
            raise CameraError("L'appareil enregistre en RAW : réglez la qualité d'image sur JPEG (Fine) dans le menu de l'appareil.")
        if not said_ok:
            raise CameraError(f"digiCamControl signale : « {server_text[:140]} »")
        raise CameraError(NO_FILE)

    @staticmethod
    def _wait_for_complete_file(path: str, timeout: float) -> bool:
        deadline = time.time() + timeout
        last_size = -1
        while time.time() < deadline:
            if os.path.exists(path):
                size = os.path.getsize(path)
                if size > 0 and size == last_size:
                    return True
                last_size = size
            time.sleep(0.1)
        return False

    # ------------------------------------------------------------------
    # Aperçu en direct (Live View) : mode « web » uniquement
    # ------------------------------------------------------------------
    @property
    def live_view_running(self) -> bool:
        return self._live_running.is_set()

    def _fetch_frame(self, session) -> bytes | None:
        """Une image JPEG valide, ou None (live view pas encore prêt : digiCamControl renvoie alors autre chose)."""
        try:
            resp = session.get(self.host + LIVE_FRAME, timeout=2.0)
        except requests.exceptions.RequestException:
            return None
        if resp.status_code == 200 and resp.content[:2] == b"\xff\xd8" and len(resp.content) > 1000:
            return resp.content
        return None

    def _best_effort(self, path: str, timeout: float = 3.0):
        try:
            requests.get(self.host + path, timeout=timeout)
        except requests.exceptions.RequestException:
            pass

    def start_live_view(self) -> bool:
        """Démarre le Live View de digiCamControl et attend la première image. Ne lève jamais d'exception :
        un aperçu qui ne démarre pas ne doit JAMAIS empêcher de prendre la photo."""
        with self._live_lock:
            self.live_error = ""
            if not self.live_view:
                return False
            try:
                if self.mode is None:
                    self.connect()
            except CameraError as exc:
                self.live_error = str(exc)
                return False
            if self.mode != "web":
                self.live_error = ("L'aperçu en direct exige le serveur web de digiCamControl "
                                   "(menu > Settings > Webserver, puis redémarrer digiCamControl).")
                return False
            if self.live_view_running:
                return True

            session = requests.Session()                 # connexion réutilisée : bien plus rapide pour ~15 images/s
            try:
                session.get(self.host + LIVE_START, timeout=5)
            except requests.exceptions.RequestException:
                self.live_error = "digiCamControl ne répond pas à la demande de Live View."
                return False
            frame, deadline = None, time.time() + self.live_start_timeout
            while frame is None and time.time() < deadline:
                frame = self._fetch_frame(session)
                if frame is None:
                    time.sleep(0.2)
            if frame is None:
                self.live_error = ("Aucune image de Live View reçue : appareil non compatible, objectif bouché, "
                                   "ou Live View bloqué dans digiCamControl.")
                self._best_effort(LIVE_STOP)
                return False

            self._live_frame, self._live_time = self._enhance(frame), time.monotonic()
            self._live_running.set()
            self._live_thread = threading.Thread(target=self._live_loop, args=(session,), daemon=True, name="dcc-liveview")
            self._live_thread.start()
            if self.minimize_live_view:
                self._best_effort(LIVE_MINIMIZE)
            self.live_notes = []
            if self.live_clean:
                self._apply_live_display()
            return True

    # -- confort visuel de l'aperçu ----------------------------------------
    def _enhance(self, jpeg: bytes) -> bytes:
        """Le Live View d'un reflex est petit (souvent ~640 px) : on l'agrandit proprement (Lanczos) puis on l'affine
        légèrement, hors du thread de l'interface. L'agrandissement flou de l'écran devient bien plus net."""
        if not self.live_enhance:
            return jpeg
        try:
            from PIL import Image, ImageFilter
            with Image.open(io.BytesIO(jpeg)) as im:
                if im.width >= 900:                          # déjà assez grande : rien à faire
                    return jpeg
                # On affine AVANT d'agrandir (4 fois moins de pixels : ~3× plus rapide, rendu identique)
                im = im.convert("RGB").filter(ImageFilter.UnsharpMask(radius=1.0, percent=80, threshold=2))
                im = im.resize((im.width * 2, im.height * 2), Image.LANCZOS)
                out = io.BytesIO()
                im.save(out, "JPEG", quality=90, subsampling=0)
                return out.getvalue()
        except Exception:                                   # noqa: BLE001 (jamais bloquer l'aperçu pour ça)
            return jpeg

    @staticmethod
    def _parse_props(raw: str) -> dict:
        """Lit la liste des réglages renvoyée par « list liveview » (formats « Nom=Valeur », « Nom: Valeur »…)."""
        props = {}
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            m = re.match(r"^([A-Za-z0-9_.]+)\s*(?:[:=]\s*|\s+)(.*)$", line)
            name, value = (m.group(1), m.group(2)) if m else (line, "")
            if name.lower().startswith("liveview."):
                name = name.split(".", 1)[1]
            props[name] = value
        return props

    def _apply_live_display(self):
        """Désactive le carré vert de mise au point et les incrustations (« No processing ») du Live View, avec
        les commandes « set liveview.<réglage> » de digiCamControl. Les noms exacts viennent de « list liveview » :
        on cherche les bons réglages et on vérifie le résultat. Le diagnostic reste dans live_notes."""
        try:
            raw = self._web_cmd("slc=list&param1=liveview&param2=", timeout=5)
        except requests.exceptions.RequestException:
            self.live_notes = ["Affichage : digiCamControl n'a pas répondu à la demande des réglages."]
            return
        self.live_props_raw = raw[:1000]
        props = self._parse_props(raw)
        rules = (("incrustations masquées (No processing)", lambda n: "noproc" in n or ("process" in n and n.startswith("no")), True),
                 ("carré vert de mise au point masqué", lambda n: "focus" in n and ("rect" in n or "square" in n), False))
        notes = []
        for label, matches, target in rules:
            names = [n for n in props if matches(n.lower())]
            applied = ""
            for name in names[:2]:
                for value in (str(target).lower(), str(target), "1" if target else "0"):
                    try:
                        self._web_cmd(f"slc=set&param1=liveview.{urllib.parse.quote(name)}&param2={value}", timeout=5)
                        got = self._web_cmd(f"slc=get&param1=liveview.{urllib.parse.quote(name)}&param2=", timeout=5).lower()
                    except requests.exceptions.RequestException:
                        continue
                    if got and (got in ("true", "1", "on", "yes")) == target:
                        applied = name
                        break
                if applied:
                    break
            if applied:
                notes.append(f"✓ {label} ({applied})")
            else:
                notes.append(f"✗ {label} : " + ("réglage introuvable" if not names else "non appliqué"))
        self.live_notes = notes

    def _live_loop(self, session):
        failures = 0
        while self._live_running.is_set():
            frame = self._fetch_frame(session)
            if frame is not None:
                failures = 0
                self._live_frame, self._live_time = self._enhance(frame), time.monotonic()
                time.sleep(0.02)
            else:
                failures += 1
                if failures > 40:                         # ~4 s sans image : le flux est perdu
                    self.live_error = "Le flux de Live View s'est arrêté."
                    self._live_running.clear()
                    break
                time.sleep(0.1)

    def stop_live_view(self) -> None:
        with self._live_lock:
            if not self._live_running.is_set():
                return
            self._live_running.clear()
            if self._live_thread:
                self._live_thread.join(timeout=2.0)
            self._live_frame = None
            self._best_effort(LIVE_STOP)

    def get_live_preview_frame(self):
        """Dernière image reçue (JPEG), sans jamais bloquer. None si le flux est arrêté ou figé."""
        if not self._live_running.is_set() or time.monotonic() - self._live_time > 2.5:
            return None
        return self._live_frame

    def disconnect(self) -> None:
        self.stop_live_view()
        self.mode = None
