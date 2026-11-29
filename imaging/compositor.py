"""
Traitement d'image, optimisé pour rester fluide sur une borne :

- les JPEG du reflex (24 Mpx) sont décodés à taille réduite (Image.draft),
  ce qui est 2 à 4 fois plus rapide qu'un décodage complet ;
- les filtres s'appliquent APRÈS réduction (donc sur ~2 Mpx, pas 24) ;
- photos réduites et templates sont mis en cache : changer de filtre ou
  valider ne refait presque aucun calcul ;
- un paramètre `scale` permet de générer un aperçu léger à l'écran, et la
  version pleine résolution uniquement pour l'enregistrement/impression.
"""
from __future__ import annotations

import os
import threading
from collections import OrderedDict
from typing import List, Tuple

from PIL import Image, ImageOps

Box = Tuple[int, int, int, int]


def normalize_boxes(photo_box) -> List[Box]:
    """Accepte une zone (x, y, l, h) OU une liste de zones (format multiphotos) ; renvoie toujours une liste."""
    if photo_box and isinstance(photo_box[0], (list, tuple)):
        return [tuple(int(v) for v in b) for b in photo_box]
    return [tuple(int(v) for v in photo_box)]

_lock = threading.Lock()
_PHOTO_CACHE: "OrderedDict[tuple, Image.Image]" = OrderedDict()
_TEMPLATE_CACHE: "OrderedDict[tuple, Image.Image]" = OrderedDict()
_qt_app = None


def _cache_get(cache, key):
    with _lock:
        value = cache.get(key)
        if value is not None:
            cache.move_to_end(key)
        return value


def _cache_put(cache, key, value, limit):
    with _lock:
        cache[key] = value
        cache.move_to_end(key)
        while len(cache) > limit:
            cache.popitem(last=False)


# ----------------------------------------------------------------------
# Templates
# ----------------------------------------------------------------------
def _render_svg(svg_path: str, size: Tuple[int, int]) -> Image.Image:
    """SVG -> image PIL (RGBA) via QtSvg (fourni avec PySide6, aucune DLL en plus)."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication, QImage, QPainter
    from PySide6.QtSvg import QSvgRenderer

    global _qt_app
    if QGuiApplication.instance() is None:   # garde-fou pour les tests isolés
        _qt_app = QGuiApplication([])

    renderer = QSvgRenderer(svg_path)
    if not renderer.isValid():
        raise RuntimeError(f"Fichier SVG invalide ou illisible : {svg_path}")

    w, h = size
    qimg = QImage(w, h, QImage.Format_RGBA8888)
    qimg.fill(Qt.transparent)
    painter = QPainter(qimg)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setRenderHint(QPainter.SmoothPixmapTransform)
    renderer.render(painter)
    painter.end()

    data = bytes(qimg.constBits())[: qimg.sizeInBytes()]
    return Image.frombuffer("RGBA", (w, h), data, "raw", "RGBA", qimg.bytesPerLine(), 1).copy()


_SIZE_CACHE: dict = {}


def template_native_size(template_path: str) -> Tuple[int, int] | None:
    """Taille d'origine du template (px) : c'est la taille de l'image finale."""
    if not template_path or not os.path.exists(template_path):
        return None
    key = (template_path, os.path.getmtime(template_path))
    if key in _SIZE_CACHE:
        return _SIZE_CACHE[key]
    if os.path.splitext(template_path)[1].lower() == ".svg":
        from PySide6.QtSvg import QSvgRenderer
        size = QSvgRenderer(template_path).defaultSize()
        native = (size.width(), size.height())
        if native[0] <= 0 or native[1] <= 0:
            raise RuntimeError("SVG sans dimensions (ajoutez width/height ou un viewBox).")
    else:
        with Image.open(template_path) as im:
            native = im.size
    _SIZE_CACHE[key] = native
    return native


