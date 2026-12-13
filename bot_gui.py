import os
import sys
import time
import ctypes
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

# Bật DPI Awareness trên Windows để tọa độ cửa sổ khớp 100% khi scale 125%/150%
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

# Tỉ lệ vùng sàn đấu bên trong viền xanh (chuẩn theo ảnh 1024x768: x=18..798, y=85..709)
BOARD_X_RATIO = 18 / 1024
BOARD_Y_RATIO = 85 / 768
BOARD_W_RATIO = 780 / 1024
BOARD_H_RATIO = 624 / 768

# Ma trận vật cản mặc định (13 Cột dọc x 15 Hàng ngang)
# 0: đường trống | 1: vật cản (thùng gỗ, hộp màu, cột, chậu nước)
DEFAULT_MAP_GRID = [
    # Hàng: 1  2  3  4  5  6  7  8  9 10 11 12 13 14 15
    [0, 1, 1, 0, 1, 1, 1, 1, 1, 1, 0, 1, 1, 0, 0],  # Cột 1
    [0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 0],  # Cột 2
    [0, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 0],  # Cột 3
    [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 0, 0],  # Cột 4  (Bot ở Hàng 5, Cột 4)
    [1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1],  # Cột 5
    [1, 1, 1, 1, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1],  # Cột 6
    [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],  # Cột 7  (Hành lang ngang giữa)
    [1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1],  # Cột 8  (Nhân vật ở Hàng 11, Cột 8)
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


def get_app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def load_image_unicode(filepath):
    if not filepath or not os.path.exists(filepath):
        return None
    data = np.fromfile(filepath, dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def release_all_arrow_keys():
    for k in ("up", "down", "left", "right"):
        try:
            pydirectinput.keyUp(k)
        except Exception:
            pass


def safe_activate_window(win):
    """Đưa cửa sổ được chọn lên tiêu điểm (focus) để nhận phím điều khiển."""
    if win is None:
        return
    try:
        if win.isMinimized:
            win.restore()
        active = gw.getActiveWindow()
        if active is None or getattr(active, "_hWnd", None) != getattr(win, "_hWnd", None):
            win.activate()
    except Exception:
        # pygetwindow đôi khi báo lỗi mã 0 trên Windows dù đã activate thành công
        pass


class SacNuocBotApp:
    def __init__(self, root):
        self.root = root
        self.app_title = "Tool Định Vị & Di Chuyển - Sặc Nước Online (15 Hàng × 13 Cột)"
        self.root.title(self.app_title)
        self.root.geometry("1140x715")
        self.root.minsize(1040, 660)
        self.root.configure(bg="#1e222a")

        self.running = False
        self.worker_thread = None
        self.lock = threading.Lock()
        self.map_grid = [row[:] for row in DEFAULT_MAP_GRID]

        # Quản lý danh sách cửa sổ game & Handle (_hWnd) của cửa sổ đang chọn
        self.window_map = {}       # label -> hwnd
        self.selected_hwnd = None  # HWND của cửa sổ game đã chọn

        self.player_tpl = None
        self.bot_tpl = None
        self.player_path = ""
        self.bot_path = ""

        self.shared_state = {
            "game_found": False,
            "win_title": "",
            "win_size": (0, 0),
            "player_pos": None,
            "player_conf": 0.0,
            "bot_pos": None,
            "bot_conf": 0.0,
            "path": [],
            "next_dir": None,
            "preview_rgb": None,
        }

        self.selected_win_var = tk.StringVar()
        self.mode_var = tk.StringVar(value="detect_only")
        self.threshold_var = tk.DoubleVar(value=0.62)
        self.player_offset_var = tk.IntVar(value=20)
        self.bot_offset_var = tk.IntVar(value=18)
        self.show_obstacles_var = tk.BooleanVar(value=True)

        self._build_ui()
        self.refresh_window_list(auto_pick=True)
        self._auto_load_default_templates()

        self.root.bind("<F5>", lambda e: self.start_bot())
        self.root.bind("<F6>", lambda e: self.stop_bot())
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        self.root.after(50, self._refresh_ui)

    def _build_ui(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background="#1e222a")
        style.configure("Card.TFrame", background="#282c34", relief="flat")
        style.configure("TLabel", background="#282c34", foreground="#e6edf3", font=("Segoe UI", 10))
        style.configure("Header.TLabel", background="#282c34", foreground="#61afef", font=("Segoe UI", 11, "bold"))
        style.configure("BigVal.TLabel", background="#282c34", foreground="#98c379", font=("Segoe UI", 13, "bold"))
        style.configure("TRadiobutton", background="#282c34", foreground="#e6edf3", font=("Segoe UI", 10))
        style.configure("TCheckbutton", background="#282c34", foreground="#e6edf3", font=("Segoe UI", 10))

        main_container = ttk.Frame(self.root, padding=12)
        main_container.pack(fill=tk.BOTH, expand=True)

        # ================= CỘT TRÁI: BẢNG ĐIỀU KHIỂN =================
        left_panel = ttk.Frame(main_container, width=410)
        left_panel.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 12))
        left_panel.pack_propagate(False)

        # 1. Card Chọn Cửa Sổ Game
        card_game = ttk.Frame(left_panel, style="Card.TFrame", padding=10)
        card_game.pack(fill=tk.X, pady=(0, 8))

        ttk.Label(card_game, text="1. CHỌN CỬA SỔ GAME THAO TÁC", style="Header.TLabel").pack(anchor="w")

        win_select_row = ttk.Frame(card_game, style="Card.TFrame")
        win_select_row.pack(fill=tk.X, pady=(6, 4))

        self.cbo_windows = ttk.Combobox(
            win_select_row,
            textvariable=self.selected_win_var,
            state="readonly",
            font=("Segoe UI", 9),
        )
        self.cbo_windows.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
        self.cbo_windows.bind("<<ComboboxSelected>>", self.on_window_selected)

        tk.Button(
            win_select_row,
            text="🔄 Làm mới",
            command=lambda: self.refresh_window_list(auto_pick=False),
            bg="#3a3f4b",
            fg="#61afef",
            activebackground="#4b5263",
            relief="flat",
            font=("Segoe UI", 9, "bold"),
            padx=8,
            pady=3,
            cursor="hand2",
        ).pack(side=tk.RIGHT)

        self.lbl_game_status = tk.Label(
            card_game,
            text="● Chưa chọn cửa sổ game nào",
            bg="#282c34",
            fg="#e5c07b",
            font=("Segoe UI", 9, "bold"),
        )
        self.lbl_game_status.pack(anchor="w", pady=(2, 6))

        win_btn_row = ttk.Frame(card_game, style="Card.TFrame")
        win_btn_row.pack(fill=tk.X)

        tk.Button(
            win_btn_row,
            text="🎯 Focus thử cửa sổ",
            command=self.test_focus_window,
            bg="#3a3f4b",
            fg="#e5c07b",
            activebackground="#4b5263",
            relief="flat",
            font=("Segoe UI", 9),
            pady=4,
            cursor="hand2",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 4))

        tk.Button(
            win_btn_row,
            text="📷 Chụp bàn cờ mẫu",
            command=self.capture_board_sample,
            bg="#3a3f4b",
            fg="#ffffff",
            activebackground="#4b5263",
            relief="flat",
            font=("Segoe UI", 9),
            pady=4,
            cursor="hand2",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 0))

        # 2. Card Chọn Ảnh Mẫu
        card_tpl = ttk.Frame(left_panel, style="Card.TFrame", padding=10)
        card_tpl.pack(fill=tk.X, pady=(0, 8))

        ttk.Label(card_tpl, text="2. ẢNH MẪU NHẬN DIỆN", style="Header.TLabel").pack(anchor="w", pady=(0, 6))

        row_p = ttk.Frame(card_tpl, style="Card.TFrame")
        row_p.pack(fill=tk.X, pady=3)
        self.lbl_player_thumb = tk.Label(row_p, text="Chưa có", width=6, height=2, bg="#1e222a", fg="#abb2bf", font=("Segoe UI", 8))
        self.lbl_player_thumb.pack(side=tk.LEFT, padx=(0, 8))
        tk.Button(
            row_p,
            text="Chọn ảnh Nhân vật (player.png)",
            command=lambda: self.select_template("player"),
            bg="#3a3f4b",
            fg="#98c379",
            relief="flat",
            font=("Segoe UI", 9, "bold"),
            pady=6,
            cursor="hand2",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)

        row_b = ttk.Frame(card_tpl, style="Card.TFrame")
        row_b.pack(fill=tk.X, pady=3)
        self.lbl_bot_thumb = tk.Label(row_b, text="Chưa có", width=6, height=2, bg="#1e222a", fg="#abb2bf", font=("Segoe UI", 8))
        self.lbl_bot_thumb.pack(side=tk.LEFT, padx=(0, 8))
        tk.Button(
            row_b,
            text="Chọn ảnh Bot (bot.png)",
            command=lambda: self.select_template("bot"),
            bg="#3a3f4b",
            fg="#e06c75",
            relief="flat",
            font=("Segoe UI", 9, "bold"),
            pady=6,
            cursor="hand2",
        ).pack(side=tk.LEFT, fill=tk.X, expand=True)

        # 3. Card Tọa Độ Thời Gian Thực
        card_pos = ttk.Frame(left_panel, style="Card.TFrame", padding=10)
        card_pos.pack(fill=tk.X, pady=(0, 8))

        ttk.Label(card_pos, text="3. TỌA ĐỘ HIỆN TẠI (15 HÀNG × 13 CỘT)", style="Header.TLabel").pack(anchor="w", pady=(0, 4))

        self.lbl_player_pos = ttk.Label(card_pos, text="Nhân vật: Hàng -- | Cột --", style="BigVal.TLabel")
        self.lbl_player_pos.pack(anchor="w", pady=2)

        self.lbl_bot_pos = tk.Label(
            card_pos, text="Bot: Hàng -- | Cột --", bg="#282c34", fg="#e06c75", font=("Segoe UI", 13, "bold")
        )
        self.lbl_bot_pos.pack(anchor="w", pady=2)

        self.lbl_path_info = ttk.Label(card_pos, text="Lộ trình: Chưa xác định")
        self.lbl_path_info.pack(anchor="w", pady=(4, 0))

        # 4. Card Chế Độ & Tinh Chỉnh
        card_cfg = ttk.Frame(left_panel, style="Card.TFrame", padding=10)
        card_cfg.pack(fill=tk.X, pady=(0, 8))

        ttk.Label(card_cfg, text="4. CHẾ ĐỘ & TINH CHỈNH", style="Header.TLabel").pack(anchor="w", pady=(0, 4))

        ttk.Radiobutton(
            card_cfg,
            text="Chỉ định vị & vẽ đường (Không tự bấm phím)",
            variable=self.mode_var,
            value="detect_only",
        ).pack(anchor="w", pady=2)

        ttk.Radiobutton(
            card_cfg,
            text="Tự động di chuyển nhân vật tới Bot",
            variable=self.mode_var,
            value="auto_move",
        ).pack(anchor="w", pady=2)

        ttk.Checkbutton(
            card_cfg,
            text="Hiện dấu X vật cản trên lưới (Click ô để bật/tắt)",
            variable=self.show_obstacles_var,
        ).pack(anchor="w", pady=(2, 6))

        grid_sliders = ttk.Frame(card_cfg, style="Card.TFrame")
        grid_sliders.pack(fill=tk.X)

        ttk.Label(grid_sliders, text="Độ khớp mẫu:").grid(row=0, column=0, sticky="w", pady=2)
        tk.Scale(
            grid_sliders,
            from_=0.45,
            to=0.90,
            resolution=0.01,
            orient=tk.HORIZONTAL,
            variable=self.threshold_var,
            bg="#282c34",
            fg="#e6edf3",
            highlightthickness=0,
            length=200,
        ).grid(row=0, column=1, sticky="e")

        ttk.Label(grid_sliders, text="Bù chân NV (px):").grid(row=1, column=0, sticky="w", pady=2)
        tk.Spinbox(
            grid_sliders, from_=-20, to=50, textvariable=self.player_offset_var, width=8, bg="#1e222a", fg="#ffffff"
        ).grid(row=1, column=1, sticky="w", padx=6)

        ttk.Label(grid_sliders, text="Bù chân Bot (px):").grid(row=2, column=0, sticky="w", pady=2)
        tk.Spinbox(
            grid_sliders, from_=-20, to=50, textvariable=self.bot_offset_var, width=8, bg="#1e222a", fg="#ffffff"
        ).grid(row=2, column=1, sticky="w", padx=6)

        # 5. Nút Bắt Đầu / Dừng Lại
        btn_box = ttk.Frame(left_panel)
        btn_box.pack(fill=tk.X, pady=(4, 0))

        self.btn_start = tk.Button(
            btn_box,
            text="▶ BẮT ĐẦU (F5)",
            command=self.start_bot,
            bg="#2ea043",
            fg="#ffffff",
            activebackground="#3fb950",
            font=("Segoe UI", 11, "bold"),
            relief="flat",
            pady=10,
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
            pady=10,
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

        self.canvas_w = 660
        self.canvas_h = 560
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
            text="Mẹo: Chọn đúng cửa sổ game ở mục 1, sau đó bấm Bắt đầu (F5). Click ô trên lưới để bật/tắt vật cản.",
            bg="#282c34",
            fg="#abb2bf",
            font=("Segoe UI", 9),
            anchor="w",
        )
        self.lbl_footer.pack(fill=tk.X, pady=(6, 0))

    # ================= QUẢN LÝ CHỌN CỬA SỔ GAME =================
    def refresh_window_list(self, auto_pick=False):
        """Quét toàn bộ cửa sổ đang mở trên Windows để đưa vào danh sách chọn."""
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
            label = f"[{idx}] {title} ({w.width}×{w.height})"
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

    def _find_game_window(self):
        """Tìm đúng cửa sổ theo Handle (_hWnd) mà người dùng đã chọn."""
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
                self.lbl_game_status.configure(
                    text=f"● Sẵn sàng: {win.title} ({win.width}×{win.height})", fg="#98c379"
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

    def _load_template_file(self, kind, path):
        img = load_image_unicode(path)
        if img is None:
            messagebox.showerror("Lỗi đọc ảnh", f"Không thể mở file ảnh:\n{path}")
            return

        rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        pil_img = Image.fromarray(rgb)
        pil_img.thumbnail((42, 42))
        tk_thumb = ImageTk.PhotoImage(pil_img)

        with self.lock:
            if kind == "player":
                self.player_tpl = img
                self.player_path = path
                self.lbl_player_thumb.configure(image=tk_thumb, text="", width=44, height=44)
                self.lbl_player_thumb.image = tk_thumb
            else:
                self.bot_tpl = img
                self.bot_path = path
                self.lbl_bot_thumb.configure(image=tk_thumb, text="", width=44, height=44)
                self.lbl_bot_thumb.image = tk_thumb

    def reset_map_grid(self):
        with self.lock:
            self.map_grid = [row[:] for row in DEFAULT_MAP_GRID]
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

        self.lbl_footer.configure(text=f"Đã đổi ô [Hàng {hang}, Cột {cot}] thành: {state}")

    def _get_board_region(self, win):
        board_x = int(win.left + win.width * BOARD_X_RATIO)
        board_y = int(win.top + win.height * BOARD_Y_RATIO)
        board_w = int(win.width * BOARD_W_RATIO)
        board_h = int(win.height * BOARD_H_RATIO)
        return {"left": board_x, "top": board_y, "width": board_w, "height": board_h}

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
            f"Đã chụp cửa sổ '{win.title}' và lưu tại:\n{save_path}\n\nBạn có thể mở file này bằng Paint/Snipping Tool để cắt nhân vật thành player.png và bot thành bot.png.",
        )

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
        self.btn_start.configure(state=tk.DISABLED)
        self.btn_stop.configure(state=tk.NORMAL)
        self.cbo_windows.configure(state=tk.DISABLED)

        self.worker_thread = threading.Thread(target=self._bot_loop, daemon=True)
        self.worker_thread.start()

    def stop_bot(self):
        self.running = False
        release_all_arrow_keys()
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

    def _move_one_cell(self, sct, target_cell, timeout=1.4):
        win = self._find_game_window()
        if not win:
            return
        # Đảm bảo cửa sổ game đang được focus trước khi gửi phím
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

        pydirectinput.keyDown(key)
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
            pydirectinput.keyUp(key)

    def _bot_loop(self):
        with mss.mss() as sct:
            while self.running:
                win = self._find_game_window()
                if not win:
                    with self.lock:
                        self.shared_state["game_found"] = False
                    time.sleep(0.2)
                    continue

                if win.isMinimized or win.width < 100 or win.height < 100:
                    with self.lock:
                        self.shared_state["game_found"] = False
                    time.sleep(0.2)
                    continue

                region = self._get_board_region(win)
                frame = np.array(sct.grab(region))[:, :, :3]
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
                    cv2.putText(vis, f"ME H{p_pos[0]},C{p_pos[1]}", (max(4, p_px[0] - 35), max(16, p_px[1] - 10)),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.52, (0, 255, 0), 2)

                if b_pos and b_px:
                    cv2.circle(vis, b_px, 6, (0, 0, 255), -1)
                    cv2.putText(vis, f"BOT H{b_pos[0]},C{b_pos[1]}", (max(4, b_px[0] - 35), max(16, b_px[1] - 10)),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.52, (0, 0, 255), 2)

                rgb_vis = cv2.cvtColor(vis, cv2.COLOR_BGR2RGB)

                with self.lock:
                    self.shared_state["game_found"] = True
                    self.shared_state["win_title"] = win.title
                    self.shared_state["win_size"] = (win.width, win.height)
                    self.shared_state["player_pos"] = p_pos
                    self.shared_state["player_conf"] = p_conf
                    self.shared_state["bot_pos"] = b_pos
                    self.shared_state["bot_conf"] = b_conf
                    self.shared_state["path"] = path
                    self.shared_state["next_dir"] = next_key
                    self.shared_state["preview_rgb"] = rgb_vis

                if self.mode_var.get() == "auto_move" and len(path) > 1 and self.running:
                    self._move_one_cell(sct, path[1])
                else:
                    time.sleep(0.05)

        release_all_arrow_keys()

    def _refresh_ui(self):
        if not self.running:
            self._update_selected_window_status()
        else:
            with self.lock:
                st = dict(self.shared_state)

            if st["game_found"]:
                w, h = st["win_size"]
                self.lbl_game_status.configure(
                    text=f"● Đang thao tác trên: {st['win_title']} ({w}×{h})", fg="#61afef"
                )
            else:
                self.lbl_game_status.configure(
                    text="● Cửa sổ game đang bị thu nhỏ hoặc đã đóng!", fg="#e06c75"
                )

            p_pos = st["player_pos"]
            b_pos = st["bot_pos"]
            if p_pos:
                self.lbl_player_pos.configure(
                    text=f"Nhân vật: Hàng {p_pos[0]} | Cột {p_pos[1]}  ({int(st['player_conf']*100)}%)"
                )
            else:
                self.lbl_player_pos.configure(text="Nhân vật: Không tìm thấy mẫu")

            if b_pos:
                self.lbl_bot_pos.configure(
                    text=f"Bot: Hàng {b_pos[0]} | Cột {b_pos[1]}  ({int(st['bot_conf']*100)}%)"
                )
            else:
                self.lbl_bot_pos.configure(text="Bot: Không tìm thấy mẫu")

            path = st["path"]
            if p_pos and b_pos:
                steps = max(0, len(path) - 1)
                if steps == 0:
                    self.lbl_path_info.configure(text="Lộ trình: Đã áp sát vị trí Bot!")
                else:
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
        release_all_arrow_keys()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = SacNuocBotApp(root)
    root.mainloop()
