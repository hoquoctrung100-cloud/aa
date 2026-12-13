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

# Thông số chuẩn trên vùng Client 1024x768 (15 ô * 51.0px = 765px, 13 ô * 48.0px = 624px)
BASE_CLIENT_W = 1024.0
BASE_CLIENT_H = 768.0
DEFAULT_ORIGIN_X = 26.0
DEFAULT_ORIGIN_Y = 89.0
DEFAULT_CELL_W = 51.0
DEFAULT_CELL_H = 48.0

# Lề hiển thị thêm xung quanh bàn cờ trên khung xem trước để dễ căn chỉnh 4 cạnh
PREVIEW_PAD_PX = 36

PW_RENDERFULLCONTENT = 0x00000002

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


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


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


def get_client_screen_rect(hwnd):
    if not hwnd or not ctypes.windll.user32.IsWindow(hwnd):
        return None
    rect = wintypes.RECT()
    pt = wintypes.POINT(0, 0)
    if ctypes.windll.user32.GetClientRect(hwnd, ctypes.byref(rect)):
        if ctypes.windll.user32.ClientToScreen(hwnd, ctypes.byref(pt)):
            cw = rect.right - rect.left
            ch = rect.bottom - rect.top
            if cw > 100 and ch > 100:
                return (pt.x, pt.y, cw, ch)
    return None


def capture_window_client_printwindow(hwnd):
    if not hwnd or not ctypes.windll.user32.IsWindow(hwnd):
        return None
    if ctypes.windll.user32.IsIconic(hwnd):
        return None

    win_rect = wintypes.RECT()
    client_rect = wintypes.RECT()
    pt_client = wintypes.POINT(0, 0)

    if not ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(win_rect)):
        return None
    if not ctypes.windll.user32.GetClientRect(hwnd, ctypes.byref(client_rect)):
        return None
    if not ctypes.windll.user32.ClientToScreen(hwnd, ctypes.byref(pt_client)):
        return None

    win_w = win_rect.right - win_rect.left
    win_h = win_rect.bottom - win_rect.top
    cli_w = client_rect.right - client_rect.left
    cli_h = client_rect.bottom - client_rect.top

    if win_w <= 0 or win_h <= 0 or cli_w <= 100 or cli_h <= 100:
        return None

    hwnd_dc = ctypes.windll.user32.GetWindowDC(hwnd)
    if not hwnd_dc:
        return None

    mem_dc = ctypes.windll.gdi32.CreateCompatibleDC(hwnd_dc)
    bmp = ctypes.windll.gdi32.CreateCompatibleBitmap(hwnd_dc, win_w, win_h)
    old_obj = ctypes.windll.gdi32.SelectObject(mem_dc, bmp)

    try:
        ok = ctypes.windll.user32.PrintWindow(hwnd, mem_dc, PW_RENDERFULLCONTENT)
        if not ok:
            ok = ctypes.windll.user32.PrintWindow(hwnd, mem_dc, 0)
        if not ok:
            return None

        bmi = BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.biWidth = win_w
        bmi.biHeight = -win_h
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bmi.biCompression = 0

        buf = ctypes.create_string_buffer(win_w * win_h * 4)
        bits = ctypes.windll.gdi32.GetDIBits(mem_dc, bmp, 0, win_h, buf, ctypes.byref(bmi), 0)
        if not bits:
            return None

        img = np.frombuffer(buf, dtype=np.uint8).reshape((win_h, win_w, 4))[:, :, :3].copy()

        off_x = max(0, pt_client.x - win_rect.left)
        off_y = max(0, pt_client.y - win_rect.top)
        end_x = min(win_w, off_x + cli_w)
        end_y = min(win_h, off_y + cli_h)
        if end_x <= off_x or end_y <= off_y:
            return None

        client_bgr = img[off_y:end_y, off_x:end_x]
        if client_bgr.size == 0 or client_bgr.max() == 0:
            return None
        return client_bgr
    finally:
        ctypes.windll.gdi32.SelectObject(mem_dc, old_obj)
        ctypes.windll.gdi32.DeleteObject(bmp)
        ctypes.windll.gdi32.DeleteDC(mem_dc)
        ctypes.windll.user32.ReleaseDC(hwnd, hwnd_dc)


