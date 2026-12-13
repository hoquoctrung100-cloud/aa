import os
import sys
import json
import time
import ctypes
from ctypes import wintypes
import threading
from collections import deque
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import cv2
import mss
import numpy as np
from PIL import Image, ImageTk
import pydirectinput
import pygetwindow as gw

pydirectinput.FAILSAFE = False

# Bật DPI Awareness trên Windows để tọa độ pixel khớp 100% ở mọi mức Scale (100%/125%/150%)
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

# ================= CẤU HÌNH BẢN ĐỒ 15 HÀNG (NGANG) x 13 CỘT (DỌC) =================
SO_HANG = 15  # Trục ngang X: Hàng 1 -> 15
SO_COT = 13   # Trục dọc Y: Cột 1 -> 13

# Tỉ lệ vùng sàn đấu bên trong vùng Client 1024x768 (15 ô * 51px = 765px, 13 ô * 48px = 624px)
BOARD_X_RATIO = 26 / 1024
BOARD_Y_RATIO = 89 / 768
BOARD_W_RATIO = 765 / 1024
BOARD_H_RATIO = 624 / 768

DEFAULT_MAP_GRID = [
    # Hàng: 1  2  3  4  5  6  7  8  9 10 11 12 13 14 15
    [0, 1, 1, 0, 1, 1, 1, 1, 1, 1, 0, 1, 1, 0, 0],  # Cột 1
    [0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0],  # Cột 2
    [0, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 0],  # Cột 3
    [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 0, 0],  # Cột 4
    [1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1],  # Cột 5
    [1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1],  # Cột 6
    [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],  # Cột 7
    [1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1],  # Cột 8
    [1, 1, 0, 0, 0, 0, 0, 0, 0, 1, 0, 0, 0, 1, 1],  # Cột 9
    [0, 1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 0],  # Cột 10
    [0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0],  # Cột 11
    [0, 1, 0, 0, 0, 1, 0, 1, 0, 0, 0, 0, 0, 1, 0],  # Cột 12
    [0, 1, 1, 1, 0, 1, 0, 1, 0, 1, 1, 1, 1, 1, 0],  # Cột 13
]

DIRECTION_LABELS = {
    "up": "Đi Lên (↑)",
    "down": "Đi Xuống (↓)",
    "left": "Sang Trái (←)",
    "right": "Sang Phải (→)",
}

KEY_ALIAS_MAP = {
    " ": "space",
    "spacebar": "space",
    "control_l": "ctrl",
    "control_r": "ctrlright",
    "control": "ctrl",
    "shift_l": "shift",
    "shift_r": "shiftright",
    "alt_l": "alt",
    "alt_r": "altright",
    "return": "enter",
    "escape": "esc",
    "back_space": "backspace",
    "delete": "del",
    "insert": "ins",
    "prior": "pageup",
    "next": "pagedown",
    "arrowup": "up",
    "arrowdown": "down",
    "arrowleft": "left",
    "arrowright": "right",
}


def normalize_key_name(raw):
    if not raw:
        return None
    cleaned = raw.strip().lower()
    if not cleaned:
        return None
    return KEY_ALIAS_MAP.get(cleaned, cleaned)


def parse_key_sequence(seq_str):
    if not seq_str:
        return []
    unified = seq_str.replace("+", ",").replace(";", ",")
    parts = []
    for chunk in unified.split(","):
        for token in chunk.strip().split():
            k = normalize_key_name(token)
            if k:
                parts.append(k)
    return parts


