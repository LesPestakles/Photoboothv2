"""
Thème visuel de la borne.

- Les COULEURS viennent de l'événement ouvert (fond, accent, texte) : changer
  quelques réglages en admin recolore toutes les pages d'un coup, sans toucher
  au code de chaque page. Les couleurs de surface (boutons, cartes) sont
  dérivées de la couleur du texte, donc cohérentes sur fond clair comme sombre.
- Les TAILLES passent par px(), adaptée à la résolution de l'écran
  (référence : 1080 px de haut).
- La feuille de style invité n'utilise que des sélecteurs [role="..."] : elle
  n'affecte jamais la fenêtre d'administration, qui garde son thème sombre.
"""
from __future__ import annotations

import re

_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

DEFAULT_COLORS = {
    "bg_mode": "gradient",
    "bg_color1": "#1c1038",
    "bg_color2": "#0b1c33",
    "bg_gradient_direction": "diagonal",
    "bg_image": "",
    "bg_image_dim": 35,
    "accent_color": "#ff5f7e",
    "accent_color2": "#ff9a5c",
    "text_color": "#f4f4f8",
}

_scale = 1.0
_colors = dict(DEFAULT_COLORS)


# ----------------------------------------------------------------------
# Échelle d'affichage
# ----------------------------------------------------------------------
def set_scale(value: float) -> None:
    global _scale
    _scale = max(0.55, min(2.4, value))


def scale_for_screen(screen) -> float:
    return screen.size().height() / 1080.0


def px(value: float) -> int:
    return max(1, int(round(value * _scale)))


# ----------------------------------------------------------------------
# Couleurs
# ----------------------------------------------------------------------
def safe_hex(value, default: str) -> str:
    return value if isinstance(value, str) and _HEX_RE.match(value) else default


def _rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def rgba(hex_color: str, alpha: float) -> str:
    r, g, b = _rgb(hex_color)
    return f"rgba({r},{g},{b},{alpha})"


def shade(hex_color: str, factor: float) -> str:
    """Assombrit (factor < 1) ou éclaircit (> 1) une couleur."""
    r, g, b = (max(0, min(255, int(c * factor))) for c in _rgb(hex_color))
    return f"#{r:02x}{g:02x}{b:02x}"


def on_color(hex_color: str) -> str:
    """Couleur de texte lisible (blanc ou presque noir) sur un fond donné."""
    r, g, b = _rgb(hex_color)
    luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255
    return "#16161f" if luminance > 0.62 else "#ffffff"


def colors_from(settings: dict) -> dict:
    """Extrait et valide les réglages de couleur d'un événement."""
    out = dict(DEFAULT_COLORS)
    for key in ("bg_color1", "bg_color2", "accent_color", "accent_color2", "text_color"):
        out[key] = safe_hex(settings.get(key), DEFAULT_COLORS[key])
    out["bg_mode"] = settings.get("bg_mode") if settings.get("bg_mode") in ("gradient", "solid", "image") else "gradient"
    out["bg_gradient_direction"] = (settings.get("bg_gradient_direction")
                                    if settings.get("bg_gradient_direction") in ("diagonal", "vertical", "horizontal")
                                    else "diagonal")
    out["bg_image"] = settings.get("bg_image") or ""
    try:
        out["bg_image_dim"] = max(0, min(90, int(settings.get("bg_image_dim", 35))))
    except (TypeError, ValueError):
        out["bg_image_dim"] = 35
    return out


def set_colors(colors: dict) -> None:
    """Définit le thème actif (couleurs de l'événement ouvert)."""
    global _colors
    _colors = colors


def color(name: str) -> str:
    """Couleur du thème actif : 'accent', 'accent2', 'text', 'bg1', 'bg2'."""
    return _colors[{"accent": "accent_color", "accent2": "accent_color2", "text": "text_color",
                    "bg1": "bg_color1", "bg2": "bg_color2"}[name]]


