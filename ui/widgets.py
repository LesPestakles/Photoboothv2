"""
Widgets sur mesure de la borne : affichage d'image fluide, aperçu live avec
compte à rebours animé, écran d'attente, message temporaire, transitions.
"""
from __future__ import annotations

from PIL import Image
from PySide6.QtCore import (
    QEasingCurve, QPropertyAnimation, QRectF, QSize, Qt, QTimer, QVariantAnimation, Signal,
)
from PySide6.QtCore import QPointF
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QTransform,
)
from PySide6.QtWidgets import (
    QFrame, QGraphicsOpacityEffect, QGridLayout, QLabel, QPushButton, QSizePolicy,
    QStackedWidget, QVBoxLayout, QWidget,
)

from ui import theme
from ui.theme import px

HINTS = QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing


def pil_to_qimage(img: Image.Image) -> QImage:
    """PIL -> QImage (copie indépendante, utilisable depuis n'importe quel thread)."""
    img = img.convert("RGBA")
    qimg = QImage(img.tobytes("raw", "RGBA"), img.width, img.height, img.width * 4, QImage.Format_RGBA8888)
    return qimg.copy()


def make_button(text: str, role: str = "", handler=None, checkable: bool = False) -> QPushButton:
    btn = QPushButton(text.replace("&", "&&"))   # "&" = raccourci clavier pour Qt : on l'échappe
    if role:
        btn.setProperty("role", role)
    btn.setFocusPolicy(Qt.NoFocus)           # pas de cadre de focus, pas de re-déclenchement clavier
    btn.setCursor(Qt.PointingHandCursor)
    btn.setCheckable(checkable)
    if handler:
        btn.clicked.connect(lambda _=False: handler())
    return btn


def _fit_rect(size: QSize, bounds: QRectF, expand: bool = False) -> QRectF:
    if size.width() <= 0 or size.height() <= 0:
        return QRectF(bounds)
    sx, sy = bounds.width() / size.width(), bounds.height() / size.height()
    s = max(sx, sy) if expand else min(sx, sy)
    w, h = size.width() * s, size.height() * s
    return QRectF(bounds.center().x() - w / 2, bounds.center().y() - h / 2, w, h)


class ImageView(QWidget):
    """Affiche une QImage ajustée au widget (dessin direct : pas de QPixmap.scaled)."""

    def __init__(self, mirror: bool = False, radius: int = 28, frame: bool = False, parent=None):
        super().__init__(parent)
        self._image: QImage | None = None
        self._mirror, self._radius, self._frame = mirror, radius, frame
        self._crop_aspect = 0.0
        self._placeholder = ""
        self.setAttribute(Qt.WA_OpaquePaintEvent, False)

    def set_image(self, image: QImage | None):
        self._image = image
        self.update()

    def set_placeholder(self, text: str):
        self._placeholder = text
        self.update()

    def set_crop_aspect(self, aspect: float):
        """Affiche le cadrage final (ratio largeur/hauteur) sur l'aperçu live."""
        self._crop_aspect = aspect
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHints(HINTS)
        full = QRectF(self.rect())
        if self._frame:
            self._paint_framed(p, full)
        else:
            self._paint_plain(p, full)
        p.end()

    def image_rect(self) -> QRectF:
        """Rectangle où l'image est dessinée (mode « tirage photo »), ou rectangle vide."""
        if self._image is None or self._image.isNull():
            return QRectF()
        pad = px(14)
        return _fit_rect(self._image.size(), QRectF(self.rect()).adjusted(pad * 2, pad * 2, -pad * 2, -pad * 2))

    def _paint_framed(self, p: QPainter, full: QRectF):
        """Rendu « tirage photo » : cadre blanc + ombre douce."""
        if self._image is None or self._image.isNull():
            return
        pad = px(14)
        img_rect = self.image_rect()
        frame = img_rect.adjusted(-pad, -pad, pad, pad)
        p.setPen(Qt.NoPen)
        for i in range(7):
            p.setBrush(QColor(0, 0, 0, 16))
            grow = i * px(3)
            p.drawRoundedRect(frame.adjusted(-grow, -grow + px(8), grow, grow + px(8)), px(14), px(14))
        p.setBrush(QColor(255, 255, 255))
        p.drawRoundedRect(frame, px(10), px(10))
        p.drawImage(img_rect, self._image)

    def _paint_plain(self, p: QPainter, full: QRectF):
        clip = QPainterPath()
        clip.addRoundedRect(full, self._radius, self._radius)
        p.setClipPath(clip)
        p.fillRect(full, QColor(8, 8, 18))

        if self._image is None or self._image.isNull():
            grad = QLinearGradient(full.topLeft(), full.bottomRight())
            grad.setColorAt(0, QColor(40, 26, 80))
            grad.setColorAt(1, QColor(14, 34, 66))
            p.fillRect(full, grad)
            if self._placeholder:
                font = QFont()
                font.setPixelSize(px(150))
                p.setFont(font)
                p.setPen(QColor(255, 255, 255, 90))
                p.drawText(full, Qt.AlignCenter, self._placeholder)
            return

        rect = _fit_rect(self._image.size(), full)
        p.save()
        if self._mirror:                       # effet miroir pour l'aperçu uniquement
            p.translate(full.width(), 0)
            p.scale(-1, 1)
        p.drawImage(rect, self._image)
        p.restore()

        if self._crop_aspect > 0:
            guide = _fit_rect(QSize(int(self._crop_aspect * 1000), 1000), rect)
            dim = QPainterPath()
            dim.addRect(full)
            hole = QPainterPath()
            hole.addRoundedRect(guide, px(14), px(14))
            p.fillPath(dim.subtracted(hole), QColor(0, 0, 0, 150))
            p.setPen(QPen(QColor(255, 255, 255, 210), px(3)))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(guide, px(14), px(14))


