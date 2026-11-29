"""
Éditeur visuel du cadrage : on voit le template, et la zone où apparaît la
caméra se déplace et se redimensionne à la souris, comme une image dans un
logiciel de bureautique (poignées aux 4 coins et sur les 4 côtés).

- Ratio verrouillé (formats photo classiques) : la zone garde ses proportions.
- Ratio « personnalisé » sans verrou : chaque côté se déplace librement.
La zone est exprimée en pixels dans le repère du template (sa taille d'origine).
"""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QLinearGradient, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from imaging import compositor
from ui import theme
from ui.theme import px
from ui.widgets import pil_to_qimage

# (identifiant, libellé, (largeur, hauteur) en portrait)
RATIO_PRESETS = [
    ("2:3", "2:3 — 10×15 cm, 20×30 cm", (2, 3)),
    ("3:4", "3:4 — 15×20 cm", (3, 4)),
    ("4:5", "4:5 — 20×25 cm, Instagram", (4, 5)),
    ("5:7", "5:7 — 13×18 cm", (5, 7)),
    ("1:1", "1:1 — carré", (1, 1)),
    ("9:16", "9:16 — story, écran vertical", (9, 16)),
    ("A", "1:√2 — A4, A5, A6", (1000, 1414)),
    ("1:3", "1:3 — bande de photomaton", (1, 3)),
    ("custom", "Personnalisé", None),
]


def ratio_value(preset_id: str, orientation: str, custom: list | tuple) -> float:
    """Ratio largeur/hauteur de la zone photo."""
    if preset_id == "custom":
        w, h = custom
        return max(w, 1) / max(h, 1)
    w, h = next(r for i, _, r in RATIO_PRESETS if i == preset_id)
    return (w / h) if orientation == "portrait" else (h / w)


HANDLES = ("tl", "t", "tr", "r", "br", "b", "bl", "l")
CURSORS = {"tl": Qt.SizeFDiagCursor, "br": Qt.SizeFDiagCursor, "tr": Qt.SizeBDiagCursor, "bl": Qt.SizeBDiagCursor,
           "t": Qt.SizeVerCursor, "b": Qt.SizeVerCursor, "l": Qt.SizeHorCursor, "r": Qt.SizeHorCursor}


