import json
import math
import os
import queue
import threading
import time
from tkinter import messagebox

import customtkinter as ctk
import keyboard

try:
    import vgamepad as vg
    VG_ERROR = None
except Exception as _e:  # driver or library missing
    vg = None
    VG_ERROR = str(_e)

BASE = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(BASE, "2_config.json")

DEFAULT_WHAMMY = {
    "enabled": False,
    "key": "v",
    "mode": "wobble",       # "wobble" (shake while held) or "hold" (fixed value)
    "strength": 100,        # 10..100 %
    "speed": 8,             # wobble speed, Hz
    "axis": "right_x",
    "rest": "0",            # resting value of the axis: "0" or "-1"
    "block_key": True,      # hide the original key from the game
}

DEFAULT_CFG = {
    "start_hotkey": "ctrl+shift+f1",
    "stop_hotkey": "ctrl+shift+f2",
    "autostart": False,
    "show_log": False,
    "mappings": [{"from": "f8", "to": "f9"}],
    "whammy": dict(DEFAULT_WHAMMY),
}

AXES = [
    ("Right stick X", "right_x"),
    ("Right stick Y", "right_y"),
    ("Left stick X", "left_x"),
    ("Left stick Y", "left_y"),
    ("Left trigger", "left_trigger"),
    ("Right trigger", "right_trigger"),
]
AXIS_BY_LABEL = {label: code for label, code in AXES}
LABEL_BY_AXIS = {code: label for label, code in AXES}

ACCENT = "#6C5CE7"
ACCENT_HOVER = "#8173F0"
GREEN = "#2ECC71"
RED = "#E74C3C"
BG = "#14151A"
CARD = "#1E2028"
ROW = "#272A35"
MUTED = "#8A8FA3"


