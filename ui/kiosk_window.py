"""
Fenêtre principale du photobooth (mode kiosque plein écran).

Parcours invité :
  Accueil -> Prise de vue (compte à rebours) -> Effets (+ « Suivant ») ->
  Partage (imprimer / e-mail / QR code) -> [saisie e-mail] -> Merci -> Accueil
  Le QR code s'ouvre sur sa propre page ; la croix ramène à la page de partage.

Toutes les couleurs, textes et le fond viennent de l'événement ouvert : les pages
n'ont aucune couleur écrite en dur, elles héritent du thème (voir ui/theme.py).
Tout ce qui peut prendre du temps (capture, traitement d'image, impression, mail)
s'exécute en arrière-plan (run_async) : l'écran ne se fige jamais.
"""
from __future__ import annotations

import os
import re
import sys
import time

from PySide6.QtCore import QEvent, QPropertyAnimation, Qt, QTimer
from PySide6.QtGui import QImage, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication, QBoxLayout, QButtonGroup, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QProgressBar, QVBoxLayout, QWidget,
)

from camera import create_camera_backend
from config import config
from data import database
from imaging import compositor
from imaging.qrcode_gen import make_qrcode_image
from mailer.emailer import send_photo_by_email
from printing.printer import print_photo
from ui import theme
from ui.admin_window import AdminWindow
from ui.keyboard import OnScreenKeyboard
from ui.stickers import StickerCanvas, StickerTray, list_stickers
from ui.theme import px
from ui.widgets import (
    BackgroundWidget, BusyOverlay, CaptureView, FadeStack, ImageView, PinPad, Toast, make_button, pil_to_qimage,
)
from ui.workers import run_async

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")
FILTER_LABELS = {"none": "Couleur", "bw": "Noir & blanc", "sepia": "Sépia"}


