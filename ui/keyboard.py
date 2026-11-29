"""
Clavier virtuel tactile pour la saisie d'une adresse e-mail : grandes touches,
chiffres, et raccourcis pour les domaines courants (@gmail.com, etc.).
"""
from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QLineEdit, QSizePolicy, QVBoxLayout, QWidget

from ui.theme import px
from ui.widgets import make_button

ROWS = ["1234567890", "azertyuiop", "qsdfghjklm", "wxcvbn"]
SYMBOLS = ["@", ".", "-", "_"]
SUFFIXES = [".com", ".fr"]
DOMAINS = ["@gmail.com", "@outlook.fr", "@orange.fr", "@yahoo.fr", "@free.fr"]


class OnScreenKeyboard(QWidget):
    def __init__(self, target: QLineEdit, parent=None):
        super().__init__(parent)
        self.target = target
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(px(10))

        for i, row in enumerate(ROWS):
            line = self._new_row(layout)
            for ch in row:
                self._add_key(line, ch, lambda c=ch: self._insert(c))
            if i == len(ROWS) - 1:
                self._add_key(line, "⌫", self._backspace, stretch=2)

        line = self._new_row(layout)
        for sym in SYMBOLS:
            self._add_key(line, sym, lambda c=sym: self._insert(c))
        for suffix in SUFFIXES:
            self._add_key(line, suffix, lambda c=suffix: self._insert(c), stretch=2)

        line = self._new_row(layout)
        for domain in DOMAINS:
            self._add_key(line, domain, lambda d=domain: self._set_domain(d), role="keyalt")

    @staticmethod
    def _new_row(layout) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(px(10))
        layout.addLayout(row, 1)
        return row

    @staticmethod
    def _add_key(row, label, handler, stretch=1, role="key"):
        btn = make_button(label, role, handler)
        btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        btn.setMinimumHeight(px(70))
        row.addWidget(btn, stretch)

    def _insert(self, text: str):
        self.target.insert(text)

    def _set_domain(self, domain: str):
        self.target.setText(self.target.text().split("@")[0] + domain)

    def _backspace(self):
        self.target.setText(self.target.text()[:-1])