class TemplateZoneEditor(QWidget):
    zoneChanged = Signal(int, int, int, int)      # zone ACTIVE : x, y, largeur, hauteur (px du template)
    activeChanged = Signal(int)                   # une autre zone est devenue active
    zonesChanged = Signal()                       # nombre ou disposition des zones modifiés

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(px(440), px(440))
        self.setMouseTracking(True)
        self._path = ""
        self._canvas: tuple[int, int] | None = None
        self._zones = [QRectF(0, 0, 100, 100)]    # une zone par photo (format multiphotos) ; au moins une
        self._active = 0
        self._ratio: float | None = None
        self._drag = None                          # (mode, poignée, zone de départ, point de départ)
        self._tpl_cache = (None, None)             # (clé, QImage)
        self._checker_cache = (None, None)

    @property
    def _zone(self) -> QRectF:                     # la zone ACTIVE : tout le code d'édition travaille dessus
        return self._zones[self._active]

    @_zone.setter
    def _zone(self, rect: QRectF):
        self._zones[self._active] = rect

    # ------------------------------------------------------------------
    # API
    # ------------------------------------------------------------------
    @staticmethod
    def _ints(z: QRectF) -> tuple[int, int, int, int]:
        return int(round(z.x())), int(round(z.y())), int(round(z.width())), int(round(z.height()))

    def zones(self) -> list[tuple[int, int, int, int]]:
        return [self._ints(z) for z in self._zones]

    def count(self) -> int:
        return len(self._zones)

    def active_index(self) -> int:
        return self._active

    def set_active(self, index: int):
        if 0 <= index < len(self._zones) and index != self._active:
            self._active = index
            self.activeChanged.emit(index)
            self._emit()
            self.update()

    def set_zones(self, boxes):
        self._zones = [QRectF(*b) for b in boxes] or [QRectF(0, 0, 100, 100)]
        self._active = min(self._active, len(self._zones) - 1)
        if self._canvas:
            self._clamp_all()
        self.zonesChanged.emit()
        self._emit()
        self.update()

    def arrange(self, arrangement: str, count: int | None = None):
        """Dispose automatiquement les zones (« vertical », « horizontal », « grid ») avec la taille de la zone active."""
        if not self._canvas:
            return
        from imaging import compositor
        n = count or len(self._zones)
        self.set_zones(compositor.auto_boxes(self._path, self.zone(), n, arrangement))

    def set_count(self, count: int, arrangement: str):
        if count != len(self._zones):
            self.arrange(arrangement, count)

    def apply_size_to_all(self):
        """Donne à toutes les zones la taille de la zone active (chacune garde son centre)."""
        if not self._canvas:
            return
        w, h = self._zone.width(), self._zone.height()
        for z in self._zones:
            c = z.center()
            z.setRect(c.x() - w / 2, c.y() - h / 2, w, h)
        self._clamp_all()
        self.zonesChanged.emit()
        self.update()

    def _clamp_all(self):
        keep = self._active
        for i in range(len(self._zones)):
            self._active = i
            self._clamp()
        self._active = keep
    def set_template(self, path: str):
        self._path = path or ""
        try:
            self._canvas = compositor.template_native_size(self._path)
        except Exception:                           # noqa: BLE001
            self._canvas = None
        self._tpl_cache = (None, None)
        if self._canvas:
            self._clamp_all()
        self.update()

    def has_canvas(self) -> bool:
        return self._canvas is not None

    def canvas_size(self) -> tuple[int, int]:
        return self._canvas or (0, 0)

    def zone(self) -> tuple[int, int, int, int]:
        z = self._zone
        return int(round(z.x())), int(round(z.y())), int(round(z.width())), int(round(z.height()))

    def set_zone(self, x, y, w, h):
        self._zone = QRectF(x, y, w, h)
        self._clamp()
        self.update()

    def set_ratio(self, ratio: float | None, refit: bool = True):
        """ratio=None : redimensionnement libre. Sinon la zone est ré-ajustée à ce format
        (refit=False : on mémorise juste le ratio, sans toucher à la zone)."""
        self._ratio = ratio
        if refit and ratio and self._canvas:
            cw, ch = self._canvas
            z = self._zone
            w = math.sqrt(max(z.width() * z.height(), 1) * ratio)
            h = w / ratio
            k = min(1.0, cw / w, ch / h)
            w, h = w * k, h * k
            c = z.center()
            self._zone = QRectF(min(max(c.x() - w / 2, 0), cw - w), min(max(c.y() - h / 2, 0), ch - h), w, h)
            self._emit()
        self.update()

    def fit_max(self):
        """Agrandit la zone au maximum (dans le ratio choisi) et la centre."""
        if not self._canvas:
            return
        cw, ch = self._canvas
        if self._ratio:
            w = min(cw, ch * self._ratio)
            h = w / self._ratio
        else:
            w, h = cw, ch
        self._zone = QRectF((cw - w) / 2, (ch - h) / 2, w, h)
        self._emit()
        self.update()

    def center_zone(self):
        if not self._canvas:
            return
        cw, ch = self._canvas
        z = self._zone
        self._zone = QRectF((cw - z.width()) / 2, (ch - z.height()) / 2, z.width(), z.height())
        self._emit()
        self.update()

    # ------------------------------------------------------------------
    # Géométrie
    # ------------------------------------------------------------------
    def _clamp(self):
        cw, ch = self._canvas
        z = self._zone
        w, h = min(max(z.width(), 10), cw), min(max(z.height(), 10), ch)
        self._zone = QRectF(min(max(z.x(), 0), cw - w), min(max(z.y(), 0), ch - h), w, h)

    def _emit(self):
        self.zoneChanged.emit(*self.zone())

    def _view_rect(self) -> QRectF:
        """Où le template (taille d'origine) est dessiné dans le widget."""
        cw, ch = self._canvas
        m = px(26)
        avail = QRectF(self.rect()).adjusted(m, m, -m, -m)
        s = min(avail.width() / cw, avail.height() / ch)
        w, h = cw * s, ch * s
        return QRectF(avail.center().x() - w / 2, avail.center().y() - h / 2, w, h)

    def _scale(self) -> float:
        return self._view_rect().width() / self._canvas[0]

    def _zone_view_of(self, z: QRectF) -> QRectF:
        v, s = self._view_rect(), self._scale()
        return QRectF(v.x() + z.x() * s, v.y() + z.y() * s, z.width() * s, z.height() * s)

    def _zone_view(self) -> QRectF:
        return self._zone_view_of(self._zone)

    def _to_canvas(self, pos: QPointF) -> QPointF:
        v, s = self._view_rect(), self._scale()
        return QPointF((pos.x() - v.x()) / s, (pos.y() - v.y()) / s)

    def _handle_points(self) -> dict[str, QPointF]:
        r = self._zone_view()
        return {"tl": r.topLeft(), "t": QPointF(r.center().x(), r.top()), "tr": r.topRight(),
                "r": QPointF(r.right(), r.center().y()), "br": r.bottomRight(),
                "b": QPointF(r.center().x(), r.bottom()), "bl": r.bottomLeft(),
                "l": QPointF(r.left(), r.center().y())}

    def _hit(self, pos: QPointF) -> str | None:
        reach = px(15)
        for name, pt in self._handle_points().items():
            if abs(pt.x() - pos.x()) <= reach and abs(pt.y() - pos.y()) <= reach:
                return name
        return "move" if self._zone_view().contains(pos) else None

    # ------------------------------------------------------------------
    # Souris
    # ------------------------------------------------------------------
    def mousePressEvent(self, event):
        if not self._canvas or event.button() != Qt.LeftButton:
            return
        pos = event.position()
        hit = self._hit(pos)                                   # poignées / intérieur de la zone ACTIVE
        if hit and hit != "move":
            self._drag = (hit, QRectF(self._zone), self._to_canvas(pos))
            return
        target = self._active if hit == "move" else next(
            (i for i in reversed(range(len(self._zones))) if self._zone_view_of(self._zones[i]).contains(pos)), None)
        if target is not None:                                  # on touche une autre zone : elle devient active
            self.set_active(target)
            self._drag = ("move", QRectF(self._zone), self._to_canvas(pos))

    def mouseMoveEvent(self, event):
        if not self._canvas:
            return
        if self._drag is None:
            hit = self._hit(event.position())
            self.setCursor(QCursor(CURSORS.get(hit, Qt.SizeAllCursor) if hit else Qt.ArrowCursor))
            return
        mode, start, origin = self._drag
        pos = self._to_canvas(event.position())
        if mode == "move":
            cw, ch = self._canvas
            self._zone = QRectF(min(max(start.x() + pos.x() - origin.x(), 0), cw - start.width()),
                                min(max(start.y() + pos.y() - origin.y(), 0), ch - start.height()),
                                start.width(), start.height())
        else:
            self._resize(mode, start, pos)
        self._emit()
        self.update()

    def mouseReleaseEvent(self, _event):
        self._drag = None

    def _resize(self, handle: str, z: QRectF, pos: QPointF):
        cw, ch = self._canvas
        minw = max(20.0, cw * 0.04)
        ax, ay, sx, sy = {
            "tl": (z.right(), z.bottom(), -1, -1), "tr": (z.left(), z.bottom(), 1, -1),
            "br": (z.left(), z.top(), 1, 1), "bl": (z.right(), z.top(), -1, 1),
            "t": (z.center().x(), z.bottom(), 0, -1), "b": (z.center().x(), z.top(), 0, 1),
            "l": (z.right(), z.center().y(), -1, 0), "r": (z.left(), z.center().y(), 1, 0),
        }[handle]
        mx, my = min(max(pos.x(), 0), cw), min(max(pos.y(), 0), ch)
        ratio = self._ratio

        if ratio is None:                                  # libre : chaque côté bouge seul
            left, right, top, bottom = z.left(), z.right(), z.top(), z.bottom()
            if sx < 0:
                left = min(mx, right - minw)
            if sx > 0:
                right = max(mx, left + minw)
            if sy < 0:
                top = min(my, bottom - minw)
            if sy > 0:
                bottom = max(my, top + minw)
            self._zone = QRectF(QPointF(left, top), QPointF(right, bottom))
            return

        if sx and sy:                                      # coin : proportions conservées
            w = max(abs(mx - ax), abs(my - ay) * ratio, minw)
            w = min(w, ax if sx < 0 else cw - ax, (ay if sy < 0 else ch - ay) * ratio)
            h = w / ratio
            x, y = (ax if sx > 0 else ax - w), (ay if sy > 0 else ay - h)
        elif sx:                                           # côté gauche/droit : centré verticalement
            w = max(abs(mx - ax), minw)
            w = min(w, ax if sx < 0 else cw - ax, 2 * min(ay, ch - ay) * ratio)
            h = w / ratio
            x, y = (ax if sx > 0 else ax - w), ay - h / 2
        else:                                              # côté haut/bas : centré horizontalement
            h = max(abs(my - ay), minw / ratio)
            h = min(h, ay if sy < 0 else ch - ay, 2 * min(ax, cw - ax) / ratio)
            w = h * ratio
            x, y = ax - w / 2, (ay if sy > 0 else ay - h)
        self._zone = QRectF(x, y, w, h)

    # ------------------------------------------------------------------
    # Dessin
    # ------------------------------------------------------------------
    def _checkerboard(self, size) -> QPixmap:
        if self._checker_cache[0] == size:
            return self._checker_cache[1]
        pix = QPixmap(size)
        p = QPainter(pix)
        tile = px(14)
        for iy in range(0, size.height() // tile + 1):
            for ix in range(0, size.width() // tile + 1):
                p.fillRect(ix * tile, iy * tile, tile, tile, QColor(214, 214, 224) if (ix + iy) % 2 else QColor(240, 240, 246))
        p.end()
        self._checker_cache = (size, pix)
        return pix

    def _template_image(self, size):
        key = (self._path, size.width(), size.height())
        if self._tpl_cache[0] != key:
            try:
                img = pil_to_qimage(compositor.load_template_as_png(self._path, (size.width(), size.height())))
            except Exception:                              # noqa: BLE001
                img = None
            self._tpl_cache = (key, img)
        return self._tpl_cache[1]

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)
        p.fillRect(self.rect(), QColor(20, 20, 34))
        if not self._canvas:
            p.setPen(QColor(255, 255, 255, 150))
            f = QFont()
            f.setPixelSize(px(18))
            p.setFont(f)
            p.drawText(QRectF(self.rect()), Qt.AlignCenter | Qt.TextWordWrap,
                       "Importez un template (PNG ou SVG)\npour positionner la zone de la caméra")
            p.end()
            return

        view, zone = self._view_rect(), self._zone_view()
        size = view.size().toSize()
        p.drawPixmap(view.topLeft(), self._checkerboard(size))
        p.save()
        p.setClipRect(view)
        for i, z in enumerate(self._zones):
            self._paint_sample(p, self._zone_view_of(z), i)
        tpl = self._template_image(size)
        if tpl is not None:
            p.drawImage(view, tpl)                        # le cadre passe au-dessus de la photo d'exemple
        p.restore()
        p.setPen(QPen(QColor(255, 255, 255, 90), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRect(view)

        # zones inactives : contour discret + numéro
        if len(self._zones) > 1:
            for i, z in enumerate(self._zones):
                if i != self._active:
                    p.setPen(QPen(QColor(255, 255, 255, 150), px(2), Qt.DashLine))
                    p.setBrush(Qt.NoBrush)
                    p.drawRect(self._zone_view_of(z))
                self._paint_badge(p, self._zone_view_of(z), i + 1, i == self._active)

        # contour de la zone active (sans remplissage : le pinceau des pastilles ne doit pas la recouvrir)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(0, 0, 0, 170), px(4)))
        p.drawRect(zone)
        pen = QPen(QColor("white"), px(2), Qt.DashLine)
        p.setPen(pen)
        p.drawRect(zone)

        # dimensions
        label = f"{self._zone.width():.0f} × {self._zone.height():.0f} px"
        f = QFont()
        f.setPixelSize(px(15))
        f.setBold(True)
        p.setFont(f)
        tw = p.fontMetrics().horizontalAdvance(label) + px(18)
        pill = QRectF(zone.x() + px(8), zone.y() + px(8), tw, px(28))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 170))
        p.drawRoundedRect(pill, px(14), px(14))
        p.setPen(QColor("white"))
        p.drawText(pill, Qt.AlignCenter, label)

        # poignées
        hs = px(14)
        p.setPen(QPen(QColor(theme.color("accent")), px(2)))
        p.setBrush(QColor("white"))
        for pt in self._handle_points().values():
            p.drawRect(QRectF(pt.x() - hs / 2, pt.y() - hs / 2, hs, hs))
        p.end()

    @staticmethod
    def _paint_badge(p: QPainter, r: QRectF, number: int, active: bool):
        """Pastille numérotée (ordre des photos) dans le coin haut-droit de la zone."""
        rad = px(15)
        c = QPointF(r.right() - rad - px(8), r.top() + rad + px(8))
        p.setPen(QPen(QColor("white"), px(2)))
        p.setBrush(QColor(theme.color("accent")) if active else QColor(30, 30, 46, 220))
        p.drawEllipse(c, rad, rad)
        f = QFont()
        f.setPixelSize(px(17))
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("white"))
        p.drawText(QRectF(c.x() - rad, c.y() - rad, 2 * rad, 2 * rad), Qt.AlignCenter, str(number))

    @staticmethod
    def _paint_sample(p: QPainter, r: QRectF, index: int = 0):
        """Photo d'exemple : permet de juger le cadrage par rapport au cadre (teinte différente par zone)."""
        p.save()
        p.setClipRect(r)
        tints = [(96, 150, 210), (150, 200, 140), (210, 150, 190), (220, 190, 110)]
        t = tints[index % len(tints)]
        grad = QLinearGradient(r.topLeft(), r.bottomRight())
        grad.setColorAt(0, QColor(*t))
        grad.setColorAt(1, QColor(244, 176, 150))
        p.fillRect(r, grad)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 175))
        head = min(r.width() * 0.26, r.height() * 0.18)
        p.drawEllipse(QPointF(r.center().x(), r.top() + r.height() * 0.40), head, head * 1.15)
        p.drawEllipse(QPointF(r.center().x(), r.top() + r.height() * 0.97), r.width() * 0.36, r.height() * 0.30)
        p.restore()
