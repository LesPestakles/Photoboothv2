"""
Stickers : bibliothèque (dossier stickers/), zone de placement tactile et palette.

L'invité touche un sticker de la palette pour l'ajouter sur sa photo, puis :
  - le fait glisser pour le déplacer ;
  - tire la poignée en bas à droite pour l'agrandir ET le faire tourner (comme sur
    les applications de messagerie) ;
  - touche la poignée en haut à gauche pour le supprimer, celle en haut à droite
    pour le retourner (effet miroir).
Tout fonctionne au doigt comme à la souris. Les positions sont mémorisées en valeurs
relatives à l'image (voir imaging/compositor.py : apply_stickers).
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QTransform
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from config import config
from ui import theme
from ui.theme import px
from ui.widgets import ImageView, make_button

EXTENSIONS = (".png", ".svg")


def list_stickers_in(folder: str) -> list[str]:
    """Fichiers PNG/SVG d'un dossier, triés par nom."""
    if not os.path.isdir(folder):
        return []
    return sorted((os.path.join(folder, f) for f in os.listdir(folder)
                   if f.lower().endswith(EXTENSIONS) and not f.startswith(".")), key=str.lower)


def list_stickers() -> list[str]:
    """Stickers de l'événement ouvert (propres à lui)."""
    return list_stickers_in(config.stickers_dir())


# ----------------------------------------------------------------------
# Image d'un sticker (SVG vectoriel net à toute taille, ou PNG)
# ----------------------------------------------------------------------
class StickerAsset:
    def __init__(self, path: str):
        self.path = path
        self.renderer = QSvgRenderer(path) if path.lower().endswith(".svg") else None
        self.pixmap = None if self.renderer else QPixmap(path)
        size = self.renderer.defaultSize() if self.renderer else self.pixmap.size()
        self.valid = size.width() > 0 and size.height() > 0
        self.aspect = size.width() / size.height() if self.valid else 1.0

    def paint(self, p: QPainter, rect: QRectF):
        if self.renderer:
            self.renderer.render(p, rect)
        elif self.pixmap and not self.pixmap.isNull():
            p.drawPixmap(rect, self.pixmap, QRectF(self.pixmap.rect()))

    def thumbnail(self, side: int) -> QPixmap:
        pix = QPixmap(side, side)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        w, h = (side, side / self.aspect) if self.aspect >= 1 else (side * self.aspect, side)
        self.paint(p, QRectF((side - w) / 2, (side - h) / 2, w, h))
        p.end()
        return pix


_ASSETS: dict = {}


def get_asset(path: str) -> StickerAsset:
    key = (path, os.path.getmtime(path))
    if key not in _ASSETS:
        _ASSETS[key] = StickerAsset(path)
    return _ASSETS[key]


# ----------------------------------------------------------------------
# Zone de placement
# ----------------------------------------------------------------------
@dataclass
class StickerItem:
    path: str
    cx: float                 # centre, en fraction de la largeur de l'image
    cy: float                 # centre, en fraction de la hauteur de l'image
    w: float                  # largeur, en fraction de la largeur de l'image
    rot: float = 0.0          # degrés, sens horaire
    flip: bool = False