def safe_crop_with_pad(img, x, y, w, h):
    ih, iw = img.shape[:2]
    x1, y1 = int(round(x)), int(round(y))
    w_i, h_i = max(20, int(round(w))), max(20, int(round(h)))
    x2, y2 = x1 + w_i, y1 + h_i

    canvas = np.zeros((h_i, w_i, 3), dtype=np.uint8)
    sx1 = max(0, x1)
    sy1 = max(0, y1)
    sx2 = min(iw, x2)
    sy2 = min(ih, y2)

    if sx2 > sx1 and sy2 > sy1:
        dx1 = sx1 - x1
        dy1 = sy1 - y1
        canvas[dy1 : dy1 + (sy2 - sy1), dx1 : dx1 + (sx2 - sx1)] = img[sy1:sy2, sx1:sx2]
    return canvas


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
        self.root.geometry("1250x820")
        self.root.minsize(1140, 760)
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

        # Bộ nhớ ảnh nền gần nhất & ảnh chụp sạch để căn chỉnh mượt 0ms
        self.last_client_bgr = None
        self.frozen_client_bgr = None
        self.last_view_transform = None

        # Trạng thái tương tác chuột trên Canvas
        self.drag_mode = None  # "move" | "left" | "right" | "top" | "bottom" | "br"
        self.drag_start_px = (0, 0)
        self.drag_init_vals = (0.0, 0.0, 0.0, 0.0)
        self.two_click_step = 0  # 0: tắt, 1: chờ click góc trên-trái, 2: chờ click góc dưới-phải
        self.two_click_pt1_client = None
        self.hover_cursor_xy = None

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

        self.selected_win_var = tk.StringVar()
        self.mode_var = tk.StringVar(value="auto_move")
        self.canvas_tool_var = tk.StringVar(value="calibrate")  # "calibrate" | "two_click" | "obstacle"
        self.pierce_window_var = tk.BooleanVar(value=True)
        self.freeze_bg_var = tk.BooleanVar(value=False)
        self.threshold_var = tk.DoubleVar(value=0.62)
        self.player_offset_var = tk.IntVar(value=20)
        self.bot_offset_var = tk.IntVar(value=18)
        self.show_obstacles_var = tk.BooleanVar(value=True)

        self.origin_x_var = tk.DoubleVar(value=DEFAULT_ORIGIN_X)
        self.origin_y_var = tk.DoubleVar(value=DEFAULT_ORIGIN_Y)
        self.cell_w_var = tk.DoubleVar(value=DEFAULT_CELL_W)
        self.cell_h_var = tk.DoubleVar(value=DEFAULT_CELL_H)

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

        # Vẽ khung lưới mặc định ngay từ đầu để luôn tương tác được dù chưa chụp game
        self._render_from_current_frame()

        self.root.bind("<KeyPress>", self._on_global_key_press)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        self.root.after(120, self._idle_preview_loop)
        self.root.after(50, self._refresh_ui)

    # ================= LƯU & TẢI CẤU HÌNH KÍCH THƯỚC Ô =================
    def _config_file_path(self):
        return os.path.join(get_app_dir(), "grid_config.json")

    def _load_grid_config(self):
        cfg_path = self._config_file_path()
        if not os.path.exists(cfg_path):
            return
        try:
            with open(cfg_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if "origin_x" in data:
                self.origin_x_var.set(round(float(data["origin_x"]), 1))
            if "origin_y" in data:
                self.origin_y_var.set(round(float(data["origin_y"]), 1))
            if "cell_w" in data:
                self.cell_w_var.set(round(float(data["cell_w"]), 2))
            if "cell_h" in data:
                self.cell_h_var.set(round(float(data["cell_h"]), 2))
            self.player_offset_var.set(int(data.get("player_offset", 20)))
            self.bot_offset_var.set(int(data.get("bot_offset", 18)))
            self.threshold_var.set(float(data.get("threshold", 0.62)))
        except Exception:
            pass

    def save_grid_config(self):
        data = {
            "origin_x": round(float(self.origin_x_var.get()), 1),
            "origin_y": round(float(self.origin_y_var.get()), 1),
            "cell_w": round(float(self.cell_w_var.get()), 2),
            "cell_h": round(float(self.cell_h_var.get()), 2),
            "player_offset": int(self.player_offset_var.get()),
            "bot_offset": int(self.bot_offset_var.get()),
            "threshold": round(float(self.threshold_var.get()), 2),
        }
        try:
            with open(self._config_file_path(), "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            self.lbl_footer.configure(
                text=f"✔ Đã lưu cấu hình lưới: Gốc ({data['origin_x']}, {data['origin_y']}) | Ô ({data['cell_w']} × {data['cell_h']} px)",
                fg="#98c379",
            )
        except Exception as e:
            messagebox.showerror("Lỗi lưu cấu hình", str(e))

    def nudge_grid(self, dx=0.0, dy=0.0, dw=0.0, dh=0.0):
        if dx != 0.0:
            self.origin_x_var.set(round(float(self.origin_x_var.get()) + dx, 1))
        if dy != 0.0:
            self.origin_y_var.set(round(float(self.origin_y_var.get()) + dy, 1))
        if dw != 0.0:
            self.cell_w_var.set(round(max(15.0, min(150.0, float(self.cell_w_var.get()) + dw)), 2))
        if dh != 0.0:
            self.cell_h_var.set(round(max(15.0, min(150.0, float(self.cell_h_var.get()) + dh)), 2))
        self._render_from_current_frame()

    def auto_fit_grid_to_window(self):
        win = self._find_game_window()
        if not win:
            messagebox.showwarning("Chưa chọn cửa sổ", "Hãy chọn cửa sổ game ở mục 1 trước!")
            return
        rect = get_client_screen_rect(self.selected_hwnd)
        if not rect:
            return
        _, _, cw, ch = rect
        scale_x = cw / BASE_CLIENT_W
        scale_y = ch / BASE_CLIENT_H
        self.origin_x_var.set(round(DEFAULT_ORIGIN_X * scale_x, 1))
        self.origin_y_var.set(round(DEFAULT_ORIGIN_Y * scale_y, 1))
        self.cell_w_var.set(round(DEFAULT_CELL_W * scale_x, 2))
        self.cell_h_var.set(round(DEFAULT_CELL_H * scale_y, 2))
        self._render_from_current_frame()
        self.lbl_footer.configure(
            text=f"Đã tự chia tỉ lệ theo cửa sổ ({cw}×{ch}): Ô {self.cell_w_var.get()} × {self.cell_h_var.get()} px",
            fg="#61afef",
        )

    def start_two_click_calibration(self):
        self.canvas_tool_var.set("two_click")
        self.two_click_step = 1
        self.two_click_pt1_client = None
        self._render_from_current_frame()
        self.lbl_footer.configure(
            text="BƯỚC 1/2: Bấm chuột trái vào GÓC TRÊN-TRÁI của ô đầu tiên (Hàng 1, Cột 1) trên khung hình!",
            fg="#e5c07b",
        )

    def capture_clean_snapshot_for_calibration(self):
        """Ẩn tool 0.25s để chụp ảnh sạch 100% của cửa sổ game, sau đó khóa nền để căn chỉnh."""
        win = self._find_game_window()
        if not win:
            messagebox.showwarning("Chưa chọn cửa sổ", "Hãy chọn cửa sổ game ở mục 1 trước!")
            return
        if win.isMinimized:
            messagebox.showwarning("Cửa sổ đang thu nhỏ", "Hãy mở cửa sổ game lên màn hình trước khi chụp!")
            return

        rect = get_client_screen_rect(self.selected_hwnd)
        if not rect:
            return

        self.root.withdraw()
        self.root.update()
        time.sleep(0.25)
        try:
            with mss.mss() as local_sct:
                region = {"left": rect[0], "top": rect[1], "width": rect[2], "height": rect[3]}
                bgr = np.array(local_sct.grab(region))[:, :, :3].copy()
        finally:
            self.root.deiconify()
            self.root.lift()

        self.frozen_client_bgr = bgr
        self.last_client_bgr = bgr
        self.freeze_bg_var.set(True)
        self._render_from_current_frame()
        self.lbl_footer.configure(
            text="✔ Đã chụp ảnh sạch và KHÓA NỀN! Giờ bạn có thể bấm '📍 Chấm 2 góc' hoặc kéo 4 cạnh lưới thoải mái.",
            fg="#98c379",
        )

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
        left_panel = ttk.Frame(main_container, width=465)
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
        self.lbl_game_status.pack(anchor="w", pady=(1, 2))

        chk_pierce_row = ttk.Frame(card_game, style="Card.TFrame")
        chk_pierce_row.pack(fill=tk.X, pady=(0, 3))
        ttk.Checkbutton(
            chk_pierce_row,
            text="Chụp xuyên cửa sổ (PrintWindow)",
            variable=self.pierce_window_var,
        ).pack(side=tk.LEFT)

        ttk.Checkbutton(
            chk_pierce_row,
            text="Khóa ảnh nền",
            variable=self.freeze_bg_var,
        ).pack(side=tk.RIGHT)

        win_btn_row = ttk.Frame(card_game, style="Card.TFrame")
        win_btn_row.pack(fill=tk.X)

        tk.Button(
            win_btn_row,
            text="📸 Chụp ảnh sạch để căn lưới",
            command=self.capture_clean_snapshot_for_calibration,
            bg="#3a3f4b",
            fg="#98c379",
            relief="flat",
            font=("Segoe UI", 8, "bold"),
            pady=3,
            cursor="hand2",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))

        tk.Button(
            win_btn_row,
            text="📷 Lưu ban_co_mau.png",
            command=self.capture_board_sample,
            bg="#3a3f4b",
            fg="#ffffff",
            relief="flat",
            font=("Segoe UI", 8),
            pady=3,
            cursor="hand2",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 0))

        # 2. Card Tự Điều Chỉnh Kích Thước Ô & Vị Trí Lưới
        card_grid = ttk.Frame(left_panel, style="Card.TFrame", padding=8)
        card_grid.pack(fill=tk.X, pady=(0, 5))

        grid_head = ttk.Frame(card_grid, style="Card.TFrame")
        grid_head.pack(fill=tk.X, pady=(0, 3))
        ttk.Label(grid_head, text="2. CĂN CHỈNH KÍCH THƯỚC Ô (15×13)", style="Header.TLabel").pack(side=tk.LEFT)

        tk.Button(
            grid_head,
            text="💾 Lưu",
            command=self.save_grid_config,
            bg="#2ea043",
            fg="#ffffff",
            relief="flat",
            font=("Segoe UI", 8, "bold"),
            padx=8,
            pady=1,
            cursor="hand2",
        ).pack(side=tk.RIGHT, padx=(4, 0))

        tk.Button(
            grid_head,
            text="📍 Chấm 2 góc",
            command=self.start_two_click_calibration,
            bg="#e5c07b",
            fg="#1e222a",
            relief="flat",
            font=("Segoe UI", 8, "bold"),
            padx=7,
            pady=1,
            cursor="hand2",
        ).pack(side=tk.RIGHT)

        # Hàng 1: Gốc Trái X & Gốc Trên Y kèm nút -/+
        origin_row = ttk.Frame(card_grid, style="Card.TFrame")
        origin_row.pack(fill=tk.X, pady=2)

        ttk.Label(origin_row, text="Gốc X:").pack(side=tk.LEFT)
        tk.Button(origin_row, text="-", command=lambda: self.nudge_grid(dx=-0.5), bg="#3a3f4b", fg="#fff", relief="flat", width=2).pack(side=tk.LEFT, padx=(3, 1))
        tk.Spinbox(
            origin_row, from_=-200.0, to=600.0, increment=0.5, format="%.1f",
            textvariable=self.origin_x_var, command=self._render_from_current_frame,
            width=6, bg="#1e222a", fg="#61afef", font=("Consolas", 9, "bold"),
        ).pack(side=tk.LEFT)
        tk.Button(origin_row, text="+", command=lambda: self.nudge_grid(dx=0.5), bg="#3a3f4b", fg="#fff", relief="flat", width=2).pack(side=tk.LEFT, padx=(1, 10))

        ttk.Label(origin_row, text="Gốc Y:").pack(side=tk.LEFT)
        tk.Button(origin_row, text="-", command=lambda: self.nudge_grid(dy=-0.5), bg="#3a3f4b", fg="#fff", relief="flat", width=2).pack(side=tk.LEFT, padx=(3, 1))
        tk.Spinbox(
            origin_row, from_=-200.0, to=600.0, increment=0.5, format="%.1f",
            textvariable=self.origin_y_var, command=self._render_from_current_frame,
            width=6, bg="#1e222a", fg="#61afef", font=("Consolas", 9, "bold"),
        ).pack(side=tk.LEFT)
        tk.Button(origin_row, text="+", command=lambda: self.nudge_grid(dy=0.5), bg="#3a3f4b", fg="#fff", relief="flat", width=2).pack(side=tk.LEFT, padx=(1, 0))

        # Hàng 2: Ô Rộng & Ô Cao kèm nút -/+
        cell_row = ttk.Frame(card_grid, style="Card.TFrame")
        cell_row.pack(fill=tk.X, pady=2)

        ttk.Label(cell_row, text="Rộng:").pack(side=tk.LEFT)
        tk.Button(cell_row, text="-", command=lambda: self.nudge_grid(dw=-0.1), bg="#3a3f4b", fg="#fff", relief="flat", width=2).pack(side=tk.LEFT, padx=(5, 1))
        tk.Spinbox(
            cell_row, from_=15.0, to=150.0, increment=0.1, format="%.2f",
            textvariable=self.cell_w_var, command=self._render_from_current_frame,
            width=6, bg="#1e222a", fg="#98c379", font=("Consolas", 9, "bold"),
        ).pack(side=tk.LEFT)
        tk.Button(cell_row, text="+", command=lambda: self.nudge_grid(dw=0.1), bg="#3a3f4b", fg="#fff", relief="flat", width=2).pack(side=tk.LEFT, padx=(1, 10))

        ttk.Label(cell_row, text="Cao:").pack(side=tk.LEFT)
        tk.Button(cell_row, text="-", command=lambda: self.nudge_grid(dh=-0.1), bg="#3a3f4b", fg="#fff", relief="flat", width=2).pack(side=tk.LEFT, padx=(8, 1))
        tk.Spinbox(
            cell_row, from_=15.0, to=150.0, increment=0.1, format="%.2f",
            textvariable=self.cell_h_var, command=self._render_from_current_frame,
            width=6, bg="#1e222a", fg="#98c379", font=("Consolas", 9, "bold"),
        ).pack(side=tk.LEFT)
        tk.Button(cell_row, text="+", command=lambda: self.nudge_grid(dh=0.1), bg="#3a3f4b", fg="#fff", relief="flat", width=2).pack(side=tk.LEFT, padx=(1, 4))

        self.lbl_total_board = ttk.Label(cell_row, text="765×624")
        self.lbl_total_board.pack(side=tk.RIGHT)

        # 3. Card Chọn Ảnh Mẫu & Tọa Độ
        card_tpl = ttk.Frame(left_panel, style="Card.TFrame", padding=8)
        card_tpl.pack(fill=tk.X, pady=(0, 5))

        ttk.Label(card_tpl, text="3. ẢNH MẪU & TỌA ĐỘ HIỆN TẠI", style="Header.TLabel").pack(anchor="w", pady=(0, 3))

        tpl_row = ttk.Frame(card_tpl, style="Card.TFrame")
        tpl_row.pack(fill=tk.X, pady=(0, 4))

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
            pady=4,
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
            pady=4,
            cursor="hand2",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)

        pos_row = ttk.Frame(card_tpl, style="Card.TFrame")
        pos_row.pack(fill=tk.X)

        self.lbl_player_pos = ttk.Label(pos_row, text="NV: Hàng -- | Cột --", style="BigVal.TLabel")
        self.lbl_player_pos.pack(side=tk.LEFT)

        self.lbl_bot_pos = tk.Label(
            pos_row, text="Bot: Hàng -- | Cột --", bg="#282c34", fg="#e06c75", font=("Segoe UI", 11, "bold")
        )
        self.lbl_bot_pos.pack(side=tk.RIGHT)

        self.lbl_path_info = ttk.Label(card_tpl, text="Lộ trình: Chưa xác định")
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

        # 5. Card Chế Độ & Tinh Chỉnh Nhận Diện
        card_cfg = ttk.Frame(left_panel, style="Card.TFrame", padding=8)
        card_cfg.pack(fill=tk.X, pady=(0, 5))

        mode_row = ttk.Frame(card_cfg, style="Card.TFrame")
        mode_row.pack(fill=tk.X, pady=(0, 3))
        ttk.Radiobutton(
            mode_row, text="Tự di chuyển & bấm phím", variable=self.mode_var, value="auto_move"
        ).pack(side=tk.LEFT, padx=(0, 10))
        ttk.Radiobutton(
            mode_row, text="Chỉ định vị (Xem thử)", variable=self.mode_var, value="detect_only"
        ).pack(side=tk.LEFT)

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
        top_bar.pack(fill=tk.X, pady=(0, 4))

        ttk.Label(top_bar, text="CHUỘT:", style="Header.TLabel").pack(side=tk.LEFT, padx=(0, 4))

        ttk.Radiobutton(
            top_bar,
            text="📐 Kéo 4 cạnh / dời lưới",
            variable=self.canvas_tool_var,
            value="calibrate",
            command=self._on_tool_mode_changed,
        ).pack(side=tk.LEFT, padx=(0, 6))

        ttk.Radiobutton(
            top_bar,
            text="📍 Chấm 2 góc",
            variable=self.canvas_tool_var,
            value="two_click",
            command=self.start_two_click_calibration,
        ).pack(side=tk.LEFT, padx=(0, 6))

        ttk.Radiobutton(
            top_bar,
            text="🧱 Vật cản (X)",
            variable=self.canvas_tool_var,
            value="obstacle",
            command=self._on_tool_mode_changed,
        ).pack(side=tk.LEFT, padx=(0, 6))

        ttk.Checkbutton(
            top_bar,
            text="Hiện X",
            variable=self.show_obstacles_var,
            command=self._render_from_current_frame,
        ).pack(side=tk.LEFT)

        tk.Button(
            top_bar,
            text="↺ Reset X",
            command=self.reset_map_grid,
            bg="#3a3f4b",
            fg="#e6edf3",
            relief="flat",
            font=("Segoe UI", 8),
            padx=6,
            pady=2,
            cursor="hand2",
        ).pack(side=tk.RIGHT)

        self.canvas_w = 720
        self.canvas_h = 650
        self.canvas = tk.Canvas(
            right_panel,
            width=self.canvas_w,
            height=self.canvas_h,
            bg="#14171d",
            highlightthickness=2,
            highlightbackground="#3a3f4b",
            cursor="crosshair",
            takefocus=True,
        )
        self.canvas.pack(pady=4)
        self.canvas.bind("<Motion>", self.on_canvas_mouse_move)
        self.canvas.bind("<ButtonPress-1>", self.on_canvas_mouse_down)
        self.canvas.bind("<B1-Motion>", self.on_canvas_mouse_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_canvas_mouse_up)
        self.canvas.bind("<MouseWheel>", self.on_canvas_wheel)
        self.canvas.bind("<KeyPress>", self.on_canvas_key_nudge)

        self.lbl_footer = tk.Label(
            right_panel,
            text="Cách dễ nhất: Bấm '📸 Chụp ảnh sạch để căn lưới' → bấm '📍 Chấm 2 góc' rồi click góc trên-trái và góc dưới-phải bàn cờ!",
            bg="#282c34",
            fg="#e5c07b",
            font=("Segoe UI", 9, "bold"),
            anchor="w",
        )
        self.lbl_footer.pack(fill=tk.X, pady=(6, 0))

    def _on_tool_mode_changed(self):
        self.two_click_step = 0
        self.two_click_pt1_client = None
        self._render_from_current_frame()

    # ================= TƯƠNG TÁC CHUỘT & PHÍM TRỰC TIẾP TRÊN LƯỚI =================
    def _canvas_to_client_xy(self, cx, cy, tf):
        ox, oy, _, _ = self._get_grid_params()
        pad = PREVIEW_PAD_PX
        img_x = (cx - tf["margin_x"]) / tf["scale_x"]
        img_y = (cy - tf["margin_y"]) / tf["scale_y"]
        client_x = (ox - pad) + img_x
        client_y = (oy - pad) + img_y
        return client_x, client_y

    def _detect_drag_zone(self, x, y, tf):
        gx0, gy0 = tf["grid_origin_canvas"]
        gw_c, gh_c = tf["grid_size_canvas"]
        gx1, gy1 = gx0 + gw_c, gy0 + gh_c
        tol = 18

        near_left = abs(x - gx0) <= tol and (gy0 - tol <= y <= gy1 + tol)
        near_right = abs(x - gx1) <= tol and (gy0 - tol <= y <= gy1 + tol)
        near_top = abs(y - gy0) <= tol and (gx0 - tol <= x <= gx1 + tol)
        near_bottom = abs(y - gy1) <= tol and (gx0 - tol <= x <= gx1 + tol)

        if near_right and near_bottom:
            return "br", "sizing"
        if near_left:
            return "left", "sb_h_double_arrow"
        if near_right:
            return "right", "sb_h_double_arrow"
        if near_top:
            return "top", "sb_v_double_arrow"
        if near_bottom:
            return "bottom", "sb_v_double_arrow"
        if gx0 <= x <= gx1 and gy0 <= y <= gy1:
            return "move", "fleur"
        return "move", "crosshair"

    def on_canvas_mouse_move(self, event):
        self.hover_cursor_xy = (event.x, event.y)
        tf = self.last_view_transform
        if not tf:
            return

        mode = self.canvas_tool_var.get()
        if mode == "two_click" and self.two_click_step in (1, 2):
            self.canvas.configure(cursor="tcross")
            self._render_from_current_frame()
        elif mode == "calibrate" and not self.drag_mode:
            _, cur = self._detect_drag_zone(event.x, event.y, tf)
            self.canvas.configure(cursor=cur)
        elif mode == "obstacle":
            self.canvas.configure(cursor="hand2")

    def on_canvas_mouse_down(self, event):
        self.canvas.focus_set()
        tf = self.last_view_transform
        if not tf:
            return

        mode = self.canvas_tool_var.get()

        # 1. Chế độ chấm 2 góc bản đồ
        if mode == "two_click":
            client_pt = self._canvas_to_client_xy(event.x, event.y, tf)
            if self.two_click_step == 1:
                self.two_click_pt1_client = client_pt
                self.two_click_step = 2
                self._render_from_current_frame()
                self.lbl_footer.configure(
                    text=f"BƯỚC 2/2: Đã ghi góc trên-trái ({client_pt[0]:.1f}, {client_pt[1]:.1f}). Hãy click vào GÓC DƯỚI-PHẢI ô (Hàng 15, Cột 13)!",
                    fg="#61afef",
                )
            elif self.two_click_step == 2 and self.two_click_pt1_client is not None:
                x1, y1 = self.two_click_pt1_client
                x2, y2 = client_pt
                left_x, right_x = min(x1, x2), max(x1, x2)
                top_y, bottom_y = min(y1, y2), max(y1, y2)

                new_cw = max(15.0, min(150.0, (right_x - left_x) / SO_HANG))
                new_ch = max(15.0, min(150.0, (bottom_y - top_y) / SO_COT))

                self.origin_x_var.set(round(left_x, 1))
                self.origin_y_var.set(round(top_y, 1))
                self.cell_w_var.set(round(new_cw, 2))
                self.cell_h_var.set(round(new_ch, 2))

                self.two_click_step = 0
                self.two_click_pt1_client = None
                self.canvas_tool_var.set("calibrate")
                self._render_from_current_frame()
                self.lbl_footer.configure(
                    text=f"✔ Đã tự tính xong: Gốc ({left_x:.1f}, {top_y:.1f}) | Ô ({new_cw:.2f} × {new_ch:.2f} px). Bấm '💾 Lưu' để lưu lại!",
                    fg="#98c379",
                )
            return

        # 2. Chế độ đặt/xóa vật cản X
        if mode == "obstacle":
            self._toggle_obstacle_at_canvas(event.x, event.y, tf)
            self._render_from_current_frame()
            return

        # 3. Chế độ kéo 4 cạnh hoặc dời toàn bộ lưới
        zone, _ = self._detect_drag_zone(event.x, event.y, tf)
        self.drag_mode = zone
        self.drag_start_px = (event.x, event.y)
        self.drag_init_vals = (
            float(self.origin_x_var.get()),
            float(self.origin_y_var.get()),
            float(self.cell_w_var.get()),
            float(self.cell_h_var.get()),
        )

    def on_canvas_mouse_drag(self, event):
        if not self.drag_mode or not self.last_view_transform:
            return
        tf = self.last_view_transform
        dx_client = (event.x - self.drag_start_px[0]) / tf["scale_x"]
        dy_client = (event.y - self.drag_start_px[1]) / tf["scale_y"]

        ox0, oy0, cw0, ch0 = self.drag_init_vals
        board_w0 = cw0 * SO_HANG
        board_h0 = ch0 * SO_COT

        if self.drag_mode == "move":
            self.origin_x_var.set(round(ox0 + dx_client, 1))
            self.origin_y_var.set(round(oy0 + dy_client, 1))
        elif self.drag_mode == "right":
            new_cw = max(15.0, min(150.0, (board_w0 + dx_client) / SO_HANG))
            self.cell_w_var.set(round(new_cw, 2))
        elif self.drag_mode == "bottom":
            new_ch = max(15.0, min(150.0, (board_h0 + dy_client) / SO_COT))
            self.cell_h_var.set(round(new_ch, 2))
        elif self.drag_mode == "br":
            new_cw = max(15.0, min(150.0, (board_w0 + dx_client) / SO_HANG))
            new_ch = max(15.0, min(150.0, (board_h0 + dy_client) / SO_COT))
            self.cell_w_var.set(round(new_cw, 2))
            self.cell_h_var.set(round(new_ch, 2))
        elif self.drag_mode == "left":
            new_w = max(15.0 * SO_HANG, board_w0 - dx_client)
            actual_dx = board_w0 - new_w
            self.origin_x_var.set(round(ox0 + actual_dx, 1))
            self.cell_w_var.set(round(new_w / SO_HANG, 2))
        elif self.drag_mode == "top":
            new_h = max(15.0 * SO_COT, board_h0 - dy_client)
            actual_dy = board_h0 - new_h
            self.origin_y_var.set(round(oy0 + actual_dy, 1))
            self.cell_h_var.set(round(new_h / SO_COT, 2))

        # Vẽ lại ngay lập tức (0ms) để kéo mượt như thật
        self._render_from_current_frame()

    def on_canvas_mouse_up(self, event):
        if self.drag_mode:
            self.drag_mode = None
            self._render_from_current_frame()
            self.lbl_footer.configure(
                text=f"Gốc: ({self.origin_x_var.get()}, {self.origin_y_var.get()}) | Ô: {self.cell_w_var.get()} × {self.cell_h_var.get()} px (Bấm 💾 Lưu để giữ lại)",
                fg="#abb2bf",
            )

    def on_canvas_wheel(self, event):
        if self.canvas_tool_var.get() != "calibrate":
            return
        step = 0.2 if event.delta > 0 else -0.2
        if event.state & 0x0001:  # Giữ Shift: chỉnh chiều cao ô
            self.nudge_grid(dh=step)
        else:  # Mặc định: chỉnh chiều rộng ô
            self.nudge_grid(dw=step)

    def on_canvas_key_nudge(self, event):
        if self.recording_key:
            return
        ctrl = bool(event.state & 0x0004)
        shift = bool(event.state & 0x0001)
        step_move = 2.0 if shift else 0.5
        step_size = 0.5 if shift else 0.1

        if event.keysym == "Left":
            self.nudge_grid(dw=-step_size) if ctrl else self.nudge_grid(dx=-step_move)
            return "break"
        if event.keysym == "Right":
            self.nudge_grid(dw=step_size) if ctrl else self.nudge_grid(dx=step_move)
            return "break"
        if event.keysym == "Up":
            self.nudge_grid(dh=-step_size) if ctrl else self.nudge_grid(dy=-step_move)
            return "break"
        if event.keysym == "Down":
            self.nudge_grid(dh=step_size) if ctrl else self.nudge_grid(dy=step_move)
            return "break"

    def _toggle_obstacle_at_canvas(self, cx, cy, tf):
        gx0, gy0 = tf["grid_origin_canvas"]
        gw_c, gh_c = tf["grid_size_canvas"]
        if not (gx0 <= cx <= gx0 + gw_c and gy0 <= cy <= gy0 + gh_c):
            return
        hang = int((cx - gx0) // (gw_c / SO_HANG)) + 1
        cot = int((cy - gy0) // (gh_c / SO_COT)) + 1
        hang = max(1, min(SO_HANG, hang))
        cot = max(1, min(SO_COT, cot))

        with self.lock:
            self.map_grid[cot - 1][hang - 1] = 0 if self.map_grid[cot - 1][hang - 1] == 1 else 1
            state = "VẬT CẢN" if self.map_grid[cot - 1][hang - 1] == 1 else "ĐƯỜNG TRỐNG"

        self.lbl_footer.configure(text=f"Đã đổi ô [Hàng {hang}, Cột {cot}] thành: {state}", fg="#61afef")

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
            rect = get_client_screen_rect(hwnd)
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
        self.freeze_bg_var.set(False)
        self.frozen_client_bgr = None
        self._update_selected_window_status()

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
                    text=f"● Đã chọn (đang thu nhỏ - hãy mở lên): {win.title}", fg="#e5c07b"
                )
            else:
                rect = get_client_screen_rect(self.selected_hwnd)
                cw, ch = (rect[2], rect[3]) if rect else (win.width, win.height)
                self.lbl_game_status.configure(
                    text=f"● Sẵn sàng: {win.title} [Client: {cw}×{ch}]", fg="#98c379"
                )
        else:
            self.lbl_game_status.configure(
                text="● Chưa chọn cửa sổ hoặc cửa sổ đã đóng (bấm Làm mới)", fg="#e06c75"
            )

    def _grab_client_bgr(self, win, sct=None):
        hwnd = getattr(win, "_hWnd", None)
        if self.pierce_window_var.get() and hwnd:
            img = capture_window_client_printwindow(hwnd)
            if img is not None:
                return img

        rect = get_client_screen_rect(hwnd)
        if not rect:
            rect = (win.left, win.top, win.width, win.height)
        region = {"left": rect[0], "top": rect[1], "width": rect[2], "height": rect[3]}
        if sct is not None:
            return np.array(sct.grab(region))[:, :, :3]
        with mss.mss() as local_sct:
            return np.array(local_sct.grab(region))[:, :, :3]

    def _get_grid_params(self):
        ox = float(self.origin_x_var.get())
        oy = float(self.origin_y_var.get())
        cw = max(15.0, float(self.cell_w_var.get()))
        ch = max(15.0, float(self.cell_h_var.get()))
        return ox, oy, cw, ch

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
        self._render_from_current_frame()
        self.lbl_footer.configure(text="Đã khôi phục ma trận vật cản ban đầu.")

    def capture_board_sample(self):
        win = self._find_game_window()
        if not win:
            messagebox.showwarning("Chưa chọn cửa sổ", "Hãy chọn cửa sổ game ở mục 1 trước khi chụp bàn cờ!")
            return
        client_bgr = self.frozen_client_bgr if (self.freeze_bg_var.get() and self.frozen_client_bgr is not None) else self._grab_client_bgr(win)
        ox, oy, cw, ch = self._get_grid_params()
        board_img = safe_crop_with_pad(client_bgr, ox, oy, cw * SO_HANG, ch * SO_COT)
        save_path = os.path.join(get_app_dir(), "ban_co_mau.png")
        cv2.imencode(".png", board_img)[1].tofile(save_path)
        messagebox.showinfo(
            "Đã chụp bàn cờ",
            f"Đã lưu bàn cờ tại:\n{save_path}\n\nBạn có thể mở file này để cắt nhân vật thành player.png và bot thành bot.png.",
        )

    # ================= PHÂN TÍCH KHUNG HÌNH & VẼ LƯỚI =================
    def _analyze_client_frame(self, client_bgr):
        ox, oy, tile_w, tile_h = self._get_grid_params()
        board_w = tile_w * SO_HANG
        board_h = tile_h * SO_COT

        board_img = safe_crop_with_pad(client_bgr, ox, oy, board_w, board_h)

        thresh = self.threshold_var.get()
        p_off = self.player_offset_var.get()
        b_off = self.bot_offset_var.get()

        p_pos, p_px, p_conf = self._find_entity(board_img, self.player_tpl, p_off, tile_w, tile_h, thresh)
        b_pos, b_px, b_conf = self._find_entity(board_img, self.bot_tpl, b_off, tile_w, tile_h, thresh)

        with self.lock:
            grid_copy = [r[:] for r in self.map_grid]

        path = self._bfs_path(grid_copy, p_pos, b_pos) if (p_pos and b_pos) else []
        next_key = self._get_dir_key(path[0], path[1]) if len(path) > 1 else None

        pad = PREVIEW_PAD_PX
        vis = safe_crop_with_pad(client_bgr, ox - pad, oy - pad, board_w + pad * 2, board_h + pad * 2)

        if self.show_obstacles_var.get():
            for c in range(1, SO_COT + 1):
                for h in range(1, SO_HANG + 1):
                    if grid_copy[c - 1][h - 1] == 1:
                        cx = int(round(pad + (h - 0.5) * tile_w))
                        cy = int(round(pad + (c - 0.5) * tile_h))
                        cv2.drawMarker(vis, (cx, cy), (0, 140, 255), cv2.MARKER_TILTED_CROSS, 10, 1)

        if len(path) > 1:
            pts = [
                (int(round(pad + (h - 0.5) * tile_w)), int(round(pad + (c - 0.5) * tile_h)))
                for h, c in path
            ]
            for i in range(len(pts) - 1):
                cv2.line(vis, pts[i], pts[i + 1], (255, 0, 255), 3)

        if p_pos and p_px:
            px_draw = (int(round(pad + p_px[0])), int(round(pad + p_px[1])))
            cv2.circle(vis, px_draw, 6, (0, 255, 0), -1)
            cv2.putText(
                vis, f"ME H{p_pos[0]},C{p_pos[1]}",
                (max(4, px_draw[0] - 35), max(16, px_draw[1] - 10)),
                cv2.FONT_HERSHEY_SIMPLEX, 0.50, (0, 255, 0), 2,
            )

        if b_pos and b_px:
            bx_draw = (int(round(pad + b_px[0])), int(round(pad + b_px[1])))
            cv2.circle(vis, bx_draw, 6, (0, 0, 255), -1)
            cv2.putText(
                vis, f"BOT H{b_pos[0]},C{b_pos[1]}",
                (max(4, bx_draw[0] - 35), max(16, bx_draw[1] - 10)),
                cv2.FONT_HERSHEY_SIMPLEX, 0.50, (0, 0, 255), 2,
            )

        return vis, p_pos, b_pos, p_conf, b_conf, path, next_key

    def _render_from_current_frame(self):
        """Vẽ lại khung lưới ngay lập tức từ ảnh đang có (không chờ chụp lại)."""
        src_bgr = None
        if self.freeze_bg_var.get() and self.frozen_client_bgr is not None:
            src_bgr = self.frozen_client_bgr
        elif self.last_client_bgr is not None:
            src_bgr = self.last_client_bgr
        else:
            src_bgr = np.full((768, 1024, 3), 30, dtype=np.uint8)

        vis, p_pos, b_pos, p_conf, b_conf, _, _ = self._analyze_client_frame(src_bgr)
        rgb_vis = cv2.cvtColor(vis, cv2.COLOR_BGR2RGB)
        self._draw_canvas_with_rulers(rgb_vis)
        if p_pos:
            self.lbl_player_pos.configure(text=f"NV: Hàng {p_pos[0]} | Cột {p_pos[1]} ({int(p_conf*100)}%)")
        if b_pos:
            self.lbl_bot_pos.configure(text=f"Bot: Hàng {b_pos[0]} | Cột {b_pos[1]} ({int(b_conf*100)}%)")

    def _idle_preview_loop(self):
        if not self.running:
            if self.freeze_bg_var.get() and self.frozen_client_bgr is not None:
                self._render_from_current_frame()
            else:
                win = self._find_game_window()
                if win and not win.isMinimized and win.width > 100 and win.height > 100:
                    try:
                        client_bgr = self._grab_client_bgr(win)
                        self.last_client_bgr = client_bgr
                        self._render_from_current_frame()
                    except Exception:
                        pass
        self.root.after(160, self._idle_preview_loop)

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

        self.freeze_bg_var.set(False)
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

        ox, oy, tile_w, tile_h = self._get_grid_params()
        client_bgr = self._grab_client_bgr(win, sct)
        board_img = safe_crop_with_pad(client_bgr, ox, oy, tile_w * SO_HANG, tile_h * SO_COT)

        curr_pos, _, _ = self._find_entity(
            board_img, self.player_tpl, self.player_offset_var.get(), tile_w, tile_h, self.threshold_var.get()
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
                ox, oy, tile_w, tile_h = self._get_grid_params()
                client_bgr = self._grab_client_bgr(win, sct)
                board_img = safe_crop_with_pad(client_bgr, ox, oy, tile_w * SO_HANG, tile_h * SO_COT)
                pos, foot_px, _ = self._find_entity(
                    board_img, self.player_tpl, self.player_offset_var.get(), tile_w, tile_h, self.threshold_var.get()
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

                client_bgr = self._grab_client_bgr(win, sct)
                self.last_client_bgr = client_bgr
                ch, cw = client_bgr.shape[:2]
                vis, p_pos, b_pos, p_conf, b_conf, path, next_key = self._analyze_client_frame(client_bgr)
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
        ox, oy, tile_w, tile_h = self._get_grid_params()
        self.lbl_total_board.configure(text=f"{int(round(tile_w * SO_HANG))}×{int(round(tile_h * SO_COT))}")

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
        margin_x, margin_y = 24, 20
        view_w = self.canvas_w - margin_x - 8
        view_h = self.canvas_h - margin_y - 8

        src_h, src_w = rgb_img.shape[:2]
        scale_x = view_w / max(1, src_w)
        scale_y = view_h / max(1, src_h)

        pil_img = Image.fromarray(rgb_img).resize((view_w, view_h), Image.Resampling.BILINEAR)
        tk_img = ImageTk.PhotoImage(pil_img)

        self.canvas.delete("all")
        self.canvas.create_image(margin_x, margin_y, anchor="nw", image=tk_img)
        self.canvas.image = tk_img

        ox, oy, tile_w, tile_h = self._get_grid_params()
        pad = PREVIEW_PAD_PX

        gx0 = margin_x + pad * scale_x
        gy0 = margin_y + pad * scale_y
        cell_w_c = tile_w * scale_x
        cell_h_c = tile_h * scale_y
        gw_c = cell_w_c * SO_HANG
        gh_c = cell_h_c * SO_COT

        # Vẽ lưới 15x13 chồng lên vùng sàn đấu
        for h in range(SO_HANG + 1):
            x = gx0 + h * cell_w_c
            is_border = h in (0, SO_HANG)
            self.canvas.create_line(
                x, gy0, x, gy0 + gh_c,
                fill="#ffea00" if is_border else "#00ffff",
                width=2 if is_border else 1,
            )
            if h < SO_HANG:
                self.canvas.create_text(
                    x + cell_w_c / 2, margin_y / 2, text=str(h + 1), fill="#61afef", font=("Segoe UI", 8, "bold")
                )

        for c in range(SO_COT + 1):
            y = gy0 + c * cell_h_c
            is_border = c in (0, SO_COT)
            self.canvas.create_line(
                gx0, y, gx0 + gw_c, y,
                fill="#ffea00" if is_border else "#00ffff",
                width=2 if is_border else 1,
            )
            if c < SO_COT:
                self.canvas.create_text(
                    margin_x / 2, y + cell_h_c / 2, text=str(c + 1), fill="#e5c07b", font=("Segoe UI", 8, "bold")
                )

        # Tay cầm 4 cạnh & góc dưới-phải để dễ nhìn và kéo
        mid_x = gx0 + gw_c / 2
        mid_y = gy0 + gh_c / 2
        for px, py in [(gx0, mid_y), (gx0 + gw_c, mid_y), (mid_x, gy0), (mid_x, gy0 + gh_c)]:
            self.canvas.create_rectangle(px - 4, py - 4, px + 4, py + 4, fill="#ffea00", outline="#1e222a")

        hx, hy = gx0 + gw_c, gy0 + gh_c
        self.canvas.create_oval(hx - 7, hy - 7, hx + 7, hy + 7, fill="#ffea00", outline="#da3633", width=2)

        # Nếu đang ở chế độ chấm 2 góc, hiển thị hướng dẫn trực quan ngay trên Canvas
        if self.canvas_tool_var.get() == "two_click" and self.two_click_step in (1, 2):
            if self.two_click_step == 2 and self.two_click_pt1_client is not None:
                p1x = margin_x + (self.two_click_pt1_client[0] - (ox - pad)) * scale_x
                p1y = margin_y + (self.two_click_pt1_client[1] - (oy - pad)) * scale_y
                self.canvas.create_oval(p1x - 6, p1y - 6, p1x + 6, p1y + 6, fill="#2ea043", outline="#ffffff", width=2)
                if self.hover_cursor_xy:
                    mx, my = self.hover_cursor_xy
                    self.canvas.create_rectangle(p1x, p1y, mx, my, outline="#ffea00", width=2, dash=(4, 4))

            if self.hover_cursor_xy:
                mx, my = self.hover_cursor_xy
                self.canvas.create_line(margin_x, my, self.canvas_w, my, fill="#ff5555", dash=(3, 3))
                self.canvas.create_line(mx, margin_y, mx, self.canvas_h, fill="#ff5555", dash=(3, 3))

            banner_txt = (
                "BƯỚC 1/2: Click vào GÓC TRÊN-TRÁI ô (Hàng 1, Cột 1)"
                if self.two_click_step == 1
                else "BƯỚC 2/2: Click vào GÓC DƯỚI-PHẢI ô (Hàng 15, Cột 13)"
            )
            self.canvas.create_rectangle(margin_x + 10, margin_y + 8, margin_x + 430, margin_y + 34, fill="#1e222a", outline="#ffea00", width=2)
            self.canvas.create_text(margin_x + 220, margin_y + 21, text=banner_txt, fill="#ffea00", font=("Segoe UI", 9, "bold"))

        self.last_view_transform = {
            "margin_x": margin_x,
            "margin_y": margin_y,
            "scale_x": scale_x,
            "scale_y": scale_y,
            "grid_origin_canvas": (gx0, gy0),
            "grid_size_canvas": (gw_c, gh_c),
            "handle_xy": (hx, hy),
        }

    def on_close(self):
        self.running = False
        self.release_all_held_keys()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = SacNuocBotApp(root)
    root.mainloop()
