"""Small reusable parts of the main window."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Sequence
from tkinter import ttk

ACCENT = "#1f5f8b"
URGENT_COLOR = "#a4262c"
REVIEW_COLOR = "#8a5300"
CAUTION_BACKGROUND, CAUTION_TEXT = "#fff4d6", "#5c3d00"
CARD = "#ffffff"
CARD_CHOSEN = "#e3eef6"
BORDER = "#c9d1d9"
MUTED = "#57606a"


def scale(widget: tk.Misc) -> float:
    """1 at normal size, 1.5 on a screen set to 150%. Fonts follow it by themselves."""
    return widget.winfo_fpixels("1i") / 96


class Card(tk.Frame):
    """A large figure with a label. Choosing it, by mouse or keyboard, filters the table."""

    def __init__(self, parent: tk.Misc, choose: Callable[[str], None]) -> None:
        super().__init__(
            parent,
            background=CARD,
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=ACCENT,
            cursor="hand2",
            takefocus=True,
        )
        self.key = ""
        self._choose = choose
        pad = round(10 * scale(self))
        self.number = tk.Label(self, background=CARD, font=("Segoe UI", 16, "bold"), anchor="w")
        self.number.pack(fill="x", padx=pad, pady=(pad // 2, 0))
        self.label = tk.Label(self, background=CARD, foreground=MUTED, anchor="w")
        self.label.pack(fill="x", padx=pad, pady=(0, pad // 2))
        for widget in (self, self.number, self.label):
            widget.bind("<Button-1>", self._chosen)
        self.bind("<Return>", self._chosen)
        self.bind("<space>", self._chosen)

    def _chosen(self, _: object) -> None:
        self.focus_set()
        self._choose(self.key)

    def show(self, key: str, label: str, count: int, color: str) -> None:
        self.key = key
        self.label.configure(text=label)
        self.number.configure(text=f"{count:,}", foreground=color if count else MUTED)

    def mark(self, chosen: bool) -> None:
        color = CARD_CHOSEN if chosen else CARD
        for widget in (self, self.number, self.label):
            widget.configure(background=color)


class Guide(ttk.Frame):
    """Shown instead of results: what to do next, and buttons that do it."""

    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent)
        self.center = ttk.Frame(self)
        self.center.place(relx=0.5, rely=0.42, anchor="center")
        self.buttons: list[ttk.Button] = []
        self.title = ""

    def show(
        self,
        title: str,
        lines: Sequence[str],
        actions: Sequence[tuple[str, Callable[[], None]]],
    ) -> None:
        for child in self.center.winfo_children():
            child.destroy()
        self.title = title
        width = round(620 * scale(self))
        ttk.Label(self.center, text=title, style="Title.TLabel").pack(anchor="w", pady=(0, 10))
        for line in lines:
            ttk.Label(self.center, text=line, wraplength=width, justify="left").pack(
                anchor="w", pady=3
            )
        bar = ttk.Frame(self.center)
        bar.pack(anchor="w", pady=(16, 0))
        self.buttons = []
        for text, command in actions:
            button = ttk.Button(bar, text=text, command=command, padding=(12, 5))
            button.pack(side="left", padx=(0, 10))
            self.buttons.append(button)