def canvas_size(template_path: str, photo_box: Box, scale: float = 1.0) -> Tuple[int, int]:
    """Taille de l'image finale : celle du template, ou de la zone photo s'il n'y a pas de template."""
    native = template_native_size(template_path)
    if native is None:
        first = normalize_boxes(photo_box)[0]
        native = (first[2], first[3])
    return max(1, int(round(native[0] * scale))), max(1, int(round(native[1] * scale)))


def load_template_as_png(template_path: str, target_size: Tuple[int, int]) -> Image.Image | None:
    """Charge le template (PNG, ou SVG rendu) à la taille cible. Résultat mis en cache."""
    if not template_path or not os.path.exists(template_path):
        return None

    key = (template_path, os.path.getmtime(template_path), target_size)
    cached = _cache_get(_TEMPLATE_CACHE, key)
    if cached is not None:
        return cached

    if os.path.splitext(template_path)[1].lower() == ".svg":
        img = _render_svg(template_path, target_size)
    else:
        img = Image.open(template_path).convert("RGBA").resize(target_size, Image.LANCZOS)

    _cache_put(_TEMPLATE_CACHE, key, img, limit=6)
    return img


# ----------------------------------------------------------------------
# Photos
# ----------------------------------------------------------------------
def load_photo_fitted(photo_path: str, size: Tuple[int, int]) -> Image.Image:
    """Charge la photo, la recadre (centre) au format `size`. Mis en cache."""
    key = (photo_path, size)
    cached = _cache_get(_PHOTO_CACHE, key)
    if cached is not None:
        return cached

    with Image.open(photo_path) as img:
        side = max(size)
        img.draft("RGB", (side, side))        # décodage JPEG à taille réduite
        img = ImageOps.exif_transpose(img).convert("RGB")
        fitted = ImageOps.fit(img, size, Image.LANCZOS)

    _cache_put(_PHOTO_CACHE, key, fitted, limit=8)
    return fitted


def apply_filter(photo: Image.Image, filter_name: str) -> Image.Image:
    if filter_name == "bw":
        return ImageOps.grayscale(photo).convert("RGB")
    if filter_name == "sepia":
        gray = ImageOps.grayscale(photo)
        return ImageOps.colorize(gray, black="#3a2812", white="#f2e0c0").convert("RGB")
    return photo


def preview_scale_for(photo_box: Box, template_path: str = "", long_side: int = 1100) -> float:
    """Échelle d'aperçu : le plus grand côté de l'image d'aperçu fait ~long_side px."""
    cw, ch = canvas_size(template_path, photo_box, 1.0)
    return min(1.0, long_side / max(1, max(cw, ch)))


def compose_with_template(
    photo_path: str,
    template_path: str,
    photo_box: Box,
    filter_name: str = "none",
    scale: float = 1.0,
) -> Image.Image:
    """Insère la photo dans la zone `photo_box` (x, y, w, h) sous le cadre.
    `photo_box` est exprimé dans le repère du template (sa taille d'origine)."""
    photo_box = normalize_boxes(photo_box)[0]
    x, y, w, h = [max(0, int(round(v * scale))) for v in photo_box]
    w, h = max(1, w), max(1, h)

    fitted = apply_filter(load_photo_fitted(photo_path, (w, h)), filter_name)
    template = None
    if template_path and template_native_size(template_path):
        template = load_template_as_png(template_path, canvas_size(template_path, photo_box, scale))
    if template is None:
        return fitted

    result = Image.new("RGBA", template.size, (255, 255, 255, 255))
    result.paste(fitted.convert("RGBA"), (x, y))
    result.alpha_composite(template)       # le cadre passe au-dessus
    return result.convert("RGB")


