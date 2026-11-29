"""
Fenêtre d'administration (ouverte par le cadenas de l'écran d'accueil).

Un onglet par thème. Tous les réglages, sauf l'onglet « Général », sont propres
à l'ÉVÉNEMENT ouvert ; l'onglet « Événements » permet d'en créer, dupliquer,
renommer, supprimer et d'ouvrir celui que l'on veut. Les réglages sont
enregistrés automatiquement à la fermeture.
"""
from __future__ import annotations

import os
import shutil
import tempfile
import time

from PySide6.QtCore import QRectF, QRegularExpression, Qt, QUrl
from PySide6.QtGui import (
    QColor, QDesktopServices, QFont, QLinearGradient, QPainter, QPainterPath, QPixmap,
    QRegularExpressionValidator,
)
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QColorDialog, QComboBox, QDialog, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
    QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit,
    QPushButton, QScrollArea, QSlider, QSpinBox, QTabWidget, QVBoxLayout, QWidget,
)
from PySide6.QtCore import QSize, QTimer
from PySide6.QtGui import QIcon, QImage, QTransform

import eventio
import paths
from camera import digicam_install, digicam_setup
from version import __version__
from config import LIBRARY_STICKERS, LIBRARY_TEMPLATES, config
from data import database
from cloud import CloudError, make_provider
from mailer.emailer import send_photo_by_email
from printing.printer import list_printers
from ui import theme
from ui.template_editor import RATIO_PRESETS, TemplateZoneEditor, ratio_value
from ui.stickers import get_asset, list_stickers, list_stickers_in
from ui.theme import px
from ui.widgets import paint_background
from ui.workers import run_async

SECURITY_CHOICES = [
    ("Automatique (selon le port)", "auto"),
    ("STARTTLS (port 587)", "starttls"),
    ("SSL (port 465)", "ssl"),
    ("Aucune (serveur local)", "none"),
]
IMAGE_FILTER = "Images (*.png *.jpg *.jpeg *.webp)"


# ----------------------------------------------------------------------
# Petits outils
# ----------------------------------------------------------------------
def muted(text: str) -> QLabel:
    label = QLabel(text)
    label.setProperty("muted", True)
    label.setWordWrap(True)
    return label


def scrolled(widget: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setWidget(widget)
    area.viewport().setAutoFillBackground(False)     # sinon fond gris clair du système sous le texte blanc
    return area


def import_asset(src: str, prefix: str, previous: str = "") -> str:
    """Copie un fichier choisi par l'utilisateur dans le dossier de l'événement."""
    dest_dir = config.assets_dir()
    dest = os.path.join(dest_dir, f"{prefix}_{int(time.time() * 1000)}{os.path.splitext(src)[1].lower()}")
    shutil.copy(src, dest)
    if previous and os.path.abspath(os.path.dirname(previous)) == os.path.abspath(dest_dir) and os.path.exists(previous):
        try:
            os.remove(previous)
        except OSError:
            pass
    return dest


def copy_unique(src: str, dst_dir: str) -> str:
    """Copie un fichier sans jamais en écraser un autre (suffixe _2, _3…)."""
    os.makedirs(dst_dir, exist_ok=True)
    base, ext = os.path.splitext(os.path.basename(src))
    dest, n = os.path.join(dst_dir, base + ext), 2
    while os.path.exists(dest):
        dest, n = os.path.join(dst_dir, f"{base}_{n}{ext}"), n + 1
    shutil.copy(src, dest)
    return dest


class LibraryPicker(QDialog):
    """Choisir des fichiers dans la bibliothèque PARTAGÉE (stickers ou templates), pour les copier dans l'événement."""

    def __init__(self, parent, title: str, folder: str, multi: bool = True):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumSize(px(760), px(520))
        self.folder = folder
        lay = QVBoxLayout(self)
        lay.addWidget(muted("Bibliothèque partagée : visible dans le dossier « library » de Photobooth. Ce que vous choisissez "
                            "est COPIÉ dans l'événement (il emporte ses propres fichiers quand on l'exporte)."))
        self.list = QListWidget()
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setMovement(QListWidget.Static)
        self.list.setIconSize(QSize(px(96), px(96)))
        self.list.setGridSize(QSize(px(150), px(140)))
        self.list.setWordWrap(True)
        self.list.setSelectionMode(QListWidget.ExtendedSelection if multi else QListWidget.SingleSelection)
        self.list.itemDoubleClicked.connect(lambda _: self.accept())
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        open_btn = QPushButton("📂  Ouvrir le dossier")
        open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(folder)))
        cancel, ok = QPushButton("Annuler"), QPushButton("Ajouter à l'événement")
        ok.setProperty("accent", True)
        cancel.clicked.connect(self.reject)
        ok.clicked.connect(self.accept)
        row.addWidget(open_btn)
        row.addStretch(1)
        row.addWidget(cancel)
        row.addWidget(ok)
        lay.addLayout(row)
        for path in list_stickers_in(folder):          # PNG/SVG : vignettes identiques pour stickers et templates
            asset = get_asset(path)
            if asset.valid:
                item = QListWidgetItem(QIcon(asset.thumbnail(px(96))), os.path.splitext(os.path.basename(path))[0].replace("_", " "))
                item.setData(Qt.UserRole, path)
                item.setTextAlignment(Qt.AlignHCenter)
                self.list.addItem(item)
        if not self.list.count():
            lay.insertWidget(1, muted("La bibliothèque est vide pour le moment."))

    def paths(self) -> list[str]:
        return [i.data(Qt.UserRole) for i in self.list.selectedItems()]


class ColorButton(QPushButton):
    """Bouton qui affiche une couleur et ouvre le sélecteur de couleur."""

    def __init__(self, value: str, on_change=None):
        super().__init__()
        self.value = value
        self._on_change = on_change
        self.clicked.connect(self._choose)
        self._paint()

    def set_value(self, value: str):
        self.value = value
        self._paint()

    def _paint(self):
        self.setText(self.value.upper())
        self.setStyleSheet(
            f"background: {self.value}; color: {theme.on_color(self.value)}; "
            f"border: 2px solid rgba(255,255,255,0.4); font-weight: 700; min-width: {px(110)}px;")

    def _choose(self):
        color = QColorDialog.getColor(QColor(self.value), self, "Choisir une couleur")
        if color.isValid():
            self.set_value(color.name())
            if self._on_change:
                self._on_change()


class Tab(QWidget):
    def save(self) -> str | None:
        """Enregistre les réglages de l'onglet. Renvoie un message d'erreur, ou None."""
        return None