class CaptureView(ImageView):
    """Aperçu live + compte à rebours animé + flash + bandeau de texte."""

    def __init__(self, parent=None):
        super().__init__(mirror=True, radius=px(30), parent=parent)
        self._countdown, self._caption = "", ""
        self._pop, self._flash = 1.0, 0.0
        self._rotation = 0

        self._pop_anim = QVariantAnimation(self)
        self._pop_anim.setStartValue(1.6)
        self._pop_anim.setEndValue(1.0)
        self._pop_anim.setDuration(420)
        self._pop_anim.setEasingCurve(QEasingCurve.OutBack)
        self._pop_anim.valueChanged.connect(self._set_pop)

        self._flash_anim = QVariantAnimation(self)
        self._flash_anim.setStartValue(1.0)
        self._flash_anim.setEndValue(0.0)
        self._flash_anim.setDuration(550)
        self._flash_anim.setEasingCurve(QEasingCurve.OutQuad)
        self._flash_anim.valueChanged.connect(self._set_flash)

    def set_rotation(self, degrees: int):
        """Pivote l'aperçu (0/90/180/270) : utile quand l'appareil est monté à la verticale."""
        self._rotation = int(degrees) % 360

    def set_image(self, image):
        if image is not None and self._rotation:
            image = image.transformed(QTransform().rotate(self._rotation))
        super().set_image(image)

    def _set_pop(self, v):
        self._pop = float(v)
        self.update()

    def _set_flash(self, v):
        self._flash = float(v)
        self.update()

    def set_countdown(self, text: str):
        self._countdown = text
        if text:
            self._pop_anim.stop()
            self._pop_anim.start()
        self.update()

    def set_caption(self, text: str):
        self._caption = text
        self.update()

    def flash(self):
        self._flash_anim.stop()
        self._flash_anim.start()

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHints(HINTS)
        full = QRectF(self.rect())
        clip = QPainterPath()
        clip.addRoundedRect(full, self._radius, self._radius)
        p.setClipPath(clip)

        if self._caption:
            font = QFont()
            font.setPixelSize(px(36))
            font.setBold(True)
            p.setFont(font)
            tw = QFontMetrics(font).horizontalAdvance(self._caption)
            pill = QRectF(0, 0, tw + px(80), px(76))
            pill.moveCenter(full.center())
            pill.moveTop(px(28))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 150))
            p.drawRoundedRect(pill, pill.height() / 2, pill.height() / 2)
            p.setPen(QColor("white"))
            p.drawText(pill, Qt.AlignCenter, self._caption)

        if self._countdown:
            r = min(full.width(), full.height()) * 0.17
            center = full.center()
            p.setPen(QPen(QColor(theme.color("accent")), px(9)))
            p.setBrush(QColor(0, 0, 0, 120))
            p.drawEllipse(center, r, r)
            font = QFont()
            font.setPixelSize(int(r * 1.45))
            font.setBold(True)
            p.setFont(font)
            p.setPen(QColor("white"))
            p.save()
            p.translate(center)
            p.scale(self._pop, self._pop)
            p.drawText(QRectF(-r, -r, 2 * r, 2 * r), Qt.AlignCenter, self._countdown)
            p.restore()

        if self._flash > 0.01:
            p.fillRect(full, QColor(255, 255, 255, int(255 * self._flash)))
        p.end()