# ----------------------------------------------------------------------
# Feuille de style de l'interface INVITÉ (sélecteurs par rôle uniquement)
# ----------------------------------------------------------------------
def kiosk_stylesheet(colors: dict) -> str:
    p = px
    a1, a2, text = colors["accent_color"], colors["accent_color2"], colors["text_color"]
    grad = f"qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {a1}, stop:1 {a2})"
    grad_pressed = (f"qlineargradient(x1:0, y1:0, x2:1, y2:0, "
                    f"stop:0 {shade(a1, 0.85)}, stop:1 {shade(a2, 0.85)})")
    on_accent = on_color(a1)
    surface, surface_hover, surface_press = rgba(text, 0.10), rgba(text, 0.16), rgba(text, 0.26)
    line = rgba(text, 0.20)
    muted = rgba(text, 0.72)

    return f"""
QLabel[role="title"]    {{ font-size: {p(104)}px; font-weight: 800; color: {text}; }}
QLabel[role="subtitle"] {{ font-size: {p(40)}px; color: {muted}; }}
QLabel[role="h1"]       {{ font-size: {p(54)}px; font-weight: 700; color: {text}; }}
QLabel[role="hint"]     {{ font-size: {p(30)}px; color: {muted}; }}

/* NB : Qt n'arrondit pas si le rayon dépasse la moitié de la hauteur du bouton */
QPushButton[role="primary"] {{
    background: {grad}; color: {on_accent}; border: none; border-radius: {p(44)}px;
    font-size: {p(46)}px; font-weight: 700; padding: {p(24)}px {p(64)}px;
}}
QPushButton[role="primary"]:pressed {{ background: {grad_pressed}; }}
QPushButton[role="hero"] {{
    background: {grad}; color: {on_accent}; border: none; border-radius: {p(76)}px;
    font-size: {p(54)}px; font-weight: 700; padding: {p(24)}px {p(90)}px;
}}
QPushButton[role="hero"]:pressed {{ background: {grad_pressed}; }}

QPushButton[role="action"] {{
    background: {surface}; color: {text}; border: 2px solid {line};
    border-radius: {p(30)}px; font-size: {p(40)}px; font-weight: 600;
    text-align: left; padding: {p(26)}px {p(44)}px;
}}
QPushButton[role="action"]:pressed {{ background: {grad}; color: {on_accent}; border-color: transparent; }}

QPushButton[role="ghost"] {{
    background: transparent; color: {text}; border: 2px solid {rgba(text, 0.38)};
    border-radius: {p(30)}px; font-size: {p(30)}px; padding: {p(16)}px {p(40)}px;
}}
QPushButton[role="ghost"]:pressed {{ background: {surface_press}; }}

QPushButton[role="chip"] {{
    background: {surface}; color: {text}; border: 2px solid {line};
    border-radius: {p(30)}px; font-size: {p(30)}px; font-weight: 600; padding: {p(14)}px {p(44)}px;
}}
QPushButton[role="chip"]:checked {{ background: {grad}; color: {on_accent}; border-color: transparent; }}

QPushButton[role="key"] {{
    background: {rgba(text, 0.14)}; color: {text}; border: none; border-radius: {p(16)}px;
    font-size: {p(36)}px; font-weight: 600; padding: 0;
}}
QPushButton[role="key"]:pressed {{ background: {grad}; color: {on_accent}; }}
QPushButton[role="keyalt"] {{
    background: {rgba(text, 0.07)}; color: {text}; border: 1px solid {line};
    border-radius: {p(16)}px; font-size: {p(26)}px; padding: 0;
}}
QPushButton[role="keyalt"]:pressed {{ background: {surface_press}; }}

QPushButton[role="sticker"] {{
    background: {rgba(text, 0.10)}; border: 2px solid {line}; border-radius: {p(28)}px; padding: 0;
}}
QPushButton[role="sticker"]:pressed {{ background: {rgba(text, 0.22)}; border-color: {a1}; }}

QPushButton[role="lock"] {{
    background: {rgba(text, 0.10)}; border: none; border-radius: {p(40)}px;
    font-size: {p(40)}px; padding: 0;
}}
QPushButton[role="lock"]:pressed {{ background: {surface_press}; }}
QPushButton[role="close"] {{
    background: {rgba(text, 0.14)}; color: {text}; border: none; border-radius: {p(40)}px;
    font-size: {p(40)}px; font-weight: 700; padding: 0;
}}
QPushButton[role="close"]:pressed {{ background: {grad}; color: {on_accent}; }}

QLineEdit[role="email"] {{
    background: rgba(255,255,255,0.96); color: #1a1a2e; border: none;
    border-radius: {p(26)}px; padding: {p(14)}px {p(30)}px; font-size: {p(48)}px;
    selection-background-color: {a1};
}}

QLabel[role="qr"] {{ background: white; border-radius: {p(34)}px; padding: {p(26)}px; }}

QProgressBar[role="countdown"] {{
    background: {rgba(text, 0.18)}; border: none; border-radius: {p(5)}px;
    min-height: {p(10)}px; max-height: {p(10)}px;
}}
QProgressBar[role="countdown"]::chunk {{ background: {grad}; border-radius: {p(5)}px; }}

/* --- éléments en surimpression : couleurs fixes (lisibles sur n'importe quel fond) --- */
QLabel[role="toast"] {{
    background: rgba(32,32,50,0.97); color: white; border-radius: {p(26)}px;
    padding: {p(22)}px {p(38)}px; font-size: {p(30)}px; border: 2px solid rgba(255,255,255,0.22);
}}
QLabel[role="toast"][kind="error"] {{ background: rgba(122,22,44,0.97); border-color: #ff6b81; }}

QFrame#pincard {{
    background: rgba(28,28,48,0.98); border: 2px solid rgba(255,255,255,0.16);
    border-radius: {p(40)}px;
}}
QLabel[role="pintitle"] {{ font-size: {p(40)}px; font-weight: 700; color: white; }}
QLabel[role="pindots"]  {{ font-size: {p(64)}px; color: white; }}
QLabel[role="pinmsg"]   {{ font-size: {p(28)}px; color: #ff8a9b; }}
QPushButton[role="padkey"] {{
    background: rgba(255,255,255,0.14); color: white; border: none; border-radius: {p(16)}px;
    font-size: {p(36)}px; font-weight: 600; padding: 0;
}}
QPushButton[role="padkey"]:pressed {{ background: {grad}; color: {on_accent}; }}
"""


