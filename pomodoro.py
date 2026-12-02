#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""番茄钟 — 单文件桌面应用（Python + tkinter，无第三方依赖）。

运行：python pomodoro.py  或双击「番茄钟.bat」
快捷键：空格 开始/暂停 · R 重置 · S 跳过

数据（设置 + 今日统计）保存在 %APPDATA%\\PomodoroTk\\data.json。
"""

import json
import os
import sys
import threading
import time
import tkinter as tk
from datetime import date
from tkinter import messagebox

APP_DIR_NAME = "PomodoroTk"

# ------------------------------ 主题 ------------------------------
BG = "#1e1e2e"
CARD = "#26263a"
CARD_HOVER = "#33334c"
TRACK = "#34344b"
TEXT = "#e6e9f5"
SUBTEXT = "#8a8fa8"
FAINT = "#5b6078"
DARK_TEXT = "#11111b"

ACCENTS = {"work": "#f38ba8", "short": "#a6e3a1", "long": "#89b4fa"}
ACCENT_LIGHT = {"work": "#f7a3bb", "short": "#b9ecb5", "long": "#a3c4fb"}
MODE_NAMES = {"work": "专注", "short": "短休息", "long": "长休息"}

FONT = "Microsoft YaHei UI"

DEFAULTS = {
    "work": 25,          # 专注时长（分钟）
    "short": 5,          # 短休息（分钟）
    "long": 15,          # 长休息（分钟）
    "long_every": 4,     # 每完成几个番茄进入长休息
    "auto_break": True,  # 专注结束后自动开始休息
    "auto_work": False,  # 休息结束后自动开始专注
    "sound": True,       # 完成时提示音
    "topmost": False,    # 窗口置顶
}


# ------------------------------ 数据 ------------------------------
def data_path():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(base, APP_DIR_NAME, "data.json")


def _fresh_stats():
    return {"date": date.today().isoformat(), "count": 0, "minutes": 0}


def load_data():
    """读取配置与统计；统计按日期自动归零。"""
    cfg = dict(DEFAULTS)
    stats = _fresh_stats()
    try:
        with open(data_path(), encoding="utf-8") as f:
            raw = json.load(f)
        cfg.update({k: v for k, v in raw.get("config", {}).items() if k in DEFAULTS})
        saved = raw.get("stats", {})
        stats.update({k: saved[k] for k in ("date", "count", "minutes") if k in saved})
    except (OSError, ValueError, TypeError):
        pass
    if stats.get("date") != date.today().isoformat():
        stats = _fresh_stats()
    return cfg, stats


def save_data(cfg, stats):
    try:
        os.makedirs(os.path.dirname(data_path()), exist_ok=True)
        with open(data_path(), "w", encoding="utf-8") as f:
            json.dump({"config": cfg, "stats": stats}, f, ensure_ascii=False, indent=2)
    except OSError:
        pass


# ------------------------------ 主程序 ------------------------------
class PomodoroApp:
    TICK_MS = 200

    def __init__(self, root):
        self.root = root
        self.config, self.stats = load_data()

        self.mode = "work"
        self.total = self._duration("work")
        self.remaining = float(self.total)
        self.running = False
        self.end_at = None
        self.tabs = {}

        self._build_ui()
        self._apply_topmost()
        self._sync_all()
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        self.root.after(self.TICK_MS, self._tick)

    # ---------- 界面搭建 ----------
    def _build_ui(self):
        root = self.root
        root.title("番茄钟")
        root.configure(bg=BG)
        root.resizable(False, False)

        top = tk.Frame(root, bg=BG)
        top.pack(fill="x", padx=20, pady=(16, 0))

        tabs = tk.Frame(top, bg=BG)
        tabs.pack(side="left")
        for key in ("work", "short", "long"):
            lbl = tk.Label(
                tabs, text=MODE_NAMES[key], font=(FONT, 10, "bold"),
                padx=12, pady=6, cursor="hand2", bg=BG, fg=SUBTEXT,
            )
            lbl.pack(side="left", padx=(0, 4))
            lbl.bind("<Button-1>", lambda e, k=key: self._on_tab(k))
            lbl.bind("<Enter>", lambda e, k=key: self._tab_hover(k, True))
            lbl.bind("<Leave>", lambda e, k=key: self._tab_hover(k, False))
            self.tabs[key] = lbl

        tk.Button(
            top, text="设置", command=self._open_settings, font=(FONT, 9),
            bg=BG, fg=SUBTEXT, activebackground=BG, activeforeground=TEXT,
            relief="flat", bd=0, highlightthickness=0, cursor="hand2",
        ).pack(side="right")

        # 圆环画布
        self.canvas = tk.Canvas(root, width=300, height=300, bg=BG, highlightthickness=0)
        self.canvas.pack(pady=(4, 0))
        self.canvas.bind("<Button-1>", lambda e: self.toggle())

        cx = cy = 150
        r = 118
        box = (cx - r - 8, cy - r - 8, cx + r + 8, cy + r + 8)
        self.canvas.create_oval(*box, outline=TRACK, width=16)
        self.progress = self.canvas.create_arc(
            *box, start=90, extent=-0.01, style="arc",
            outline=ACCENTS["work"], width=16,
        )
        self.time_text = self.canvas.create_text(
            cx, cy + 2, text="25:00", fill=TEXT, font=("Segoe UI", 46, "bold"),
        )
        self.mode_text = self.canvas.create_text(
            cx, cy - 58, text="专注", fill=ACCENTS["work"], font=(FONT, 11),
        )
        self.hint_text = self.canvas.create_text(
            cx, cy + 58, text="", fill=SUBTEXT, font=(FONT, 9),
        )

        # 按钮
        btns = tk.Frame(root, bg=BG)
        btns.pack(pady=(8, 0))
        self.start_btn = self._button(btns, "开始", self.toggle, primary=True)
        self.start_btn.pack(side="left", padx=5)
        self._button(btns, "重置", self.reset).pack(side="left", padx=5)
        self._button(btns, "跳过", self.skip).pack(side="left", padx=5)

        self.stats_var = tk.StringVar()
        tk.Label(
            root, textvariable=self.stats_var, bg=BG, fg=SUBTEXT, font=(FONT, 9),
        ).pack(pady=(16, 0))

        tk.Label(
            root, text="空格 开始/暂停   ·   R 重置   ·   S 跳过",
            bg=BG, fg=FAINT, font=(FONT, 8),
        ).pack(pady=(6, 12))

        # 快捷键
        root.bind("<space>", lambda e: self.toggle())
        root.bind("<Key-r>", lambda e: self.reset())
        root.bind("<Key-s>", lambda e: self.skip())
        root.bind("<Key-R>", lambda e: self.reset())
        root.bind("<Key-S>", lambda e: self.skip())

        # 窗口居中
        root.update_idletasks()
        w, h = root.winfo_reqwidth(), root.winfo_reqheight()
        x = (root.winfo_screenwidth() - w) // 2
        y = (root.winfo_screenheight() - h) // 3
        root.geometry(f"{w}x{h}+{x}+{y}")

    def _button(self, parent, text, command, primary=False):
        btn = tk.Button(
            parent, text=text, command=command,
            font=(FONT, 11, "bold"), padx=20, pady=8,
            relief="flat", bd=0, highlightthickness=0, cursor="hand2",
        )
        if primary:
            accent, light = ACCENTS[self.mode], ACCENT_LIGHT[self.mode]
            btn.configure(bg=accent, fg=DARK_TEXT, activebackground=light,
                          activeforeground=DARK_TEXT)
            btn.bind("<Enter>", lambda e: btn.configure(bg=ACCENT_LIGHT[self.mode]))
            btn.bind("<Leave>", lambda e: btn.configure(bg=ACCENTS[self.mode]))
        else:
            btn.configure(bg=CARD, fg=TEXT, activebackground=CARD_HOVER,
                          activeforeground=TEXT)
            btn.bind("<Enter>", lambda e: btn.configure(bg=CARD_HOVER))
            btn.bind("<Leave>", lambda e: btn.configure(bg=CARD))
        return btn

    # ---------- 状态同步与绘制 ----------
    def _duration(self, mode):
        return int(self.config[mode]) * 60

    def _style_tabs(self):
        for key, lbl in self.tabs.items():
            if key == self.mode:
                lbl.configure(bg=CARD, fg=ACCENTS[key])
            else:
                lbl.configure(bg=BG, fg=SUBTEXT)

    def _tab_hover(self, key, entering):
        if key != self.mode:
            self.tabs[key].configure(fg=TEXT if entering else SUBTEXT)

    def _sync_button(self):
        if self.running:
            text = "暂停"
        elif self.remaining < self.total - 0.01:
            text = "继续"
        else:
            text = "开始"
        self.start_btn.configure(
            text=text, bg=ACCENTS[self.mode], activebackground=ACCENT_LIGHT[self.mode],
        )

    def _draw(self):
        secs = max(0, int(self.remaining + 0.999))
        mm, ss = divmod(secs, 60)
        self.canvas.itemconfigure(self.time_text, text=f"{mm:02d}:{ss:02d}")

        progress = 0.0 if self.total <= 0 else 1.0 - self.remaining / self.total
        progress = min(max(progress, 0.0), 1.0)
        self.canvas.itemconfigure(
            self.progress, extent=-max(0.01, 359.9 * progress),
            outline=ACCENTS[self.mode],
        )
        self.root.title(f"{mm:02d}:{ss:02d} · {MODE_NAMES[self.mode]} - 番茄钟")

    def _refresh_static(self):
        self.canvas.itemconfigure(
            self.mode_text, text=MODE_NAMES[self.mode], fill=ACCENTS[self.mode],
        )
        if self.mode == "work":
            hint = f"今日第 {self.stats['count'] + 1} 个番茄"
        elif self.mode == "short":
            hint = "放松一下"
        else:
            hint = "好好休息"
        self.canvas.itemconfigure(self.hint_text, text=hint)

    def _update_stats_label(self):
        self.stats_var.set(
            f"今日完成 {self.stats['count']} 个番茄 · 专注 {self.stats['minutes']} 分钟"
        )

    def _sync_all(self):
        self._style_tabs()
        self._refresh_static()
        self._sync_button()
        self._update_stats_label()
        self._draw()

    # ---------- 计时逻辑 ----------
    def _tick(self):
        if self.running:
            left = self.end_at - time.monotonic()
            if left <= 0:
                self.remaining = 0.0
                self._draw()
                self._complete()
            else:
                self.remaining = left
                self._draw()
        self.root.after(self.TICK_MS, self._tick)

    def start(self):
        if self.remaining <= 0:
            self.remaining = float(self.total)
        self.end_at = time.monotonic() + self.remaining
        self.running = True
        self._sync_button()
        self._draw()

    def pause(self):
        if self.end_at is not None:
            self.remaining = max(0.0, self.end_at - time.monotonic())
        self.running = False
        self.end_at = None
        self._sync_button()
        self._draw()

    def toggle(self):
        if self.running:
            self.pause()
        else:
            self.start()

    def reset(self):
        self.running = False
        self.end_at = None
        self.remaining = float(self.total)
        self._sync_button()
        self._draw()

    def skip(self):
        self.running = False
        self.end_at = None
        self._switch_mode("short" if self.mode == "work" else "work")

    def _complete(self):
        finished = self.mode
        self.running = False
        self.end_at = None

        if finished == "work":
            self._bump_stats(int(self.config["work"]))
            every = max(1, int(self.config["long_every"]))
            nxt = "long" if self.stats["count"] % every == 0 else "short"
        else:
            nxt = "work"

        self._switch_mode(nxt)

        auto = self.config["auto_work"] if nxt == "work" else self.config["auto_break"]
        if auto:
            self.start()
        self._notify()

    def _bump_stats(self, minutes):
        if self.stats.get("date") != date.today().isoformat():
            self.stats = _fresh_stats()
        self.stats["count"] += 1
        self.stats["minutes"] += minutes
        save_data(self.config, self.stats)
        self._update_stats_label()

    def _switch_mode(self, mode):
        if mode == self.mode and self.running:
            return
        self.mode = mode
        self.total = self._duration(mode)
        self.remaining = float(self.total)
        self.running = False
        self.end_at = None
        self._sync_all()

    def _on_tab(self, key):
        if key != self.mode:
            self.running = False
            self.end_at = None
            self._switch_mode(key)

    # ---------- 提醒 ----------
    def _notify(self):
        self._play_chime()
        try:
            self.root.deiconify()
            self.root.lift()
            import ctypes
            hwnd = ctypes.windll.user32.GetParent(self.root.winfo_id())
            ctypes.windll.user32.FlashWindow(hwnd, True)
        except Exception:
            pass

    def _play_chime(self):
        if not self.config["sound"]:
            return

        def run():
            try:
                import winsound
                for freq in (784, 988, 1175, 988):
                    winsound.Beep(freq, 140)
                    time.sleep(0.03)
            except Exception:
                pass

        threading.Thread(target=run, daemon=True).start()

    # ---------- 设置 ----------
    def _apply_topmost(self):
        try:
            self.root.attributes("-topmost", bool(self.config["topmost"]))
        except tk.TclError:
            pass

    def _open_settings(self):
        win = tk.Toplevel(self.root)
        win.title("设置")
        win.configure(bg=BG, padx=24, pady=18)
        win.resizable(False, False)
        win.transient(self.root)
        win.grab_set()

        vars_ = {}
        rows = [
            ("专注时长（分钟）", "work", 1, 180),
            ("短休息（分钟）", "short", 1, 60),
            ("长休息（分钟）", "long", 1, 120),
            ("长休息间隔（番茄数）", "long_every", 1, 12),
        ]
        for i, (label, key, lo, hi) in enumerate(rows):
            tk.Label(
                win, text=label, bg=BG, fg=TEXT, font=(FONT, 10),
            ).grid(row=i, column=0, sticky="w", pady=6)
            var = tk.StringVar(value=str(self.config[key]))
            tk.Spinbox(
                win, from_=lo, to=hi, textvariable=var, width=6,
                font=(FONT, 10), bg=CARD, fg=TEXT, buttonbackground=CARD,
                insertbackground=TEXT, justify="center",
                relief="flat", highlightthickness=0,
            ).grid(row=i, column=1, sticky="e", padx=(24, 0), pady=6)
            vars_[key] = var

        checks = [
            ("自动开始休息", "auto_break"),
            ("自动开始专注", "auto_work"),
            ("完成时提示音", "sound"),
            ("窗口置顶", "topmost"),
        ]
        base_row = len(rows)
        for j, (label, key) in enumerate(checks):
            bv = tk.BooleanVar(value=bool(self.config[key]))
            tk.Checkbutton(
                win, text=label, variable=bv, bg=BG, fg=TEXT,
                activebackground=BG, activeforeground=TEXT, selectcolor=CARD,
                font=(FONT, 10), anchor="w", bd=0, highlightthickness=0,
            ).grid(row=base_row + j, column=0, columnspan=2, sticky="w", pady=2)
            vars_[key] = bv

        def save():
            new = {}
            try:
                for key, hi in (("work", 180), ("short", 60), ("long", 120), ("long_every", 12)):
                    val = int(vars_[key].get())
                    if not 1 <= val <= hi:
                        raise ValueError
                    new[key] = val
            except ValueError:
                messagebox.showwarning(
                    "输入无效",
                    "请输入有效数字：时长 1–180 分钟，长休息间隔 1–12 个。",
                    parent=win,
                )
                return
            for key in ("auto_break", "auto_work", "sound", "topmost"):
                new[key] = bool(vars_[key].get())

            idle = (not self.running) and self.remaining >= self.total - 0.01
            self.config.update(new)
            save_data(self.config, self.stats)
            self._apply_topmost()
            if idle:
                self.total = self._duration(self.mode)
                self.remaining = float(self.total)
            self._sync_all()
            win.destroy()

        actions = tk.Frame(win, bg=BG)
        actions.grid(row=base_row + len(checks), column=0, columnspan=2, pady=(16, 0))
        tk.Button(
            actions, text="保存", command=save, font=(FONT, 10, "bold"),
            bg=ACCENTS[self.mode], fg=DARK_TEXT, activebackground=ACCENT_LIGHT[self.mode],
            activeforeground=DARK_TEXT, relief="flat", bd=0, highlightthickness=0,
            padx=20, pady=6, cursor="hand2",
        ).pack(side="left", padx=(0, 8))
        tk.Button(
            actions, text="取消", command=win.destroy, font=(FONT, 10),
            bg=CARD, fg=TEXT, activebackground=CARD_HOVER, activeforeground=TEXT,
            relief="flat", bd=0, highlightthickness=0, padx=20, pady=6, cursor="hand2",
        ).pack(side="left")

        win.update_idletasks()
        x = self.root.winfo_x() + (self.root.winfo_width() - win.winfo_reqwidth()) // 2
        y = self.root.winfo_y() + 60
        win.geometry(f"+{max(x, 0)}+{max(y, 0)}")

    def _close(self):
        save_data(self.config, self.stats)
        self.root.destroy()


def main():
    try:  # 高分屏下字体更清晰
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

    root = tk.Tk()
    PomodoroApp(root)
    if "--smoke" in sys.argv:  # 自检模式：短暂运行后自动退出
        root.after(1200, root.destroy)
    root.mainloop()


if __name__ == "__main__":
    main()
