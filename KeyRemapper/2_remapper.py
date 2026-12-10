import json
import os
import queue
import threading
import time
import tkinter as tk
from tkinter import messagebox

import customtkinter as ctk
import keyboard

BASE = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(BASE, "2_config.json")

DEFAULT_CFG = {
    "start_hotkey": "ctrl+shift+f1",
    "stop_hotkey": "ctrl+shift+f2",
    "autostart": False,
    "show_log": True,
    "mappings": [{"from": "f8", "to": "f9"}],
}

ACCENT = "#6C5CE7"
ACCENT_HOVER = "#8173F0"
GREEN = "#2ECC71"
RED = "#E74C3C"
BG = "#14151A"
CARD = "#1E2028"
ROW = "#272A35"
MUTED = "#8A8FA3"


def load_cfg():
    cfg = dict(DEFAULT_CFG)
    if os.path.exists(CFG_PATH):
        try:
            with open(CFG_PATH, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception:
            pass
    return cfg


def save_cfg(cfg):
    with open(CFG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


class Engine:
    """Turns key remapping on and off."""

    def __init__(self, cfg, log, post, on_state):
        self.cfg = cfg
        self.log = log
        self.post = post
        self.on_state = on_state
        self.running = False
        self.mapping_removers = []
        self.control_removers = []

    # --- control hotkeys (start / stop) are always active ---
    def unbind_control(self):
        for rm in self.control_removers:
            try:
                rm()
            except Exception:
                pass
        self.control_removers = []

    def bind_control(self):
        self.unbind_control()
        pairs = (("start_hotkey", self.start), ("stop_hotkey", self.stop))
        for key, fn in pairs:
            hk = self.cfg.get(key, "").strip().lower()
            if not hk:
                continue
            try:
                rm = keyboard.add_hotkey(hk, lambda f=fn: self.post(f))
                self.control_removers.append(rm)
            except Exception as e:
                self.log(f"Could not bind '{hk}': {e}")

    # --- remaps ---
    def clear_mappings(self):
        for rm in self.mapping_removers:
            try:
                rm()
            except Exception:
                pass
        self.mapping_removers = []

    def apply_mappings(self):
        self.clear_mappings()
        count = 0
        for m in self.cfg.get("mappings", []):
            src = m.get("from", "").strip().lower()
            dst = m.get("to", "").strip().lower()
            if not src or not dst:
                continue
            try:
                if "+" not in src and "+" not in dst:
                    rm = keyboard.remap_key(src, dst)
                else:
                    rm = keyboard.add_hotkey(
                        src, lambda d=dst: keyboard.send(d), suppress=True
                    )
                self.mapping_removers.append(rm)
                count += 1
            except Exception as e:
                self.log(f"Error '{src} -> {dst}': {e}")
        return count

    def start(self):
        if self.running:
            self.log("Already running")
            return
        n = self.apply_mappings()
        self.running = True
        self.on_state(True)
        self.log(f"STARTED - active remaps: {n}")

    def stop(self):
        if not self.running:
            self.log("Already stopped")
            return
        self.clear_mappings()
        self.running = False
        self.on_state(False)
        self.log("STOPPED - remapping disabled")

    def reload(self):
        self.bind_control()
        if self.running:
            n = self.apply_mappings()
            self.log(f"Settings applied, remaps: {n}")

    # used while recording a key so nothing interferes
    def suspend(self):
        keyboard.unhook_all()
        self.mapping_removers = []
        self.control_removers = []

    def resume(self):
        self.bind_control()
        if self.running:
            self.apply_mappings()


class LogWindow(ctk.CTkToplevel):
    """Small log window in the bottom-left corner of the screen."""

    def __init__(self, master):
        super().__init__(master)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        try:
            self.attributes("-alpha", 0.93)
        except Exception:
            pass
        w, h = 340, 150
        sh = self.winfo_screenheight()
        self.geometry(f"{w}x{h}+12+{sh - h - 60}")
        self.configure(fg_color=CARD)

        head = ctk.CTkLabel(
            self, text="●  Log", anchor="w",
            font=ctk.CTkFont(size=12, weight="bold"), text_color=ACCENT_HOVER,
        )
        head.pack(fill="x", padx=12, pady=(8, 0))
        self.box = ctk.CTkTextbox(
            self, font=ctk.CTkFont(family="Consolas", size=11),
            fg_color=BG, text_color="#D5D8E5", corner_radius=8,
            border_width=0, wrap="word",
        )
        self.box.pack(fill="both", expand=True, padx=8, pady=8)
        self.box.configure(state="disabled")

    def add(self, text):
        self.box.configure(state="normal")
        self.box.insert("end", text + "\n")
        lines = int(self.box.index("end-1c").split(".")[0])
        if lines > 200:
            self.box.delete("1.0", "50.0")
        self.box.see("end")
        self.box.configure(state="disabled")


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")
        self.title("Key Remapper")
        self.geometry("620x720")
        self.minsize(580, 620)
        self.configure(fg_color=BG)

        self.cfg = load_cfg()
        self.q = queue.Queue()
        self.rows = []
        self.recording = False
        self.logwin = None

        self.engine = Engine(self.cfg, self.log, self.post, self.set_state)

        self.build_ui()

        self.logwin = LogWindow(self)
        if not self.cfg.get("show_log", True):
            self.logwin.withdraw()

        self.engine.bind_control()
        self.log("Ready. Waiting for start.")
        if self.cfg.get("autostart"):
            self.engine.start()

        self.after(100, self.pump)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    # ---------- helpers ----------
    def post(self, fn):
        self.q.put(fn)

    def pump(self):
        try:
            while True:
                self.q.get_nowait()()
        except queue.Empty:
            pass
        self.after(100, self.pump)

    def log(self, msg):
        stamp = time.strftime("%H:%M:%S")

        def _do():
            if self.logwin is not None:
                self.logwin.add(f"[{stamp}] {msg}")

        self.post(_do)

    def set_state(self, running):
        if running:
            self.status.configure(text="●  RUNNING", text_color=GREEN)
        else:
            self.status.configure(text="●  STOPPED", text_color=RED)

    # ---------- interface ----------
    def build_ui(self):
        head = ctk.CTkFrame(self, fg_color="transparent")
        head.pack(fill="x", padx=22, pady=(20, 8))
        ctk.CTkLabel(
            head, text="Key Remapper",
            font=ctk.CTkFont(size=26, weight="bold"),
        ).pack(side="left")
        self.status = ctk.CTkLabel(
            head, text="●  STOPPED", text_color=RED,
            font=ctk.CTkFont(size=14, weight="bold"),
        )
        self.status.pack(side="right")

        # start / stop buttons
        ctl = ctk.CTkFrame(self, fg_color=CARD, corner_radius=14)
        ctl.pack(fill="x", padx=22, pady=8)
        ctl.grid_columnconfigure((0, 1), weight=1)
        ctk.CTkButton(
            ctl, text="▶  Start", height=42, corner_radius=10,
            fg_color=GREEN, hover_color="#27AE60", text_color="#0B1A10",
            font=ctk.CTkFont(size=14, weight="bold"),
            command=self.engine.start,
        ).grid(row=0, column=0, padx=(14, 7), pady=14, sticky="ew")
        ctk.CTkButton(
            ctl, text="■  Stop", height=42, corner_radius=10,
            fg_color=RED, hover_color="#C0392B",
            font=ctk.CTkFont(size=14, weight="bold"),
            command=self.engine.stop,
        ).grid(row=0, column=1, padx=(7, 14), pady=14, sticky="ew")

        # start/stop hotkeys
        hk = ctk.CTkFrame(self, fg_color=CARD, corner_radius=14)
        hk.pack(fill="x", padx=22, pady=8)
        ctk.CTkLabel(
            hk, text="Control hotkeys",
            font=ctk.CTkFont(size=14, weight="bold"), anchor="w",
        ).grid(row=0, column=0, columnspan=3, padx=16, pady=(12, 4), sticky="w")
        hk.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(hk, text="Start", text_color=MUTED).grid(
            row=1, column=0, padx=(16, 8), pady=6, sticky="w")
        self.e_start = ctk.CTkEntry(hk, height=34)
        self.e_start.insert(0, self.cfg["start_hotkey"])
        self.e_start.grid(row=1, column=1, padx=4, pady=6, sticky="ew")
        ctk.CTkButton(
            hk, text="⏺ Record", width=100, height=34,
            fg_color=ACCENT, hover_color=ACCENT_HOVER,
            command=lambda: self.record(self.e_start),
        ).grid(row=1, column=2, padx=(4, 16), pady=6)

        ctk.CTkLabel(hk, text="Stop", text_color=MUTED).grid(
            row=2, column=0, padx=(16, 8), pady=(6, 14), sticky="w")
        self.e_stop = ctk.CTkEntry(hk, height=34)
        self.e_stop.insert(0, self.cfg["stop_hotkey"])
        self.e_stop.grid(row=2, column=1, padx=4, pady=(6, 14), sticky="ew")
        ctk.CTkButton(
            hk, text="⏺ Record", width=100, height=34,
            fg_color=ACCENT, hover_color=ACCENT_HOVER,
            command=lambda: self.record(self.e_stop),
        ).grid(row=2, column=2, padx=(4, 16), pady=(6, 14))

        # remaps
        mp = ctk.CTkFrame(self, fg_color=CARD, corner_radius=14)
        mp.pack(fill="both", expand=True, padx=22, pady=8)
        top = ctk.CTkFrame(mp, fg_color="transparent")
        top.pack(fill="x", padx=16, pady=(12, 0))
        ctk.CTkLabel(
            top, text="Remaps: press → get",
            font=ctk.CTkFont(size=14, weight="bold"),
        ).pack(side="left")
        ctk.CTkButton(
            top, text="＋ Add", width=100, height=30,
            fg_color=ACCENT, hover_color=ACCENT_HOVER,
            command=lambda: self.add_row(),
        ).pack(side="right")
        ctk.CTkLabel(
            mp, text="The ⏺ button records a key press (Esc to cancel). "
                     "Combos work too: ctrl+a",
            text_color=MUTED, font=ctk.CTkFont(size=11), anchor="w",
        ).pack(fill="x", padx=16, pady=(2, 4))

        self.list = ctk.CTkScrollableFrame(mp, fg_color="transparent")
        self.list.pack(fill="both", expand=True, padx=8, pady=(0, 10))
        for m in self.cfg.get("mappings", []):
            self.add_row(m.get("from", ""), m.get("to", ""))

        # bottom bar
        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.pack(fill="x", padx=22, pady=(4, 18))
        self.sw_auto = ctk.CTkSwitch(
            bottom, text="Autostart on launch", progress_color=ACCENT)
        if self.cfg.get("autostart"):
            self.sw_auto.select()
        self.sw_auto.pack(side="left")
        self.sw_log = ctk.CTkSwitch(
            bottom, text="Log", progress_color=ACCENT)
        if self.cfg.get("show_log", True):
            self.sw_log.select()
        self.sw_log.pack(side="left", padx=18)
        ctk.CTkButton(
            bottom, text="💾  Save", height=38, width=140,
            fg_color=ACCENT, hover_color=ACCENT_HOVER,
            font=ctk.CTkFont(size=13, weight="bold"),
            command=self.save,
        ).pack(side="right")

    def add_row(self, src="", dst=""):
        row = ctk.CTkFrame(self.list, fg_color=ROW, corner_radius=10)
        row.pack(fill="x", pady=4, padx=2)
        row.grid_columnconfigure((0, 3), weight=1)

        e1 = ctk.CTkEntry(row, height=32, placeholder_text="press")
        e1.insert(0, src)
        e1.grid(row=0, column=0, padx=(10, 4), pady=8, sticky="ew")
        ctk.CTkButton(
            row, text="⏺", width=32, height=32,
            fg_color=ACCENT, hover_color=ACCENT_HOVER,
            command=lambda: self.record(e1),
        ).grid(row=0, column=1, padx=2)

        ctk.CTkLabel(row, text="→", font=ctk.CTkFont(size=18, weight="bold"),
                     text_color=ACCENT_HOVER).grid(row=0, column=2, padx=6)

        e2 = ctk.CTkEntry(row, height=32, placeholder_text="get")
        e2.insert(0, dst)
        e2.grid(row=0, column=3, padx=(4, 4), sticky="ew")
        ctk.CTkButton(
            row, text="⏺", width=32, height=32,
            fg_color=ACCENT, hover_color=ACCENT_HOVER,
            command=lambda: self.record(e2),
        ).grid(row=0, column=4, padx=2)

        item = (row, e1, e2)
        ctk.CTkButton(
            row, text="✕", width=32, height=32,
            fg_color="#3A2A2E", hover_color=RED,
            command=lambda: self.del_row(item),
        ).grid(row=0, column=5, padx=(2, 10))
        self.rows.append(item)

    def del_row(self, item):
        if item in self.rows:
            self.rows.remove(item)
        item[0].destroy()

    # ---------- key recording ----------
    def record(self, entry):
        if self.recording:
            return
        self.recording = True
        old = entry.get()
        entry.delete(0, "end")
        entry.insert(0, "press a key…")
        self.engine.suspend()

        def work():
            try:
                hk = keyboard.read_hotkey(suppress=False)
            except Exception:
                hk = ""
            self.post(lambda: self.finish_record(entry, old, hk))

        threading.Thread(target=work, daemon=True).start()

    def finish_record(self, entry, old, hk):
        self.recording = False
        entry.delete(0, "end")
        entry.insert(0, old if hk in ("", "esc") else hk)
        self.engine.resume()

    # ---------- saving ----------
    def save(self):
        start = self.e_start.get().strip().lower()
        stop = self.e_stop.get().strip().lower()
        if start and start == stop:
            messagebox.showwarning(
                "Key Remapper", "Start and stop hotkeys must be different.")
            return
        maps = []
        for _, e1, e2 in self.rows:
            s, d = e1.get().strip().lower(), e2.get().strip().lower()
            if s and d:
                maps.append({"from": s, "to": d})
        self.cfg["start_hotkey"] = start
        self.cfg["stop_hotkey"] = stop
        self.cfg["mappings"] = maps
        self.cfg["autostart"] = bool(self.sw_auto.get())
        self.cfg["show_log"] = bool(self.sw_log.get())
        save_cfg(self.cfg)
        if self.cfg["show_log"]:
            self.logwin.deiconify()
        else:
            self.logwin.withdraw()
        self.engine.reload()
        self.log("Settings saved")

    def on_close(self):
        try:
            keyboard.unhook_all()
        except Exception:
            pass
        self.destroy()


if __name__ == "__main__":
    App().mainloop()
