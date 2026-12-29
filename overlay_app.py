"""Overlay desktop StutterPulse: finestra separata, senza injection/hook.

Uso:
  python overlay_app.py --demo
  python overlay_app.py --input data/overlay.json
  python overlay_app.py --self-test
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Optional

from core.overlay import (
    OverlayConfig, OverlayRingBuffer, OverheadTracker, demo_sample,
    format_overlay_lines, load_samples_json,
)

BG = "#15171a"
FG = "#e8e6df"
MUTED = "#a9adb3"
ACCENT = "#3db09c"
WARN = "#d08a3e"


def enable_click_through_windows(window) -> bool:
    """Abilita click-through solo su Windows; False altrove o in caso di errore."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        hwnd = int(window.winfo_id())
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        get_style = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
        set_style = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
        gwl_exstyle = -20
        ws_ex_layered = 0x00080000
        ws_ex_transparent = 0x00000020
        style = get_style(hwnd, gwl_exstyle)
        return bool(set_style(hwnd, gwl_exstyle, style | ws_ex_layered | ws_ex_transparent))
    except Exception:
        return False


class OverlayApp:
    def __init__(self, root, config: OverlayConfig, input_path: Optional[Path], demo: bool):
        self.root = root
        self.config = config
        self.input_path = input_path
        self.demo = demo
        self.buffer = OverlayRingBuffer(config.capacity)
        self.overhead = OverheadTracker()
        self.index = 0
        self.last_stamp = None
        self.status = "DEMO" if demo else "In attesa di dati"

        root.title("StutterPulse Overlay")
        root.configure(bg=BG)
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        try:
            root.attributes("-alpha", config.opacity)
        except Exception:
            pass
        root.resizable(False, False)

        import tkinter as tk
        self.label = tk.Label(
            root, text="StutterPulse\nIn attesa di dati", justify="left", anchor="nw",
            bg=BG, fg=FG, font=("Consolas", 10), padx=12, pady=9,
        )
        self.label.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(root, width=248, height=42, bg="#0f1113", highlightthickness=0)
        self.canvas.pack(fill="x", padx=10, pady=(0, 10))
        root.bind("<Escape>", lambda _event: root.destroy())
        root.bind("<Button-3>", lambda _event: root.destroy())
        self._place()
        if config.click_through:
            root.after(50, lambda: enable_click_through_windows(root))
        root.after(10, self._tick)

    def _place(self) -> None:
        self.root.update_idletasks()
        width, height = 272, 172
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        margin = 18
        x = margin if self.config.position.endswith("left") else max(margin, screen_w - width - margin)
        y = margin if self.config.position.startswith("top") else max(margin, screen_h - height - margin)
        self.root.geometry(f"{width}x{height}+{x}+{y}")

    def _read_input(self) -> None:
        if self.demo:
            self.buffer.append(demo_sample(self.index))
            self.index += 1
            self.status = "DEMO"
            return
        if self.input_path is None:
            self.status = "Nessun input"
            return
        try:
            stat = self.input_path.stat()
            stamp = (stat.st_mtime_ns, stat.st_size)
            if stamp != self.last_stamp:
                samples = load_samples_json(self.input_path)
                # Il file rappresenta lo snapshot corrente: evita duplicati a ogni poll.
                self.buffer = OverlayRingBuffer(self.config.capacity)
                self.buffer.extend(samples)
                self.last_stamp = stamp
                self.status = "Live"
        except Exception as exc:
            self.status = f"Input non valido: {type(exc).__name__}"

    def _draw_graph(self) -> None:
        self.canvas.delete("all")
        items = self.buffer.snapshot()[-90:]
        if len(items) < 2:
            self.canvas.create_text(8, 21, anchor="w", fill=MUTED,
                                    font=("Consolas", 9), text=self.status)
            return
        width, height = 248, 42
        peak = max(33.3, max(item.frametime_ms for item in items))
        points = []
        for i, item in enumerate(items):
            x = i * (width - 4) / max(1, len(items) - 1) + 2
            y = height - 3 - min(1.0, item.frametime_ms / peak) * (height - 8)
            points.extend((x, y))
            if item.spike:
                self.canvas.create_line(x, 3, x, height - 3, fill=WARN, width=1)
        self.canvas.create_line(*points, fill=ACCENT, width=2, smooth=False)
        y_60 = height - 3 - (16.67 / peak) * (height - 8)
        self.canvas.create_line(2, y_60, width - 2, y_60, fill="#3a3f45", dash=(3, 3))

    def _tick(self) -> None:
        started = time.perf_counter()
        self._read_input()
        summary = self.buffer.summary()
        lines = format_overlay_lines(summary, self.overhead.summary())
        if self.status not in {"Live", "DEMO"}:
            lines.append(self.status)
        self.label.configure(text="\n".join(lines))
        self._draw_graph()
        self.overhead.record((time.perf_counter() - started) * 1000)
        self.root.after(self.config.interval_ms, self._tick)


def self_test() -> dict:
    buffer = OverlayRingBuffer(60)
    for index in range(60):
        buffer.append(demo_sample(index, timestamp=1_700_000_000 + index))
    overhead = OverheadTracker()
    overhead.record(0.25)
    return {
        "ok": True,
        "demo": True,
        "summary": buffer.summary(),
        "overhead": overhead.summary(),
        "lines": format_overlay_lines(buffer.summary(), overhead.summary()),
        "injection": False,
        "hook": False,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Overlay leggero StutterPulse")
    parser.add_argument("--input", type=Path, help="File JSON locale con campioni overlay")
    parser.add_argument("--demo", action="store_true", help="Dati dimostrativi etichettati DEMO")
    parser.add_argument("--hz", type=float, default=4.0, help="Aggiornamenti al secondo, 1-10")
    parser.add_argument("--opacity", type=float, default=0.88)
    parser.add_argument("--position", default="top-left",
                        choices=("top-left", "top-right", "bottom-left", "bottom-right"))
    parser.add_argument("--click-through", action="store_true",
                        help="Solo Windows; rende la finestra trasparente ai clic")
    parser.add_argument("--self-test", action="store_true", help="Verifica headless senza aprire finestre")
    args = parser.parse_args(argv)
    if args.self_test:
        print(json.dumps(self_test(), ensure_ascii=False, indent=2))
        return 0
    if not args.demo and args.input is None:
        parser.error("specificare --demo oppure --input FILE.json")
    try:
        config = OverlayConfig(args.hz, args.opacity, args.position, args.click_through)
    except ValueError as exc:
        parser.error(str(exc))
    import tkinter as tk
    root = tk.Tk()
    OverlayApp(root, config, args.input, args.demo)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
