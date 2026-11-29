# -*- mode: python ; coding: utf-8 -*-
# Construction du logiciel avec PyInstaller :   pyinstaller --noconfirm packaging/photobooth.spec
# Résultat : dist/Photobooth/ (dossier prêt à être empaqueté par l'installeur, voir installer.iss)
import os
import sys
from PyInstaller.utils.hooks import collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
ICON = os.path.join(SPECPATH, "photobooth.ico")

hidden = []
for package in ("camera", "cloud", "imaging", "mailer", "printing", "data", "ui"):
    hidden += collect_submodules(package)                  # les backends caméra sont importés à la demande : on les inclut tous
hidden += ["PySide6.QtSvg"]
if sys.platform == "win32":
    hidden += ["win32print", "win32api", "win32con", "pywintypes"]     # impression Windows

a = Analysis(
    [os.path.join(ROOT, "main.py")],
    pathex=[ROOT],
    datas=[(os.path.join(ROOT, "stickers_default"), "stickers_default")],     # stickers livrés avec le logiciel
    hiddenimports=hidden,
    excludes=["tkinter", "matplotlib", "scipy", "pytest", "IPython", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets",
              "PySide6.Qt3DCore", "PySide6.QtQuick", "PySide6.QtQml"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="Photobooth",
    console=False,                                           # application graphique : pas de fenêtre noire
    icon=ICON if os.path.exists(ICON) else None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="Photobooth")
