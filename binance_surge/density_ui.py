"""Windows for densities: the order-book view (opens when a wall on the chart is clicked) and the density settings."""

from __future__ import annotations

import dataclasses
import time
import tkinter as tk
import webbrowser
from tkinter import messagebox, ttk

from . import theme
from .density import Density, DensityFeed, fmt_age, fmt_usd, ladder
from .exchanges import EXCHANGES, exchange_label, exchange_url
from .settings import APP_NAME, load_settings, save_settings
from .theme import Card, PillButton, Switch

SPANS = ["0.5", "1", "2", "3", "5", "10", "20"]      # % around the price shown in the order book window
ROWS = 12                                            # price steps per side
ROW_H = 24


def pick_span(distance_percent: float) -> str:
    """Smallest span from SPANS that contains the wall with some room to spare."""
    for span in SPANS:
        if float(span) >= distance_percent * 1.25:
            return span
    return SPANS[-1]


class BookWindow(tk.Toplevel):
    """Order book of one exchange for one coin: asks on top, bids below, the clicked wall highlighted.

    The data comes from the chart's feed (refreshed every few seconds), so no extra requests are made."""

    REDRAW_MS = 1000

    def __init__(self, parent, feed: DensityFeed, exchange_id: str, focus: Density | None = None) -> None:
        super().__init__(parent)
        self.feed = feed
        self.exchange_id = exchange_id
        self.focus = focus
        self.symbol = feed.symbol
        label = exchange_label(exchange_id)
        self.title(f"{label} — стакан {self.symbol}")
        self.configure(bg=theme.BG)
        self.resizable(False, False)
        self._job = None

        top = tk.Frame(self, bg=theme.BG)
        top.pack(fill="x", padx=14, pady=(12, 6))
        tk.Label(top, text=self.symbol, bg=theme.BG, fg=theme.TEXT, font=theme.font(16, "bold")).pack(side="left")
        tk.Label(top, text=f"  {label}", bg=theme.BG, fg=theme.ACCENT, font=theme.font(12, "bold")).pack(side="left", pady=(3, 0))
        PillButton(top, "На сайте биржи", self.open_site, style="secondary", height=26, size=10).pack(side="right")
        PillButton(top, "Обновить", self.feed.refresh_now, style="ghost", height=26, size=10).pack(side="right", padx=4)

        bar = tk.Frame(self, bg=theme.BG)
        bar.pack(fill="x", padx=14)
        tk.Label(bar, text="Охват, % от цены", bg=theme.BG, fg=theme.MUTED, font=theme.font(10)).pack(side="left")
        self.span_var = tk.StringVar(value=pick_span(focus.distance_percent if focus else 1.0))
        box = ttk.Combobox(bar, textvariable=self.span_var, values=SPANS, width=5, state="readonly")
        box.pack(side="left", padx=6)
        box.bind("<<ComboboxSelected>>", lambda _e: self._draw())

        frame = tk.Frame(self, bg=theme.CARD, highlightbackground=theme.BORDER, highlightthickness=1)
        frame.pack(padx=14, pady=8)
        self.width = 400
        self.canvas = tk.Canvas(frame, width=self.width, height=(2 * ROWS + 1) * ROW_H + 8, bg=theme.CARD,
                                highlightthickness=0)
        self.canvas.pack()
        self.info = tk.StringVar(value="")
        tk.Label(self, textvariable=self.info, bg=theme.BG, fg=theme.MUTED, font=theme.font(10), anchor="w",
                 justify="left", wraplength=self.width).pack(fill="x", padx=14, pady=(0, 12))
        self.protocol("WM_DELETE_WINDOW", self._close)
        self._tick()

    def open_site(self) -> None:
        url = exchange_url(self.exchange_id, self.symbol)
        if url:
            webbrowser.open(url)

    def _close(self) -> None:
        if self._job is not None:
            self.after_cancel(self._job)
            self._job = None
        self.destroy()

    def _tick(self) -> None:
        try:
            self._draw()
        except Exception as exc:     # a drawing problem must never break the app
            self.info.set(f"Ошибка отрисовки: {exc}")
        self._job = self.after(self.REDRAW_MS, self._tick)

    def _draw(self) -> None:
        c = self.canvas
        c.delete("all")
        result = self.feed.result
        book = result.books.get(self.exchange_id)
        if book is None:
            problem = result.errors.get(self.exchange_id)
            if self.exchange_id in result.missing:
                problem = "на этой бирже нет такой монеты"
            c.create_text(self.width / 2, 80, fill=theme.MUTED, width=self.width - 40,
                          text=problem or "Загрузка стакана...")
            return
        ref = result.ref_price or book.mid or 0.0
        span = float(self.span_var.get())
        asks, bids = ladder(book, ref, span, ROWS)
        biggest = max([row[1] for row in asks + bids] + [1.0])
        min_usd = load_settings().dens_min_usd
        focus_price = self.focus.price if self.focus else None
        y = 4
        for row in asks:
            self._row(y, row, "ask", biggest, min_usd, focus_price)
            y += ROW_H
        c.create_rectangle(0, y + 2, self.width, y + ROW_H - 2, fill=theme.CARD_HI, outline="")
        c.create_text(self.width / 2, y + ROW_H / 2, fill=theme.TEXT, font=theme.font(11, "bold"), text=f"{ref:.8g}")
        y += ROW_H
        for row in bids:
            self._row(y, row, "bid", biggest, min_usd, focus_price)
            y += ROW_H
        age = time.time() - book.fetched_at
        self.info.set(
            f"Стакан обновлён {time.strftime('%H:%M:%S', time.localtime(book.fetched_at))} ({age:.0f} с назад). "
            f"Строка = шаг {span / ROWS:.3g}% цены; цвет ярче — размер не меньше {fmt_usd(min_usd)} $. "
            "Рамка — плотность, по которой вы кликнули."
        )

    def _row(self, y: float, row, side: str, biggest: float, min_usd: float, focus_price: float | None) -> None:
        price, usd, _qty, low, high = row
        c = self.canvas
        color = theme.BAD if side == "ask" else theme.GOOD
        if usd > 0:
            bar = 8 + (self.width - 16) * min(1.0, usd / biggest)
            c.create_rectangle(self.width - bar, y + 2, self.width - 8, y + ROW_H - 2,
                               fill=color if usd >= min_usd else theme.BORDER, outline="")
        if focus_price is not None and low <= focus_price < high:
            c.create_rectangle(2, y + 1, self.width - 2, y + ROW_H - 1, outline=theme.ACCENT, width=2)
        c.create_text(10, y + ROW_H / 2, anchor="w", fill=theme.TEXT, font=(theme.MONO, 11), text=f"{price:.8g}")
        if usd > 0:
            c.create_text(self.width - 12, y + ROW_H / 2, anchor="e", fill=theme.TEXT if usd >= min_usd else theme.MUTED,
                          font=(theme.MONO, 11, "bold" if usd >= min_usd else "normal"), text=f"{fmt_usd(usd)} $")