# ----------------------------------------------------------------------
# Événements
# ----------------------------------------------------------------------
class EventsTab(Tab):
    def __init__(self, before_change, on_changed):
        super().__init__()
        self._before_change, self._on_changed = before_change, on_changed
        lay = QVBoxLayout(self)
        lay.addWidget(muted(
            "Chaque événement a ses propres réglages (textes, couleurs, template, e-mail…) et son "
            "propre dossier de photos. L'événement ouvert (●) est celui qui s'ouvrira au prochain démarrage."))

        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(lambda _: self._open())
        lay.addWidget(self.list, 1)
        self.info = muted("")
        lay.addWidget(self.info)

        row = QHBoxLayout()
        for text, handler, extra in (("➕  Nouvel événement", self._new, None), ("⧉  Dupliquer", self._duplicate, None),
                                     ("✎  Renommer", self._rename, None), ("🗑  Supprimer", self._delete, "danger")):
            btn = QPushButton(text)
            if extra:
                btn.setProperty(extra, True)
            btn.clicked.connect(handler)
            row.addWidget(btn)
        row.addStretch(1)
        open_btn = QPushButton("Ouvrir cet événement")
        open_btn.setProperty("accent", True)
        open_btn.clicked.connect(self._open)
        row.addWidget(open_btn)
        lay.addLayout(row)
        row2 = QHBoxLayout()
        for text, handler in (("⬆  Exporter l'événement…", self._export), ("⬇  Importer un événement…", self._import)):
            btn = QPushButton(text)
            btn.clicked.connect(handler)
            row2.addWidget(btn)
        row2.addWidget(muted("Fichier « .photobooth » : réglages, template, logo, fond et stickers (sans les photos). "
                             "Pratique pour préparer l'événement sur un autre PC, puis le copier sur la borne avec une clé USB."), 1)
        lay.addLayout(row2)
        self.refresh()
        self.list.currentItemChanged.connect(lambda *_: self._update_info())

    def refresh(self):
        self.list.clear()
        for ev in config.events():
            item = QListWidgetItem(("●  " if ev["id"] == config.event_id else "     ") + ev["name"])
            item.setData(Qt.UserRole, ev["id"])
            if ev["id"] == config.event_id:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
                self.list.setCurrentItem(item)
            self.list.addItem(item)
        self._update_info()

    def _selected(self) -> str | None:
        item = self.list.currentItem()
        return item.data(Qt.UserRole) if item else None

    def _update_info(self):
        eid = self._selected()
        ev = next((e for e in config.events() if e["id"] == eid), None)
        self.info.setText(f"Dossier des photos : gallery/{ev['folder']}/" if ev else "")

    def _ask_name(self, title: str, default: str = "") -> str | None:
        name, ok = QInputDialog.getText(self, title, "Nom de l'événement :", text=default)
        return name.strip() if ok and name.strip() else None

    def _switch_to(self, eid: str):
        config.open_event(eid)
        self._on_changed()

    def _open(self):
        eid = self._selected()
        if eid and eid != config.event_id and self._before_change():
            self._switch_to(eid)

    def _new(self):
        name = self._ask_name("Nouvel événement")
        if name and self._before_change():
            self._switch_to(config.create_event(name))

    def _duplicate(self):
        eid = self._selected()
        if not eid:
            return
        src = next(e for e in config.events() if e["id"] == eid)
        name = self._ask_name("Dupliquer l'événement", f"{src['name']} (copie)")
        if name and self._before_change():
            self._switch_to(config.duplicate_event(eid, name))

    def _rename(self):
        eid = self._selected()
        if not eid:
            return
        src = next(e for e in config.events() if e["id"] == eid)
        name = self._ask_name("Renommer l'événement", src["name"])
        if name:
            try:
                config.rename_event(eid, name)
            except OSError as exc:
                QMessageBox.warning(self, "Renommer", f"Impossible de renommer le dossier des photos :\n{exc}\n"
                                    "(un fichier de ce dossier est peut-être ouvert dans un autre programme)")
            self._on_changed()

    def _export(self):
        eid = self._selected()
        if not eid:
            return
        src = next(e for e in config.events() if e["id"] == eid)
        if eid == config.event_id and not self._before_change():
            return                                  # enregistre d'abord les réglages en cours
        dest, _ = QFileDialog.getSaveFileName(self, "Exporter l'événement", f"{src['name']}{eventio.EXTENSION}",
                                              "Événement Photobooth (*.photobooth)")
        if not dest:
            return
        secrets = QMessageBox.question(
            self, "Mots de passe", "Inclure les mots de passe (e-mail, cloud) dans le fichier ?\n\n"
            "Non (recommandé) : vous les ressaisirez sur l'autre PC.\nOui : pratique, mais quiconque a le fichier peut les lire.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes
        try:
            path = eventio.export_event(eid, dest, include_secrets=secrets)
        except OSError as exc:
            QMessageBox.critical(self, "Exporter", f"Impossible d'écrire le fichier :\n{exc}")
            return
        QMessageBox.information(self, "Exporter", f"Événement exporté :\n{path}\n\nIl contient les réglages, le template, le "
                                "logo, l'image de fond et les stickers (pas les photos).")

    def _import(self):
        path, _ = QFileDialog.getOpenFileName(self, "Importer un événement", "", "Événement Photobooth (*.photobooth)")
        if not path or not self._before_change():
            return
        try:
            eid = eventio.import_event(path)
        except (eventio.EventIOError, OSError) as exc:
            QMessageBox.warning(self, "Importer", str(exc))
            return
        self._switch_to(eid)
        QMessageBox.information(self, "Importer", f"Événement « {config.event_name} » importé et ouvert.\n"
                                "Si l'envoi d'e-mails ou le cloud sont utilisés, ressaisissez les mots de passe.")

    def _delete(self):
        eid = self._selected()
        if not eid:
            return
        if len(config.events()) <= 1:
            QMessageBox.information(self, "Supprimer", "Il faut garder au moins un événement.")
            return
        src = next(e for e in config.events() if e["id"] == eid)
        if QMessageBox.question(
                self, "Supprimer l'événement",
                f"Supprimer les réglages de « {src['name']} » ?\n\nSes photos ne sont PAS effacées : "
                f"elles restent dans le dossier gallery/{src['folder']}/.") == QMessageBox.Yes:
            config.delete_event(eid)
            self._on_changed()


# ----------------------------------------------------------------------
# Interface (textes, fond, couleurs)
# ----------------------------------------------------------------------
class ThemePreview(QWidget):
    """Mini-page d'accueil : montre le fond, les couleurs et les textes tels qu'ils seront."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(px(400), px(250))
        self._colors, self._texts = dict(theme.DEFAULT_COLORS), ("", "", "")
        self._pix, self._pix_path, self._cache = None, "", {}

    def set_state(self, colors: dict, title: str, subtitle: str, button: str):
        self._colors, self._texts = colors, (title, subtitle, button)
        path = colors["bg_image"] if colors["bg_mode"] == "image" else ""
        if path != self._pix_path:
            self._pix, self._pix_path, self._cache = (QPixmap(path) if path else None), path, {}
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        rect = QRectF(self.rect())
        clip = QPainterPath()
        clip.addRoundedRect(rect, px(14), px(14))
        p.setClipPath(clip)
        paint_background(p, rect, self._colors, self._pix, self._cache)

        text = QColor(self._colors["text_color"])
        title, subtitle, button = self._texts
        f = QFont()
        f.setPixelSize(px(28))
        f.setBold(True)
        p.setFont(f)
        p.setPen(text)
        p.drawText(QRectF(0, rect.height() * 0.16, rect.width(), px(44)), Qt.AlignCenter, title)
        f.setPixelSize(px(14))
        f.setBold(False)
        p.setFont(f)
        sub = QColor(text)
        sub.setAlpha(190)
        p.setPen(sub)
        p.drawText(QRectF(0, rect.height() * 0.16 + px(46), rect.width(), px(24)), Qt.AlignCenter, subtitle)

        btn = QRectF(0, 0, rect.width() * 0.5, px(46))
        btn.moveCenter(rect.center())
        btn.moveTop(rect.height() * 0.58)
        grad = QLinearGradient(btn.topLeft(), btn.topRight())
        grad.setColorAt(0, QColor(self._colors["accent_color"]))
        grad.setColorAt(1, QColor(self._colors["accent_color2"]))
        p.setPen(Qt.NoPen)
        p.setBrush(grad)
        p.drawRoundedRect(btn, btn.height() / 2, btn.height() / 2)
        f.setPixelSize(px(17))
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(theme.on_color(self._colors["accent_color"])))
        p.drawText(btn, Qt.AlignCenter, button)
        p.end()


class InterfaceTab(Tab):
    OTHER_TEXTS = [
        ("txt_capture_ready", "Avant la photo (cadrage)"), ("txt_capture_smile", "Pendant le compte à rebours"),
        ("txt_effects_title", "Page des effets — titre"), ("txt_next", "Bouton « Suivant »"),
        ("txt_share_title", "Page de partage — titre"), ("txt_email_title", "Saisie e-mail — titre"),
        ("txt_qr_title", "Page QR code — titre"), ("txt_qr_hint", "Page QR code — explication"),
        ("txt_thanks_title", "Remerciement — titre"), ("txt_thanks_subtitle", "Remerciement — sous-titre"),
        ("txt_home_button", "Remerciement — bouton d'accueil"), ("txt_stickers_title", "Page stickers — titre"),
        ("txt_stickers_hint", "Page stickers — explication"), ("txt_qr_local_caption", "QR code local — légende"),
        ("txt_qr_cloud_caption", "QR code cloud — légende"),
    ]

    def __init__(self):
        super().__init__()
        self.logo_path, self.bg_image = config.get("logo_path"), config.get("bg_image")

        content = QWidget()
        form_lay = QVBoxLayout(content)

        box = QGroupBox("Page d'accueil")
        f = QFormLayout(box)
        self.welcome_title = QLineEdit(config.get("welcome_title"))
        self.welcome_subtitle = QLineEdit(config.get("welcome_subtitle"))
        self.welcome_button = QLineEdit(config.get("welcome_button"))
        self.welcome_footer = QLineEdit(config.get("welcome_footer"))
        f.addRow("Titre", self.welcome_title)
        f.addRow("Sous-titre", self.welcome_subtitle)
        f.addRow("Texte du bouton", self.welcome_button)
        f.addRow("Texte en bas de page", self.welcome_footer)
        self.logo_label = QLabel(os.path.basename(self.logo_path) or "(aucun logo)")
        logo_row = QHBoxLayout()
        for text, handler in (("Choisir un logo…", self._choose_logo), ("Retirer", self._clear_logo)):
            b = QPushButton(text)
            b.clicked.connect(handler)
            logo_row.addWidget(b)
        logo_row.addWidget(self.logo_label, 1)
        f.addRow("Logo", logo_row)
        f.addRow(muted("Vous pouvez mettre des émojis dans les textes. Laissez un champ vide pour le masquer."))
        form_lay.addWidget(box)

        box = QGroupBox("Fond (toutes les pages)")
        f = QFormLayout(box)
        self.bg_mode = QComboBox()
        for label, value in (("Dégradé de couleurs", "gradient"), ("Couleur unie", "solid"), ("Photo", "image")):
            self.bg_mode.addItem(label, value)
        self.bg_mode.setCurrentIndex(max(0, self.bg_mode.findData(config.get("bg_mode"))))
        self.bg_color1 = ColorButton(config.get("bg_color1"), self._refresh)
        self.bg_color2 = ColorButton(config.get("bg_color2"), self._refresh)
        self.bg_dir = QComboBox()
        for label, value in (("En diagonale", "diagonal"), ("De haut en bas", "vertical"), ("De gauche à droite", "horizontal")):
            self.bg_dir.addItem(label, value)
        self.bg_dir.setCurrentIndex(max(0, self.bg_dir.findData(config.get("bg_gradient_direction"))))
        self.bg_img_label = QLabel(os.path.basename(self.bg_image) or "(aucune photo)")
        img_btn = QPushButton("Choisir une photo…")
        img_btn.clicked.connect(self._choose_bg)
        img_row = QHBoxLayout()
        img_row.addWidget(img_btn)
        img_row.addWidget(self.bg_img_label, 1)
        self.bg_dim = QSlider(Qt.Horizontal)
        self.bg_dim.setRange(0, 90)
        self.bg_dim.setValue(int(config.get("bg_image_dim")))
        self.dim_label = QLabel()
        dim_row = QHBoxLayout()
        dim_row.addWidget(self.bg_dim, 1)
        dim_row.addWidget(self.dim_label)
        self.rows = {}
        for key, label, widget in (("mode", "Type de fond", self.bg_mode), ("c1", "Couleur", self.bg_color1),
                                   ("c2", "Seconde couleur", self.bg_color2), ("dir", "Direction", self.bg_dir),
                                   ("img", "Photo", img_row), ("dim", "Assombrir la photo", dim_row)):
            f.addRow(label, widget)
            self.rows[key] = (f.labelForField(widget), widget)
        form_lay.addWidget(box)

        box = QGroupBox("Couleurs de l'interface")
        f = QFormLayout(box)
        self.accent1 = ColorButton(config.get("accent_color"), self._refresh)
        self.accent2 = ColorButton(config.get("accent_color2"), self._refresh)
        self.text_color = ColorButton(config.get("text_color"), self._refresh)
        f.addRow("Boutons — couleur", self.accent1)
        f.addRow("Boutons — seconde couleur (dégradé)", self.accent2)
        f.addRow("Texte", self.text_color)
        f.addRow(muted("Mettez deux fois la même couleur pour des boutons unis. Les couleurs s'appliquent "
                       "à toutes les pages et à la page web du QR code."))
        form_lay.addWidget(box)

        box = QGroupBox("Autres textes")
        f = QFormLayout(box)
        self.other = {}
        for key, label in self.OTHER_TEXTS:
            self.other[key] = QLineEdit(config.get(key))
            f.addRow(label, self.other[key])
        form_lay.addWidget(box)
        form_lay.addStretch(1)

        side = QVBoxLayout()
        side.addWidget(QLabel("Aperçu de la page d'accueil"))
        self.preview = ThemePreview()
        side.addWidget(self.preview)
        side.addWidget(muted("Le fond et les couleurs choisis ici s'appliquent à toutes les pages."))
        side.addStretch(1)

        lay = QHBoxLayout(self)
        lay.addWidget(scrolled(content), 1)
        lay.addLayout(side)

        for w in (self.welcome_title, self.welcome_subtitle, self.welcome_button):
            w.textChanged.connect(self._refresh)
        for w in (self.bg_mode, self.bg_dir):
            w.currentIndexChanged.connect(self._refresh)
        self.bg_dim.valueChanged.connect(self._refresh)
        self._refresh()

    def _colors(self) -> dict:
        return theme.colors_from({
            "bg_mode": self.bg_mode.currentData(), "bg_color1": self.bg_color1.value, "bg_color2": self.bg_color2.value,
            "bg_gradient_direction": self.bg_dir.currentData(), "bg_image": self.bg_image,
            "bg_image_dim": self.bg_dim.value(), "accent_color": self.accent1.value,
            "accent_color2": self.accent2.value, "text_color": self.text_color.value})

    def _refresh(self, *_):
        mode = self.bg_mode.currentData()
        visible = {"mode": True, "c1": mode != "image", "c2": mode == "gradient", "dir": mode == "gradient",
                   "img": mode == "image", "dim": mode == "image"}
        for key, (label, widget) in self.rows.items():
            for w in ([label] if label else []) + ([widget] if isinstance(widget, QWidget) else []):
                w.setVisible(visible[key])
            if not isinstance(widget, QWidget):          # lignes composées (photo, assombrissement)
                for i in range(widget.count()):
                    item = widget.itemAt(i).widget()
                    if item:
                        item.setVisible(visible[key])
        self.dim_label.setText(f"{self.bg_dim.value()} %")
        self.preview.set_state(self._colors(), self.welcome_title.text(), self.welcome_subtitle.text(),
                               self.welcome_button.text())

    def _choose_logo(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choisir un logo", "", IMAGE_FILTER)
        if path:
            self.logo_path = import_asset(path, "logo", self.logo_path)
            self.logo_label.setText(os.path.basename(self.logo_path))

    def _clear_logo(self):
        self.logo_path = ""
        self.logo_label.setText("(aucun logo)")

    def _choose_bg(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choisir une photo de fond", "", IMAGE_FILTER)
        if path:
            self.bg_image = import_asset(path, "fond", self.bg_image)
            self.bg_img_label.setText(os.path.basename(self.bg_image))
            self._refresh()

    def save(self):
        colors = self._colors()
        config.update(
            welcome_title=self.welcome_title.text(), welcome_subtitle=self.welcome_subtitle.text(),
            welcome_button=self.welcome_button.text(), welcome_footer=self.welcome_footer.text(),
            logo_path=self.logo_path, bg_image=self.bg_image,
            **{k: colors[k] for k in ("bg_mode", "bg_color1", "bg_color2", "bg_gradient_direction",
                                      "bg_image_dim", "accent_color", "accent_color2", "text_color")},
            **{key: edit.text() for key, edit in self.other.items()})


# ----------------------------------------------------------------------
# Template et cadrage de la caméra
# ----------------------------------------------------------------------
class TemplateTab(Tab):
    def __init__(self):
        super().__init__()
        self.template_path = config.get("template_path")
        lay = QHBoxLayout(self)

        left = QVBoxLayout()
        box = QGroupBox("Template (cadre)")
        v = QVBoxLayout(box)
        self.tpl_label = QLabel()
        self.tpl_label.setWordWrap(True)
        v.addWidget(self.tpl_label)
        for buttons in ((("Importer (PNG / SVG)…", self._import), ("Retirer", self._remove)),
                        (("📚  Bibliothèque…", self._from_library), ("↗  Ajouter à la bibliothèque", self._to_library),
                         ("📂", self._open_library))):
            row = QHBoxLayout()
            for text, handler in buttons:
                b = QPushButton(text)
                b.clicked.connect(handler)
                row.addWidget(b)
            v.addLayout(row)
        left.addWidget(box)

        box = QGroupBox("Nombre de photos")
        f = QFormLayout(box)
        multi = config.get("collage_layout") == "multi"
        zones = config.get("template_photo_boxes") if multi else []
        self.layout_combo = QComboBox()
        self.layout_combo.addItem("Une seule photo", "single")
        self.layout_combo.addItem("Plusieurs photos sous le même template (bandelette, grille…)", "multi")
        self.layout_combo.setCurrentIndex(1 if multi else 0)
        self.count_spin = QSpinBox(minimum=2, maximum=8)
        self.count_spin.setValue(max(2, len(zones)) if zones else max(2, int(config.get("shots_per_session")) if multi else 3))
        self.arr_combo = QComboBox()
        for label, value in (("En bande verticale", "vertical"), ("En ligne horizontale", "horizontal"), ("En grille", "grid")):
            self.arr_combo.addItem(label, value)
        self.arr_combo.setCurrentIndex(max(0, self.arr_combo.findData(config.get("multi_arrangement"))))
        f.addRow("Format", self.layout_combo)
        f.addRow("Photos par session", self.count_spin)
        f.addRow("Disposition automatique", self.arr_combo)
        row = QHBoxLayout()
        self.same_btn = QPushButton("Même taille pour toutes les zones")
        self.same_btn.clicked.connect(lambda: self.editor.apply_size_to_all())
        row.addWidget(self.same_btn)
        f.addRow(row)
        self.zone_label = muted("")
        f.addRow(self.zone_label)
        left.addWidget(box)

        box = QGroupBox("Format de la zone caméra")
        f = QFormLayout(box)
        self.ratio_combo = QComboBox()
        for rid, label, _ in RATIO_PRESETS:
            self.ratio_combo.addItem(label, rid)
        self.ratio_combo.setCurrentIndex(max(0, self.ratio_combo.findData(config.get("photo_ratio"))))
        self.orient_combo = QComboBox()
        self.orient_combo.addItem("Portrait (vertical)", "portrait")
        self.orient_combo.addItem("Paysage (horizontal)", "landscape")
        self.orient_combo.setCurrentIndex(max(0, self.orient_combo.findData(config.get("photo_orientation"))))
        custom = config.get("photo_ratio_custom")
        self.cw_spin, self.ch_spin = QSpinBox(minimum=1, maximum=100), QSpinBox(minimum=1, maximum=100)
        self.cw_spin.setValue(int(custom[0]))
        self.ch_spin.setValue(int(custom[1]))
        self.custom_row = QWidget()
        cr = QHBoxLayout(self.custom_row)
        cr.setContentsMargins(0, 0, 0, 0)
        cr.addWidget(self.cw_spin)
        cr.addWidget(QLabel(":"))
        cr.addWidget(self.ch_spin)
        self.lock_check = QCheckBox("Verrouiller les proportions")
        self.lock_check.setChecked(bool(config.get("photo_ratio_lock")))
        f.addRow("Format", self.ratio_combo)
        f.addRow("Orientation", self.orient_combo)
        f.addRow("Ratio personnalisé", self.custom_row)
        f.addRow(self.lock_check)
        left.addWidget(box)

        box = QGroupBox("Position et taille de la zone active (pixels du template)")
        f = QFormLayout(box)
        self.spins = {}
        for key, label in (("x", "Gauche"), ("y", "Haut"), ("w", "Largeur"), ("h", "Hauteur")):
            self.spins[key] = QSpinBox(minimum=0, maximum=20000)
            f.addRow(label, self.spins[key])
        row = QHBoxLayout()
        for text, handler in (("Centrer", lambda: self.editor.center_zone()),
                              ("Agrandir au maximum", lambda: self.editor.fit_max())):
            b = QPushButton(text)
            b.clicked.connect(handler)
            row.addWidget(b)
        f.addRow(row)
        left.addWidget(box)
        left.addWidget(muted("Glissez une zone avec la souris pour la déplacer, tirez sur les poignées blanches pour la "
                             "redimensionner. En format multiphotos, touchez une zone pour la sélectionner : la photo n° 1 va dans la "
                             "zone 1, etc. La photo d'exemple montre le résultat sous le cadre."))
        left.addStretch(1)

        self.editor = TemplateZoneEditor()
        lay.addLayout(left)
        lay.addWidget(self.editor, 1)

        arrangement = self.arr_combo.currentData()
        box0 = list(config.get("template_photo_box"))
        self.editor.set_template(self.template_path)
        if self.editor.has_canvas():
            if multi and len(zones) >= self.count_spin.value():
                self.editor.set_zones(zones[:self.count_spin.value()])
            elif multi:
                self.editor.set_zone(*box0)
                self.editor.set_count(self.count_spin.value(), arrangement)
            else:
                self.editor.set_zone(*box0)
        self._sync_ratio_controls(refit=False)
        self._sync_multi_controls()
        self._fill_spins(*self.editor.zone() if self.editor.has_canvas() else box0)
        self._update_label()

        self.editor.zoneChanged.connect(self._fill_spins)
        self.editor.activeChanged.connect(lambda _i: (self._fill_spins(*self.editor.zone()), self._sync_multi_controls()))
        self.layout_combo.currentIndexChanged.connect(lambda *_: self._layout_changed())
        self.count_spin.valueChanged.connect(lambda *_: self._count_changed())
        self.arr_combo.currentIndexChanged.connect(lambda *_: self._arrangement_changed())
        self.ratio_combo.currentIndexChanged.connect(lambda *_: self._sync_ratio_controls(refit=True))
        self.orient_combo.currentIndexChanged.connect(lambda *_: self._sync_ratio_controls(refit=True))
        self.cw_spin.valueChanged.connect(lambda *_: self._sync_ratio_controls(refit=True))
        self.ch_spin.valueChanged.connect(lambda *_: self._sync_ratio_controls(refit=True))
        self.lock_check.toggled.connect(lambda *_: self._sync_ratio_controls(refit=True))
        for key, spin in self.spins.items():
            spin.valueChanged.connect(lambda _v, k=key: self._spin_edited(k))

    # -- plusieurs photos --------------------------------------------------
    def _multi(self) -> bool:
        return self.layout_combo.currentData() == "multi"

    def _sync_multi_controls(self):
        multi = self._multi()
        self.count_spin.setEnabled(multi)
        self.arr_combo.setEnabled(multi)
        self.same_btn.setEnabled(multi)
        if multi:
            text = f"Zone active : {self.editor.active_index() + 1} sur {self.editor.count()}" if self.editor.has_canvas() else \
                "Sans template, les photos sont assemblées automatiquement l'une à la suite de l'autre."
        else:
            text = "Une seule photo : une seule zone."
        self.zone_label.setText(text)

    def _layout_changed(self):
        if self.editor.has_canvas():
            if self._multi():
                self.editor.set_count(self.count_spin.value(), self.arr_combo.currentData())
            else:
                self.editor.set_zones(self.editor.zones()[:1])
        self._sync_multi_controls()
        if self.editor.has_canvas():
            self._fill_spins(*self.editor.zone())

    def _count_changed(self):
        if self._multi() and self.editor.has_canvas():
            self.editor.set_count(self.count_spin.value(), self.arr_combo.currentData())
            self._sync_multi_controls()
            self._fill_spins(*self.editor.zone())

    def _arrangement_changed(self):
        if self._multi() and self.editor.has_canvas():
            self.editor.arrange(self.arr_combo.currentData())
            self._fill_spins(*self.editor.zone())

    # -- ratio ---------------------------------------------------------
    def _ratio(self) -> float | None:
        if self.ratio_combo.currentData() == "custom" and not self.lock_check.isChecked():
            return None
        return ratio_value(self.ratio_combo.currentData(), self.orient_combo.currentData(),
                           (self.cw_spin.value(), self.ch_spin.value()))

    def _sync_ratio_controls(self, refit: bool):
        custom = self.ratio_combo.currentData() == "custom"
        self.custom_row.setEnabled(custom)
        self.lock_check.setEnabled(custom)
        self.orient_combo.setEnabled(not custom)
        if not custom:
            self.lock_check.blockSignals(True)
            self.lock_check.setChecked(True)
            self.lock_check.blockSignals(False)
        self.editor.set_ratio(self._ratio(), refit=refit)
        if refit and self._multi() and self.editor.has_canvas():
            self.editor.apply_size_to_all()                 # le nouveau format s'applique à toutes les zones
        if self.editor.has_canvas():
            self._fill_spins(*self.editor.zone())
        elif refit:
            self._fill_spins(*self._box_without_template())

    @staticmethod
    def _fit_long_side(ratio: float, long_side: int = 1800) -> tuple[int, int]:
        return (int(long_side * ratio), long_side) if ratio < 1 else (long_side, int(long_side / ratio))

    def _box_without_template(self) -> tuple[int, int, int, int]:
        ratio = self._ratio() or (self.spins["w"].value() / max(self.spins["h"].value(), 1))
        w, h = self._fit_long_side(ratio)
        return 0, 0, w, h

    # -- champs numériques (zone active) ---------------------------------
    def _fill_spins(self, x, y, w, h):
        for key, value in zip("xywh", (x, y, w, h)):
            spin = self.spins[key]
            spin.blockSignals(True)
            spin.setValue(int(value))
            spin.blockSignals(False)

    def _spin_edited(self, key: str):
        if not self.editor.has_canvas():
            return
        x, y, w, h = (self.spins[k].value() for k in "xywh")
        ratio = self._ratio()
        if ratio and key == "w":
            h = max(1, round(w / ratio))
        elif ratio and key == "h":
            w = max(1, round(h * ratio))
        self.editor.set_zone(x, y, w, h)
        self._fill_spins(*self.editor.zone())

    # -- template ------------------------------------------------------
    def _update_label(self):
        has = self.editor.has_canvas()
        if has:
            cw, ch = self.editor.canvas_size()
            self.tpl_label.setText(f"{os.path.basename(self.template_path)}  —  {cw} × {ch} px")
        else:
            self.tpl_label.setText("(aucun template : la photo est enregistrée seule, au format choisi)")
        for spin in self.spins.values():
            spin.setEnabled(has)

    def _import(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choisir le template", "", "Templates (*.png *.svg)")
        if path:
            self._import_path(path)

    def _from_library(self):
        dlg = LibraryPicker(self, "Bibliothèque de templates", LIBRARY_TEMPLATES, multi=False)
        if dlg.exec() == QDialog.Accepted and dlg.paths():
            self._import_path(dlg.paths()[0])

    def _to_library(self):
        if not (self.template_path and os.path.exists(self.template_path)):
            QMessageBox.information(self, "Template", "Cet événement n'a pas de template à ajouter.")
            return
        copy_unique(self.template_path, LIBRARY_TEMPLATES)
        QMessageBox.information(self, "Template", "Le template est maintenant dans la bibliothèque partagée.")

    def _open_library(self):
        os.makedirs(LIBRARY_TEMPLATES, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(LIBRARY_TEMPLATES))

    def _import_path(self, path: str):
        self.template_path = import_asset(path, "template", self.template_path)
        self.editor.set_template(self.template_path)
        if not self.editor.has_canvas():
            QMessageBox.warning(self, "Template", "Ce fichier n'a pas pu être lu (SVG sans dimensions ?).")
            return
        self.editor.set_zones(self.editor.zones()[:1])
        self.editor.set_ratio(self._ratio(), refit=False)
        self.editor.fit_max()
        x, y, w, h = self.editor.zone()                       # zone par défaut : 85 % du maximum, centrée
        self.editor.set_zone(x + w * 0.075, y + h * 0.075, w * 0.85, h * 0.85)
        if self._multi():
            self.editor.set_count(self.count_spin.value(), self.arr_combo.currentData())
        self._fill_spins(*self.editor.zone())
        self._sync_multi_controls()
        self._update_label()

    def _remove(self):
        self.template_path = ""
        self.editor.set_template("")
        self._sync_ratio_controls(refit=True)
        self._sync_multi_controls()
        self._update_label()

    def save(self):
        multi = self._multi()
        zones = self.editor.zones() if self.editor.has_canvas() else []
        box = zones[0] if zones else self._box_without_template()
        config.update(
            template_path=self.template_path, template_photo_box=list(box),
            template_photo_boxes=[list(z) for z in zones] if multi else [],
            collage_layout="multi" if multi else "single", shots_per_session=self.count_spin.value() if multi else 1,
            multi_arrangement=self.arr_combo.currentData(),
            photo_ratio=self.ratio_combo.currentData(), photo_orientation=self.orient_combo.currentData(),
            photo_ratio_custom=[self.cw_spin.value(), self.ch_spin.value()],
            photo_ratio_lock=self.lock_check.isChecked())


# ----------------------------------------------------------------------
# Prise de vue
# ----------------------------------------------------------------------
class CaptureTab(Tab):
    def __init__(self):
        super().__init__()
        form = QFormLayout(self)
        self.countdown = QSpinBox(minimum=0, maximum=10)
        self.countdown.setValue(int(config.get("countdown_seconds")))
        enabled = config.get("filters_enabled")
        self.bw, self.sepia = QCheckBox("Noir & blanc"), QCheckBox("Sépia")
        self.bw.setChecked("bw" in enabled)
        self.sepia.setChecked("sepia" in enabled)
        form.addRow("Compte à rebours (secondes, 0 = immédiat)", self.countdown)
        form.addRow(muted("Le nombre de photos par session (bandelette, grille…) se règle dans l'onglet « Template et cadrage »."))
        form.addRow("Effets proposés", self.bw)
        form.addRow("", self.sepia)
        form.addRow(muted("« Couleur » est toujours disponible. S'il n'y a aucun autre effet, "
                          "la page de choix des effets est sautée."))

    def save(self):
        filters = ["none"] + (["bw"] if self.bw.isChecked() else []) + (["sepia"] if self.sepia.isChecked() else [])
        config.update(countdown_seconds=self.countdown.value(), filters_enabled=filters)


# ----------------------------------------------------------------------
# Partage (impression, mail, QR code, version sans cadre, écrans)
# ----------------------------------------------------------------------
class SharingTab(Tab):
    def __init__(self):
        super().__init__()
        content = QWidget()
        lay = QVBoxLayout(content)

        box = QGroupBox("Impression")
        f = QFormLayout(box)
        self.print_on = QCheckBox("Proposer l'impression")
        self.print_on.setChecked(bool(config.get("printing_enabled")))
        self.printer = QComboBox()
        self.printer.addItem("(imprimante par défaut du système)", "")
        for name in list_printers():
            self.printer.addItem(name, name)
        self.printer.setCurrentIndex(max(0, self.printer.findData(config.get("printer_name"))))
        self.copies = QSpinBox(minimum=1, maximum=10)
        self.copies.setValue(int(config.get("print_copies_default")))
        f.addRow(self.print_on)
        f.addRow("Imprimante", self.printer)
        f.addRow("Copies", self.copies)
        f.addRow(muted("L'impression utilise toujours la version AVEC cadre."))
        lay.addWidget(box)

        box = QGroupBox("E-mail et QR code")
        f = QFormLayout(box)
        self.mail_on = QCheckBox("Proposer l'envoi par e-mail (réglages dans l'onglet E-mail)")
        self.mail_on.setChecked(bool(config.get("email_enabled")))
        self.qr_on = QCheckBox("Proposer le QR code (page web de téléchargement)")
        self.qr_on.setChecked(bool(config.get("qrcode_enabled")))
        self.qr_source = QComboBox()
        for label, value in (("Local : sur le Wi-Fi de la borne uniquement", "local"),
                             ("Cloud : accessible partout (onglet Cloud à configurer)", "cloud"),
                             ("Les deux : deux QR codes côte à côte", "both")):
            self.qr_source.addItem(label, value)
        self.qr_source.setCurrentIndex(max(0, self.qr_source.findData(config.get("qr_source"))))
        self.qr_bar_on = QCheckBox("Afficher une barre de décompte sur la page du QR code")
        self.qr_bar_on.setChecked(bool(config.get("qr_countdown_enabled")))
        self.qr_secs = QSpinBox(minimum=5, maximum=600, suffix=" s")
        self.qr_secs.setValue(int(config.get("qr_countdown_seconds")))
        f.addRow(self.mail_on)
        f.addRow(self.qr_on)
        f.addRow("Le QR code mène vers", self.qr_source)
        f.addRow(self.qr_bar_on)
        f.addRow("Durée d'affichage du QR code", self.qr_secs)
        f.addRow(muted("Sans barre de décompte, le QR code reste affiché jusqu'à ce que l'invité touche la croix. "
                       "Le QR « local » nécessite que le téléphone soit sur le même réseau que la borne ; "
                       "le QR « cloud » fonctionne partout, avec la version avec cadre."))
        lay.addWidget(box)

        box = QGroupBox("Version sans cadre")
        f = QFormLayout(box)
        self.plain_on = QCheckBox("PARTAGER aussi la photo sans le template (e-mail et QR code local)")
        self.plain_on.setChecked(bool(config.get("export_plain_enabled")))
        f.addRow(self.plain_on)
        f.addRow(muted("Les DEUX versions sont toujours enregistrées dans le dossier de l'événement. Cette option décide "
                       "seulement si la version sans cadre est aussi partagée avec l'invité (jointe au mail, proposée sur la "
                       "page du QR code local). Même format que la version avec cadre, mais la photo occupe toute l'image. "
                       "Jamais utilisée pour l'impression. Sans template, les deux versions seraient identiques : une seule "
                       "est alors créée. Dans le cloud, voir l'onglet Cloud."))
        lay.addWidget(box)

        box = QGroupBox("Écrans")
        f = QFormLayout(box)
        self.thanks_secs = QSpinBox(minimum=2, maximum=60, suffix=" s")
        self.thanks_secs.setValue(int(config.get("thanks_seconds")))
        self.idle_secs = QSpinBox(minimum=0, maximum=3600, suffix=" s")
        self.idle_secs.setSpecialValueText("désactivé")
        self.idle_secs.setValue(int(config.get("idle_timeout_seconds")))
        self.home_btn_on = QCheckBox("Afficher un bouton « Revenir à l'accueil » sur l'écran de remerciement")
        self.home_btn_on.setChecked(bool(config.get("thanks_home_button")))
        f.addRow("Durée de l'écran de remerciement", self.thanks_secs)
        f.addRow(self.home_btn_on)
        f.addRow("Retour à l'accueil après inactivité", self.idle_secs)
        f.addRow(muted("Si plus personne ne touche l'écran, la borne revient seule à l'accueil."))
        lay.addWidget(box)
        lay.addStretch(1)
        QVBoxLayout(self).addWidget(scrolled(content))

    def save(self):
        config.update(
            printing_enabled=self.print_on.isChecked(), printer_name=self.printer.currentData(),
            print_copies_default=self.copies.value(), email_enabled=self.mail_on.isChecked(),
            qrcode_enabled=self.qr_on.isChecked(), qr_source=self.qr_source.currentData(),
            thanks_home_button=self.home_btn_on.isChecked(), qr_countdown_enabled=self.qr_bar_on.isChecked(),
            qr_countdown_seconds=self.qr_secs.value(), export_plain_enabled=self.plain_on.isChecked(),
            thanks_seconds=self.thanks_secs.value(), idle_timeout_seconds=self.idle_secs.value())


# ----------------------------------------------------------------------
# E-mail
# ----------------------------------------------------------------------
class EmailTab(Tab):
    def __init__(self):
        super().__init__()
        content = QWidget()
        lay = QVBoxLayout(content)

        box = QGroupBox("Contenu du message")
        f = QFormLayout(box)
        self.from_name = QLineEdit(config.get("smtp_from_name"))
        self.subject = QLineEdit(config.get("mail_subject"))
        self.body = QPlainTextEdit(config.get("mail_body"))
        self.body.setFixedHeight(px(130))
        f.addRow("Nom de l'expéditeur affiché", self.from_name)
        f.addRow("Objet", self.subject)
        f.addRow("Message", self.body)
        f.addRow(muted("Écrivez {evenement} pour insérer le nom de l'événement (objet et message)."))
        lay.addWidget(box)

        box = QGroupBox("Pied de page (en petit, en gris, à la fin du mail)")
        f = QFormLayout(box)
        self.legal_on = QCheckBox("Mentions légales")
        self.legal_on.setChecked(bool(config.get("mail_legal_enabled")))
        self.legal = QPlainTextEdit(config.get("mail_legal_text"))
        self.legal.setFixedHeight(px(90))
        self.ad_on = QCheckBox("Publicité / message promotionnel")
        self.ad_on.setChecked(bool(config.get("mail_ad_enabled")))
        self.ad = QPlainTextEdit(config.get("mail_ad_text"))
        self.ad.setFixedHeight(px(90))
        f.addRow(self.legal_on)
        f.addRow(self.legal)
        f.addRow(self.ad_on)
        f.addRow(self.ad)
        f.addRow(muted("Les adresses web (https://…) deviennent des liens cliquables."))
        lay.addWidget(box)

        box = QGroupBox("Serveur d'envoi (SMTP)")
        f = QFormLayout(box)
        self.host = QLineEdit(config.get("smtp_host"))
        self.port = QSpinBox(minimum=1, maximum=65535)
        self.port.setValue(int(config.get("smtp_port")))
        self.user = QLineEdit(config.get("smtp_user"))
        self.password = QLineEdit(config.get("smtp_password"))
        self.password.setEchoMode(QLineEdit.Password)
        self.security = QComboBox()
        for label, value in SECURITY_CHOICES:
            self.security.addItem(label, value)
        self.security.setCurrentIndex(max(0, self.security.findData(config.get("smtp_security"))))
        self.tls = QCheckBox()
        self.tls.setChecked(bool(config.get("smtp_use_tls")))
        f.addRow("Serveur SMTP", self.host)
        f.addRow("Port", self.port)
        f.addRow("Utilisateur / adresse", self.user)
        f.addRow("Mot de passe (d'application)", self.password)
        f.addRow("Sécurité de la connexion", self.security)
        f.addRow("Utiliser TLS (mode automatique)", self.tls)
        f.addRow(muted("Le mode doit correspondre au port : 587 → STARTTLS, 465 → SSL (sinon « Connection unexpectedly "
                       "closed: timed out »). Gmail : smtp.gmail.com, port 587 ou 465, avec un mot de passe d'application."))
        self.test_btn = QPushButton("Envoyer un e-mail de test (à l'adresse ci-dessus)")
        self.test_btn.clicked.connect(self._test)
        f.addRow(self.test_btn)
        lay.addWidget(box)
        lay.addStretch(1)
        QVBoxLayout(self).addWidget(scrolled(content))

    def _values(self) -> dict:
        return dict(
            smtp_from_name=self.from_name.text(), mail_subject=self.subject.text(), mail_body=self.body.toPlainText(),
            mail_legal_enabled=self.legal_on.isChecked(), mail_legal_text=self.legal.toPlainText(),
            mail_ad_enabled=self.ad_on.isChecked(), mail_ad_text=self.ad.toPlainText(),
            smtp_host=self.host.text().strip(), smtp_port=self.port.value(), smtp_user=self.user.text().strip(),
            smtp_password=self.password.text(), smtp_security=self.security.currentData(),
            smtp_use_tls=self.tls.isChecked())

    def _test(self):
        """Envoie un mail de test avec les valeurs saisies (sans les enregistrer), contenu et pied de page compris."""
        v = self._values()
        if not v["smtp_user"]:
            QMessageBox.warning(self, "Test e-mail", "Renseignez d'abord l'utilisateur / adresse.")
            return
        footers = ([v["mail_legal_text"]] if v["mail_legal_enabled"] else []) + ([v["mail_ad_text"]] if v["mail_ad_enabled"] else [])
        subject = v["mail_subject"].replace("{evenement}", config.event_name)
        body = v["mail_body"].replace("{evenement}", config.event_name)
        self.test_btn.setEnabled(False)
        self.test_btn.setText("Envoi du test en cours…")

        def finished(title, text, error=False):
            self.test_btn.setEnabled(True)
            self.test_btn.setText("Envoyer un e-mail de test (à l'adresse ci-dessus)")
            (QMessageBox.critical if error else QMessageBox.information)(self, title, text)

        run_async(
            lambda: send_photo_by_email(
                v["smtp_host"], v["smtp_port"], v["smtp_user"], v["smtp_password"], v["smtp_use_tls"],
                v["smtp_from_name"], v["smtp_user"], None, subject=subject, body=body, footers=footers,
                security=v["smtp_security"]),
            lambda _: finished("Test e-mail", f"E-mail de test envoyé à {v['smtp_user']}.\nVérifiez la boîte de réception (et les spams)."),
            lambda msg: finished("Test e-mail", msg, error=True))

    def save(self):
        config.update(**self._values())


# ----------------------------------------------------------------------
# Stickers
# ----------------------------------------------------------------------
class StickersTab(Tab):
    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        self.enabled = QCheckBox("Proposer une page « Stickers » après le choix des effets")
        self.enabled.setChecked(bool(config.get("stickers_enabled")))
        lay.addWidget(self.enabled)
        lay.addWidget(muted(
            "Les stickers (PNG avec fond transparent, ou SVG) sont PROPRES À CET ÉVÉNEMENT : ils sont exportés, copiés et "
            "supprimés avec lui. La bibliothèque partagée (dossier « library ») permet de réutiliser des stickers d'un "
            "événement à l'autre. Les invités peuvent les déplacer, agrandir, faire tourner et retourner sur l'écran tactile."))
        self.count = QLabel()
        lay.addWidget(self.count)

        self.list = QListWidget()
        self.list.setViewMode(QListWidget.IconMode)
        self.list.setResizeMode(QListWidget.Adjust)
        self.list.setMovement(QListWidget.Static)
        self.list.setIconSize(QSize(px(86), px(86)))
        self.list.setGridSize(QSize(px(150), px(130)))
        self.list.setWordWrap(True)
        lay.addWidget(self.list, 1)

        for row_buttons in ((("➕  Importer des fichiers…", self._import, "accent"),
                             ("📚  Ajouter depuis la bibliothèque…", self._from_library, None),
                             ("↗  Copier le sticker choisi dans la bibliothèque", self._to_library, None)),
                            (("🗑  Supprimer le sticker choisi", self._delete, "danger"),
                             ("📂  Dossier de l'événement", self._open_folder, None),
                             ("📂  Bibliothèque", self._open_library, None))):
            row = QHBoxLayout()
            for text, handler, flag in row_buttons:
                btn = QPushButton(text)
                if flag:
                    btn.setProperty(flag, True)
                btn.clicked.connect(handler)
                row.addWidget(btn)
            row.addStretch(1)
            lay.addLayout(row)
        self.refresh()

    def refresh(self):
        self.list.clear()
        for path in list_stickers():
            asset = get_asset(path)
            if not asset.valid:
                continue
            item = QListWidgetItem(QIcon(asset.thumbnail(px(86))), os.path.splitext(os.path.basename(path))[0].replace("_", " "))
            item.setData(Qt.UserRole, path)
            item.setTextAlignment(Qt.AlignHCenter)
            self.list.addItem(item)
        n = self.list.count()
        self.count.setText(f"{n} sticker{'s' if n > 1 else ''} dans cet événement"
                           + ("  —  la page Stickers sera ignorée tant qu'il n'y en a aucun." if n == 0 else ""))

    def _import(self):
        files, _ = QFileDialog.getOpenFileNames(self, "Importer des stickers", "", "Stickers (*.png *.svg)")
        bad = []
        for src in files:
            dest = copy_unique(src, config.stickers_dir())
            if not get_asset(dest).valid:
                os.remove(dest)
                bad.append(os.path.basename(src))
        if bad:
            QMessageBox.warning(self, "Stickers", "Fichiers illisibles, non importés :\n" + "\n".join(bad))
        self.refresh()

    def _from_library(self):
        dlg = LibraryPicker(self, "Bibliothèque de stickers", LIBRARY_STICKERS, multi=True)
        if dlg.exec() == QDialog.Accepted:
            for path in dlg.paths():
                copy_unique(path, config.stickers_dir())
            self.refresh()

    def _to_library(self):
        item = self.list.currentItem()
        if not item:
            QMessageBox.information(self, "Stickers", "Choisissez d'abord un sticker dans la liste.")
            return
        copy_unique(item.data(Qt.UserRole), LIBRARY_STICKERS)
        QMessageBox.information(self, "Stickers", f"« {item.text()} » est maintenant dans la bibliothèque partagée.")

    def _delete(self):
        item = self.list.currentItem()
        if item and QMessageBox.question(self, "Supprimer", f"Retirer « {item.text()} » de cet événement ?\n"
                                         "(la bibliothèque partagée n'est pas touchée)") == QMessageBox.Yes:
            os.remove(item.data(Qt.UserRole))
            self.refresh()

    def _open_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(config.stickers_dir()))

    def _open_library(self):
        os.makedirs(LIBRARY_STICKERS, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(LIBRARY_STICKERS))

    def save(self):
        config.update(stickers_enabled=self.enabled.isChecked())


# ----------------------------------------------------------------------
# Cloud
# ----------------------------------------------------------------------
class LinkDialog(QDialog):
    def __init__(self, parent, title: str, text: str, link: str):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(px(620))
        lay = QVBoxLayout(self)
        lay.addWidget(muted(text))
        self.edit = QLineEdit(link)
        self.edit.setReadOnly(True)
        lay.addWidget(self.edit)
        row = QHBoxLayout()
        copy = QPushButton("Copier le lien")
        copy.setProperty("accent", True)
        copy.clicked.connect(lambda: (QApplication.clipboard().setText(link), copy.setText("✓ Copié")))
        close = QPushButton("Fermer")
        close.clicked.connect(self.accept)
        row.addStretch(1)
        row.addWidget(copy)
        row.addWidget(close)
        lay.addLayout(row)


class CloudTab(Tab):
    def __init__(self, uploader=None):
        super().__init__()
        self.uploader = uploader
        content = QWidget()
        lay = QVBoxLayout(content)

        self.enabled = QCheckBox("Envoyer les photos de cet événement dans le cloud")
        self.enabled.setChecked(bool(config.get("cloud_enabled")))
        lay.addWidget(self.enabled)
        lay.addWidget(muted(
            "Chaque photo est envoyée en arrière-plan (la borne ne ralentit jamais). Sans Internet, l'envoi est repris "
            "automatiquement dès que la connexion revient. L'invité peut récupérer sa photo par QR code depuis n'importe où "
            "(à choisir dans l'onglet Partage). En fin de soirée, partagez le dossier complet à l'organisateur avec le bouton "
            "ci-dessous."))

        box = QGroupBox("Service")
        f = QFormLayout(box)
        self.provider = QComboBox()
        self.provider.addItem("Nextcloud (connexion directe)", "nextcloud")
        self.provider.addItem("Google Drive, Dropbox, OneDrive, Box… (via rclone)", "rclone")
        self.provider.setCurrentIndex(max(0, self.provider.findData(config.get("cloud_provider"))))
        f.addRow("Service", self.provider)
        lay.addWidget(box)

        self.nc_box = QGroupBox("Nextcloud")
        f = QFormLayout(self.nc_box)
        self.nc_url = QLineEdit(config.get("nc_url"))
        self.nc_url.setPlaceholderText("https://cloud.exemple.fr")
        self.nc_user = QLineEdit(config.get("nc_user"))
        self.nc_pwd = QLineEdit(config.get("nc_password"))
        self.nc_pwd.setEchoMode(QLineEdit.Password)
        self.nc_folder = QLineEdit(config.get("nc_folder"))
        f.addRow("Adresse du serveur", self.nc_url)
        f.addRow("Utilisateur", self.nc_user)
        f.addRow("Mot de passe d'application", self.nc_pwd)
        f.addRow("Dossier racine", self.nc_folder)
        f.addRow(muted("Créez un mot de passe d'application dans Nextcloud : Paramètres > Sécurité > Appareils et sessions. "
                       "N'utilisez pas votre mot de passe habituel. Le partage par lien public doit être autorisé sur le serveur."))
        lay.addWidget(self.nc_box)

        self.rc_box = QGroupBox("rclone (Google Drive, Dropbox, OneDrive…)")
        f = QFormLayout(self.rc_box)
        self.rc_remote = QLineEdit(config.get("rclone_remote"))
        self.rc_remote.setPlaceholderText("gdrive:Photobooth")
        self.rc_path = QLineEdit(config.get("rclone_path"))
        self.rc_path.setPlaceholderText("(vide : rclone est cherché automatiquement)")
        f.addRow("Remote rclone", self.rc_remote)
        f.addRow("Chemin de rclone", self.rc_path)
        f.addRow(muted("1) Installez rclone (rclone.org/install).  2) Dans un terminal : « rclone config » → New remote → "
                       "nom « gdrive », type « drive » (ou dropbox, onedrive…) → connectez-vous dans le navigateur.  "
                       "3) Indiquez ici « gdrive:Photobooth » (nom du remote, puis le dossier à utiliser). "
                       "Les liens publics fonctionnent avec Drive, Dropbox, OneDrive, Box, pCloud, Mega…"))
        lay.addWidget(self.rc_box)

        box = QGroupBox("Options")
        f = QFormLayout(box)
        self.plain = QCheckBox("Envoyer aussi les versions sans cadre (dossier « Sans cadre »), pour l'organisateur")
        self.plain.setChecked(bool(config.get("cloud_upload_plain")))
        f.addRow(self.plain)
        f.addRow(muted("Le lien du QR code mène toujours à la version AVEC cadre. Dans le cloud, les photos sont rangées dans "
                       "un dossier au nom de l'événement."))
        lay.addWidget(box)

        box = QGroupBox("Actions")
        v = QVBoxLayout(box)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        v.addWidget(self.status)
        row = QHBoxLayout()
        self.test_btn = QPushButton("Tester la connexion")
        self.test_btn.clicked.connect(self._test)
        self.link_btn = QPushButton("🔗  Lien du dossier complet de l'événement")
        self.link_btn.clicked.connect(self._folder_link)
        self.retry_btn = QPushButton("↻  Relancer les envois en attente")
        self.retry_btn.clicked.connect(self._retry)
        for b in (self.test_btn, self.link_btn, self.retry_btn):
            row.addWidget(b)
        v.addLayout(row)
        lay.addWidget(box)
        lay.addStretch(1)
        QVBoxLayout(self).addWidget(scrolled(content))

        self.provider.currentIndexChanged.connect(self._sync)
        self._sync()
        self._update_pending()

    def _sync(self, *_):
        nextcloud = self.provider.currentData() == "nextcloud"
        self.nc_box.setVisible(nextcloud)
        self.rc_box.setVisible(not nextcloud)

    def _update_pending(self):
        n = database.get_stats(config.event_id)["cloud_pending"]
        self.status.setText(f"{n} photo(s) en attente d'envoi." if n else "Aucune photo en attente d'envoi.")

    def _values(self) -> dict:
        return dict(
            cloud_enabled=self.enabled.isChecked(), cloud_provider=self.provider.currentData(),
            nc_url=self.nc_url.text().strip(), nc_user=self.nc_user.text().strip(), nc_password=self.nc_pwd.text(),
            nc_folder=self.nc_folder.text().strip() or "Photobooth", rclone_remote=self.rc_remote.text().strip(),
            rclone_path=self.rc_path.text().strip(), cloud_upload_plain=self.plain.isChecked())

    def _settings(self) -> dict:
        return {**config.event_settings(config.event_id), **self._values()}

    def _busy(self, on: bool, text: str = ""):
        for b in (self.test_btn, self.link_btn, self.retry_btn):
            b.setEnabled(not on)
        if on:
            self.status.setText(text)

    def _test(self):
        settings = self._settings()
        self._busy(True, "Test de la connexion…")

        def done(message):
            self._busy(False)
            self._update_pending()
            QMessageBox.information(self, "Cloud", message)

        def failed(message):
            self._busy(False)
            self._update_pending()
            QMessageBox.critical(self, "Cloud", message)

        run_async(lambda: make_provider(settings).test(), done, failed)

    def _folder_link(self):
        settings = self._settings()
        folder = settings.get("cloud_folder") or config.event_folder
        self._busy(True, "Création du lien…")

        def job():
            provider = make_provider(settings)
            provider.ensure_folder(folder)
            return provider.share_link(folder)

        def done(link):
            self._busy(False)
            self._update_pending()
            if not config.get("cloud_folder"):
                config.update(cloud_folder=folder)               # on fige le nom du dossier cloud de l'événement
            LinkDialog(self, "Dossier de l'événement",
                       "Ce lien donne accès à TOUTES les photos de l'événement (lecture seule). "
                       "Envoyez-le à l'organisateur :", link).exec()

        def failed(message):
            self._busy(False)
            self._update_pending()
            QMessageBox.critical(self, "Cloud", message)

        run_async(job, done, failed)

    def _retry(self):
        if self.uploader is None:
            QMessageBox.information(self, "Cloud", "Le module d'envoi n'est pas actif.")
            return
        config.update(**self._values())                          # utilise les réglages saisis
        self.uploader.retry_all_now()
        self.status.setText("Envois relancés en arrière-plan…")

    def save(self):
        config.update(**self._values())


# ----------------------------------------------------------------------
# Général (commun à tous les événements)
# ----------------------------------------------------------------------
DCC_CHECKLIST = (
    "À vérifier, dans l'ordre :\n"
    "1. « digiCamControl Stable Version » est installé et OUVERT (vous pouvez le réduire).\n"
    "2. Le Nikon est allumé, relié en USB directement au PC (sans hub) et apparaît dans digiCamControl.\n"
    "3. Dans digiCamControl : menu en haut à droite > Settings > Webserver : cochez « Use web server » et "
    "« Allow interaction via web server », puis redémarrez digiCamControl (recommandé : plus rapide et plus fiable).\n"
    "4. Qualité d'image de l'appareil sur JPEG (pas RAW seul) ; transfert de digiCamControl sur « PC ».\n"
    "5. Aucun autre logiciel Nikon ouvert (Nikon Transfer, ViewNX, Camera Control Pro).\n"
    "6. Inutile d'ouvrir « Live View » : il n'est pas nécessaire pour prendre des photos.")


class CameraTestDialog(QDialog):
    """Résultat du test de l'appareil photo : diagnostic + photo de test."""

    def __init__(self, parent, result: dict, backend_name: str):
        super().__init__(parent)
        self.setWindowTitle("Test de l'appareil photo")
        self.setMinimumWidth(px(720))
        self._path = result.get("path")
        lay = QVBoxLayout(self)
        ok = result["ok"]
        title = QLabel("✓  L'appareil photo fonctionne" if ok else "✗  L'appareil photo ne répond pas")
        font = QFont()
        font.setPixelSize(px(24))
        font.setBold(True)
        title.setFont(font)
        title.setStyleSheet("color: " + ("#5ee08a" if ok else "#ff8a9b"))
        lay.addWidget(title)

        if ok:
            kb = result["bytes"] / 1_000_000
            w, h = result["size"]
            lay.addWidget(QLabel(f"Photo reçue en {result['seconds']:.1f} s  —  {w} × {h} px, {kb:.1f} Mo."))
            if result["seconds"] > 8:
                lay.addWidget(muted("C'est lent : si digiCamControl est fermé, ouvrez-le et activez son serveur web."))
            pix = QPixmap(self._path)
            if not pix.isNull():
                img = QLabel()
                img.setPixmap(pix.scaledToWidth(px(520), Qt.SmoothTransformation))
                img.setAlignment(Qt.AlignCenter)
                lay.addWidget(img)
        else:
            err = QLabel(result["error"])
            err.setWordWrap(True)
            lay.addWidget(err)
        if result.get("report"):
            rep = QLabel("\n".join(result["report"]))
            rep.setWordWrap(True)
            rep.setProperty("muted", True)
            lay.addWidget(rep)
        if not ok and backend_name == "digicamcontrol":
            lay.addWidget(muted(DCC_CHECKLIST))
        close = QPushButton("Fermer")
        close.setProperty("accent", True)
        close.clicked.connect(self.accept)
        lay.addWidget(close, alignment=Qt.AlignRight)

    def showEvent(self, event):
        super().showEvent(event)
        # Les textes qui passent à la ligne ne donnent leur vraie hauteur qu'une fois la largeur connue
        needed = self.layout().totalHeightForWidth(self.width())
        if needed > self.height():
            self.resize(self.width(), min(needed, int(self.screen().availableGeometry().height() * 0.92)))

    def done(self, result):
        if self._path and os.path.exists(self._path):
            try:
                os.remove(self._path)
            except OSError:
                pass
        super().done(result)


class LiveViewTestDialog(QDialog):
    """Montre l'aperçu en direct pendant quelques secondes, puis dit s'il est utilisable."""
    DURATION = 8.0

    def __init__(self, parent, cam, rotation: int = 0):
        super().__init__(parent)
        self.cam, self.rotation = cam, rotation
        self.setWindowTitle("Test de l'aperçu en direct")
        self.setMinimumWidth(px(720))
        lay = QVBoxLayout(self)
        self.title = QLabel("Démarrage de l'aperçu… (jusqu'à 10 s)")
        font = QFont()
        font.setPixelSize(px(24))
        font.setBold(True)
        self.title.setFont(font)
        lay.addWidget(self.title)
        self.view = QLabel()
        self.view.setFixedSize(px(660), px(440))
        self.view.setAlignment(Qt.AlignCenter)
        self.view.setStyleSheet("background: #08080f; border-radius: 12px;")
        lay.addWidget(self.view, alignment=Qt.AlignHCenter)
        self.info = muted("")
        lay.addWidget(self.info)
        close = QPushButton("Fermer")
        close.setProperty("accent", True)
        close.clicked.connect(self.accept)
        lay.addWidget(close, alignment=Qt.AlignRight)

        self._frames, self._first, self._last, self._size = 0, None, None, None
        self._t_start, self._t_live = time.monotonic(), time.monotonic()
        self._finished = False
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._poll)
        run_async(self._start_job, self._on_started, lambda _msg: self._on_started(False))

    def _start_job(self):
        self.cam.connect()
        return self.cam.start_live_view()

    def _on_started(self, ok):
        if self._finished:
            return
        if not ok:
            self._finish(False)
            return
        self._t_live = time.monotonic()
        self.title.setText("Aperçu en cours…")
        self._timer.start(50)

    def _poll(self):
        frame = self.cam.get_live_preview_frame()
        if frame is not None and frame is not self._last:
            self._last = frame
            self._frames += 1
            if self._first is None:
                self._first = time.monotonic() - self._t_start
            img = QImage.fromData(frame)
            if not img.isNull():
                if self.rotation:
                    img = img.transformed(QTransform().rotate(self.rotation))
                self._size = img.size()
                self.view.setPixmap(QPixmap.fromImage(img).scaled(self.view.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        if time.monotonic() - self._t_live >= self.DURATION:
            self._finish(True)

    def _finish(self, started: bool):
        if self._finished:
            return
        self._finished = True
        self._timer.stop()
        elapsed = max(time.monotonic() - self._t_live, 0.1)
        self._fps = self._frames / elapsed
        if started and self._frames > 3:
            self.title.setText("Aperçu OK — prise d'une photo de test…")
            run_async(self._photo_job, self._on_photo, lambda m: self._on_photo({"ok": False, "error": m}))
            return
        run_async(self.cam.stop_live_view, None, lambda _m: None)
        if started:
            self.title.setText("✗  L'aperçu démarre, mais les images sont trop rares")
            self.title.setStyleSheet("color: #ff8a9b")
            self.info.setText((self.cam.live_error or "Le flux de Live View s'interrompt.") +
                              "\nEssayez de décocher « Réduire la fenêtre Live View », et fermez les autres logiciels Nikon.")
        else:
            self.title.setText("✗  L'aperçu en direct ne démarre pas")
            self.title.setStyleSheet("color: #ff8a9b")
            self.info.setText((self.cam.live_error or "digiCamControl n'a pas répondu.") +
                              "\n\nÀ vérifier : digiCamControl ouvert avec son serveur web activé (Settings > Webserver), "
                              "Nikon allumé, objectif non bouché, et aucun autre logiciel Nikon ouvert. "
                              "Vous pouvez continuer à utiliser la borne sans aperçu : seul le compte à rebours s'affichera.")

    def _photo_job(self):
        """Photo de test PENDANT l'aperçu, exactement comme en situation réelle."""
        dest = os.path.join(tempfile.gettempdir(), f"photobooth_lvtest_{int(time.time() * 1000)}.jpg")
        t0 = time.monotonic()
        try:
            path = self.cam.capture(dest)
            result = {"ok": True, "seconds": time.monotonic() - t0, "method": getattr(self.cam, "last_capture_method", "")}
            os.remove(path)
            return result
        except Exception as exc:                                       # noqa: BLE001
            return {"ok": False, "error": str(exc)}
        finally:
            self.cam.stop_live_view()

    def _on_photo(self, photo: dict):
        w, h = (self._size.width(), self._size.height()) if self._size else (0, 0)
        lines = [f"Première image après {self._first:.1f} s  —  environ {self._fps:.0f} images/s  —  {w} × {h} px."
                 + ("" if self._fps >= 6 else "  C'est saccadé : fermez les autres logiciels qui utilisent l'appareil.")]
        notes = list(getattr(self.cam, "live_notes", []))
        if notes:
            lines.append("Affichage : " + "   ".join(notes))
        if any(n.startswith("✗") for n in notes):
            lines.append("Si le carré vert reste visible : dans la fenêtre Live View de digiCamControl, décochez « Show focus "
                         "rectangle » et cochez « No processing » (réglage mémorisé ensuite).")
            raw = getattr(self.cam, "live_props_raw", "")
            if raw:
                lines.append("Réglages reçus de digiCamControl (à me transmettre si besoin) : " + raw.replace("\n", " | ")[:300])
        good = photo["ok"]
        if good and photo["method"] == "live":
            lines.append(f"✓ Photo prise SANS quitter l'aperçu en {photo['seconds']:.1f} s : le miroir ne bouge qu'à l'ouverture "
                         "et à la fermeture de l'aperçu.")
        elif good:
            lines.append(f"⚠ Photo prise en {photo['seconds']:.1f} s, mais en COUPANT l'aperçu : cet appareil ne photographie pas "
                         "en Live View, d'où des bruits de miroir supplémentaires. Décochez « sans quitter l'aperçu » pour "
                         "supprimer l'essai qui rallonge la 1re photo.")
        else:
            lines.append("✗ La photo de test a échoué : " + photo["error"])
        if not good:
            self.title.setText("⚠  L'aperçu fonctionne, mais pas la photo")
            self.title.setStyleSheet("color: #ff8a9b")
        elif photo["method"] != "live":
            self.title.setText("⚠  L'aperçu fonctionne, mais la photo coupe l'aperçu")
            self.title.setStyleSheet("color: #ffb347")
        else:
            self.title.setText("✓  L'aperçu en direct fonctionne")
            self.title.setStyleSheet("color: #5ee08a")
        self.info.setText("\n".join(lines))
        needed = self.layout().totalHeightForWidth(self.width())
        if needed > self.height():
            self.resize(self.width(), needed)

    def done(self, result):
        self._finished = True
        self._timer.stop()
        cam = self.cam
        run_async(lambda: (cam.stop_live_view(), cam.disconnect()), None, lambda _m: None)
        super().done(result)


class GeneralTab(Tab):
    def __init__(self):
        super().__init__()
        form = QFormLayout(self)
        form.addRow(muted("Ces réglages sont communs à TOUS les événements."))
        self.pin = QLineEdit(str(config.get("admin_pin")))
        self.pin.setValidator(QRegularExpressionValidator(QRegularExpression(r"\d{0,8}")))
        form.addRow("Code PIN administrateur (4 à 8 chiffres)", self.pin)

        self.backend = QComboBox()
        for label, value in (("Webcam de l'ordinateur (test)", "webcam"), ("Nikon via digiCamControl (Windows)", "digicamcontrol"),
                             ("Appareil via gphoto2 (Linux)", "gphoto2")):
            self.backend.addItem(label, value)
        self.backend.setCurrentIndex(max(0, self.backend.findData(config.get("camera_backend"))))
        self.device = QSpinBox(minimum=0, maximum=10)
        self.device.setValue(int(config.get("camera_device_index")))
        form.addRow("Appareil photo", self.backend)
        form.addRow("Numéro de la webcam (si webcam)", self.device)

        box = QGroupBox("digiCamControl (Nikon sous Windows)")
        f = QFormLayout(box)
        self.dcc_dir = QLineEdit(config.get("digicamcontrol_dir"))
        self.dcc_dir.setPlaceholderText("(vide : détecté automatiquement)")
        browse = QPushButton("Parcourir…")
        browse.clicked.connect(self._browse_dcc)
        dir_row = QHBoxLayout()
        dir_row.addWidget(self.dcc_dir, 1)
        dir_row.addWidget(browse)
        self.dcc_host = QLineEdit(config.get("digicamcontrol_host"))
        self.dcc_auto = QCheckBox("Lancer digiCamControl automatiquement avec la borne (s'il est fermé)")
        self.dcc_auto.setChecked(bool(config.get("digicamcontrol_autostart")))
        self.dcc_install_btn = QPushButton("⬇  Télécharger et installer digiCamControl")
        self.dcc_install_btn.clicked.connect(self._install_dcc)
        self.dcc_web_btn = QPushButton("Activer le serveur web de digiCamControl")
        self.dcc_web_btn.clicked.connect(self._enable_dcc_web)
        self.dcc_af = QCheckBox("Faire la mise au point automatique avant chaque photo")
        self.dcc_af.setChecked(bool(config.get("digicamcontrol_autofocus")))
        self.lv_on = QCheckBox("Aperçu en direct du Nikon pendant le compte à rebours (Live View)")
        self.lv_on.setChecked(bool(config.get("live_view_enabled")))
        self.lv_rot = QComboBox()
        for label, value in (("Aucune (appareil à l'horizontale)", 0), ("90° vers la droite", 90),
                             ("180°", 180), ("90° vers la gauche", 270)):
            self.lv_rot.addItem(label, value)
        self.lv_rot.setCurrentIndex(max(0, self.lv_rot.findData(int(config.get("live_view_rotation")))))
        self.lv_min = QCheckBox("Réduire la fenêtre Live View de digiCamControl (seulement si elle gêne)")
        self.lv_min.setChecked(bool(config.get("live_view_minimize")))
        self.lv_keep = QCheckBox("Prendre la photo SANS quitter l'aperçu (moins de bruits de miroir)")
        self.lv_keep.setChecked(bool(config.get("live_view_keep_on_capture")))
        self.lv_clean = QCheckBox("Masquer le carré vert de mise au point et les incrustations")
        self.lv_clean.setChecked(bool(config.get("live_view_clean")))
        self.lv_enhance = QCheckBox("Améliorer la netteté de l'aperçu (agrandissement et affinage)")
        self.lv_enhance.setChecked(bool(config.get("live_view_enhance")))
        self.lv_warm = QCheckBox("Garder l'aperçu allumé entre deux invités")
        self.lv_warm.setChecked(bool(config.get("live_view_keep_warm")))
        self.lv_warm_min = QSpinBox(minimum=1, maximum=30, suffix=" min")
        self.lv_warm_min.setValue(int(config.get("live_view_warm_minutes")))
        self.lv_test_btn = QPushButton("▶  Tester l'aperçu en direct (prend aussi une photo de test)")
        self.lv_test_btn.clicked.connect(self._test_live_view)
        f.addRow("Dossier d'installation", dir_row)
        f.addRow("Adresse du serveur web", self.dcc_host)
        f.addRow(self.dcc_install_btn)
        f.addRow(self.dcc_auto)
        f.addRow(self.dcc_web_btn)
        f.addRow(self.dcc_af)
        f.addRow(self.lv_on)
        f.addRow("Rotation de l'aperçu", self.lv_rot)
        f.addRow(self.lv_min)
        f.addRow(self.lv_keep)
        f.addRow(self.lv_clean)
        f.addRow(self.lv_enhance)
        f.addRow(self.lv_warm)
        f.addRow("…pendant au plus", self.lv_warm_min)
        f.addRow(self.lv_test_btn)
        f.addRow(muted("L'aperçu en direct exige le serveur web de digiCamControl. Le « clac » que l'on entend à l'ouverture et "
                       "à la fermeture de l'aperçu est le MIROIR du reflex (il se relève pour le Live View), pas une photo. "
                       "En prenant la photo sans quitter l'aperçu, le miroir ne bouge qu'à l'ouverture et à la fermeture ; "
                       "« garder l'aperçu allumé » supprime même ces bruits entre deux invités (à utiliser avec "
                       "modération : l'appareil chauffe et consomme plus). Si l'appareil ne sait pas photographier en "
                       "Live View, le logiciel le détecte tout seul et revient à l'ancienne méthode. Testez avant l'événement !"))
        f.addRow(muted(
            "Installez « digiCamControl Stable Version » (digicamcontrol.com/download), pas « Virtual Webcam ». "
            "Laissez-le OUVERT (réduit) et activez son serveur web : menu en haut à droite > Settings > Webserver > "
            "« Use web server » + « Allow interaction via web server », puis redémarrez-le. "
            "Décochez l'autofocus si l'appareil refuse de déclencher faute de mise au point (objectif en MF)."))
        form.addRow(box)

        self.cam_test_btn = QPushButton("📷  Tester l'appareil photo (prend une photo de test)")
        self.cam_test_btn.setProperty("accent", True)
        self.cam_test_btn.clicked.connect(self._test_camera)
        form.addRow(self.cam_test_btn)

        row = QHBoxLayout()
        data_btn = QPushButton("📂  Ouvrir le dossier des données (photos, événements, bibliothèque)")
        data_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(paths.DATA_DIR)))
        row.addWidget(data_btn)
        form.addRow(muted(f"Photobooth {__version__}  —  données : {paths.DATA_DIR}"))
        form.addRow(row)
        self.start_fs = QCheckBox("Démarrer le logiciel en plein écran")
        self.start_fs.setChecked(bool(config.get("start_fullscreen")))
        form.addRow(self.start_fs)
        form.addRow(muted("Pour revenir en plein écran à tout moment : bouton « Plein écran » en bas de cette fenêtre, ou touche F11."))

        self.gallery_on = QCheckBox("Activer le serveur web du QR code")
        self.gallery_on.setChecked(bool(config.get("gallery_enabled")))
        self.port = QSpinBox(minimum=1024, maximum=65535)
        self.port.setValue(int(config.get("gallery_http_port")))
        form.addRow(self.gallery_on)
        form.addRow("Port du serveur web", self.port)
        form.addRow(muted("Le serveur web et son port ne sont pris en compte qu'au prochain démarrage du logiciel. "
                          "Le changement d'appareil photo, lui, s'applique à la fermeture de cette fenêtre."))

    def _install_dcc(self):
        """Télécharge l'installeur officiel de digiCamControl (internet requis, ~90 Mo) et le lance."""
        label = self.dcc_install_btn.text()
        self.dcc_install_btn.setEnabled(False)
        self.dcc_install_btn.setText("Téléchargement en cours… (~90 Mo)")

        def job():
            return digicam_install.run_installer(digicam_install.download())

        def restore():
            self.dcc_install_btn.setEnabled(True)
            self.dcc_install_btn.setText(label)

        def done(launched):
            restore()
            QMessageBox.information(
                self, "digiCamControl",
                "L'installation de digiCamControl est lancée : acceptez la demande d'autorisation de Windows et attendez "
                "la fin. Ensuite, cliquez sur « Tester l'appareil photo »." if launched else
                "Le téléchargement a réussi, mais l'installeur n'a pas pu être lancé (autorisation refusée ?). "
                "Il est dans le dossier temporaire de Windows : digiCamControlsetup.exe.")

        def failed(message):
            restore()
            QMessageBox.warning(self, "digiCamControl", f"{message}\n\nLa page officielle de téléchargement va s'ouvrir dans "
                                "votre navigateur : installez digiCamControl « Stable Version », puis revenez ici.")
            QDesktopServices.openUrl(QUrl(digicam_install.DOWNLOAD_PAGE))

        run_async(job, done, failed)

    def _enable_dcc_web(self):
        """Active « Use web server » dans les réglages de digiCamControl (fermé). Au mieux : sinon, geste manuel."""
        from camera.digicamcontrol import DigiCamControlBackend
        if DigiCamControlBackend._is_running():
            QMessageBox.information(self, "digiCamControl", "digiCamControl est ouvert : fermez-le d'abord (il réécrit ses réglages en "
                                    "se fermant), puis recliquez. Il sera relancé automatiquement avec la borne.")
            return
        result = digicam_setup.enable_web_server()
        QMessageBox.information(self, "digiCamControl", {
            "enabled": "Serveur web activé dans les réglages de digiCamControl. Il prendra effet au prochain lancement.",
            "already": "Le serveur web de digiCamControl est déjà activé.",
            "unknown": "Les réglages de digiCamControl n'ont pas été trouvés (il n'a peut-être jamais été lancé). Ouvrez-le une fois, "
                       "puis : menu en haut à droite > Settings > Webserver > cochez « Use web server » et "
                       "« Allow interaction via web server », et redémarrez-le."}[result])

    def _browse_dcc(self):
        path = QFileDialog.getExistingDirectory(self, "Dossier d'installation de digiCamControl", self.dcc_dir.text() or "")
        if path:
            self.dcc_dir.setText(path)

    def _test_live_view(self):
        """Ouvre une fenêtre qui montre l'aperçu en direct (avec les réglages saisis, non enregistrés)."""
        if self.backend.currentData() != "digicamcontrol":
            QMessageBox.information(self, "Aperçu en direct", "L'aperçu en direct de l'appareil photo concerne digiCamControl "
                                    "(Nikon). Avec la webcam, l'aperçu est déjà automatique.")
            return
        from camera import create_camera_backend
        cam = create_camera_backend("digicamcontrol", 0, host=self.dcc_host.text().strip(), install_dir=self.dcc_dir.text().strip(),
                                    autofocus=self.dcc_af.isChecked(), live_view=True, minimize_live_view=self.lv_min.isChecked(),
                                    live_capture=self.lv_keep.isChecked(), live_clean=self.lv_clean.isChecked(),
                                    live_enhance=self.lv_enhance.isChecked())
        LiveViewTestDialog(self, cam, self.lv_rot.currentData()).exec()

    def _test_camera(self):
        """Connecte l'appareil avec les réglages saisis (sans les enregistrer) et prend une photo de test."""
        name, index = self.backend.currentData(), self.device.value()
        options = dict(host=self.dcc_host.text().strip(), install_dir=self.dcc_dir.text().strip(),
                       autofocus=self.dcc_af.isChecked())
        kiosk = self.window().parent()
        shared = getattr(kiosk, "camera", None) if name != "digicamcontrol" else None   # webcam : une seule ouverture possible
        self.cam_test_btn.setEnabled(False)
        self.cam_test_btn.setText("Test en cours… (jusqu'à 40 s)")

        def job():
            from camera import create_camera_backend
            from camera.base import CameraError
            cam = shared or create_camera_backend(name, index, **options)
            report = []
            try:
                cam.connect()
                report = cam.status_report() if hasattr(cam, "status_report") else []
                dest = os.path.join(tempfile.gettempdir(), f"photobooth_test_{int(time.time() * 1000)}.jpg")
                t0 = time.monotonic()
                path = cam.capture(dest)
                seconds = time.monotonic() - t0
                from PIL import Image
                with Image.open(path) as im:
                    size = im.size
                return {"ok": True, "path": path, "seconds": seconds, "size": size,
                        "bytes": os.path.getsize(path), "report": report}
            except (CameraError, OSError) as exc:
                if not report and hasattr(cam, "status_report"):
                    try:
                        report = cam.status_report()
                    except Exception:                                  # noqa: BLE001
                        pass
                return {"ok": False, "error": str(exc), "report": report}
            finally:
                if shared is None:
                    cam.disconnect()

        def finished(result):
            self.cam_test_btn.setEnabled(True)
            self.cam_test_btn.setText("📷  Tester l'appareil photo (prend une photo de test)")
            CameraTestDialog(self, result, name).exec()

        run_async(job, finished, lambda msg: finished({"ok": False, "error": msg, "report": []}))

    def save(self):
        if len(self.pin.text()) < 4:
            return "Le code PIN doit contenir entre 4 et 8 chiffres."
        config.update(admin_pin=self.pin.text(), camera_backend=self.backend.currentData(),
                      camera_device_index=self.device.value(), digicamcontrol_dir=self.dcc_dir.text().strip(),
                      digicamcontrol_host=self.dcc_host.text().strip() or "http://127.0.0.1:5513",
                      digicamcontrol_autofocus=self.dcc_af.isChecked(), digicamcontrol_autostart=self.dcc_auto.isChecked(),
                      live_view_enabled=self.lv_on.isChecked(), live_view_rotation=self.lv_rot.currentData(),
                      live_view_minimize=self.lv_min.isChecked(), live_view_keep_on_capture=self.lv_keep.isChecked(),
                      live_view_clean=self.lv_clean.isChecked(), live_view_enhance=self.lv_enhance.isChecked(),
                      live_view_keep_warm=self.lv_warm.isChecked(), live_view_warm_minutes=self.lv_warm_min.value(), start_fullscreen=self.start_fs.isChecked(), gallery_enabled=self.gallery_on.isChecked(),
                      gallery_http_port=self.port.value())