class BusyOverlay(QWidget):
    """Voile + roue animée pendant une tâche en arrière-plan."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self._angle, self._text = 0, ""
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._advance)
        self.hide()

    def start(self, text: str):
        self._text = text
        self.setGeometry(self.parentWidget().rect())
        self.raise_()
        self.show()
        self._timer.start()

    def stop(self):
        self._timer.stop()
        self.hide()

    def _advance(self):
        self._angle = (self._angle - 7) % 360
        self.update()

    def mousePressEvent(self, event):
        event.accept()                       # bloque les touches « à travers » le voile

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHints(HINTS)
        p.fillRect(self.rect(), QColor(8, 8, 20, 225))
        r = px(62)
        center = self.rect().center()
        center.setY(center.y() - px(40))
        ring = QRectF(center.x() - r, center.y() - r, 2 * r, 2 * r)
        p.setBrush(Qt.NoBrush)
        pen = QPen(QColor(255, 255, 255, 38), px(12))
        p.setPen(pen)
        p.drawEllipse(ring)
        pen = QPen(QColor(theme.color("accent")), px(12))
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.drawArc(ring, self._angle * 16, 110 * 16)
        font = QFont()
        font.setPixelSize(px(40))
        font.setWeight(QFont.DemiBold)
        p.setFont(font)
        p.setPen(QColor("white"))
        text_rect = QRectF(0, center.y() + r + px(36), self.width(), px(70))
        p.drawText(text_rect, Qt.AlignCenter, self._text)
        p.end()


class Toast(QLabel):
    """Message temporaire en bas de l'écran (à la place des boîtes de dialogue)."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setProperty("role", "toast")
        self.setAlignment(Qt.AlignCenter)
        self.setWordWrap(True)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        self.hide()

    def show_message(self, text: str, error: bool = False, ms: int = 5000):
        self.setProperty("kind", "error" if error else "info")
        self.style().unpolish(self)
        self.style().polish(self)
        parent = self.parentWidget()
        width = int(min(parent.width() * 0.85, px(1200)))
        self.setText(text)
        self.setFixedWidth(width)
        self.setFixedHeight(self.heightForWidth(width))
        self.move((parent.width() - width) // 2, parent.height() - self.height() - px(70))
        self.raise_()
        self.show()
        self._timer.start(ms)


class FadeStack(QStackedWidget):
    """QStackedWidget avec un fondu enchaîné court entre les pages."""

    def fade_to(self, widget: QWidget, ms: int = 240):
        if self.currentWidget() is widget:
            return
        self.setCurrentWidget(widget)
        effect = QGraphicsOpacityEffect(widget)
        effect.setOpacity(0.0)
        widget.setGraphicsEffect(effect)
        anim = QPropertyAnimation(effect, b"opacity", widget)
        anim.setDuration(ms)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.finished.connect(lambda w=widget: w.setGraphicsEffect(None))
        anim.start(QPropertyAnimation.DeleteWhenStopped)


class PinPad(QWidget):
    """Pavé numérique tactile, affiché en surimpression uniquement quand on touche le cadenas.

    Le code est validé automatiquement dès que le nombre de chiffres attendu est saisi.
    """
    submitted = Signal(str)

    KEYS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "✕", "0", "⌫"]

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self._digits, self._length = "", 4
        self.setFocusPolicy(Qt.StrongFocus)      # pour recevoir les touches du clavier de l'ordinateur
        self.hide()

        outer = QVBoxLayout(self)
        outer.setAlignment(Qt.AlignCenter)
        card = QFrame()
        card.setObjectName("pincard")
        card.setFixedWidth(px(600))
        outer.addWidget(card)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(px(44), px(40), px(44), px(44))
        lay.setSpacing(px(18))

        title = QLabel("Code administrateur")
        title.setProperty("role", "pintitle")
        title.setAlignment(Qt.AlignCenter)
        self.dots = QLabel()
        self.dots.setProperty("role", "pindots")
        self.dots.setAlignment(Qt.AlignCenter)
        self.msg = QLabel(" ")
        self.msg.setProperty("role", "pinmsg")
        self.msg.setAlignment(Qt.AlignCenter)
        lay.addWidget(title)
        lay.addWidget(self.dots)
        lay.addWidget(self.msg)

        grid = QGridLayout()
        grid.setSpacing(px(14))
        for i, key in enumerate(self.KEYS):
            btn = make_button(key, "padkey", lambda k=key: self._press(k))
            btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            btn.setFixedHeight(px(100))
            grid.addWidget(btn, i // 3, i % 3)
        lay.addLayout(grid)

    def open_pad(self, length: int):
        self._length = max(1, length)
        self._digits = ""
        self.msg.setText(" ")
        self._refresh()
        self.setGeometry(self.parentWidget().rect())
        self.raise_()
        self.show()
        self.setFocus()

    def close_pad(self):
        self._digits = ""
        self.hide()

    def show_error(self, text: str):
        self.msg.setText(text)

    def _refresh(self):
        filled = len(self._digits)
        self.dots.setText("  ".join("●" if i < filled else "○" for i in range(self._length)))

    def _press(self, key: str):
        if key == "✕":
            self.close_pad()
        elif key == "⌫":
            self._digits = self._digits[:-1]
            self.msg.setText(" ")
        elif len(self._digits) < self._length:
            self._digits += key
            self.msg.setText(" ")
            if len(self._digits) == self._length:
                QTimer.singleShot(150, self._submit)    # laisse voir le dernier point se remplir
        self._refresh()

    def _submit(self):
        pin, self._digits = self._digits, ""
        self._refresh()
        self.submitted.emit(pin)

    def keyPressEvent(self, event):
        """Clavier de l'ordinateur : chiffres (rangée du haut ou pavé numérique), Retour arrière, Entrée, Échap."""
        key = event.key()
        if Qt.Key_0 <= key <= Qt.Key_9:
            self._press(chr(key))
        elif key in (Qt.Key_Backspace, Qt.Key_Delete):
            self._press("⌫")
        elif key == Qt.Key_Escape:
            self.close_pad()
        elif key in (Qt.Key_Return, Qt.Key_Enter):
            if self._digits:
                self._submit()
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event):
        event.accept()                                   # bloque les touches « à travers » le voile

    def paintEvent(self, _event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(8, 8, 20, 232))
        p.end()