class DensitySettingsDialog(tk.Toplevel):
    """Which exchanges are searched and which walls are shown."""

    FIELDS = [
        ("dens_min_usd", "Минимальный размер плотности (USD)", float, 1.0),
        ("dens_max_distance_percent", "Не дальше от цены, % ", float, 0.1),
        ("dens_min_age_minutes", "Стоит не меньше, мин (0 = любая)", float, 0.0),
        ("dens_erosion_minutes", "Период разъедания, мин", float, 0.2),
        ("dens_hide_eroded_percent", "Скрывать, если съедено больше, % (0 = не скрывать)", float, 0.0),
        ("dens_max_lines", "Максимум плотностей на графике", int, 1),
        ("dens_refresh_sec", "Обновление стаканов, сек", int, 3),
    ]

    def __init__(self, parent, on_saved=None) -> None:
        super().__init__(parent)
        self.on_saved = on_saved
        self.title("Плотности: настройки")
        self.configure(bg=theme.BG)
        self.resizable(False, False)
        self.transient(parent)
        settings = load_settings()

        outer = tk.Frame(self, bg=theme.BG)
        outer.pack(fill="both", expand=True, padx=16, pady=14)
        left = tk.Frame(outer, bg=theme.BG)
        left.grid(row=0, column=0, sticky="new", padx=(0, 8))
        right = tk.Frame(outer, bg=theme.BG)
        right.grid(row=0, column=1, sticky="new", padx=(8, 0))

        card = Card(left, accent=theme.ACCENT)
        card.pack(fill="x", pady=(0, 10))
        card.body.columnconfigure(0, weight=1)
        tk.Label(card.body, text="Какие плотности показывать", bg=theme.CARD, fg=theme.TEXT, font=theme.font(12, "bold"),
                 anchor="w").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 4))
        self.show_var = tk.BooleanVar(value=settings.dens_enabled)
        self.auto_var = tk.BooleanVar(value=settings.dens_autoscale)
        self._switch_row(card.body, 1, "Показывать плотности на графике", self.show_var)
        self._switch_row(card.body, 2, "Расширять шкалу цены до плотностей", self.auto_var)
        self.vars: dict[str, tk.StringVar] = {}
        self.types: dict = {}
        self.labels: dict = {}
        row = 3
        for key, label, py_type, minimum in self.FIELDS:
            var = tk.StringVar()
            value = getattr(settings, key)
            var.set(f"{value:g}" if isinstance(value, float) else str(value))
            self.vars[key], self.types[key], self.labels[key] = var, (py_type, minimum), label
            tk.Label(card.body, text=label, bg=theme.CARD, fg=theme.MUTED, font=theme.font(10), anchor="w",
                     justify="left", wraplength=230).grid(row=row, column=0, sticky="w", pady=3, padx=(0, 12))
            ttk.Entry(card.body, textvariable=var, width=8, justify="right").grid(row=row, column=1, sticky="e", pady=3)
            row += 1

        note = Card(left, accent=theme.WARN)
        note.pack(fill="x")
        tk.Label(
            note.body, bg=theme.CARD, fg=theme.MUTED, font=theme.font(10), justify="left", anchor="w", wraplength=330,
            text=("Возраст считается с момента, когда приложение впервые увидело плотность: биржи не отдают время "
                  "выставления заявки. Разъедание — на сколько плотность уменьшилась за период (пик → сейчас) и за "
                  "сколько минут исчезнет при такой скорости. Уменьшение может быть и отменой заявки, публичные данные "
                  "этого не различают."),
        ).pack(anchor="w")

        ex = Card(right, accent=theme.PINK)
        ex.pack(fill="x", pady=(0, 10))
        ex.body.columnconfigure(0, weight=1)
        tk.Label(ex.body, text="Биржи для поиска", bg=theme.CARD, fg=theme.TEXT, font=theme.font(12, "bold"),
                 anchor="w").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 4))
        self.ex_vars: dict[str, tk.BooleanVar] = {}
        for i, info in enumerate(EXCHANGES):
            var = tk.BooleanVar(value=getattr(settings, f"dens_ex_{info.id}", info.default_on))
            self.ex_vars[info.id] = var
            cell = tk.Frame(ex.body, bg=theme.CARD)
            cell.grid(row=1 + i, column=0, sticky="we", pady=2)
            tk.Label(cell, text=info.label, bg=theme.CARD, fg=theme.TEXT, font=theme.font(11)).pack(side="left")
            tk.Label(cell, text=f"  {info.market}", bg=theme.CARD, fg=theme.MUTED, font=theme.font(9)).pack(side="left")
            Switch(ex.body, var).grid(row=1 + i, column=1, sticky="e", pady=2, padx=(12, 0))

        buttons = tk.Frame(right, bg=theme.BG)
        buttons.pack(fill="x")
        PillButton(buttons, "Сохранить", self.save, style="primary").pack(side="right")
        PillButton(buttons, "Отмена", self.destroy, style="secondary").pack(side="right", padx=8)

    @staticmethod
    def _switch_row(parent, row: int, text: str, var: tk.BooleanVar) -> None:
        tk.Label(parent, text=text, bg=theme.CARD, fg=theme.TEXT, font=theme.font(10), anchor="w").grid(
            row=row, column=0, sticky="w", pady=3)
        Switch(parent, var).grid(row=row, column=1, sticky="e", pady=3)

    def read(self):
        values: dict = {}
        for key, var in self.vars.items():
            py_type, minimum = self.types[key]
            raw = var.get().strip().replace(",", ".")
            try:
                value = py_type(raw)
            except ValueError:
                messagebox.showerror(APP_NAME, f"«{self.labels[key].strip()}» должно быть числом.", parent=self)
                return None
            if value < minimum:
                messagebox.showerror(APP_NAME, f"«{self.labels[key].strip()}» не может быть меньше {minimum:g}.", parent=self)
                return None
            values[key] = value
        flags = {f"dens_ex_{i}": var.get() for i, var in self.ex_vars.items()}
        return dataclasses.replace(
            load_settings(), dens_enabled=self.show_var.get(), dens_autoscale=self.auto_var.get(), **flags, **values)

    def save(self) -> None:
        settings = self.read()
        if settings is None:
            return
        try:
            save_settings(settings)
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"Не удалось сохранить настройки: {exc}", parent=self)
            return
        if self.on_saved:
            self.on_saved()
        self.destroy()
