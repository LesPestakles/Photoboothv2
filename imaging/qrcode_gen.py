"""
Génère un QR code pointant vers l'URL de la photo sur la galerie locale
(voir gallery_server.py), pour que les invités puissent la récupérer sur
leur téléphone sans passer par le mail.
"""
from __future__ import annotations

import qrcode
from PIL import Image


def make_qrcode_image(url: str, box_size: int = 8) -> Image.Image:
    qr = qrcode.QRCode(box_size=box_size, border=2)
    qr.add_data(url)
    qr.make(fit=True)
    return qr.make_image(fill_color="black", back_color="white").convert("RGB")