def _check_icon() -> str:
    """Petite coche blanche (PNG) pour les cases à cocher de l'admin, créée au besoin."""
    import os
    from paths import DATA_DIR
    path = os.path.join(DATA_DIR, "assets", "ui", "check.png")
    if not os.path.exists(path):
        try:
            from PIL import Image, ImageDraw
            os.makedirs(os.path.dirname(path), exist_ok=True)
            img = Image.new("RGBA", (96, 96), (0, 0, 0, 0))
            ImageDraw.Draw(img).line([(22, 50), (42, 70), (76, 28)], fill=(255, 255, 255, 255), width=12, joint="curve")
            img.save(path)
        except Exception:                                   # noqa: BLE001
            return ""
    return path.replace("\\", "/")


# ----------------------------------------------------------------------
# Feuille de style de l'ADMINISTRATION (thème sombre fixe, sélecteurs génériques)
# ----------------------------------------------------------------------
def admin_stylesheet() -> str:
    p = px
    a1 = DEFAULT_COLORS["accent_color"]
    check = _check_icon()
    return f"""
* {{ font-family: "Segoe UI", "Inter", "Helvetica Neue", "DejaVu Sans", Arial, sans-serif; outline: 0; }}
QCheckBox {{ spacing: {p(10)}px; }}
QCheckBox::indicator {{ width: {p(22)}px; height: {p(22)}px; border-radius: {p(6)}px;
                        border: 2px solid rgba(255,255,255,0.5); background: rgba(255,255,255,0.06); }}
QCheckBox::indicator:checked {{ background: {a1}; border-color: {a1}; {"image: url(" + check + ");" if check else ""} }}
QCheckBox::indicator:disabled {{ border-color: rgba(255,255,255,0.2); }}
QDialog, QMessageBox, QInputDialog {{ background: #171726; }}
QLabel, QCheckBox, QRadioButton, QGroupBox {{ color: #f4f4f8; font-size: {p(17)}px; background: transparent; }}
QGroupBox {{ border: 1px solid rgba(255,255,255,0.14); border-radius: {p(10)}px; margin-top: {p(14)}px;
             padding-top: {p(12)}px; font-weight: 600; }}
QGroupBox::title {{ subcontrol-origin: margin; left: {p(14)}px; padding: 0 {p(6)}px; }}
QLabel[muted="true"] {{ color: rgba(255,255,255,0.6); font-size: {p(15)}px; }}

QPushButton {{
    background: rgba(255,255,255,0.10); color: white;
    border: 1px solid rgba(255,255,255,0.18); border-radius: {p(10)}px;
    padding: {p(8)}px {p(18)}px; font-size: {p(17)}px;
}}
QPushButton:hover   {{ background: rgba(255,255,255,0.16); }}
QPushButton:pressed {{ background: rgba(255,255,255,0.26); }}
QPushButton:disabled {{ color: rgba(255,255,255,0.35); }}
QPushButton[accent="true"] {{ background: {a1}; border: none; font-weight: 700; }}
QPushButton[accent="true"]:hover {{ background: #ff7893; }}
QPushButton[danger="true"] {{ border-color: #ff6b81; color: #ff8a9b; }}

QLineEdit, QSpinBox, QComboBox, QPlainTextEdit, QListWidget {{
    background: rgba(255,255,255,0.08); color: white;
    border: 1px solid rgba(255,255,255,0.22); border-radius: {p(8)}px;
    padding: {p(7)}px {p(10)}px; font-size: {p(17)}px; selection-background-color: {a1};
}}
QSpinBox, QComboBox, QLineEdit {{ min-height: {p(24)}px; }}
QListWidget::item {{ padding: {p(10)}px; border-radius: {p(8)}px; }}
QListWidget::item:selected {{ background: rgba(255,95,126,0.35); color: white; }}
QComboBox QAbstractItemView {{ background: #222236; color: white; selection-background-color: {a1}; }}
QTabWidget::pane {{ border: 1px solid rgba(255,255,255,0.14); border-radius: {p(10)}px; top: -1px; }}
QTabBar::tab {{
    background: transparent; color: rgba(255,255,255,0.6);
    padding: {p(11)}px {p(12)}px; font-size: {p(16)}px; border-bottom: 3px solid transparent;
}}
QTabBar::tab:selected {{ color: white; border-bottom: 3px solid {a1}; }}
QTabBar::tab:hover {{ color: white; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: {p(12)}px; margin: 0; }}
QScrollBar:horizontal {{ background: transparent; height: {p(12)}px; margin: 0; }}
QScrollBar::handle:vertical {{ background: rgba(255,255,255,0.28); border-radius: {p(5)}px; min-height: {p(40)}px; margin: 0 {p(2)}px; }}
QScrollBar::handle:horizontal {{ background: rgba(255,255,255,0.28); border-radius: {p(5)}px; min-width: {p(40)}px; margin: {p(2)}px 0; }}
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {{ background: rgba(255,255,255,0.45); }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QSlider::groove:horizontal {{ height: {p(6)}px; background: rgba(255,255,255,0.2); border-radius: {p(3)}px; }}
QSlider::handle:horizontal {{ background: {a1}; width: {p(18)}px; margin: -{p(7)}px 0; border-radius: {p(9)}px; }}
"""