def assemble_strip(photos: List[Image.Image], layout: str = "strip3") -> Image.Image:
    """Assemble plusieurs photos en bande verticale ou grille 2x2."""
    if not photos:
        raise ValueError("Aucune photo à assembler.")

    w, h = photos[0].size
    if layout == "grid2x2":
        cols, rows = 2, 2
        canvas = Image.new("RGB", (w * cols, h * rows), "white")
        for i, p in enumerate(photos[: cols * rows]):
            canvas.paste(p, ((i % cols) * w, (i // cols) * h))
        return canvas

    canvas = Image.new("RGB", (w, h * len(photos)), "white")
    for i, p in enumerate(photos):
        canvas.paste(p, (0, i * h))
    return canvas


def is_multi(photo_box, n_photos: int, template_path: str) -> bool:
    """Format multiphotos : plusieurs zones sous UN SEUL template, une photo par zone."""
    boxes = normalize_boxes(photo_box)
    return len(boxes) >= n_photos > 1 and has_template(template_path)


def compose_zones(photo_paths: List[str], template_path: str, boxes: List[Box],
                  filter_name: str = "none", scale: float = 1.0) -> Image.Image:
    """La photo n°i se place sous le template dans la zone n°i ; le template est posé une seule fois par-dessus."""
    cw, ch = canvas_size(template_path, boxes, scale)
    canvas = Image.new("RGBA", (cw, ch), (255, 255, 255, 255))
    for path, (x, y, w, h) in zip(photo_paths, boxes):
        x, y, w, h = int(round(x * scale)), int(round(y * scale)), max(1, int(round(w * scale))), max(1, int(round(h * scale)))
        canvas.paste(apply_filter(load_photo_fitted(path, (w, h)), filter_name).convert("RGBA"), (x, y))
    template = load_template_as_png(template_path, (cw, ch))
    if template is not None:
        canvas.alpha_composite(template)
    return canvas.convert("RGB")


def plain_cells(boxes: List[Box], cw: int, ch: int) -> List[Tuple[int, int, int, int]]:
    """Version SANS cadre d'un format multiphotos : chaque photo occupe une « cellule » et les cellules couvrent
    TOUT le format (aucune bande). Les cellules sont déduites des zones : les frontières passent à mi-chemin
    entre deux zones voisines (bande verticale, ligne horizontale ou grille). Renvoie (x0, y0, x1, y1) par zone."""
    n = len(boxes)
    cy = lambda b: b[1] + b[3] / 2
    rows: list = []
    for i in sorted(range(n), key=lambda i: (cy(boxes[i]), boxes[i][0])):          # regroupe les zones par rangée
        if rows and abs(cy(boxes[i]) - rows[-1]["cy"]) < 0.5 * min(boxes[j][3] for j in rows[-1]["idx"] + [i]):
            rows[-1]["idx"].append(i)
        else:
            rows.append({"cy": cy(boxes[i]), "idx": [i]})
    tops = [min(boxes[i][1] for i in r["idx"]) for r in rows]
    bottoms = [max(boxes[i][1] + boxes[i][3] for i in r["idx"]) for r in rows]
    cells: list = [None] * n
    for r, row in enumerate(rows):
        y0 = 0 if r == 0 else (bottoms[r - 1] + tops[r]) / 2
        y1 = ch if r == len(rows) - 1 else (bottoms[r] + tops[r + 1]) / 2
        idx = sorted(row["idx"], key=lambda i: boxes[i][0])
        for c, i in enumerate(idx):
            x, w = boxes[i][0], boxes[i][2]
            x0 = 0 if c == 0 else (boxes[idx[c - 1]][0] + boxes[idx[c - 1]][2] + x) / 2
            x1 = cw if c == len(idx) - 1 else (x + w + boxes[idx[c + 1]][0]) / 2
            cell = tuple(int(round(v)) for v in (x0, y0, x1, y1))
            bad = cell[2] - cell[0] < 8 or cell[3] - cell[1] < 8                # zones qui se chevauchent : on garde la zone
            cells[i] = (boxes[i][0], boxes[i][1], boxes[i][0] + boxes[i][2], boxes[i][1] + boxes[i][3]) if bad else cell
    return cells


def auto_boxes(template_path: str, base_box, n: int, arrangement: str = "vertical") -> List[List[int]]:
    """Dispose automatiquement `n` zones de même format que `base_box` sur le template :
    « vertical » (bandelette), « horizontal » (ligne) ou « grid » (grille). Espace libre réparti régulièrement."""
    b = normalize_boxes(base_box)[0]
    if not has_template(template_path):
        return [list(b) for _ in range(n)]
    cw, ch = canvas_size(template_path, b, 1.0)
    cols, rows = (n, 1) if arrangement == "horizontal" else ((2 if n <= 4 else 3), -(-n // (2 if n <= 4 else 3))) if arrangement == "grid" else (1, n)
    gap = 0.03 * min(cw, ch)
    k = min(1.0, (cw - (cols + 1) * gap) / (cols * b[2]), (ch - (rows + 1) * gap) / (rows * b[3]))     # même réduction en l et h
    w, h = max(10, int(b[2] * k)), max(10, int(b[3] * k))
    gx, gy = (cw - cols * w) / (cols + 1), (ch - rows * h) / (rows + 1)
    out = []
    for i in range(n):
        r, c = divmod(i, cols)
        out.append([int(round(gx + c * (w + gx))), int(round(gy + r * (h + gy))), w, h])
    return out


def render_session(
    photo_paths: List[str], template_path: str, photo_box, filter_name: str = "none",
    layout: str = "single", scale: float = 1.0,
) -> Image.Image:
    """Image finale d'une session : une photo, plusieurs photos sous un même template (zones), ou — sans zones
    multiples — une bande/grille de photos chacune encadrée."""
    boxes = normalize_boxes(photo_box)
    if is_multi(boxes, len(photo_paths), template_path):
        return compose_zones(photo_paths, template_path, boxes[:len(photo_paths)], filter_name, scale)
    photos = [compose_with_template(p, template_path, boxes[0], filter_name, scale) for p in photo_paths]
    return photos[0] if len(photos) == 1 else assemble_strip(photos, layout)


def render_session_plain(
    photo_paths: List[str], template_path: str, photo_box, filter_name: str = "none",
    layout: str = "single", scale: float = 1.0,
) -> Image.Image:
    """Version SANS cadre : même format que l'image avec cadre (taille du template), mais la photo occupe TOUTE
    l'image (recadrage « remplir », sans bandes ni dézoom). En multiphotos : une cellule par photo, cellules
    jointives sur tout le format."""
    boxes = normalize_boxes(photo_box)
    n = len(photo_paths)
    if is_multi(boxes, n, template_path):
        ncw, nch = canvas_size(template_path, boxes, 1.0)
        canvas = Image.new("RGB", canvas_size(template_path, boxes, scale), (255, 255, 255))
        for path, (x0, y0, x1, y1) in zip(photo_paths, plain_cells(boxes[:n], ncw, nch)):
            x0, y0, x1, y1 = (int(round(v * scale)) for v in (x0, y0, x1, y1))   # mêmes arrondis aux frontières : pas de fente
            canvas.paste(apply_filter(load_photo_fitted(path, (max(1, x1 - x0), max(1, y1 - y0))), filter_name), (x0, y0))
        return canvas
    size = canvas_size(template_path, boxes, scale)
    photos = [apply_filter(load_photo_fitted(p, size), filter_name) for p in photo_paths]
    return photos[0] if len(photos) == 1 else assemble_strip(photos, layout)


def has_template(template_path: str) -> bool:
    return bool(template_path) and os.path.exists(template_path)


def warm_cache(photo_paths: List[str], template_path: str, photo_box, scale: float = 1.0, plain: bool = False):
    """Précalcule en arrière-plan ce qui servira à l'enregistrement final."""
    boxes = normalize_boxes(photo_box)
    n = len(photo_paths)
    if is_multi(boxes, n, template_path):
        for path, (x, y, w, h) in zip(photo_paths, boxes):
            load_photo_fitted(path, (max(1, int(round(w * scale))), max(1, int(round(h * scale)))))
        load_template_as_png(template_path, canvas_size(template_path, boxes, scale))
        if plain:
            ncw, nch = canvas_size(template_path, boxes, 1.0)
            for path, (x0, y0, x1, y1) in zip(photo_paths, plain_cells(boxes[:n], ncw, nch)):
                x0, y0, x1, y1 = (int(round(v * scale)) for v in (x0, y0, x1, y1))
                load_photo_fitted(path, (max(1, x1 - x0), max(1, y1 - y0)))
        return
    w, h = [max(1, int(round(v * scale))) for v in boxes[0][2:]]
    for p in photo_paths:
        load_photo_fitted(p, (w, h))
    if template_path and template_native_size(template_path):
        load_template_as_png(template_path, canvas_size(template_path, boxes, scale))
        if plain:
            size = canvas_size(template_path, boxes, scale)
            for p in photo_paths:
                load_photo_fitted(p, size)


# ----------------------------------------------------------------------
# Stickers
# ----------------------------------------------------------------------
# Un sticker est décrit par des valeurs relatives à l'image finale (donc valables
# pour l'aperçu comme pour l'image pleine résolution) :
#   {"path": fichier PNG/SVG, "cx": centre x (0..1), "cy": centre y (0..1),
#    "w": largeur (fraction de la largeur de l'image), "rot": degrés (sens horaire), "flip": miroir}
_STICKER_CACHE: "OrderedDict[tuple, Image.Image]" = OrderedDict()
_ASPECT_CACHE: dict = {}


def sticker_aspect(path: str) -> float:
    """Rapport largeur/hauteur d'origine d'un sticker."""
    key = (path, os.path.getmtime(path))
    if key not in _ASPECT_CACHE:
        if path.lower().endswith(".svg"):
            from PySide6.QtSvg import QSvgRenderer
            size = QSvgRenderer(path).defaultSize()
            w, h = size.width(), size.height()
        else:
            with Image.open(path) as im:
                w, h = im.size
        _ASPECT_CACHE[key] = (w / h) if w > 0 and h > 0 else 1.0
    return _ASPECT_CACHE[key]


def sticker_rgba(path: str, size: Tuple[int, int]) -> Image.Image:
    """Sticker (RGBA) à la taille demandée, mis en cache."""
    key = (path, os.path.getmtime(path), size)
    cached = _cache_get(_STICKER_CACHE, key)
    if cached is not None:
        return cached
    if path.lower().endswith(".svg"):
        img = _render_svg(path, size)
    else:
        img = Image.open(path).convert("RGBA").resize(size, Image.LANCZOS)
    _cache_put(_STICKER_CACHE, key, img, limit=60)
    return img


def _sticker_pixel_size(sticker: dict, canvas_w: int) -> Tuple[int, int]:
    w = max(8, int(round(sticker["w"] * canvas_w)))
    return w, max(8, int(round(w / sticker_aspect(sticker["path"]))))


def apply_stickers(image: Image.Image, stickers: list) -> Image.Image:
    """Incruste les stickers (dans l'ordre : le dernier est au premier plan)."""
    if not stickers:
        return image
    W, H = image.size
    canvas = image.convert("RGBA")
    for s in stickers:
        if not os.path.exists(s["path"]):
            continue
        sp = sticker_rgba(s["path"], _sticker_pixel_size(s, W))
        if s.get("flip"):
            sp = ImageOps.mirror(sp)
        if s.get("rot"):
            sp = sp.rotate(-s["rot"], resample=Image.BICUBIC, expand=True)   # PIL tourne dans le sens inverse
        x = int(round(s["cx"] * W - sp.width / 2))
        y = int(round(s["cy"] * H - sp.height / 2))
        x0, y0 = max(0, -x), max(0, -y)                                       # on coupe ce qui dépasse de l'image
        x1, y1 = min(sp.width, W - x), min(sp.height, H - y)
        if x1 > x0 and y1 > y0:
            canvas.alpha_composite(sp.crop((x0, y0, x1, y1)), (max(0, x), max(0, y)))
    return canvas.convert("RGB")


def source_size(photo_path: str) -> Tuple[int, int]:
    """Dimensions d'une photo une fois remise à l'endroit (orientation EXIF)."""
    with Image.open(photo_path) as im:
        w, h = im.size
        if im.getexif().get(274) in (5, 6, 7, 8):
            w, h = h, w
    return w, h


def total_canvas_size(template_path: str, photo_box: Box, n_photos: int, layout: str) -> Tuple[int, int]:
    """Taille de l'image finale entière (une cellule, ou bande/grille de plusieurs)."""
    cw, ch = canvas_size(template_path, photo_box, 1.0)
    if n_photos <= 1 or is_multi(photo_box, n_photos, template_path):
        return cw, ch
    return (cw * 2, ch * 2) if layout == "grid2x2" else (cw, ch * n_photos)


def plain_stickers(stickers: list, template_path: str, photo_box: Box, photo_paths: List[str], layout: str) -> list:
    """Replace les stickers pour la version SANS cadre.

    Dans la version sans cadre, la photo est recadrée autrement (elle remplit tout
    le format) : un sticker posé sur une tête doit suivre la tête. On applique donc
    le même zoom que celui qui sépare les deux recadrages, autour du centre de la zone photo."""
    if not stickers:
        return []
    boxes = normalize_boxes(photo_box)
    if is_multi(boxes, len(photo_paths), template_path):
        n = len(photo_paths)
        W, H = canvas_size(template_path, boxes, 1.0)
        cells = plain_cells(boxes[:n], W, H)
        out = []
        for s in stickers:
            x, y = s["cx"] * W, s["cy"] * H
            idx = next((i for i, b in enumerate(boxes[:n]) if b[0] <= x <= b[0] + b[2] and b[1] <= y <= b[1] + b[3]), None)
            if idx is None:                                            # sur le décor du template : zone la plus proche
                idx = min(range(n), key=lambda i: (x - boxes[i][0] - boxes[i][2] / 2) ** 2 + (y - boxes[i][1] - boxes[i][3] / 2) ** 2)
            bx, by, bw, bh = boxes[idx]
            x0, y0, x1, y1 = cells[idx]
            sw, sh = source_size(photo_paths[idx])
            k = max((x1 - x0) / sw, (y1 - y0) / sh) / max(bw / sw, bh / sh)         # zoom « cellule » / zoom « zone »
            out.append({**s, "cx": ((x0 + x1) / 2 + (x - bx - bw / 2) * k) / W,
                        "cy": ((y0 + y1) / 2 + (y - by - bh / 2) * k) / H, "w": s["w"] * k})
        return out
    photo_box = boxes[0]
    cw, ch = canvas_size(template_path, photo_box, 1.0)
    bx, by, bw, bh = photo_box
    zx, zy = bx + bw / 2, by + bh / 2
    n = len(photo_paths)
    W, H = total_canvas_size(template_path, photo_box, n, layout)
    grid = layout == "grid2x2" and n > 1
    out = []
    for s in stickers:
        x, y = s["cx"] * W, s["cy"] * H
        if n <= 1:
            idx, ox, oy = 0, 0, 0
        elif grid:
            col, row = min(1, int(x // cw)), min(1, int(y // ch))
            idx, ox, oy = row * 2 + col, col * cw, row * ch
        else:
            idx = min(n - 1, int(y // ch))
            ox, oy = 0, idx * ch
        if idx >= n:
            out.append(dict(s))                                   # cellule vide : rien à recaler
            continue
        sw, sh = source_size(photo_paths[idx])
        k = max(cw / sw, ch / sh) / max(bw / sw, bh / sh)         # zoom plain / zoom avec cadre
        nx = ox + cw / 2 + (x - ox - zx) * k
        ny = oy + ch / 2 + (y - oy - zy) * k
        out.append({**s, "cx": nx / W, "cy": ny / H, "w": s["w"] * k})
    return out


def warm_stickers(stickers: list, canvas_size_px: Tuple[int, int]):
    """À appeler depuis le thread de l'interface : prépare les stickers SVG avant le calcul en arrière-plan."""
    for s in stickers:
        if os.path.exists(s["path"]):
            sticker_rgba(s["path"], _sticker_pixel_size(s, canvas_size_px[0]))