# ----------------------------------------------------------------------
# Statistiques
# ----------------------------------------------------------------------
class StatsTab(Tab):
    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        self.label = QLabel()
        self.label.setTextFormat(Qt.RichText)
        lay.addWidget(self.label)
        open_btn = QPushButton("📂  Ouvrir le dossier des photos de cet événement")
        open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(config.photos_dir())))
        lay.addWidget(open_btn, alignment=Qt.AlignLeft)
        lay.addStretch(1)
        self.refresh()

    def refresh(self):
        s = database.get_stats(config.event_id)
        rows = "".join(
            f"<tr><td>{e['name']}</td><td align='right'>&nbsp;&nbsp;{database.get_stats(e['id'])['total_photos']} photos</td></tr>"
            for e in config.events())
        self.label.setText(
            f"<h3>« {config.event_name} »</h3>"
            f"<p>Photos prises : <b>{s['total_photos']}</b><br>E-mails envoyés : <b>{s['total_emails']}</b><br>"
            f"Copies imprimées : <b>{s['total_prints']}</b><br>Photos en attente d'envoi dans le cloud : <b>{s['cloud_pending']}</b></p>"
            f"<p>Dossier : gallery/{config.event_folder}/</p><h4>Tous les événements</h4><table>{rows}</table>")