def get_app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def load_image_unicode(filepath):
    if not filepath or not os.path.exists(filepath):
        return None
    data = np.fromfile(filepath, dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def get_client_screen_rect(win):
    """Lấy tọa độ vùng hiển thị thực bên trong cửa sổ game (bỏ qua thanh tiêu đề & viền Windows)."""
    if win is None:
        return None
    hwnd = getattr(win, "_hWnd", None)
    if hwnd:
        rect = wintypes.RECT()
        pt = wintypes.POINT(0, 0)
        if ctypes.windll.user32.GetClientRect(hwnd, ctypes.byref(rect)):
            if ctypes.windll.user32.ClientToScreen(hwnd, ctypes.byref(pt)):
                cw = rect.right - rect.left
                ch = rect.bottom - rect.top
                if cw > 100 and ch > 100:
                    return (pt.x, pt.y, cw, ch)
    return (win.left, win.top, win.width, win.height)


def safe_activate_window(win):
    if win is None:
        return
    try:
        if win.isMinimized:
            win.restore()
        active = gw.getActiveWindow()
        if active is None or getattr(active, "_hWnd", None) != getattr(win, "_hWnd", None):
            win.activate()
    except Exception:
        pass


class SacNuocBotApp:
    def __init__(self, root):
        self.root = root
        self.app_title = "Tool Định Vị & Thao Tác Phím - Sặc Nước Online (15×13)"
        self.root.title(self.app_title)
        self.root.geometry("1220x790")
        self.root.minsize(1100, 740)
        self.root.configure(bg="#1e222a")

        self.running = False
        self.recording_key = False
        self.worker_thread = None
        self.lock = threading.Lock()
        self.map_grid = [row[:] for row in DEFAULT_MAP_GRID]

        self.held_keys = set()
        self.last_action_time = 0.0
        self.action_count = 0

        self.window_map = {}
        self.selected_hwnd = None

        self.player_tpl = None
        self.bot_tpl = None
        self.player_path = ""
        self.bot_path = ""

        self.shared_state = {
            "game_found": False,
            "win_title": "",
            "client_size": (0, 0),
            "player_pos": None,
            "player_conf": 0.0,
            "bot_pos": None,
            "bot_conf": 0.0,
            "path": [],
            "next_dir": None,
            "action_status": "Chưa thực hiện thao tác phím nào",
            "preview_rgb": None,
        }

        # Biến UI chính
        self.selected_win_var = tk.StringVar()
        self.mode_var = tk.StringVar(value="auto_move")
        self.threshold_var = tk.DoubleVar(value=0.62)
        self.player_offset_var = tk.IntVar(value=20)
        self.bot_offset_var = tk.IntVar(value=18)
        self.show_obstacles_var = tk.BooleanVar(value=True)

        # Biến tinh chỉnh viền lưới (pixel bù thêm vào vùng bàn cờ)
        self.adj_left_var = tk.IntVar(value=0)
        self.adj_top_var = tk.IntVar(value=0)
        self.adj_width_var = tk.IntVar(value=0)
        self.adj_height_var = tk.IntVar(value=0)

        # Biến cấu hình thao tác phím
        self.action_enabled_var = tk.BooleanVar(value=True)
        self.trigger_dist_var = tk.StringVar(value="exact")
        self.action_keys_var = tk.StringVar(value="space")
        self.key_hold_ms_var = tk.IntVar(value=80)
        self.key_delay_ms_var = tk.IntVar(value=100)
        self.action_cooldown_var = tk.DoubleVar(value=1.5)
        self.action_once_var = tk.BooleanVar(value=False)

        self._load_grid_config()
        self._build_ui()
        self.refresh_window_list(auto_pick=True)
        self._auto_load_default_templates()

        self.root.bind("<KeyPress>", self._on_global_key_press)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        self.root.after(150, self.preview_grid_once)
        self.root.after(50, self._refresh_ui)

    # ================= LƯU & TẢI CẤU HÌNH CĂN CHỈNH LƯỚI =================
    def _config_file_path(self):
        return os.path.join(get_app_dir(), "grid_config.json")

    def _load_grid_config(self):
        cfg_path = self._config_file_path()
        if not os.path.exists(cfg_path):
            return
        try:
            with open(cfg_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self.adj_left_var.set(int(data.get("adj_left", 0)))
            self.adj_top_var.set(int(data.get("adj_top", 0)))
            self.adj_width_var.set(int(data.get("adj_width", 0)))
            self.adj_height_var.set(int(data.get("adj_height", 0)))
            self.player_offset_var.set(int(data.get("player_offset", 20)))
            self.bot_offset_var.set(int(data.get("bot_offset", 18)))
            self.threshold_var.set(float(data.get("threshold", 0.62)))
        except Exception:
            pass

    def save_grid_config(self):
        data = {
            "adj_left": self.adj_left_var.get(),
            "adj_top": self.adj_top_var.get(),
            "adj_width": self.adj_width_var.get(),
            "adj_height": self.adj_height_var.get(),
            "player_offset": self.player_offset_var.get(),
            "bot_offset": self.bot_offset_var.get(),
            "threshold": self.threshold_var.get(),
        }
        try:
            with open(self._config_file_path(), "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            self.lbl_footer.configure(text="Đã lưu thông số căn chỉnh lưới vào grid_config.json!")
        except Exception as e:
            messagebox.showerror("Lỗi lưu cấu hình", str(e))

    def reset_grid_offsets(self):
        self.adj_left_var.set(0)
        self.adj_top_var.set(0)
        self.adj_width_var.set(0)
        self.adj_height_var.set(0)
        if not self.running:
            self.preview_grid_once()
        self.lbl_footer.configure(text="Đã đưa 4 thông số bù viền lưới về 0.")

    def _on_grid_tune_changed(self):
        if not self.running:
            self.preview_grid_once()

    def _build_ui(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background="#1e222a")
        style.configure("Card.TFrame", background="#282c34", relief="flat")
        style.configure("TLabel", background="#282c34", foreground="#e6edf3", font=("Segoe UI", 9))
        style.configure("Header.TLabel", background="#282c34", foreground="#61afef", font=("Segoe UI", 10, "bold"))
        style.configure("BigVal.TLabel", background="#282c34", foreground="#98c379", font=("Segoe UI", 11, "bold"))
        style.configure("TRadiobutton", background="#282c34", foreground="#e6edf3", font=("Segoe UI", 9))
        style.configure("TCheckbutton", background="#282c34", foreground="#e6edf3", font=("Segoe UI", 9))

        main_container = ttk.Frame(self.root, padding=10)
        main_container.pack(fill=tk.BOTH, expand=True)

        # ================= CỘT TRÁI: BẢNG ĐIỀU KHIỂN =================
        left_panel = ttk.Frame(main_container, width=445)
        left_panel.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 10))
        left_panel.pack_propagate(False)

        # 1. Card Chọn Cửa Sổ Game
        card_game = ttk.Frame(left_panel, style="Card.TFrame", padding=8)
        card_game.pack(fill=tk.X, pady=(0, 5))

        ttk.Label(card_game, text="1. CHỌN CỬA SỔ GAME THAO TÁC", style="Header.TLabel").pack(anchor="w")

        win_select_row = ttk.Frame(card_game, style="Card.TFrame")
        win_select_row.pack(fill=tk.X, pady=(3, 2))

        self.cbo_windows = ttk.Combobox(
            win_select_row,
            textvariable=self.selected_win_var,
            state="readonly",
            font=("Segoe UI", 9),
        )
        self.cbo_windows.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))
        self.cbo_windows.bind("<<ComboboxSelected>>", self.on_window_selected)

        tk.Button(
            win_select_row,
            text="🔄 Làm mới",
            command=lambda: self.refresh_window_list(auto_pick=False),
            bg="#3a3f4b",
            fg="#61afef",
            relief="flat",
            font=("Segoe UI", 9, "bold"),
            padx=7,
            pady=2,
            cursor="hand2",
        ).pack(side=tk.RIGHT)

        self.lbl_game_status = tk.Label(
            card_game,
            text="● Chưa chọn cửa sổ game nào",
            bg="#282c34",
            fg="#e5c07b",
            font=("Segoe UI", 8, "bold"),
        )
        self.lbl_game_status.pack(anchor="w", pady=(1, 3))

        win_btn_row = ttk.Frame(card_game, style="Card.TFrame")
        win_btn_row.pack(fill=tk.X)

        tk.Button(
            win_btn_row,
            text="👁 Xem thử lưới",
            command=self.preview_grid_once,
            bg="#3a3f4b",
            fg="#98c379",
            relief="flat",
            font=("Segoe UI", 8, "bold"),
            pady=3,
            cursor="hand2",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 3))

        tk.Button(
            win_btn_row,
            text="🎯 Focus cửa sổ",
            command=self.test_focus_window,
            bg="#3a3f4b",
            fg="#e5c07b",
            relief="flat",
            font=("Segoe UI", 8),
            pady=3,
            cursor="hand2",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=3)

        tk.Button(
            win_btn_row,
            text="📷 Chụp bàn cờ",
            command=self.capture_board_sample,
            bg="#3a3f4b",
            fg="#ffffff",
            relief="flat",
            font=("Segoe UI", 8),
            pady=3,
            cursor="hand2",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(3, 0))

        # 2. Card Chọn Ảnh Mẫu
        card_tpl = ttk.Frame(left_panel, style="Card.TFrame", padding=8)
        card_tpl.pack(fill=tk.X, pady=(0, 5))

        ttk.Label(card_tpl, text="2. ẢNH MẪU NHẬN DIỆN", style="Header.TLabel").pack(anchor="w", pady=(0, 3))

        tpl_row = ttk.Frame(card_tpl, style="Card.TFrame")
        tpl_row.pack(fill=tk.X)

        self.lbl_player_thumb = tk.Label(tpl_row, text="NV", width=4, height=2, bg="#1e222a", fg="#abb2bf", font=("Segoe UI", 8))
        self.lbl_player_thumb.pack(side=tk.LEFT, padx=(0, 4))
        tk.Button(
            tpl_row,
            text="Ảnh NV (player.png)",
            command=lambda: self.select_template("player"),
            bg="#3a3f4b",
            fg="#98c379",
            relief="flat",
            font=("Segoe UI", 9, "bold"),
            pady=5,
            cursor="hand2",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))

        self.lbl_bot_thumb = tk.Label(tpl_row, text="BOT", width=4, height=2, bg="#1e222a", fg="#abb2bf", font=("Segoe UI", 8))
        self.lbl_bot_thumb.pack(side=tk.LEFT, padx=(0, 4))
        tk.Button(
            tpl_row,
            text="Ảnh Bot (bot.png)",
            command=lambda: self.select_template("bot"),
            bg="#3a3f4b",
            fg="#e06c75",
            relief="flat",
            font=("Segoe UI", 9, "bold"),
            pady=5,
            cursor="hand2",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)

        # 3. Card Tọa Độ Thời Gian Thực
        card_pos = ttk.Frame(left_panel, style="Card.TFrame", padding=8)
        card_pos.pack(fill=tk.X, pady=(0, 5))

        ttk.Label(card_pos, text="3. TỌA ĐỘ HIỆN TẠI (15 HÀNG × 13 CỘT)", style="Header.TLabel").pack(anchor="w", pady=(0, 2))

        pos_row = ttk.Frame(card_pos, style="Card.TFrame")
        pos_row.pack(fill=tk.X)

        self.lbl_player_pos = ttk.Label(pos_row, text="NV: Hàng -- | Cột --", style="BigVal.TLabel")
        self.lbl_player_pos.pack(side=tk.LEFT)

        self.lbl_bot_pos = tk.Label(
            pos_row, text="Bot: Hàng -- | Cột --", bg="#282c34", fg="#e06c75", font=("Segoe UI", 11, "bold")
        )
        self.lbl_bot_pos.pack(side=tk.RIGHT)

        self.lbl_path_info = ttk.Label(card_pos, text="Lộ trình: Chưa xác định")
        self.lbl_path_info.pack(anchor="w", pady=(2, 0))

        # 4. Card Cài Đặt Thao Tác Phím Khi Tới Bot
        card_act = ttk.Frame(left_panel, style="Card.TFrame", padding=8)
        card_act.pack(fill=tk.X, pady=(0, 5))

        act_head = ttk.Frame(card_act, style="Card.TFrame")
        act_head.pack(fill=tk.X)
        ttk.Label(act_head, text="4. THAO TÁC PHÍM KHI TỚI BOT", style="Header.TLabel").pack(side=tk.LEFT)
        ttk.Checkbutton(act_head, text="Kích hoạt", variable=self.action_enabled_var).pack(side=tk.RIGHT)

        trig_row = ttk.Frame(card_act, style="Card.TFrame")
        trig_row.pack(fill=tk.X, pady=(3, 2))
        ttk.Label(trig_row, text="Khi:").pack(side=tk.LEFT, padx=(0, 6))
        ttk.Radiobutton(
            trig_row, text="Trùng ô Bot (0 ô)", variable=self.trigger_dist_var, value="exact"
        ).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Radiobutton(
            trig_row, text="Cạnh hoặc trùng Bot (≤ 1 ô)", variable=self.trigger_dist_var, value="adjacent"
        ).pack(side=tk.LEFT)

        key_row = ttk.Frame(card_act, style="Card.TFrame")
        key_row.pack(fill=tk.X, pady=2)
        ttk.Label(key_row, text="Phím:").pack(side=tk.LEFT, padx=(0, 4))

        self.ent_keys = tk.Entry(
            key_row,
            textvariable=self.action_keys_var,
            bg="#1e222a",
            fg="#98c379",
            insertbackground="#ffffff",
            font=("Consolas", 10, "bold"),
            relief="flat",
        )
        self.ent_keys.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=2, padx=(0, 5))

        self.btn_record_key = tk.Button(
            key_row,
            text="🎙 Ghi phím",
            command=self.toggle_record_key,
            bg="#3a3f4b",
            fg="#e5c07b",
            relief="flat",
            font=("Segoe UI", 8, "bold"),
            padx=6,
            pady=2,
            cursor="hand2",
        )
        self.btn_record_key.pack(side=tk.LEFT, padx=(0, 4))

        tk.Button(
            key_row,
            text="▶ Test",
            command=self.test_action_keys,
            bg="#3a3f4b",
            fg="#61afef",
            relief="flat",
            font=("Segoe UI", 8, "bold"),
            padx=6,
            pady=2,
            cursor="hand2",
        ).pack(side=tk.LEFT)

        quick_row = ttk.Frame(card_act, style="Card.TFrame")
        quick_row.pack(fill=tk.X, pady=(2, 3))
        ttk.Label(quick_row, text="Thêm nhanh:").pack(side=tk.LEFT, padx=(0, 4))
        for label_btn, key_val in [
            ("Space", "space"),
            ("Ctrl", "ctrl"),
            ("1", "1"),
            ("2", "2"),
            ("3", "3"),
            ("Enter", "enter"),
        ]:
            tk.Button(
                quick_row,
                text=label_btn,
                command=lambda kv=key_val: self.append_quick_key(kv),
                bg="#1e222a",
                fg="#abb2bf",
                relief="flat",
                font=("Segoe UI", 8),
                padx=5,
                pady=1,
                cursor="hand2",
            ).pack(side=tk.LEFT, padx=2)

        tk.Button(
            quick_row,
            text="Xóa",
            command=lambda: self.action_keys_var.set(""),
            bg="#3a3f4b",
            fg="#e06c75",
            relief="flat",
            font=("Segoe UI", 8),
            padx=5,
            pady=1,
            cursor="hand2",
        ).pack(side=tk.RIGHT)

        timing_row = ttk.Frame(card_act, style="Card.TFrame")
        timing_row.pack(fill=tk.X, pady=(1, 2))

        ttk.Label(timing_row, text="Giữ(ms):").pack(side=tk.LEFT)
        tk.Spinbox(
            timing_row, from_=20, to=2000, increment=10, textvariable=self.key_hold_ms_var,
            width=5, bg="#1e222a", fg="#ffffff"
        ).pack(side=tk.LEFT, padx=(2, 8))

        ttk.Label(timing_row, text="Nghỉ(ms):").pack(side=tk.LEFT)
        tk.Spinbox(
            timing_row, from_=0, to=3000, increment=20, textvariable=self.key_delay_ms_var,
            width=5, bg="#1e222a", fg="#ffffff"
        ).pack(side=tk.LEFT, padx=(2, 8))

        ttk.Label(timing_row, text="Lặp lại(s):").pack(side=tk.LEFT)
        tk.Spinbox(
            timing_row, from_=0.2, to=30.0, increment=0.2, format="%.1f", textvariable=self.action_cooldown_var,
            width=5, bg="#1e222a", fg="#ffffff"
        ).pack(side=tk.LEFT, padx=(2, 0))

        ttk.Checkbutton(
            card_act,
            text="Chỉ bấm 1 lần khi tới Bot rồi tự dừng tool",
            variable=self.action_once_var,
        ).pack(anchor="w", pady=(1, 0))

        self.lbl_action_status = tk.Label(
            card_act,
            text="Trạng thái phím: Chưa thực hiện",
            bg="#282c34",
            fg="#98c379",
            font=("Segoe UI", 8, "italic"),
        )
        self.lbl_action_status.pack(anchor="w")

        # 5. Card Căn Chỉnh Khung Lưới & Chế Độ
        card_cfg = ttk.Frame(left_panel, style="Card.TFrame", padding=8)
        card_cfg.pack(fill=tk.X, pady=(0, 5))

        cfg_head = ttk.Frame(card_cfg, style="Card.TFrame")
        cfg_head.pack(fill=tk.X, pady=(0, 2))
        ttk.Label(cfg_head, text="5. CĂN CHỈNH LƯỚI & CHẾ ĐỘ", style="Header.TLabel").pack(side=tk.LEFT)

        tk.Button(
            cfg_head,
            text="💾 Lưu",
            command=self.save_grid_config,
            bg="#2ea043",
            fg="#ffffff",
            relief="flat",
            font=("Segoe UI", 8, "bold"),
            padx=7,
            pady=1,
            cursor="hand2",
        ).pack(side=tk.RIGHT, padx=(4, 0))

        tk.Button(
            cfg_head,
            text="0px",
            command=self.reset_grid_offsets,
            bg="#3a3f4b",
            fg="#abb2bf",
            relief="flat",
            font=("Segoe UI", 8),
            padx=5,
            pady=1,
            cursor="hand2",
        ).pack(side=tk.RIGHT)

        # Hàng tinh chỉnh 4 cạnh bàn cờ (pixel)
        border_row = ttk.Frame(card_cfg, style="Card.TFrame")
        border_row.pack(fill=tk.X, pady=(2, 3))

        for lbl_txt, var_obj in [
            ("Trái:", self.adj_left_var),
            ("Trên:", self.adj_top_var),
            ("Rộng:", self.adj_width_var),
            ("Cao:", self.adj_height_var),
        ]:
            ttk.Label(border_row, text=lbl_txt).pack(side=tk.LEFT)
            tk.Spinbox(
                border_row,
                from_=-120,
                to=120,
                increment=1,
                textvariable=var_obj,
                command=self._on_grid_tune_changed,
                width=4,
                bg="#1e222a",
                fg="#61afef",
                font=("Consolas", 9, "bold"),
            ).pack(side=tk.LEFT, padx=(2, 6))

        mode_row = ttk.Frame(card_cfg, style="Card.TFrame")
        mode_row.pack(fill=tk.X)
        ttk.Radiobutton(
            mode_row, text="Tự di chuyển & bấm phím", variable=self.mode_var, value="auto_move"
        ).pack(side=tk.LEFT, padx=(0, 10))
        ttk.Radiobutton(
            mode_row, text="Chỉ định vị (Xem thử)", variable=self.mode_var, value="detect_only"
        ).pack(side=tk.LEFT)

        ttk.Checkbutton(
            card_cfg,
            text="Hiện dấu X vật cản trên lưới (Click ô để bật/tắt)",
            variable=self.show_obstacles_var,
            command=self._on_grid_tune_changed,
        ).pack(anchor="w", pady=(1, 3))

        tune_row = ttk.Frame(card_cfg, style="Card.TFrame")
        tune_row.pack(fill=tk.X)

        ttk.Label(tune_row, text="Khớp:").pack(side=tk.LEFT)
        tk.Spinbox(
            tune_row, from_=0.45, to=0.95, increment=0.02, format="%.2f", textvariable=self.threshold_var,
            width=5, bg="#1e222a", fg="#ffffff"
        ).pack(side=tk.LEFT, padx=(2, 10))

        ttk.Label(tune_row, text="Bù chân NV:").pack(side=tk.LEFT)
        tk.Spinbox(
            tune_row, from_=-20, to=50, textvariable=self.player_offset_var,
            width=4, bg="#1e222a", fg="#ffffff"
        ).pack(side=tk.LEFT, padx=(2, 10))

        ttk.Label(tune_row, text="Bù chân Bot:").pack(side=tk.LEFT)
        tk.Spinbox(
            tune_row, from_=-20, to=50, textvariable=self.bot_offset_var,
            width=4, bg="#1e222a", fg="#ffffff"
        ).pack(side=tk.LEFT, padx=(2, 0))

        # 6. Nút Bắt Đầu / Dừng Lại
        btn_box = ttk.Frame(left_panel)
        btn_box.pack(fill=tk.X, pady=(2, 0))

        self.btn_start = tk.Button(
            btn_box,
            text="▶ BẮT ĐẦU (F5)",
            command=self.start_bot,
            bg="#2ea043",
            fg="#ffffff",
            activebackground="#3fb950",
            font=("Segoe UI", 11, "bold"),
            relief="flat",
            pady=8,
            cursor="hand2",
        )
        self.btn_start.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))

        self.btn_stop = tk.Button(
            btn_box,
            text="⏹ DỪNG LẠI (F6)",
            command=self.stop_bot,
            bg="#da3633",
            fg="#ffffff",
            activebackground="#f85149",
            font=("Segoe UI", 11, "bold"),
            relief="flat",
            pady=8,
            state=tk.DISABLED,
            cursor="hand2",
        )
        self.btn_stop.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(5, 0))

        # ================= CỘT PHẢI: KHUNG XEM LƯỚI TRỰC TIẾP =================
        right_panel = ttk.Frame(main_container, style="Card.TFrame", padding=10)
        right_panel.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        top_bar = ttk.Frame(right_panel, style="Card.TFrame")
        top_bar.pack(fill=tk.X, pady=(0, 6))

        ttk.Label(
            top_bar,
            text="BẢN ĐỒ TRỰC TIẾP (Hàng 1→15 ngang | Cột 1→13 dọc)",
            style="Header.TLabel",
        ).pack(side=tk.LEFT)

        tk.Button(
            top_bar,
            text="↺ Khôi phục vật cản gốc",
            command=self.reset_map_grid,
            bg="#3a3f4b",
            fg="#e6edf3",
            relief="flat",
            font=("Segoe UI", 9),
            padx=8,
            pady=2,
            cursor="hand2",
        ).pack(side=tk.RIGHT)

        self.canvas_w = 700
        self.canvas_h = 625
        self.canvas = tk.Canvas(
            right_panel,
            width=self.canvas_w,
            height=self.canvas_h,
            bg="#14171d",
            highlightthickness=1,
            highlightbackground="#3a3f4b",
            cursor="crosshair",
        )
        self.canvas.pack(pady=4)
        self.canvas.bind("<Button-1>", self.on_canvas_click)

        self.lbl_footer = tk.Label(
            right_panel,
            text="Mẹo: Dùng 4 ô Trái / Trên / Rộng / Cao ở mục 5 nếu cần nhích đường kẻ khớp 100% mép gạch, sau đó bấm 💾 Lưu.",
            bg="#282c34",
            fg="#abb2bf",
            font=("Segoe UI", 9),
            anchor="w",
        )
        self.lbl_footer.pack(fill=tk.X, pady=(6, 0))

    # ================= CÀI ĐẶT & THỰC THI THAO TÁC PHÍM =================
    def append_quick_key(self, key_name):
        curr = self.action_keys_var.get().strip()
        if not curr:
            self.action_keys_var.set(key_name)
        else:
            self.action_keys_var.set(f"{curr}, {key_name}")

    def toggle_record_key(self):
        self.recording_key = not self.recording_key
        if self.recording_key:
            self.btn_record_key.configure(text="🔴 Nhấn phím...", bg="#da3633", fg="#ffffff")
            self.lbl_footer.configure(text="Đang chờ bạn nhấn 1 phím bất kỳ trên bàn phím để thêm vào danh sách...")
        else:
            self.btn_record_key.configure(text="🎙 Ghi phím", bg="#3a3f4b", fg="#e5c07b")

    def _on_global_key_press(self, event):
        if self.recording_key:
            mapped = normalize_key_name(event.keysym)
            if mapped:
                self.append_quick_key(mapped)
                self.lbl_footer.configure(text=f"Đã ghi nhận phím: '{mapped}'")
            self.recording_key = False
            self.btn_record_key.configure(text="🎙 Ghi phím", bg="#3a3f4b", fg="#e5c07b")
            return "break"

        if event.keysym == "F5":
            self.start_bot()
        elif event.keysym == "F6":
            self.stop_bot()

    def _press_key_safely(self, key):
        try:
            self.held_keys.add(key)
            pydirectinput.keyDown(key)
        except Exception:
            pass

    def _release_key_safely(self, key):
        try:
            pydirectinput.keyUp(key)
        except Exception:
            pass
        finally:
            self.held_keys.discard(key)

    def release_all_held_keys(self):
        for k in list(self.held_keys) + ["up", "down", "left", "right"]:
            try:
                pydirectinput.keyUp(k)
            except Exception:
                pass
        self.held_keys.clear()

    def _execute_key_sequence(self, win, is_test=False):
        keys = parse_key_sequence(self.action_keys_var.get())
        if not keys:
            return False

        safe_activate_window(win)
        if is_test:
            time.sleep(0.15)

        hold_sec = max(0.01, self.key_hold_ms_var.get() / 1000.0)
        delay_sec = max(0.0, self.key_delay_ms_var.get() / 1000.0)

        for idx, k in enumerate(keys):
            if not is_test and not self.running:
                break
            self._press_key_safely(k)
            time.sleep(hold_sec)
            self._release_key_safely(k)
            if idx < len(keys) - 1 and delay_sec > 0:
                time.sleep(delay_sec)

        self.action_count += 1
        seq_display = " → ".join(k.upper() for k in keys)
        with self.lock:
            self.shared_state["action_status"] = f"Đã bấm: {seq_display} (lần #{self.action_count})"
        return True

    def test_action_keys(self):
        win = self._find_game_window()
        if not win:
            messagebox.showwarning("Chưa chọn cửa sổ", "Hãy chọn cửa sổ game ở mục 1 trước khi Test phím!")
            return
        keys = parse_key_sequence(self.action_keys_var.get())
        if not keys:
            messagebox.showwarning("Chưa nhập phím", "Vui lòng nhập ít nhất 1 phím ở mục 4 trước khi Test!")
            return
        threading.Thread(target=self._execute_key_sequence, args=(win, True), daemon=True).start()

    # ================= QUẢN LÝ CHỌN CỬA SỔ GAME =================
    def refresh_window_list(self, auto_pick=False):
        all_wins = gw.getAllWindows()
        new_map = {}
        labels = []
        default_label = None
        keep_label = None

        idx = 1
        for w in all_wins:
            title = (w.title or "").strip()
            if not title or title == self.app_title:
                continue
            if w.width < 200 or w.height < 200:
                continue

            hwnd = getattr(w, "_hWnd", None)
            rect = get_client_screen_rect(w)
            cw, ch = (rect[2], rect[3]) if rect else (w.width, w.height)
            label = f"[{idx}] {title} ({cw}×{ch})"
            new_map[label] = hwnd
            labels.append(label)

            if self.selected_hwnd is not None and hwnd == self.selected_hwnd:
                keep_label = label

            if default_label is None and ("sặc nước" in title.lower() or "sac nuoc" in title.lower()):
                default_label = label
            idx += 1

        self.window_map = new_map
        self.cbo_windows["values"] = labels

        if keep_label:
            self.selected_win_var.set(keep_label)
        elif auto_pick and default_label:
            self.selected_win_var.set(default_label)
            self.selected_hwnd = new_map[default_label]
        elif labels:
            if self.selected_win_var.get() not in new_map:
                self.selected_win_var.set(labels[0])
                self.selected_hwnd = new_map[labels[0]]
        else:
            self.selected_win_var.set("")
            self.selected_hwnd = None

        self._update_selected_window_status()

    def on_window_selected(self, event=None):
        label = self.selected_win_var.get()
        self.selected_hwnd = self.window_map.get(label)
        self._update_selected_window_status()
        if not self.running:
            self.preview_grid_once()

    def _find_game_window(self):
        if self.selected_hwnd is None:
            return None
        for w in gw.getAllWindows():
            if getattr(w, "_hWnd", None) == self.selected_hwnd:
                return w
        return None

    def _update_selected_window_status(self):
        win = self._find_game_window()
        if win:
            if win.isMinimized:
                self.lbl_game_status.configure(
                    text=f"● Đã chọn (đang thu nhỏ): {win.title}", fg="#e5c07b"
                )
            else:
                rect = get_client_screen_rect(win)
                cw, ch = (rect[2], rect[3]) if rect else (win.width, win.height)
                self.lbl_game_status.configure(
                    text=f"● Sẵn sàng: {win.title} [Client: {cw}×{ch}]", fg="#98c379"
                )
        else:
            self.lbl_game_status.configure(
                text="● Chưa chọn cửa sổ hoặc cửa sổ đã đóng (bấm Làm mới)", fg="#e06c75"
            )

    def test_focus_window(self):
        win = self._find_game_window()
        if not win:
            messagebox.showwarning("Chưa chọn cửa sổ", "Vui lòng chọn cửa sổ game trong danh sách trước!")
            return
        safe_activate_window(win)
        self.preview_grid_once()
        self.lbl_footer.configure(text=f"Đã đưa cửa sổ '{win.title}' lên phía trước.")

    # ================= XỬ LÝ ẢNH MẪU & BẢN ĐỒ =================
    def _auto_load_default_templates(self):
        app_dir = get_app_dir()
        p_default = os.path.join(app_dir, "player.png")
        b_default = os.path.join(app_dir, "bot.png")

        if os.path.exists(p_default):
            self._load_template_file("player", p_default)
        if os.path.exists(b_default):
            self._load_template_file("bot", b_default)

    def select_template(self, kind):
        title = "Chọn ảnh mẫu Nhân vật (player.png)" if kind == "player" else "Chọn ảnh mẫu Bot (bot.png)"
        path = filedialog.askopenfilename(
            title=title,
            initialdir=get_app_dir(),
            filetypes=[("Ảnh PNG/JPG", "*.png;*.jpg;*.jpeg;*.bmp"), ("Tất cả file", "*.*")],
        )
        if path:
            self._load_template_file(kind, path)
            if not self.running:
                self.preview_grid_once()

    def _load_template_file(self, kind, path):
        img = load_image_unicode(path)
        if img is None:
            messagebox.showerror("Lỗi đọc ảnh", f"Không thể mở file ảnh:\n{path}")
            return

        rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        pil_img = Image.fromarray(rgb)
        pil_img.thumbnail((34, 34))
        tk_thumb = ImageTk.PhotoImage(pil_img)

        with self.lock:
            if kind == "player":
                self.player_tpl = img
                self.player_path = path
                self.lbl_player_thumb.configure(image=tk_thumb, text="", width=36, height=36)
                self.lbl_player_thumb.image = tk_thumb
            else:
                self.bot_tpl = img
                self.bot_path = path
                self.lbl_bot_thumb.configure(image=tk_thumb, text="", width=36, height=36)
                self.lbl_bot_thumb.image = tk_thumb

    def reset_map_grid(self):
        with self.lock:
            self.map_grid = [row[:] for row in DEFAULT_MAP_GRID]
        if not self.running:
            self.preview_grid_once()
        self.lbl_footer.configure(text="Đã khôi phục ma trận vật cản ban đầu.")

    def on_canvas_click(self, event):
        margin_x, margin_y = 26, 22
        grid_w = self.canvas_w - margin_x - 10
        grid_h = self.canvas_h - margin_y - 10

        if not (margin_x <= event.x <= margin_x + grid_w and margin_y <= event.y <= margin_y + grid_h):
            return

        hang = int((event.x - margin_x) // (grid_w / SO_HANG)) + 1
        cot = int((event.y - margin_y) // (grid_h / SO_COT)) + 1
        hang = max(1, min(SO_HANG, hang))
        cot = max(1, min(SO_COT, cot))

        with self.lock:
            self.map_grid[cot - 1][hang - 1] = 0 if self.map_grid[cot - 1][hang - 1] == 1 else 1
            state = "VẬT CẢN" if self.map_grid[cot - 1][hang - 1] == 1 else "ĐƯỜNG TRỐNG"

        if not self.running:
            self.preview_grid_once()
        self.lbl_footer.configure(text=f"Đã đổi ô [Hàng {hang}, Cột {cot}] thành: {state}")

    def _get_board_region(self, win):
        """Tính vùng bàn cờ 15x13 dựa trên vùng Client thực + các pixel tinh chỉnh thủ công."""
        cx, cy, cw, ch = get_client_screen_rect(win)
        board_x = int(round(cx + cw * BOARD_X_RATIO)) + self.adj_left_var.get()
        board_y = int(round(cy + ch * BOARD_Y_RATIO)) + self.adj_top_var.get()
        board_w = max(150, int(round(cw * BOARD_W_RATIO)) + self.adj_width_var.get())
        board_h = max(130, int(round(ch * BOARD_H_RATIO)) + self.adj_height_var.get())
        return {"left": board_x, "top": board_y, "width": board_w, "height": board_h}

    def preview_grid_once(self):
        """Chụp nhanh 1 khung hình để kiểm tra độ khớp đường kẻ lưới ngay cả khi chưa bấm Bắt Đầu."""
        win = self._find_game_window()
        if not win or win.isMinimized:
            return
        try:
            region = self._get_board_region(win)
            with mss.mss() as sct:
                frame = np.array(sct.grab(region))[:, :, :3]
            vis, p_pos, b_pos, p_conf, b_conf, path, _ = self._analyze_frame(frame)
            rgb_vis = cv2.cvtColor(vis, cv2.COLOR_BGR2RGB)
            self._draw_canvas_with_rulers(rgb_vis)
            if p_pos:
                self.lbl_player_pos.configure(text=f"NV: Hàng {p_pos[0]} | Cột {p_pos[1]} ({int(p_conf*100)}%)")
            if b_pos:
                self.lbl_bot_pos.configure(text=f"Bot: Hàng {b_pos[0]} | Cột {b_pos[1]} ({int(b_conf*100)}%)")
        except Exception:
            pass

    def capture_board_sample(self):
        win = self._find_game_window()
        if not win:
            messagebox.showwarning("Chưa chọn cửa sổ", "Hãy chọn cửa sổ game ở mục 1 trước khi chụp bàn cờ!")
            return
        safe_activate_window(win)
        time.sleep(0.15)
        region = self._get_board_region(win)
        with mss.mss() as sct:
            frame = np.array(sct.grab(region))[:, :, :3]
        save_path = os.path.join(get_app_dir(), "ban_co_mau.png")
        cv2.imencode(".png", frame)[1].tofile(save_path)
        messagebox.showinfo(
            "Đã chụp bàn cờ",
            f"Đã chụp cửa sổ '{win.title}' và lưu tại:\n{save_path}\n\nBạn có thể mở file này để cắt nhân vật thành player.png và bot thành bot.png.",
        )

    # ================= PHÂN TÍCH KHUNG HÌNH & LỘ TRÌNH =================
    def _analyze_frame(self, frame):
        bh, bw = frame.shape[:2]
        tile_w = bw / SO_HANG
        tile_h = bh / SO_COT

        thresh = self.threshold_var.get()
        p_off = self.player_offset_var.get()
        b_off = self.bot_offset_var.get()

        p_pos, p_px, p_conf = self._find_entity(frame, self.player_tpl, p_off, tile_w, tile_h, thresh)
        b_pos, b_px, b_conf = self._find_entity(frame, self.bot_tpl, b_off, tile_w, tile_h, thresh)

        with self.lock:
            grid_copy = [r[:] for r in self.map_grid]

        path = self._bfs_path(grid_copy, p_pos, b_pos) if (p_pos and b_pos) else []
        next_key = self._get_dir_key(path[0], path[1]) if len(path) > 1 else None

        vis = frame.copy()
        if self.show_obstacles_var.get():
            for c in range(1, SO_COT + 1):
                for h in range(1, SO_HANG + 1):
                    if grid_copy[c - 1][h - 1] == 1:
                        cx = int((h - 0.5) * tile_w)
                        cy = int((c - 0.5) * tile_h)
                        cv2.drawMarker(vis, (cx, cy), (0, 140, 255), cv2.MARKER_TILTED_CROSS, 10, 1)

        if len(path) > 1:
            pts = [(int((h - 0.5) * tile_w), int((c - 0.5) * tile_h)) for h, c in path]
            for i in range(len(pts) - 1):
                cv2.line(vis, pts[i], pts[i + 1], (255, 0, 255), 3)

        if p_pos and p_px:
            cv2.circle(vis, p_px, 6, (0, 255, 0), -1)
            cv2.putText(
                vis, f"ME H{p_pos[0]},C{p_pos[1]}",
                (max(4, p_px[0] - 35), max(16, p_px[1] - 10)),
                cv2.FONT_HERSHEY_SIMPLEX, 0.52, (0, 255, 0), 2,
            )

        if b_pos and b_px:
            cv2.circle(vis, b_px, 6, (0, 0, 255), -1)
            cv2.putText(
                vis, f"BOT H{b_pos[0]},C{b_pos[1]}",
                (max(4, b_px[0] - 35), max(16, b_px[1] - 10)),
                cv2.FONT_HERSHEY_SIMPLEX, 0.52, (0, 0, 255), 2,
            )

        return vis, p_pos, b_pos, p_conf, b_conf, path, next_key

    # ================= ĐIỀU KHIỂN LUỒNG CHẠY & DI CHUYỂN =================
    def start_bot(self):
        if self.running:
            return
        win = self._find_game_window()
        if not win:
            messagebox.showwarning("Chưa chọn cửa sổ game", "Vui lòng chọn cửa sổ game ở mục 1 trước khi bắt đầu!")
            return
        if self.player_tpl is None or self.bot_tpl is None:
            messagebox.showwarning(
                "Thiếu ảnh mẫu",
                "Vui lòng chọn đủ 2 ảnh mẫu Nhân vật (player.png) và Bot (bot.png) trước khi chạy!",
            )
            return

        if self.mode_var.get() == "auto_move":
            safe_activate_window(win)

        self.running = True
        self.last_action_time = 0.0
        self.btn_start.configure(state=tk.DISABLED)
        self.btn_stop.configure(state=tk.NORMAL)
        self.cbo_windows.configure(state=tk.DISABLED)

        self.worker_thread = threading.Thread(target=self._bot_loop, daemon=True)
        self.worker_thread.start()

    def stop_bot(self):
        self.running = False
        self.release_all_held_keys()
        self.btn_start.configure(state=tk.NORMAL)
        self.btn_stop.configure(state=tk.DISABLED)
        self.cbo_windows.configure(state="readonly")
        self.lbl_footer.configure(text="Đã dừng hoạt động và nhả toàn bộ phím điều khiển.")

    def _find_entity(self, board_img, template, foot_offset_y, tile_w, tile_h, threshold):
        if template is None:
            return None, None, 0.0
        th, tw = template.shape[:2]
        bh, bw = board_img.shape[:2]
        if th >= bh or tw >= bw:
            return None, None, 0.0

        res = cv2.matchTemplate(board_img, template, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        if max_val < threshold:
            return None, None, float(max_val)

        foot_x = max_loc[0] + tw // 2
        foot_y = max_loc[1] + th // 2 + foot_offset_y
        hang = max(1, min(SO_HANG, int(foot_x // tile_w) + 1))
        cot = max(1, min(SO_COT, int(foot_y // tile_h) + 1))
        return (hang, cot), (foot_x, foot_y), float(max_val)

    def _bfs_path(self, grid, start, goal):
        if start == goal:
            return [start]
        queue = deque([[start]])
        visited = {start}
        directions = [(-1, 0), (1, 0), (0, -1), (0, 1)]
        while queue:
            path = queue.popleft()
            h, c = path[-1]
            for dh, dc in directions:
                nh, nc = h + dh, c + dc
                if 1 <= nh <= SO_HANG and 1 <= nc <= SO_COT:
                    if (nh, nc) not in visited and (grid[nc - 1][nh - 1] == 0 or (nh, nc) == goal):
                        new_path = path + [(nh, nc)]
                        if (nh, nc) == goal:
                            return new_path
                        visited.add((nh, nc))
                        queue.append(new_path)
        return []

    def _get_dir_key(self, curr, nxt):
        dh = nxt[0] - curr[0]
        dc = nxt[1] - curr[1]
        if dh == -1:
            return "left"
        if dh == 1:
            return "right"
        if dc == -1:
            return "up"
        if dc == 1:
            return "down"
        return None

    def _is_reached_bot(self, p_pos, b_pos):
        if not p_pos or not b_pos:
            return False
        dist = abs(p_pos[0] - b_pos[0]) + abs(p_pos[1] - b_pos[1])
        if self.trigger_dist_var.get() == "adjacent":
            return dist <= 1
        return dist == 0

    def _move_one_cell(self, sct, target_cell, timeout=1.4):
        win = self._find_game_window()
        if not win:
            return
        safe_activate_window(win)

        region = self._get_board_region(win)
        tile_w = region["width"] / SO_HANG
        tile_h = region["height"] / SO_COT

        frame = np.array(sct.grab(region))[:, :, :3]
        curr_pos, _, _ = self._find_entity(
            frame, self.player_tpl, self.player_offset_var.get(), tile_w, tile_h, self.threshold_var.get()
        )
        if curr_pos is None or curr_pos == target_cell:
            return

        key = self._get_dir_key(curr_pos, target_cell)
        if not key:
            return

        self._press_key_safely(key)
        start_t = time.time()
        try:
            while self.running and (time.time() - start_t < timeout):
                win = self._find_game_window()
                if not win:
                    break
                region = self._get_board_region(win)
                tile_w = region["width"] / SO_HANG
                tile_h = region["height"] / SO_COT
                frame = np.array(sct.grab(region))[:, :, :3]
                pos, foot_px, _ = self._find_entity(
                    frame, self.player_tpl, self.player_offset_var.get(), tile_w, tile_h, self.threshold_var.get()
                )
                if pos == target_cell and foot_px is not None:
                    tx = (target_cell[0] - 0.5) * tile_w
                    ty = (target_cell[1] - 0.5) * tile_h
                    if abs(foot_px[0] - tx) <= tile_w * 0.25 and abs(foot_px[1] - ty) <= tile_h * 0.25:
                        break
                time.sleep(0.015)
        finally:
            self._release_key_safely(key)

    def _bot_loop(self):
        with mss.mss() as sct:
            while self.running:
                win = self._find_game_window()
                if not win or win.isMinimized or win.width < 100 or win.height < 100:
                    with self.lock:
                        self.shared_state["game_found"] = False
                    time.sleep(0.2)
                    continue

                rect = get_client_screen_rect(win)
                cw, ch = (rect[2], rect[3]) if rect else (win.width, win.height)

                region = self._get_board_region(win)
                frame = np.array(sct.grab(region))[:, :, :3]
                vis, p_pos, b_pos, p_conf, b_conf, path, next_key = self._analyze_frame(frame)
                rgb_vis = cv2.cvtColor(vis, cv2.COLOR_BGR2RGB)

                with self.lock:
                    self.shared_state["game_found"] = True
                    self.shared_state["win_title"] = win.title
                    self.shared_state["client_size"] = (cw, ch)
                    self.shared_state["player_pos"] = p_pos
                    self.shared_state["player_conf"] = p_conf
                    self.shared_state["bot_pos"] = b_pos
                    self.shared_state["bot_conf"] = b_conf
                    self.shared_state["path"] = path
                    self.shared_state["next_dir"] = next_key
                    self.shared_state["preview_rgb"] = rgb_vis

                if self.mode_var.get() == "auto_move" and p_pos and b_pos and self.running:
                    if self._is_reached_bot(p_pos, b_pos):
                        if self.action_enabled_var.get():
                            now = time.time()
                            cooldown = max(0.1, float(self.action_cooldown_var.get()))
                            if now - self.last_action_time >= cooldown:
                                executed = self._execute_key_sequence(win, is_test=False)
                                self.last_action_time = time.time()
                                if executed and self.action_once_var.get():
                                    self.root.after(0, self.stop_bot)
                                    break
                        time.sleep(0.05)
                    elif len(path) > 1:
                        self._move_one_cell(sct, path[1])
                    else:
                        time.sleep(0.05)
                else:
                    time.sleep(0.05)

        self.release_all_held_keys()

    def _refresh_ui(self):
        with self.lock:
            act_txt = self.shared_state["action_status"]
        self.lbl_action_status.configure(text=f"Trạng thái phím: {act_txt}")

        if not self.running:
            self._update_selected_window_status()
        else:
            with self.lock:
                st = dict(self.shared_state)

            if st["game_found"]:
                w, h = st["client_size"]
                self.lbl_game_status.configure(
                    text=f"● Đang chạy: {st['win_title']} [Client: {w}×{h}]", fg="#61afef"
                )
            else:
                self.lbl_game_status.configure(
                    text="● Cửa sổ game đang bị thu nhỏ hoặc đã đóng!", fg="#e06c75"
                )

            p_pos = st["player_pos"]
            b_pos = st["bot_pos"]
            if p_pos:
                self.lbl_player_pos.configure(
                    text=f"NV: Hàng {p_pos[0]} | Cột {p_pos[1]} ({int(st['player_conf']*100)}%)"
                )
            else:
                self.lbl_player_pos.configure(text="NV: Không tìm thấy mẫu")

            if b_pos:
                self.lbl_bot_pos.configure(
                    text=f"Bot: Hàng {b_pos[0]} | Cột {b_pos[1]} ({int(st['bot_conf']*100)}%)"
                )
            else:
                self.lbl_bot_pos.configure(text="Bot: Không tìm thấy mẫu")

            path = st["path"]
            if p_pos and b_pos:
                if self._is_reached_bot(p_pos, b_pos):
                    keys_str = " → ".join(k.upper() for k in parse_key_sequence(self.action_keys_var.get()))
                    self.lbl_path_info.configure(text=f"Lộ trình: Đã tới Bot! Kích hoạt [{keys_str}]")
                else:
                    steps = max(0, len(path) - 1)
                    dir_txt = DIRECTION_LABELS.get(st["next_dir"], "")
                    self.lbl_path_info.configure(text=f"Lộ trình: Còn {steps} bước → {dir_txt}")
            else:
                self.lbl_path_info.configure(text="Lộ trình: Đang chờ nhận diện đủ cả 2...")

            if st["preview_rgb"] is not None:
                self._draw_canvas_with_rulers(st["preview_rgb"])

        self.root.after(50, self._refresh_ui)

    def _draw_canvas_with_rulers(self, rgb_img):
        margin_x, margin_y = 26, 22
        grid_w = self.canvas_w - margin_x - 10
        grid_h = self.canvas_h - margin_y - 10

        pil_img = Image.fromarray(rgb_img).resize((grid_w, grid_h), Image.Resampling.BILINEAR)
        tk_img = ImageTk.PhotoImage(pil_img)

        self.canvas.delete("all")
        self.canvas.create_image(margin_x, margin_y, anchor="nw", image=tk_img)
        self.canvas.image = tk_img

        tile_w = grid_w / SO_HANG
        tile_h = grid_h / SO_COT

        for h in range(SO_HANG + 1):
            x = margin_x + h * tile_w
            self.canvas.create_line(x, margin_y, x, margin_y + grid_h, fill="#00ffff", width=1)
            if h < SO_HANG:
                self.canvas.create_text(
                    x + tile_w / 2, margin_y / 2, text=str(h + 1), fill="#61afef", font=("Segoe UI", 8, "bold")
                )

        for c in range(SO_COT + 1):
            y = margin_y + c * tile_h
            self.canvas.create_line(margin_x, y, margin_x + grid_w, y, fill="#00ffff", width=1)
            if c < SO_COT:
                self.canvas.create_text(
                    margin_x / 2, y + tile_h / 2, text=str(c + 1), fill="#e5c07b", font=("Segoe UI", 8, "bold")
                )

    def on_close(self):
        self.running = False
        self.release_all_held_keys()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = SacNuocBotApp(root)
    root.mainloop()