def load_cfg():
    cfg = json.loads(json.dumps(DEFAULT_CFG))
    if os.path.exists(CFG_PATH):
        try:
            with open(CFG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            wh = data.pop("whammy", {})
            cfg.update(data)
            cfg["whammy"] = {**DEFAULT_WHAMMY, **wh}
        except Exception:
            pass
    return cfg


def save_cfg(cfg):
    with open(CFG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


class Whammy:
    """A keyboard key that drives an axis of a virtual Xbox 360 gamepad."""

    def __init__(self, cfg, log):
        self.cfg = cfg
        self.log = log
        self.pad = None
        self.held = False
        self.gen = 0
        self.lock = threading.Lock()
        self.removers = []

    def _ensure_pad(self):
        if vg is None:
            raise RuntimeError(
                "vgamepad is not available. Run 1_install.bat first. "
                f"({VG_ERROR})"
            )
        if self.pad is None:
            self.pad = vg.VX360Gamepad()

    def _write(self, amount):
        """amount: 0.0 (rest) .. 1.0 (full)."""
        w = self.cfg["whammy"]
        rest = -1.0 if w.get("rest") == "-1" else 0.0
        val = rest + (1.0 - rest) * amount
        axis = w.get("axis", "right_x")
        pad = self.pad
        if axis == "right_x":
            pad.right_joystick_float(x_value_float=val, y_value_float=0.0)
        elif axis == "right_y":
            pad.right_joystick_float(x_value_float=0.0, y_value_float=val)
        elif axis == "left_x":
            pad.left_joystick_float(x_value_float=val, y_value_float=0.0)
        elif axis == "left_y":
            pad.left_joystick_float(x_value_float=0.0, y_value_float=val)
        elif axis == "left_trigger":
            pad.left_trigger_float(value_float=amount)
        elif axis == "right_trigger":
            pad.right_trigger_float(value_float=amount)
        pad.update()

    def _press(self):
        with self.lock:
            if self.held:
                return
            self.held = True
            self.gen += 1
            gen = self.gen
        threading.Thread(target=self._loop, args=(gen,), daemon=True).start()

    def _release(self):
        self.held = False

    def _loop(self, gen):
        w = self.cfg["whammy"]
        amp = max(0.05, min(1.0, float(w.get("strength", 100)) / 100.0))
        speed = max(0.5, float(w.get("speed", 8)))
        mode = w.get("mode", "wobble")
        t0 = time.perf_counter()
        try:
            while self.held and self.gen == gen:
                if mode == "hold":
                    a = amp
                else:
                    phase = ((time.perf_counter() - t0) * speed) % 1.0
                    a = amp * (0.5 - 0.5 * math.cos(2 * math.pi * phase))
                self._write(a)
                time.sleep(0.008)
        except Exception as e:
            self.log(f"Whammy error: {e}")
        finally:
            if self.gen == gen:
                try:
                    self._write(0.0)
                except Exception:
                    pass

    def bind(self):
        self.unbind()
        w = self.cfg["whammy"]
        key = w.get("key", "").strip().lower()
        if not w.get("enabled") or not key:
            return
        if "+" in key:
            self.log("Whammy key must be a single key (no combos)")
            return
        try:
            self._ensure_pad()
            sup = bool(w.get("block_key", True))
            self.removers.append(
                keyboard.on_press_key(key, lambda e: self._press(), suppress=sup))
            self.removers.append(
                keyboard.on_release_key(key, lambda e: self._release(), suppress=sup))
            self.log(f"Whammy ready on key '{key}'")
        except Exception as e:
            self.log(f"Whammy error: {e}")

    def unbind(self):
        for rm in self.removers:
            try:
                rm()
            except Exception:
                pass
        self.removers = []
        self.held = False
        if self.pad is not None:
            try:
                self._write(0.0)
            except Exception:
                pass

    def forget(self):
        """Called after keyboard.unhook_all(): the hooks are already gone."""
        self.removers = []
        self.held = False

    def test(self):
        try:
            self._ensure_pad()
        except Exception as e:
            self.log(f"Whammy error: {e}")
            return
        self._press()
        time.sleep(2.5)
        self._release()

    def close(self):
        self.unbind()
        self.pad = None


class Engine:
    """Turns key remapping (and the whammy key) on and off."""

    def __init__(self, cfg, log, post, on_state):
        self.cfg = cfg
        self.log = log
        self.post = post
        self.on_state = on_state
        self.running = False
        self.mapping_removers = []
        self.control_removers = []
        self.whammy = Whammy(cfg, log)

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
        self.whammy.unbind()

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
        self.whammy.bind()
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
        self.whammy.forget()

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
        self.title("Key Remapper + Whammy")
        self.geometry("660x840")
        self.minsize(600, 620)
        self.configure(fg_color=BG)

        self.cfg = load_cfg()
        self.q = queue.Queue()
        self.rows = []
        self.recording = False
        self.logwin = None

        self.engine = Engine(self.cfg, self.log, self.post, self.set_state)

        self.build_ui()

        self.logwin = LogWindow(self)
        if not self.cfg.get("show_log", False):
            self.logwin.withdraw()

        self.engine.bind_control()
        self.log("Ready. Waiting for start.")
        if vg is None:
            self.log("Whammy unavailable: vgamepad not installed")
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
        # fixed bottom bar
        bottom = ctk.CTkFrame(self, fg_color="transparent")
        bottom.pack(side="bottom", fill="x", padx=22, pady=(4, 16))
        self.sw_auto = ctk.CTkSwitch(
            bottom, text="Autostart on launch", progress_color=ACCENT)
        if self.cfg.get("autostart"):
            self.sw_auto.select()
        self.sw_auto.pack(side="left")
        self.sw_log = ctk.CTkSwitch(
            bottom, text="Log", progress_color=ACCENT)
        if self.cfg.get("show_log", False):
            self.sw_log.select()
        self.sw_log.pack(side="left", padx=18)
        ctk.CTkButton(
            bottom, text="💾  Save", height=38, width=140,
            fg_color=ACCENT, hover_color=ACCENT_HOVER,
            font=ctk.CTkFont(size=13, weight="bold"),
            command=self.save,
        ).pack(side="right")

        page = ctk.CTkScrollableFrame(self, fg_color="transparent")
        page.pack(fill="both", expand=True, padx=4, pady=(4, 0))

        head = ctk.CTkFrame(page, fg_color="transparent")
        head.pack(fill="x", padx=18, pady=(14, 8))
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
        ctl = ctk.CTkFrame(page, fg_color=CARD, corner_radius=14)
        ctl.pack(fill="x", padx=18, pady=8)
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
        hk = ctk.CTkFrame(page, fg_color=CARD, corner_radius=14)
        hk.pack(fill="x", padx=18, pady=8)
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

        self.build_whammy_card(page)

        # remaps
        mp = ctk.CTkFrame(page, fg_color=CARD, corner_radius=14)
        mp.pack(fill="x", padx=18, pady=8)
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

        self.list = ctk.CTkFrame(mp, fg_color="transparent")
        self.list.pack(fill="x", padx=8, pady=(0, 10))
        for m in self.cfg.get("mappings", []):
            self.add_row(m.get("from", ""), m.get("to", ""))

    def build_whammy_card(self, parent):
        w = self.cfg["whammy"]
        wh = ctk.CTkFrame(parent, fg_color=CARD, corner_radius=14)
        wh.pack(fill="x", padx=18, pady=8)
        wh.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(
            wh, text="Whammy key (virtual gamepad axis)",
            font=ctk.CTkFont(size=14, weight="bold"), anchor="w",
        ).grid(row=0, column=0, columnspan=3, padx=16, pady=(12, 2), sticky="w")
        note = ("Hold the key and the whammy axis moves, like the bar on a guitar."
                if vg is not None else
                "vgamepad is not installed - run 1_install.bat to enable this.")
        ctk.CTkLabel(
            wh, text=note, anchor="w", font=ctk.CTkFont(size=11),
            text_color=MUTED if vg is not None else RED,
        ).grid(row=1, column=0, columnspan=3, padx=16, pady=(0, 6), sticky="w")

        self.sw_wh = ctk.CTkSwitch(
            wh, text="Enable whammy key", progress_color=ACCENT)
        if w.get("enabled"):
            self.sw_wh.select()
        self.sw_wh.grid(row=2, column=0, columnspan=3, padx=16, pady=6, sticky="w")

        ctk.CTkLabel(wh, text="Key", text_color=MUTED).grid(
            row=3, column=0, padx=(16, 8), pady=6, sticky="w")
        self.e_wkey = ctk.CTkEntry(wh, height=34)
        self.e_wkey.insert(0, w.get("key", ""))
        self.e_wkey.grid(row=3, column=1, padx=4, pady=6, sticky="ew")
        ctk.CTkButton(
            wh, text="⏺ Record", width=100, height=34,
            fg_color=ACCENT, hover_color=ACCENT_HOVER,
            command=lambda: self.record(self.e_wkey),
        ).grid(row=3, column=2, padx=(4, 16), pady=6)

        ctk.CTkLabel(wh, text="Mode", text_color=MUTED).grid(
            row=4, column=0, padx=(16, 8), pady=6, sticky="w")
        self.seg_mode = ctk.CTkSegmentedButton(
            wh, values=["Wobble", "Hold"],
            selected_color=ACCENT, selected_hover_color=ACCENT_HOVER)
        self.seg_mode.set("Hold" if w.get("mode") == "hold" else "Wobble")
        self.seg_mode.grid(row=4, column=1, columnspan=2, padx=(4, 16), pady=6, sticky="ew")

        ctk.CTkLabel(wh, text="Strength", text_color=MUTED).grid(
            row=5, column=0, padx=(16, 8), pady=6, sticky="w")
        self.sl_strength = ctk.CTkSlider(
            wh, from_=10, to=100, number_of_steps=18, button_color=ACCENT,
            button_hover_color=ACCENT_HOVER, progress_color=ACCENT,
            command=lambda v: self.lbl_strength.configure(text=f"{int(v)}%"))
        self.sl_strength.set(int(w.get("strength", 100)))
        self.sl_strength.grid(row=5, column=1, padx=4, pady=6, sticky="ew")
        self.lbl_strength = ctk.CTkLabel(
            wh, text=f"{int(w.get('strength', 100))}%", width=60)
        self.lbl_strength.grid(row=5, column=2, padx=(4, 16), pady=6)

        ctk.CTkLabel(wh, text="Wobble speed", text_color=MUTED).grid(
            row=6, column=0, padx=(16, 8), pady=6, sticky="w")
        self.sl_speed = ctk.CTkSlider(
            wh, from_=1, to=20, number_of_steps=19, button_color=ACCENT,
            button_hover_color=ACCENT_HOVER, progress_color=ACCENT,
            command=lambda v: self.lbl_speed.configure(text=f"{int(v)} Hz"))
        self.sl_speed.set(int(w.get("speed", 8)))
        self.sl_speed.grid(row=6, column=1, padx=4, pady=6, sticky="ew")
        self.lbl_speed = ctk.CTkLabel(
            wh, text=f"{int(w.get('speed', 8))} Hz", width=60)
        self.lbl_speed.grid(row=6, column=2, padx=(4, 16), pady=6)

        ctk.CTkLabel(wh, text="Axis", text_color=MUTED).grid(
            row=7, column=0, padx=(16, 8), pady=6, sticky="w")
        self.opt_axis = ctk.CTkOptionMenu(
            wh, values=[label for label, _ in AXES], fg_color=ROW,
            button_color=ACCENT, button_hover_color=ACCENT_HOVER)
        self.opt_axis.set(LABEL_BY_AXIS.get(w.get("axis"), "Right stick X"))
        self.opt_axis.grid(row=7, column=1, columnspan=2, padx=(4, 16), pady=6, sticky="ew")

        ctk.CTkLabel(wh, text="Resting value", text_color=MUTED).grid(
            row=8, column=0, padx=(16, 8), pady=6, sticky="w")
        self.seg_rest = ctk.CTkSegmentedButton(
            wh, values=["Rest at 0", "Rest at -1"],
            selected_color=ACCENT, selected_hover_color=ACCENT_HOVER)
        self.seg_rest.set("Rest at -1" if w.get("rest") == "-1" else "Rest at 0")
        self.seg_rest.grid(row=8, column=1, columnspan=2, padx=(4, 16), pady=6, sticky="ew")

        self.sw_block = ctk.CTkSwitch(
            wh, text="Hide the original key from the game", progress_color=ACCENT)
        if w.get("block_key", True):
            self.sw_block.select()
        self.sw_block.grid(row=9, column=0, columnspan=3, padx=16, pady=6, sticky="w")

        ctk.CTkButton(
            wh, text="Test (2.5 s)", height=34,
            fg_color=ROW, hover_color=ACCENT,
            command=self.test_whammy,
        ).grid(row=10, column=0, columnspan=3, padx=16, pady=(6, 14), sticky="ew")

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

    # ---------- settings ----------
    def collect_cfg(self):
        """Read the widgets into self.cfg. Returns an error text or None."""
        start = self.e_start.get().strip().lower()
        stop = self.e_stop.get().strip().lower()
        if start and start == stop:
            return "Start and stop hotkeys must be different."
        wkey = self.e_wkey.get().strip().lower()
        if "+" in wkey:
            return "The whammy key must be a single key (no combos)."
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
        self.cfg["whammy"] = {
            "enabled": bool(self.sw_wh.get()),
            "key": wkey,
            "mode": "hold" if self.seg_mode.get() == "Hold" else "wobble",
            "strength": int(self.sl_strength.get()),
            "speed": int(self.sl_speed.get()),
            "axis": AXIS_BY_LABEL.get(self.opt_axis.get(), "right_x"),
            "rest": "-1" if self.seg_rest.get() == "Rest at -1" else "0",
            "block_key": bool(self.sw_block.get()),
        }
        return None

    def save(self):
        err = self.collect_cfg()
        if err:
            messagebox.showwarning("Key Remapper", err)
            return
        save_cfg(self.cfg)
        if self.cfg["show_log"]:
            self.logwin.deiconify()
        else:
            self.logwin.withdraw()
        self.engine.reload()
        self.log("Settings saved")

    def test_whammy(self):
        err = self.collect_cfg()
        if err:
            messagebox.showwarning("Key Remapper", err)
            return
        if vg is None:
            messagebox.showwarning(
                "Key Remapper",
                "vgamepad is not installed. Run 1_install.bat first.")
            return
        self.log("Whammy test: 2.5 s")
        threading.Thread(target=self.engine.whammy.test, daemon=True).start()

    def on_close(self):
        try:
            self.engine.whammy.close()
        except Exception:
            pass
        try:
            keyboard.unhook_all()
        except Exception:
            pass
        self.destroy()


if __name__ == "__main__":
    App().mainloop()