# ----------------------------------------------------------------------
# Code PIN (secours, si la fenêtre est ouverte sans pavé tactile)
# ----------------------------------------------------------------------
class PinDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Code administrateur")
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Entrez le code PIN :"))
        self.pin_input = QLineEdit()
        self.pin_input.setEchoMode(QLineEdit.Password)
        lay.addWidget(self.pin_input)
        ok = QPushButton("Valider")
        ok.clicked.connect(self.accept)
        lay.addWidget(ok)

    def entered_pin(self) -> str:
        return self.pin_input.text()


# ----------------------------------------------------------------------
# Fenêtre
# ----------------------------------------------------------------------
class AdminWindow(QDialog):
    def __init__(self, parent=None, authenticated: bool = False):
        """authenticated=True : le code PIN a déjà été saisi (pavé tactile de l'accueil)."""
        super().__init__(parent)
        self.setWindowTitle("Administration Photobooth")
        self.resize(1280, 840)
        self.authorized = False

        if not authenticated:
            pin_dialog = PinDialog(self)
            if pin_dialog.exec() != QDialog.Accepted or pin_dialog.entered_pin() != str(config.get("admin_pin")):
                QMessageBox.warning(self, "Accès refusé", "Code PIN incorrect.")
                return
        self.authorized = True

        root = QVBoxLayout(self)
        self.header = QLabel()
        font = QFont()
        font.setPixelSize(px(22))
        font.setBold(True)
        self.header.setFont(font)
        root.addWidget(self.header)
        self.tabs = QTabWidget()
        self.tabs.setUsesScrollButtons(False)
        root.addWidget(self.tabs, 1)

        bottom = QHBoxLayout()
        self.fs_btn = QPushButton()
        self.fs_btn.clicked.connect(self._toggle_fullscreen)
        bottom.addWidget(self.fs_btn)
        self.status = QLabel("")
        bottom.addWidget(self.status, 1)
        save = QPushButton("Enregistrer")
        save.clicked.connect(self._save_clicked)
        close = QPushButton("Enregistrer et fermer")
        close.setProperty("accent", True)
        close.clicked.connect(self.accept)
        bottom.addWidget(save)
        bottom.addWidget(close)
        root.addLayout(bottom)
        self._build_tabs()
        self._update_fs_button()

    # -- plein écran de la borne ----------------------------------------
    def _kiosk(self):
        return self.parent()

    def _update_fs_button(self):
        kiosk = self._kiosk()
        if kiosk is None or not hasattr(kiosk, "isFullScreen"):
            self.fs_btn.setVisible(False)
            return
        self.fs_btn.setText("▢  Quitter le plein écran" if kiosk.isFullScreen() else "⛶  Plein écran")

    def _toggle_fullscreen(self):
        kiosk = self._kiosk()
        if kiosk is None:
            return
        kiosk.showNormal() if kiosk.isFullScreen() else kiosk.showFullScreen()
        self._update_fs_button()
        self.raise_()
        self.activateWindow()

    def _build_tabs(self, keep_index: int | None = None):
        index = self.tabs.currentIndex() if keep_index is None else keep_index
        self.tabs.clear()
        self.events_tab = EventsTab(self._save_all, self._events_changed)
        self.tab_list = [
            ("Événements", self.events_tab), ("Interface", InterfaceTab()), ("Template et cadrage", TemplateTab()),
            ("Prise de vue", CaptureTab()), ("Stickers", StickersTab()), ("Partage", SharingTab()),
            ("Cloud", CloudTab(getattr(self.parent(), "uploader", None))), ("E-mail", EmailTab()),
            ("Général", GeneralTab()), ("Statistiques", StatsTab()),
        ]
        for title, tab in self.tab_list:
            self.tabs.addTab(tab, title)
        self.tabs.setCurrentIndex(max(0, index))
        self.header.setText(f"Événement ouvert :  {config.event_name}")

    def _events_changed(self):
        self._build_tabs()

    def _save_all(self) -> bool:
        for title, tab in self.tab_list:
            error = tab.save()
            if error:
                self.tabs.setCurrentWidget(tab)
                QMessageBox.warning(self, title, error)
                return False
        return True

    def _save_clicked(self):
        if self._save_all():
            self.status.setText("✓ Enregistré")
            self.tabs.widget(self.tabs.count() - 1).refresh()

    def done(self, result):
        # Les réglages sont enregistrés à la fermeture (bouton, Échap ou croix)
        if self.authorized and not self._save_all():
            return
        super().done(result)