class StickerCanvas(ImageView):
    changed = Signal()
    MAX_STICKERS = 20
    MIN_W, MAX_W = 0.06, 1.1

    def __init__(self, parent=None):
        super().__init__(frame=True, parent=parent)
        self.items: list[StickerItem] = []
        self._sel: StickerItem | None = None
        self._drag = None

    # -- données ---------------------------------------------------------
    def stickers(self) -> list[dict]:
        return [{"path": i.path, "cx": i.cx, "cy": i.cy, "w": i.w, "rot": i.rot, "flip": i.flip} for i in self.items]

    def clear_stickers(self):
        self.items, self._sel, self._drag = [], None, None
        self.changed.emit()
        self.update()

    def add_sticker(self, path: str, width: float = 0.34):
        asset = get_asset(path)
        if not asset.valid:
            return
        if len(self.items) >= self.MAX_STICKERS:
            self.items.pop(0)
        offset = (len(self.items) % 5) * 0.03                  # évite l'empilement exact
        item = StickerItem(path, 0.5 + offset, 0.5 + offset, width)
        self.items.append(item)
        self._sel = item
        self.changed.emit()
        self.update()

    # -- géométrie -------------------------------------------------------
    def _geometry(self, it: StickerItem):
        r = self.image_rect()
        w = it.w * r.width()
        h = w / get_asset(it.path).aspect
        return QPointF(r.x() + it.cx * r.width(), r.y() + it.cy * r.height()), w, h

    def _transform(self, it: StickerItem) -> QTransform:
        c, _, _ = self._geometry(it)
        t = QTransform()
        t.translate(c.x(), c.y())
        t.rotate(it.rot)
        return t

    def _handles(self, it: StickerItem) -> dict[str, QPointF]:
        _, w, h = self._geometry(it)
        t = self._transform(it)
        return {"delete": t.map(QPointF(-w / 2, -h / 2)), "flip": t.map(QPointF(w / 2, -h / 2)),
                "scale": t.map(QPointF(w / 2, h / 2))}

    def _contains(self, it: StickerItem, pos: QPointF) -> bool:
        inv, ok = self._transform(it).inverted()
        if not ok:
            return False
        _, w, h = self._geometry(it)
        m = px(14)
        return QRectF(-w / 2 - m, -h / 2 - m, w + 2 * m, h + 2 * m).contains(inv.map(pos))

    # -- dessin ----------------------------------------------------------
    def paintEvent(self, event):
        super().paintEvent(event)                              # cadre blanc + photo
        r = self.image_rect()
        if r.isEmpty():
            return
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)
        for it in self.items:
            c, w, h = self._geometry(it)
            p.save()
            p.setClipRect(r)                                   # ce qu'on voit = ce qui sera imprimé
            p.translate(c)
            p.rotate(it.rot)
            if it.flip:
                p.scale(-1, 1)
            get_asset(it.path).paint(p, QRectF(-w / 2, -h / 2, w, h))
            p.restore()
        if self._sel in self.items:
            self._paint_selection(p, self._sel)
        p.end()

    def _paint_selection(self, p: QPainter, it: StickerItem):
        _, w, h = self._geometry(it)
        t = self._transform(it)
        box = QPainterPath()
        box.addPolygon(t.map(QRectF(-w / 2, -h / 2, w, h)))
        box.closeSubpath()
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(0, 0, 0, 120), px(5)))
        p.drawPath(box)
        p.setPen(QPen(QColor("white"), px(2.5), Qt.DashLine))
        p.drawPath(box)
        for name, pt in self._handles(it).items():
            self._paint_handle(p, name, pt)

    @staticmethod
    def _paint_handle(p: QPainter, kind: str, c: QPointF):
        r = px(24)
        p.setPen(QPen(QColor(0, 0, 0, 70), px(6)))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(c, r, r)                                  # halo d'ombre
        fill = {"delete": QColor("#e5384f"), "flip": QColor("white"), "scale": QColor(theme.color("accent"))}[kind]
        p.setPen(QPen(QColor("white"), px(3)) if kind != "flip" else QPen(QColor(theme.color("accent")), px(3)))
        p.setBrush(fill)
        p.drawEllipse(c, r, r)
        ink = QColor("#1b1b2b") if kind == "flip" else QColor("white")
        pen = QPen(ink, px(3.4), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        k = r * 0.42
        if kind == "delete":
            p.drawLine(QPointF(c.x() - k, c.y() - k), QPointF(c.x() + k, c.y() + k))
            p.drawLine(QPointF(c.x() - k, c.y() + k), QPointF(c.x() + k, c.y() - k))
        elif kind == "flip":                                    # axe central + deux flèches opposées
            p.drawLine(QPointF(c.x(), c.y() - k * 1.2), QPointF(c.x(), c.y() + k * 1.2))
            for s in (-1, 1):
                tri = QPainterPath()
                tri.moveTo(c.x() + s * k * 0.35, c.y() - k * 0.7)
                tri.lineTo(c.x() + s * k * 1.25, c.y() + k * 0.9)
                tri.lineTo(c.x() + s * k * 0.35, c.y() + k * 0.9)
                tri.closeSubpath()
                p.setBrush(ink)
                p.drawPath(tri)
                p.setBrush(Qt.NoBrush)
        else:                                                   # flèche circulaire : taille + rotation
            rect = QRectF(c.x() - k, c.y() - k, 2 * k, 2 * k)
            p.drawArc(rect, 40 * 16, 250 * 16)
            a = math.radians(40)
            tip = QPointF(c.x() + k * math.cos(a), c.y() - k * math.sin(a))
            head = QPainterPath()
            head.moveTo(tip)
            head.lineTo(QPointF(tip.x() + k * 0.9, tip.y() + k * 0.15))
            head.lineTo(QPointF(tip.x() + k * 0.15, tip.y() + k * 0.95))
            head.closeSubpath()
            p.setBrush(ink)
            p.drawPath(head)

    # -- interaction (doigt ou souris) ---------------------------------------
    def _hit_handle(self, it: StickerItem, pos: QPointF) -> str | None:
        reach = px(34)                                          # grande zone tactile
        for name, pt in self._handles(it).items():
            if math.hypot(pt.x() - pos.x(), pt.y() - pos.y()) <= reach:
                return name
        return None

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton or self.image_rect().isEmpty():
            return
        pos = event.position()
        if self._sel in self.items:
            handle = self._hit_handle(self._sel, pos)
            if handle == "delete":
                self.items.remove(self._sel)
                self._sel = None
                self.changed.emit()
                self.update()
                return
            if handle == "flip":
                self._sel.flip = not self._sel.flip
                self.changed.emit()
                self.update()
                return
            if handle == "scale":
                c, _, _ = self._geometry(self._sel)
                self._drag = ("scale", self._sel, c, max(math.hypot(pos.x() - c.x(), pos.y() - c.y()), 1.0),
                              math.atan2(pos.y() - c.y(), pos.x() - c.x()), self._sel.w, self._sel.rot)
                return
        for it in reversed(self.items):                         # le plus haut en premier
            if self._contains(it, pos):
                self._sel = it
                self.items.remove(it)
                self.items.append(it)                           # passe au premier plan
                r = self.image_rect()
                self._drag = ("move", it, QPointF(pos.x() - (r.x() + it.cx * r.width()),
                                                  pos.y() - (r.y() + it.cy * r.height())))
                self.update()
                return
        self._sel = None                                        # on a touché à côté : désélection
        self.update()

    def mouseMoveEvent(self, event):
        if not self._drag:
            return
        pos, r = event.position(), self.image_rect()
        if self._drag[0] == "move":
            _, it, off = self._drag
            it.cx = min(max((pos.x() - off.x() - r.x()) / r.width(), 0.0), 1.0)
            it.cy = min(max((pos.y() - off.y() - r.y()) / r.height(), 0.0), 1.0)
        else:
            _, it, c, d0, a0, w0, rot0 = self._drag
            d = math.hypot(pos.x() - c.x(), pos.y() - c.y())
            it.w = min(max(w0 * d / d0, self.MIN_W), self.MAX_W)
            rot = rot0 + math.degrees(math.atan2(pos.y() - c.y(), pos.x() - c.x()) - a0)
            rot = (rot + 180) % 360 - 180
            nearest = round(rot / 45) * 45                      # petit aimant sur 0°, 45°, 90°…
            it.rot = float(nearest) if abs(rot - nearest) < 3.0 else rot
        self.changed.emit()
        self.update()

    def mouseReleaseEvent(self, _event):
        self._drag = None


# ----------------------------------------------------------------------
# Palette (pages, sans défilement : tout se fait au toucher)
# ----------------------------------------------------------------------
class StickerTray(QWidget):
    picked = Signal(str)

    def __init__(self, paths: list[str], parent=None):
        super().__init__(parent)
        self.paths = [p for p in paths if get_asset(p).valid]
        self.page, self.landscape = 0, True
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(px(16))
        self.grid = QGridLayout()
        self.grid.setSpacing(px(14))
        lay.addLayout(self.grid)
        pager = QHBoxLayout()
        pager.setSpacing(px(16))
        self.prev_btn = make_button("‹", "key", lambda: self._go(-1))
        self.next_btn = make_button("›", "key", lambda: self._go(1))
        for b in (self.prev_btn, self.next_btn):
            b.setFixedSize(px(76), px(64))
        self.page_label = QLabel()
        self.page_label.setProperty("role", "hint")
        self.page_label.setAlignment(Qt.AlignCenter)
        pager.addStretch(1)
        pager.addWidget(self.prev_btn)
        pager.addWidget(self.page_label)
        pager.addWidget(self.next_btn)
        pager.addStretch(1)
        self.pager = QWidget()
        self.pager.setLayout(pager)
        lay.addWidget(self.pager)
        self._rebuild()

    def _shape(self) -> tuple[int, int]:
        return (3, 3) if self.landscape else (5, 2)             # colonnes, lignes

    def set_landscape(self, landscape: bool):
        if landscape != self.landscape:
            self.landscape, self.page = landscape, 0
            self._rebuild()

    def _go(self, step: int):
        cols, rows = self._shape()
        pages = max(1, math.ceil(len(self.paths) / (cols * rows)))
        self.page = (self.page + step) % pages
        self._rebuild()

    def _rebuild(self):
        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        cols, rows = self._shape()
        per_page = cols * rows
        pages = max(1, math.ceil(len(self.paths) / per_page))
        self.page = min(self.page, pages - 1)
        tile, icon = px(160), px(124)
        for i, path in enumerate(self.paths[self.page * per_page:(self.page + 1) * per_page]):
            btn = make_button("", "sticker", lambda pth=path: self.picked.emit(pth))
            btn.setIcon(QIcon(get_asset(path).thumbnail(icon)))
            btn.setIconSize(QSize(icon, icon))
            btn.setFixedSize(tile, tile)
            self.grid.addWidget(btn, i // cols, i % cols)
        self.pager.setVisible(pages > 1)
        self.page_label.setText(f"{self.page + 1} / {pages}")
