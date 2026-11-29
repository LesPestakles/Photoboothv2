"""
Impression de la photo finale, avec une implémentation par OS :
- Windows : verbe "print" via ShellExecute (utilise le pilote/l'imprimante
  par défaut, ou une imprimante nommée si précisée).
- Linux : commande `lp` (CUPS), standard sur la quasi-totalité des
  distributions.
"""
from __future__ import annotations

import os
import platform
import subprocess


class PrintError(Exception):
    pass


def list_printers() -> list[str]:
    system = platform.system()
    if system == "Windows":
        import win32print  # nécessite pywin32
        return [p[2] for p in win32print.EnumPrinters(win32print.PRINTER_ENUM_LOCAL)]
    else:
        try:
            result = subprocess.run(["lpstat", "-p"], capture_output=True, text=True)
            names = []
            for line in result.stdout.splitlines():
                if line.startswith("printer "):
                    names.append(line.split()[1])
            return names
        except FileNotFoundError:
            return []


def print_photo(photo_path: str, printer_name: str = "", copies: int = 1) -> None:
    if not os.path.exists(photo_path):
        raise PrintError(f"Fichier introuvable : {photo_path}")

    system = platform.system()

    if system == "Windows":
        try:
            import win32api
            import win32print

            target_printer = printer_name or win32print.GetDefaultPrinter()
            for _ in range(max(1, copies)):
                win32api.ShellExecute(
                    0, "printto", photo_path, f'"{target_printer}"', ".", 0
                )
        except Exception as e:
            raise PrintError(f"Échec de l'impression Windows : {e}")
    else:
        cmd = ["lp"]
        if printer_name:
            cmd += ["-d", printer_name]
        cmd += ["-n", str(max(1, copies)), photo_path]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            raise PrintError(f"Échec de l'impression (lp) : {result.stderr}")