def paint_background(p: QPainter, rect: QRectF, colors: dict, image: QPixmap | None = None, cache: dict | None = None):
    """Dessine le fond de l'événement : dégradé, couleur unie ou photo (recadrée « remplir »
    et assombrie). Utilisé par toutes les pages ET par l'aperçu de l'admin : même rendu partout."""
    mode = colors.get("bg_mode", "gradient")
    c1, c2 = QColor(colors["bg_color1"]), QColor(colors["bg_color2"])

    if mode == "image" and image is not None and not image.isNull():
        size = rect.size().toSize()
        cache = cache if cache is not None else {}
        if cache.get("size") != size or cache.get("src") != image.cacheKey():
            cache.update(size=size, src=image.cacheKey(),
                         pix=image.scaled(size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation))
        pix = cache["pix"]
        source = QRectF((pix.width() - size.width()) / 2, (pix.height() - size.height()) / 2,
                        size.width(), size.height())
        p.drawPixmap(rect.topLeft(), pix, source)
        p.fillRect(rect, QColor(0, 0, 0, int(255 * colors.get("bg_image_dim", 35) / 100)))
    elif mode == "solid":
        p.fillRect(rect, c1)
    else:
        direction = colors.get("bg_gradient_direction", "diagonal")
        end = {"vertical": rect.bottomLeft(), "horizontal": rect.topRight()}.get(direction, rect.bottomRight())
        grad = QLinearGradient(rect.topLeft(), end)
        grad.setColorAt(0, c1)
        grad.setColorAt(1, c2)
        p.fillRect(rect, grad)


class BackgroundWidget(QWidget):
    """Fond commun à toutes les pages : les pages sont transparentes et se posent dessus."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._colors = dict(theme.DEFAULT_COLORS)
        self._image: QPixmap | None = None
        self._cache: dict = {}

    def set_theme(self, colors: dict):
        self._colors = colors
        path = colors.get("bg_image")
        self._image = QPixmap(path) if colors.get("bg_mode") == "image" and path else None
        self._cache = {}
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        paint_background(p, QRectF(self.rect()), self._colors, self._image, self._cache)
        p.end()