class KioskWindow(QMainWindow):
    def __init__(self, gallery_server=None, uploader=None):
        super().__init__()
        self.setObjectName("kiosk")
        self.setWindowTitle("Photobooth")
        self.gallery_server = gallery_server
        self.uploader = uploader                      # envoi cloud en arrière-plan (peut être None)

        self._adaptive: list[QBoxLayout] = []
        self.camera = None
        self._camera_ready = False
        self._camera_connecting = False
        self._camera_key = None
        self._session_active = False
        self._last_activity = time.monotonic()
        self._reset_session_state()

        self.background = BackgroundWidget()
        self.setCentralWidget(self.background)
        lay = QVBoxLayout(self.background)
        lay.setContentsMargins(0, 0, 0, 0)
        self.stack = FadeStack()
        lay.addWidget(self.stack)

        self.busy = BusyOverlay(self)
        self.toast = Toast(self)
        self.pinpad = PinPad(self)
        self.pinpad.submitted.connect(self._check_pin)

        # Minuteries réutilisées pendant les sessions
        self._preview_timer = QTimer(self)
        self._preview_timer.timeout.connect(self._update_live_preview)
        self._countdown_timer = QTimer(self)
        self._countdown_timer.timeout.connect(self._tick_countdown)
        self._live_stop_timer = QTimer(self)                  # coupe l'aperçu après N min sans invité (mode « gardé allumé »)
        self._live_stop_timer.setSingleShot(True)
        self._live_stop_timer.timeout.connect(self._stop_live_view)
        self._thanks_timer = QTimer(self)
        self._thanks_timer.setSingleShot(True)
        self._thanks_timer.timeout.connect(self._return_to_welcome)
        self._idle_timer = QTimer(self)
        self._idle_timer.timeout.connect(self._check_idle)
        self._idle_timer.start(1000)
        QApplication.instance().installEventFilter(self)       # détecte toute touche sur l'écran

        QShortcut(QKeySequence("Esc"), self, activated=self._toggle_fullscreen)
        QShortcut(QKeySequence("F11"), self, activated=self._toggle_fullscreen)

        self._apply_event()
        self._init_camera()
        if config.get("start_fullscreen", True):
            self.showFullScreen()
        else:
            self.show()

    # ------------------------------------------------------------------
    # État de session
    # ------------------------------------------------------------------
    def _reset_session_state(self):
        self.session_photo_paths: list[str] = []
        self.current_filter = "none"
        self.final_image_path: str | None = None
        self.plain_image_path: str | None = None
        self.current_photo_db_id: int | None = None
        self._preview_image: QImage | None = None
        self._session_stickers: list = []
        self._render_id = 0
        self._shot_index = 0
        self._shots_total = 1
        self._session_boxes: list = []

    # Lecture de la configuration (toujours depuis le thread de l'interface,
    # puis passée aux tâches d'arrière-plan)
    def _is_multi_layout(self) -> bool:
        return config.get("collage_layout") == "multi"

    def _shots(self) -> int:
        """Nombre de photos d'une session : 1, ou une par zone en format multiphotos (bandelette, grille…)."""
        if not self._is_multi_layout():
            return 1
        zones = config.get("template_photo_boxes")
        return max(2, len(zones)) if zones else max(2, int(config.get("shots_per_session", 3)))

    def _box(self):
        """LISTE des zones photo du template (une seule en format une photo)."""
        first = tuple(config.get("template_photo_box"))
        if not self._is_multi_layout():
            return [first]
        n, zones = self._shots(), config.get("template_photo_boxes")
        if len(zones) >= n:
            return [tuple(z) for z in zones[:n]]
        return [tuple(z) for z in compositor.auto_boxes(self._template(), first, n, config.get("multi_arrangement"))]

    def _template(self) -> str:
        return config.get("template_path") or ""

    def _layout_name(self) -> str:
        if self._is_multi_layout():                  # sans template : les photos sont assemblées bout à bout
            return "grid2x2" if config.get("multi_arrangement") == "grid" else "strip3"
        return "single"

    # ------------------------------------------------------------------
    # Appliquer l'événement ouvert (thème + pages) ; rejoué après l'admin
    # ------------------------------------------------------------------
    def _apply_event(self):
        colors = theme.colors_from(config.event_settings(config.event_id))
        theme.set_colors(colors)
        self.setStyleSheet(theme.kiosk_stylesheet(colors))
        self.background.set_theme(colors)
        self._build_pages()
        QTimer.singleShot(400, self._prime_template_cache)

    def _apply_config_changes(self):
        self._thanks_timer.stop()
        self._session_active = False
        self._apply_event()
        if self._current_camera_key() != self._camera_key:
            self._init_camera()

    @staticmethod
    def _current_camera_key():
        return (config.get("camera_backend"), config.get("camera_device_index", 0), config.get("digicamcontrol_host"),
                config.get("digicamcontrol_dir"), config.get("digicamcontrol_autofocus"),
                config.get("live_view_enabled"), config.get("live_view_minimize"),
                config.get("live_view_keep_on_capture"), config.get("live_view_clean"), config.get("live_view_enhance"))

    def _prime_template_cache(self):
        """Prépare le template (surtout le SVG) pour que la 1re photo soit instantanée."""
        tpl, box = self._template(), self._box()
        if not compositor.has_template(tpl):
            return
        try:
            for scale in (compositor.preview_scale_for(box, tpl), 1.0):
                compositor.load_template_as_png(tpl, compositor.canvas_size(tpl, box, scale))
        except Exception as exc:                          # noqa: BLE001
            self.toast.show_message(f"Template illisible : {exc}", error=True, ms=8000)

    # ------------------------------------------------------------------
    # Caméra
    # ------------------------------------------------------------------
    def _init_camera(self):
        name, index = config.get("camera_backend"), config.get("camera_device_index", 0)
        self._camera_key = self._current_camera_key()
        self._camera_ready = False
        old = self.camera
        try:
            cam = create_camera_backend(name, index)
        except Exception as exc:                          # noqa: BLE001
            self.toast.show_message(f"Caméra : {exc}", error=True, ms=10000)
            return
        self.camera = cam
        self._camera_connecting = True

        def job():
            if old is not None:
                try:
                    old.disconnect()
                except Exception:                         # noqa: BLE001
                    pass
            cam.connect()                                 # peut être lent : hors thread UI
            return True

        run_async(job, self._on_camera_ready, self._on_camera_error)

    def _on_camera_ready(self, _):
        self._camera_connecting = False
        self._camera_ready = True
        if config.get("camera_backend") == "digicamcontrol" and config.get("digicamcontrol_autostart"):
            self._bring_to_front()          # digiCamControl a pu s'ouvrir par-dessus : on repasse devant

    def _on_camera_error(self, message: str):
        self._camera_connecting = False
        self._camera_ready = False
        self.toast.show_message(f"Caméra indisponible : {message}", error=True, ms=10000)

    # ------------------------------------------------------------------
    # Construction des pages
    # ------------------------------------------------------------------
    @staticmethod
    def _label(text: str, role: str, align=Qt.AlignCenter) -> QLabel:
        label = QLabel(text)
        label.setProperty("role", role)
        label.setAlignment(align)
        label.setWordWrap(True)
        return label

    def _build_pages(self):
        while self.stack.count():
            page = self.stack.widget(0)
            self.stack.removeWidget(page)
            page.deleteLater()
        self._adaptive = []

        self.page_welcome = self._build_welcome_page()
        self.page_capture = self._build_capture_page()
        self.page_effects = self._build_effects_page()
        self.page_stickers = self._build_stickers_page()
        self.page_share = self._build_share_page()
        self.page_email = self._build_email_page()
        self.page_qr = self._build_qr_page()
        self.page_thanks = self._build_thanks_page()
        for page in (self.page_welcome, self.page_capture, self.page_effects, self.page_stickers, self.page_share,
                     self.page_email, self.page_qr, self.page_thanks):
            self.stack.addWidget(page)
        self.stack.setCurrentWidget(self.page_welcome)
        self._apply_orientation()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.busy.setGeometry(self.rect())
        self.pinpad.setGeometry(self.rect())
        self._apply_orientation()

    def _apply_orientation(self):
        """Écran large : photo à gauche / options à droite. Écran vertical : l'une sous l'autre."""
        direction = QBoxLayout.LeftToRight if self.width() >= self.height() else QBoxLayout.TopToBottom
        for lay in self._adaptive:
            lay.setDirection(direction)
        if hasattr(self, "sticker_tray"):
            self.sticker_tray.set_landscape(self.width() >= self.height())

    # ---- Accueil -----------------------------------------------------
    def _build_welcome_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(px(80), px(40), px(50), px(50))

        top = QHBoxLayout()
        top.addStretch(1)
        self.lock_btn = make_button("🔒", "lock", self._open_pinpad)
        self.lock_btn.setFixedSize(px(84), px(84))
        discreet = QGraphicsOpacityEffect(self.lock_btn)     # discret : les invités ne le remarquent pas
        discreet.setOpacity(0.5)
        self.lock_btn.setGraphicsEffect(discreet)
        top.addWidget(self.lock_btn)
        lay.addLayout(top)
        lay.addStretch(2)

        logo_path = config.get("logo_path")
        if logo_path and os.path.exists(logo_path):
            logo = QLabel()
            logo.setPixmap(QPixmap(logo_path).scaledToHeight(px(220), Qt.SmoothTransformation))
            logo.setAlignment(Qt.AlignCenter)
            lay.addWidget(logo)
            lay.addSpacing(px(30))

        title, subtitle = config.get("welcome_title"), config.get("welcome_subtitle")
        if title.strip():
            lay.addWidget(self._label(title, "title"))
        if subtitle.strip():
            lay.addSpacing(px(14))
            lay.addWidget(self._label(subtitle, "subtitle"))
        lay.addSpacing(px(90))

        self.start_btn = make_button(config.get("welcome_button") or "Commencer", "hero", self.start_session)
        self.start_btn.setMinimumHeight(px(160))
        lay.addWidget(self.start_btn, alignment=Qt.AlignHCenter)

        footer = config.get("welcome_footer")
        if footer.strip():
            lay.addSpacing(px(50))
            lay.addWidget(self._label(footer, "hint"))
        lay.addStretch(3)
        return page

    # ---- Prise de vue ------------------------------------------------
    def _build_capture_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(px(40), px(40), px(40), px(40))
        self.capture_view = CaptureView()
        self.capture_view.set_rotation(config.get("live_view_rotation", 0))
        lay.addWidget(self.capture_view)
        return page

    # ---- Choix des effets --------------------------------------------
    def _build_effects_page(self) -> QWidget:
        page = QWidget()
        root = QBoxLayout(QBoxLayout.LeftToRight, page)
        root.setContentsMargins(px(60), px(50), px(60), px(50))
        root.setSpacing(px(60))
        self._adaptive.append(root)

        self.effects_view = ImageView(frame=True)
        root.addWidget(self.effects_view, 5)

        side = QVBoxLayout()
        side.setSpacing(px(26))
        side.addStretch(1)
        side.addWidget(self._label(config.get("txt_effects_title"), "h1", Qt.AlignLeft | Qt.AlignVCenter))

        self.filter_group = QButtonGroup(page)
        self.filter_buttons = {}
        chips = QHBoxLayout()
        chips.setSpacing(px(16))
        for filt in config.get("filters_enabled", ["none"]):
            chip = make_button(FILTER_LABELS.get(filt, filt), "chip", lambda f=filt: self._choose_filter(f), checkable=True)
            self.filter_group.addButton(chip)
            self.filter_buttons[filt] = chip
            chips.addWidget(chip)
        chips.addStretch(1)
        side.addLayout(chips)
        side.addSpacing(px(30))
        side.addWidget(make_button(f"{config.get('txt_next')}   →", "primary", self._after_effects), alignment=Qt.AlignLeft)
        side.addStretch(1)
        root.addLayout(side, 4)
        return page

    # ---- Stickers ----------------------------------------------------
    def _build_stickers_page(self) -> QWidget:
        page = QWidget()
        root = QBoxLayout(QBoxLayout.LeftToRight, page)
        root.setContentsMargins(px(60), px(50), px(60), px(50))
        root.setSpacing(px(50))
        self._adaptive.append(root)

        self.sticker_canvas = StickerCanvas()
        root.addWidget(self.sticker_canvas, 5)

        side = QVBoxLayout()
        side.setSpacing(px(20))
        side.addStretch(1)
        side.addWidget(self._label(config.get("txt_stickers_title"), "h1", Qt.AlignLeft | Qt.AlignVCenter))
        if config.get("txt_stickers_hint").strip():
            side.addWidget(self._label(config.get("txt_stickers_hint"), "hint", Qt.AlignLeft | Qt.AlignVCenter))
        self.sticker_tray = StickerTray(list_stickers())
        self.sticker_tray.picked.connect(self.sticker_canvas.add_sticker)
        side.addWidget(self.sticker_tray)
        row = QHBoxLayout()
        row.setSpacing(px(24))
        row.addWidget(make_button("🗑   Tout effacer", "ghost", self.sticker_canvas.clear_stickers))
        row.addStretch(1)
        row.addWidget(make_button(f"{config.get('txt_next')}   →", "primary", self._after_stickers))
        side.addLayout(row)
        side.addStretch(1)
        root.addLayout(side, 5)
        return page

    # ---- Partage -----------------------------------------------------
    def _build_share_page(self) -> QWidget:
        page = QWidget()
        root = QBoxLayout(QBoxLayout.LeftToRight, page)
        root.setContentsMargins(px(60), px(50), px(60), px(50))
        root.setSpacing(px(60))
        self._adaptive.append(root)

        self.share_view = ImageView(frame=True)
        root.addWidget(self.share_view, 5)

        side = QVBoxLayout()
        side.setSpacing(px(22))
        side.addStretch(1)
        side.addWidget(self._label(config.get("txt_share_title"), "h1", Qt.AlignLeft | Qt.AlignVCenter))
        side.addSpacing(px(16))

        printing, mailing = config.get("printing_enabled"), config.get("email_enabled")
        if printing:
            side.addWidget(make_button("🖨️   Imprimer", "action", lambda: self._action("print")))
        if mailing:
            side.addWidget(make_button("✉️   Recevoir par e-mail", "action", lambda: self._action("email")))
        if printing and mailing:
            side.addWidget(make_button("🖨️ + ✉️   Les deux", "action", lambda: self._action("both")))
        if self._qr_available():
            side.addWidget(make_button("📱   QR code", "action", lambda: self._action("qr")))

        side.addSpacing(px(8))
        row = QHBoxLayout()
        row.setSpacing(px(20))
        row.addWidget(make_button("↺   Recommencer", "ghost", self.start_session))
        row.addWidget(make_button("✔   Terminer", "ghost", self._return_to_welcome))
        row.addStretch(1)
        side.addLayout(row)
        side.addStretch(1)
        root.addLayout(side, 4)
        return page

    # ---- Saisie e-mail -----------------------------------------------
    def _build_email_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(px(70), px(40), px(70), px(40))
        lay.setSpacing(px(22))
        lay.addWidget(self._label(config.get("txt_email_title"), "h1"))

        self.email_input = QLineEdit()
        self.email_input.setProperty("role", "email")
        self.email_input.setPlaceholderText("prenom.nom@exemple.fr")
        self.email_input.setAttribute(Qt.WA_InputMethodEnabled, False)   # pas de clavier Windows par-dessus
        self.email_input.returnPressed.connect(self._send_email)
        lay.addWidget(self.email_input)
        lay.addWidget(OnScreenKeyboard(self.email_input), 1)

        row = QHBoxLayout()
        row.setSpacing(px(30))
        row.addWidget(make_button("←   Retour", "ghost", lambda: self.stack.fade_to(self.page_share)))
        row.addStretch(1)
        row.addWidget(make_button("Envoyer  ✈️", "primary", self._send_email))
        lay.addLayout(row)
        return page

    # ---- Page du QR code ---------------------------------------------
    def _build_qr_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(px(70), px(40), px(50), px(60))
        lay.setSpacing(px(24))

        top = QHBoxLayout()
        top.addStretch(1)
        close = make_button("✕", "close", self._close_qr)
        close.setFixedSize(px(84), px(84))
        top.addWidget(close)
        lay.addLayout(top)
        lay.addStretch(1)

        lay.addWidget(self._label(config.get("txt_qr_title"), "h1"))
        row = QHBoxLayout()
        row.setSpacing(px(70))
        row.addStretch(1)
        self.qr_labels, self.qr_captions, self.qr_columns = [], [], []
        for _ in range(2):                                   # 1er : local (Wi-Fi), 2e : cloud
            col = QVBoxLayout()
            col.setSpacing(px(14))
            label = QLabel()
            label.setProperty("role", "qr")
            label.setAlignment(Qt.AlignCenter)
            caption = self._label("", "hint")
            col.addWidget(label, alignment=Qt.AlignHCenter)
            col.addWidget(caption)
            holder = QWidget()
            holder.setLayout(col)
            row.addWidget(holder)
            self.qr_labels.append(label)
            self.qr_captions.append(caption)
            self.qr_columns.append(holder)
        row.addStretch(1)
        lay.addLayout(row)
        hint = config.get("txt_qr_hint")
        if hint.strip():
            lay.addWidget(self._label(hint, "hint"))
        lay.addStretch(1)

        self.qr_bar = QProgressBar()
        self.qr_bar.setProperty("role", "countdown")
        self.qr_bar.setRange(0, 1000)
        self.qr_bar.setTextVisible(False)
        lay.addWidget(self.qr_bar)
        self._qr_anim = QPropertyAnimation(self.qr_bar, b"value", self)
        self._qr_anim.setStartValue(1000)
        self._qr_anim.setEndValue(0)
        self._qr_anim.finished.connect(self._close_qr)
        return page

    # ---- Remerciement ------------------------------------------------
    def _build_thanks_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(px(80), px(50), px(80), px(60))
        lay.setSpacing(px(20))
        lay.addStretch(1)
        lay.addWidget(self._label(config.get("txt_thanks_title"), "title"))
        if config.get("txt_thanks_subtitle").strip():
            lay.addWidget(self._label(config.get("txt_thanks_subtitle"), "subtitle"))
        if config.get("thanks_home_button"):
            lay.addSpacing(px(50))
            lay.addWidget(make_button(config.get("txt_home_button") or "Revenir à l'accueil", "primary",
                                      self._return_to_welcome), alignment=Qt.AlignHCenter)
        lay.addStretch(1)
        return page

    # ------------------------------------------------------------------
    # Session : compte à rebours + capture
    # ------------------------------------------------------------------
    def start_session(self):
        if self._session_active and self.stack.currentWidget() is self.page_welcome:
            return
        if not self._camera_ready:
            if not self._camera_connecting:
                self._init_camera()
            self.toast.show_message("Connexion à l'appareil photo… réessayez dans un instant.", ms=4000)
            return

        self._thanks_timer.stop()
        self._qr_anim.stop()
        self._reset_session_state()
        self._session_active = True

        boxes = self._box()
        self._session_boxes = boxes
        self._last_preview_frame = None
        self.capture_view.set_image(None)
        self.capture_view.set_placeholder("📷")
        self.capture_view.set_countdown("")
        self.capture_view.set_crop_aspect(boxes[0][2] / boxes[0][3] if boxes[0][3] else 0.0)
        self._shots_total = self._shots()

        self.stack.fade_to(self.page_capture)
        self._preview_timer.start(40)
        self._live_stop_timer.stop()
        self._start_live_view()                              # déjà allumé ? (mode « gardé allumé ») : instantané
        self.capture_view.set_caption(config.get("txt_capture_ready"))
        QTimer.singleShot(1500, self._begin_countdown)

    # ---- aperçu en direct (Live View) : toujours hors du thread de l'interface ----
    def _start_live_view(self):
        """Lance l'aperçu en direct si l'appareil le propose. Un échec n'a aucune conséquence : le compte à
        rebours et la photo se déroulent normalement, avec le simple fond « 📷 »."""
        camera = self.camera
        if camera is None or not config.get("live_view_enabled"):
            return
        run_async(camera.start_live_view, self._live_view_started, lambda _msg: None)

    def _live_view_started(self, started: bool):
        if started and self._session_active:
            self._bring_to_front()          # la fenêtre « Live View » de digiCamControl vient de s'ouvrir : on repasse devant

    def _schedule_live_stop(self):
        """Fin de prise de vue : on coupe l'aperçu tout de suite, ou seulement après N minutes sans invité si
        « garder l'aperçu allumé » est activé (pas de bruit de miroir ni de redémarrage entre deux invités)."""
        if config.get("live_view_keep_warm"):
            self._live_stop_timer.start(max(1, int(config.get("live_view_warm_minutes"))) * 60_000)
        else:
            self._stop_live_view()

    def _stop_live_view(self):
        camera = self.camera
        if camera is not None and camera.live_view_running:
            run_async(camera.stop_live_view, None, lambda _msg: None)

    def _bring_to_front(self):
        self.raise_()
        self.activateWindow()
        if sys.platform == "win32":
            try:                            # passe devant sans rester « toujours au premier plan »
                import ctypes
                hwnd, flags = int(self.winId()), 0x0001 | 0x0002 | 0x0040      # NOSIZE | NOMOVE | SHOWWINDOW
                ctypes.windll.user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, flags)  # HWND_TOPMOST
                ctypes.windll.user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, flags)  # HWND_NOTOPMOST
            except Exception:                                                  # noqa: BLE001
                pass

    def _update_live_preview(self):
        frame = self.camera.get_live_preview_frame() if self.camera else None
        if frame and frame is not self._last_preview_frame:       # même image que tout à l'heure : rien à redessiner
            self._last_preview_frame = frame
            img = QImage.fromData(frame)
            if not img.isNull():
                self.capture_view.set_image(img)

    def _begin_countdown(self):
        if not self._session_active:
            return
        self._shot_index += 1
        zone = self._session_boxes[min(self._shot_index, len(self._session_boxes)) - 1] if self._session_boxes else None
        if zone and zone[3]:                         # le cadre affiché suit la zone de CETTE photo
            self.capture_view.set_crop_aspect(zone[2] / zone[3])
        total = self._shots_total
        self.capture_view.set_caption(f"Photo {self._shot_index} sur {total}" if total > 1 else config.get("txt_capture_smile"))
        self._countdown_value = max(0, int(config.get("countdown_seconds", 3)))
        if self._countdown_value == 0:
            self._capture_now()
            return
        self.capture_view.set_countdown(str(self._countdown_value))
        self._countdown_timer.start(1000)

    def _tick_countdown(self):
        self._countdown_value -= 1
        if self._countdown_value <= 0:
            self._countdown_timer.stop()
            self._capture_now()
        else:
            self.capture_view.set_countdown(str(self._countdown_value))

    def _capture_now(self):
        self._preview_timer.stop()                      # l'image reste « figée » à l'écran
        self.capture_view.set_countdown("")
        self.capture_view.set_caption("Ne bougez pas !")
        self.capture_view.flash()
        dest = os.path.join(config.raw_dir(), f"raw_{int(time.time() * 1000)}.jpg")
        camera = self.camera
        run_async(lambda: camera.capture(dest), self._on_photo_taken, self._on_capture_error)

    def _on_photo_taken(self, path: str):
        if not self._session_active:
            return
        self.session_photo_paths.append(path)
        if self._shot_index < self._shots_total:
            self.capture_view.set_caption("Super ! On continue…")
            self._start_live_view()                          # normalement toujours allumé ; relancé si l'appareil l'a coupé
            self._preview_timer.start(40)
            QTimer.singleShot(1400, self._begin_countdown)
        else:
            self._schedule_live_stop()                       # dernière photo : le miroir redescend pendant le « développement »
            self._start_processing()

    def _on_capture_error(self, message: str):
        self._abort_session(f"Erreur de l'appareil photo : {message}")

    def _abort_session(self, message: str):
        self._schedule_live_stop()
        self._preview_timer.stop()
        self._countdown_timer.stop()
        self.busy.stop()
        self.toast.show_message(message, error=True, ms=8000)
        self._return_to_welcome()

    # ------------------------------------------------------------------
    # Traitement, choix des effets, enregistrement
    # ------------------------------------------------------------------
    def _start_processing(self):
        self.busy.start("Développement de votre photo…")
        paths, tpl, box, layout = list(self.session_photo_paths), self._template(), self._box(), self._layout_name()
        scale = compositor.preview_scale_for(box, tpl)

        def job():
            return pil_to_qimage(compositor.render_session(paths, tpl, box, "none", layout, scale))

        run_async(job, self._on_first_preview, self._on_render_error)

    def _on_first_preview(self, qimage):
        self.busy.stop()
        self._preview_timer.stop()
        self._preview_image = qimage
        self.effects_view.set_image(qimage)
        self.current_filter = "none"
        if "none" in self.filter_buttons:
            self.filter_buttons["none"].setChecked(True)

        # Pendant que l'invité regarde, on prépare les versions pleine résolution.
        paths, tpl, box = list(self.session_photo_paths), self._template(), self._box()
        plain = compositor.has_template(tpl)                # les 2 versions sont toujours enregistrées
        run_async(lambda: compositor.warm_cache(paths, tpl, box, 1.0, plain))

        if len(config.get("filters_enabled", ["none"])) > 1:
            self.stack.fade_to(self.page_effects)
        else:
            self._after_effects()                       # un seul « effet » : rien à choisir

    def _choose_filter(self, filt: str):
        self.current_filter = filt
        self._render_id += 1
        rid = self._render_id
        paths, tpl, box, layout = list(self.session_photo_paths), self._template(), self._box(), self._layout_name()
        scale = compositor.preview_scale_for(box, tpl)

        def job():
            return pil_to_qimage(compositor.render_session(paths, tpl, box, filt, layout, scale))

        run_async(job, lambda qimg, r=rid: self._on_filter_preview(r, qimg), self._on_render_error)

    def _on_filter_preview(self, rid: int, qimage):
        if rid == self._render_id:                      # ignore les résultats périmés
            self._preview_image = qimage
            self.effects_view.set_image(qimage)

    def _on_render_error(self, message: str):
        self._abort_session(f"Erreur de traitement de la photo : {message}")

    def _stickers_available(self) -> bool:
        return bool(config.get("stickers_enabled")) and bool(self.sticker_tray.paths)

    def _after_effects(self):
        """« Suivant » (effets) : page des stickers si elle est activée, sinon enregistrement direct."""
        if self._stickers_available():
            self.sticker_canvas.set_image(self._preview_image)
            self.sticker_canvas.clear_stickers()
            self.stack.fade_to(self.page_stickers)
        else:
            self._session_stickers = []
            self._save_session()

    def _after_stickers(self):
        self._session_stickers = self.sticker_canvas.stickers()
        self._save_session()

    def _save_session(self):
        """Enregistre TOUJOURS les deux versions (avec cadre et sans cadre) dans le dossier de l'événement,
        puis passe au partage. L'aperçu affiché est tiré du fichier final (stickers compris)."""
        self.busy.start("Enregistrement de votre photo…")
        paths, tpl, box, layout = list(self.session_photo_paths), self._template(), self._box(), self._layout_name()
        filt, event_id, event_name = self.current_filter, config.event_id, config.event_name
        photos_dir = config.photos_dir()
        has_tpl = compositor.has_template(tpl)
        stickers = list(self._session_stickers)
        plain_st = compositor.plain_stickers(stickers, tpl, box, paths, layout) if (stickers and has_tpl) else []
        total = compositor.total_canvas_size(tpl, box, len(paths), layout)
        compositor.warm_stickers(stickers, total)               # rendu SVG ici (thread de l'interface), pas en arrière-plan
        compositor.warm_stickers(plain_st, total)

        def job():
            base = f"photo_{int(time.time() * 1000)}"
            path = os.path.join(photos_dir, base + ".jpg")
            framed = compositor.apply_stickers(compositor.render_session(paths, tpl, box, filt, layout, 1.0), stickers)
            framed.save(path, quality=92, dpi=(300, 300))
            plain_path = None
            if has_tpl:                                         # sans template, les 2 versions seraient identiques
                plain_path = os.path.join(photos_dir, base + "_sans_cadre.jpg")
                plain = compositor.apply_stickers(compositor.render_session_plain(paths, tpl, box, filt, layout, 1.0), plain_st)
                plain.save(plain_path, quality=92, dpi=(300, 300))
            preview = framed.copy()
            preview.thumbnail((1100, 1100))
            return path, plain_path, database.record_photo(event_id, event_name, path), pil_to_qimage(preview)

        def done(result):
            self.final_image_path, self.plain_image_path, self.current_photo_db_id, qimage = result
            self._preview_image = qimage
            self.busy.stop()
            self.share_view.set_image(qimage)
            if config.get("cloud_enabled") and self.uploader:
                if not config.get("cloud_folder"):              # nom du dossier cloud figé au 1er envoi
                    config.update(cloud_folder=config.event_folder)
                self.uploader.enqueue(self.current_photo_db_id)
            self.stack.fade_to(self.page_share)

        run_async(job, done, self._on_render_error)

    # ------------------------------------------------------------------
    # Partage : imprimer / e-mail / QR code
    # ------------------------------------------------------------------
    def _action(self, kind: str):
        if kind == "print":
            self._do_print(self._go_thanks)
        elif kind == "email":
            self._go_to_email()
        elif kind == "both":
            self._do_print(self._go_to_email)
        elif kind == "qr":
            self._show_qr()

    def _do_print(self, then):
        """L'impression utilise TOUJOURS la version avec cadre."""
        self.busy.start("Impression en cours…")
        path, db_id = self.final_image_path, self.current_photo_db_id
        printer, copies = config.get("printer_name", ""), config.get("print_copies_default", 1)

        def job():
            print_photo(path, printer, copies)
            database.record_print(db_id, copies)

        def finished(error=None):
            self.busy.stop()
            if error:
                self.toast.show_message(f"Impression impossible : {error}", error=True, ms=7000)
            then()

        # petit délai pour que l'invité voie le message avant de passer à la suite
        run_async(job, lambda _: QTimer.singleShot(1500, finished), lambda msg: finished(msg))

    def _go_to_email(self):
        self.email_input.clear()
        self.stack.fade_to(self.page_email)

    def _send_email(self):
        address = self.email_input.text().strip()
        if not EMAIL_RE.match(address):
            self.toast.show_message("Cette adresse e-mail semble incorrecte.", error=True, ms=4000)
            return

        self.busy.start("Envoi de votre photo par e-mail…")
        db_id = self.current_photo_db_id
        attachments = [(self.final_image_path, "photobooth.jpg")]
        if self.plain_image_path and config.get("export_plain_enabled"):
            attachments.append((self.plain_image_path, "photobooth_sans_cadre.jpg"))
        footers = []
        if config.get("mail_legal_enabled"):
            footers.append(config.get("mail_legal_text"))
        if config.get("mail_ad_enabled"):
            footers.append(config.get("mail_ad_text"))
        event = config.event_name
        args = (config.get("smtp_host"), config.get("smtp_port"), config.get("smtp_user"),
                config.get("smtp_password"), config.get("smtp_use_tls"), config.get("smtp_from_name"),
                address, attachments)
        kwargs = dict(subject=config.get("mail_subject").replace("{evenement}", event),
                      body=config.get("mail_body").replace("{evenement}", event),
                      footers=footers, security=config.get("smtp_security", "auto"))

        def job():
            send_photo_by_email(*args, **kwargs)
            database.record_email_sent(db_id, address)

        def done(_):
            self.busy.stop()
            self.email_input.clear()
            self._go_thanks()

        def failed(message):
            self.busy.stop()
            self.toast.show_message(message, error=True, ms=9000)   # on reste sur la page pour réessayer

        run_async(job, done, failed)

    def _qr_available(self) -> bool:
        src = config.get("qr_source", "local")
        local = bool(self.gallery_server)
        cloud = bool(config.get("cloud_enabled") and self.uploader)
        return bool(config.get("qrcode_enabled")) and ((src == "local" and local) or (src == "cloud" and cloud)
                                                       or (src == "both" and (local or cloud)))

    def _show_qr(self):
        src = config.get("qr_source", "local")
        want_local = src in ("local", "both") and bool(self.gallery_server)
        want_cloud = src in ("cloud", "both") and bool(config.get("cloud_enabled") and self.uploader)
        local_url = (self.gallery_server.url_for(config.event_folder, os.path.basename(self.final_image_path))
                     if want_local else None)
        if not want_cloud:
            self._display_qr(local_url, None)
            return
        self.busy.start("Préparation de votre lien…")           # le lien existe quand l'envoi dans le cloud est terminé
        photo_id, uploader = self.current_photo_db_id, self.uploader
        run_async(lambda: uploader.wait_link(photo_id, 30.0),
                  lambda result: self._cloud_link_ready(local_url, result),
                  lambda message: self._cloud_link_ready(local_url, (None, message)))

    def _cloud_link_ready(self, local_url, result):
        self.busy.stop()
        cloud_url, error = result
        if cloud_url is None:
            if local_url is None:
                self.toast.show_message(f"Le lien en ligne n'est pas prêt ({error}). Réessayez dans un instant.",
                                        error=True, ms=7000)
                return
            self.toast.show_message("Lien en ligne indisponible pour le moment : QR code local affiché.", ms=5000)
        self._display_qr(local_url, cloud_url)

    def _display_qr(self, local_url, cloud_url):
        entries = [(local_url, config.get("txt_qr_local_caption")), (cloud_url, config.get("txt_qr_cloud_caption"))]
        entries = [e for e in entries if e[0]]
        side = px(380) if len(entries) > 1 else px(480)
        for i, holder in enumerate(self.qr_columns):
            holder.setVisible(i < len(entries))
            if i < len(entries):
                url, caption = entries[i]
                qimg = pil_to_qimage(make_qrcode_image(url, box_size=10))
                self.qr_labels[i].setPixmap(QPixmap.fromImage(qimg).scaled(side, side, Qt.KeepAspectRatio, Qt.FastTransformation))
                self.qr_captions[i].setText(caption if len(entries) > 1 else "")
                self.qr_captions[i].setVisible(len(entries) > 1 and bool(caption.strip()))

        show_bar = bool(config.get("qr_countdown_enabled"))
        self.qr_bar.setVisible(show_bar)
        self._qr_anim.stop()
        self.stack.fade_to(self.page_qr)
        if show_bar:
            self._qr_anim.setDuration(max(5, int(config.get("qr_countdown_seconds"))) * 1000)
            self._qr_anim.start()

    def _close_qr(self):
        """La croix (ou la fin du décompte) ramène à la page de partage."""
        self._qr_anim.stop()
        if self.stack.currentWidget() is self.page_qr:
            self.stack.fade_to(self.page_share)

    # ------------------------------------------------------------------
    # Remerciement, retour accueil, inactivité
    # ------------------------------------------------------------------
    def _go_thanks(self):
        self.stack.fade_to(self.page_thanks)
        self._thanks_timer.start(max(2, int(config.get("thanks_seconds"))) * 1000)

    def _return_to_welcome(self):
        self._schedule_live_stop()
        self._thanks_timer.stop()
        self._qr_anim.stop()
        self._preview_timer.stop()
        self._countdown_timer.stop()
        self._session_active = False
        self.email_input.clear()
        self.stack.fade_to(self.page_welcome)

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.MouseButtonPress, QEvent.KeyPress, QEvent.TouchBegin):
            self._last_activity = time.monotonic()
        return False

    def _check_idle(self):
        timeout = int(config.get("idle_timeout_seconds", 0))
        if timeout <= 0 or self.busy.isVisible() or self.pinpad.isVisible():
            return
        watched = (self.page_effects, self.page_share, self.page_email, self.page_qr)
        if self.stack.currentWidget() in watched and time.monotonic() - self._last_activity > timeout:
            self._return_to_welcome()

    # ------------------------------------------------------------------
    # Administration (cadenas + code PIN), divers
    # ------------------------------------------------------------------
    def _open_pinpad(self):
        if self.stack.currentWidget() is not self.page_welcome:
            return
        self.pinpad.open_pad(len(str(config.get("admin_pin"))))

    def _check_pin(self, pin: str):
        if pin == str(config.get("admin_pin")):
            self.pinpad.close_pad()
            self.open_admin()
        else:
            self.pinpad.show_error("Code incorrect")

    def open_admin(self):
        admin = AdminWindow(self, authenticated=True)      # le PIN vient d'être validé
        admin.exec()
        self._apply_config_changes()

    def _toggle_fullscreen(self):
        if self.pinpad.isVisible():                        # Échap ferme d'abord le pavé PIN
            self.pinpad.close_pad()
        elif self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def closeEvent(self, event):
        if self.camera is not None:
            try:
                self.camera.disconnect()
            except Exception:                             # noqa: BLE001
                pass
        super().closeEvent(event)
