import ctypes
from ctypes import wintypes
from datetime import datetime
import math
import struct
import tkinter as tk
from tkinter import ttk

# Bật DPI Aware để tọa độ chuột và cửa sổ khớp chính xác từng pixel
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

# Hằng số Win32 API
PROCESS_VM_READ = 0x0010
PROCESS_QUERY_INFORMATION = 0x0400
MEM_COMMIT = 0x1000
PAGE_READWRITE = 0x04
PAGE_EXECUTE_READWRITE = 0x40
TH32CS_SNAPPROCESS = 0x00000002
TH32CS_SNAPMODULE = 0x00000008
TH32CS_SNAPMODULE32 = 0x00000010
VK_LBUTTON = 0x01


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class MEMORY_BASIC_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BaseAddress", ctypes.c_void_p),
        ("AllocationBase", ctypes.c_void_p),
        ("AllocationProtect", wintypes.DWORD),
        ("RegionSize", ctypes.c_size_t),
        ("State", wintypes.DWORD),
        ("Protect", wintypes.DWORD),
        ("Type", wintypes.DWORD),
    ]


class PROCESSENTRY32(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", ctypes.c_char * 260),
    ]


class MODULEENTRY32(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("th32ModuleID", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("GlblcntUsage", wintypes.DWORD),
        ("ProccntUsage", wintypes.DWORD),
        ("modBaseAddr", ctypes.POINTER(ctypes.c_byte)),
        ("modBaseSize", wintypes.DWORD),
        ("hModule", wintypes.HMODULE),
        ("szModule", ctypes.c_char * 256),
        ("szExePath", ctypes.c_char * 260),
    ]


# Khai báo chuẩn kiểu con trỏ 64-bit cho Win32 API
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
kernel32.Process32First.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32)]
kernel32.Process32Next.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32)]
kernel32.VirtualQueryEx.argtypes = [
    wintypes.HANDLE,
    ctypes.c_void_p,
    ctypes.POINTER(MEMORY_BASIC_INFORMATION),
    ctypes.c_size_t,
]
kernel32.VirtualQueryEx.restype = ctypes.c_size_t
kernel32.ReadProcessMemory.argtypes = [
    wintypes.HANDLE,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_size_t,
    ctypes.POINTER(ctypes.c_size_t),
]
kernel32.ReadProcessMemory.restype = wintypes.BOOL


def get_running_window_processes():
    """Lấy danh sách các cửa sổ đang mở kèm PID và tên file .exe."""
    pid_to_exe = {}
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap != ctypes.c_void_p(-1).value:
        pe = PROCESSENTRY32()
        pe.dwSize = ctypes.sizeof(PROCESSENTRY32)
        if kernel32.Process32First(snap, ctypes.byref(pe)):
            while True:
                exe_name = pe.szExeFile.decode("utf-8", errors="ignore")
                pid_to_exe[pe.th32ProcessID] = exe_name
                if not kernel32.Process32Next(snap, ctypes.byref(pe)):
                    break
        kernel32.CloseHandle(snap)

    items = []
    seen_hwnds = set()

    def enum_cb(hwnd, _):
        if hwnd in seen_hwnds or not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True

        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if not title:
            return True

        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        pid_val = pid.value
        exe_name = pid_to_exe.get(pid_val, "unknown.exe")

        seen_hwnds.add(hwnd)
        items.append(
            {
                "hwnd": hwnd,
                "pid": pid_val,
                "exe": exe_name,
                "title": title,
                "display": f"[{pid_val}] {exe_name} — {title}",
            }
        )
        return True

    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows(WNDENUMPROC(enum_cb), 0)

    # Ưu tiên đưa game Boom / Sặc Nước lên đầu danh sách nếu có
    def sort_key(item):
        low = (item["exe"] + " " + item["title"]).lower()
        is_boom = any(k in low for k in ("boom", "sac nuoc", "sặc nước"))
        return (not is_boom, item["exe"].lower(), item["pid"])

    items.sort(key=sort_key)
    return items


class EmbeddedMemoryEngine:
    """Lõi quét và đối chiếu RAM 32-bit/64-bit tích hợp trong Python."""

    def __init__(self):
        self.pid = None
        self.h_process = None
        self.modules = []
        self.snapshot_pages = {}
        self.results = []

    def attach(self, pid):
        self.close()
        h_proc = kernel32.OpenProcess(
            PROCESS_VM_READ | PROCESS_QUERY_INFORMATION, False, pid
        )
        if not h_proc:
            return False
        self.pid = pid
        self.h_process = h_proc
        self._load_modules(pid)
        return True

    def close(self):
        if self.h_process:
            kernel32.CloseHandle(self.h_process)
        self.h_process = None
        self.pid = None
        self.modules.clear()
        self.snapshot_pages.clear()
        self.results.clear()

    def _load_modules(self, pid):
        self.modules.clear()
        snap = kernel32.CreateToolhelp32Snapshot(
            TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32, pid
        )
        if snap == ctypes.c_void_p(-1).value:
            return
        me32 = MODULEENTRY32()
        me32.dwSize = ctypes.sizeof(MODULEENTRY32)
        if kernel32.Module32First(snap, ctypes.byref(me32)):
            while True:
                name = me32.szModule.decode("utf-8", errors="ignore")
                base = ctypes.cast(me32.modBaseAddr, ctypes.c_void_p).value
                size = me32.modBaseSize
                if base and size:
                    self.modules.append((name, base, base + size))
                if not kernel32.Module32Next(snap, ctypes.byref(me32)):
                    break
        kernel32.CloseHandle(snap)

    def format_address(self, addr):
        for name, start, end in self.modules:
            if start <= addr < end:
                return f'"{name}"+{hex(addr - start)}', True
        return f"0x{addr:08X}", False

    def read_bytes(self, address, size):
        if not self.h_process or not address:
            return None
        buf = ctypes.create_string_buffer(size)
        bytes_read = ctypes.c_size_t(0)
        ok = kernel32.ReadProcessMemory(
            self.h_process,
            ctypes.c_void_p(address),
            buf,
            size,
            ctypes.byref(bytes_read),
        )
        if ok and bytes_read.value == size:
            return buf.raw
        return None

    def _iter_writable_regions(self):
        addr = 0x00010000
        max_addr = 0x7FFF0000
        mbi = MEMORY_BASIC_INFORMATION()
        mbi_size = ctypes.sizeof(mbi)

        while addr < max_addr:
            if (
                kernel32.VirtualQueryEx(
                    self.h_process, ctypes.c_void_p(addr), ctypes.byref(mbi), mbi_size
                )
                == 0
            ):
                break
            base = mbi.BaseAddress or addr
            size = mbi.RegionSize
            if (
                mbi.State == MEM_COMMIT
                and mbi.Protect in (PAGE_READWRITE, PAGE_EXECUTE_READWRITE)
                and 0 < size <= 32 * 1024 * 1024
            ):
                raw = self.read_bytes(base, size)
                if raw:
                    yield base, raw
            addr = base + size

    def capture_snapshot(self):
        if not self.h_process:
            return 0
        pages = {}
        for base, raw in self._iter_writable_regions():
            for offset in range(0, len(raw), 4096):
                pages[base + offset] = raw[offset : offset + 4096]
        self.snapshot_pages = pages
        return len(pages)

    def scan_exact_number(self, target_val, max_items=1500):
        """Quét chính xác một giá trị số nguyên hoặc số thực trong RAM."""
        if not self.h_process:
            return []
        found = []
        target_int = int(target_val)
        target_float = float(target_val)
        is_whole = abs(target_val - target_int) < 1e-6

        for base, raw in self._iter_writable_regions():
            limit = len(raw) - 4
            for off in range(0, limit + 1, 4):
                chunk = raw[off : off + 4]
                val_i = struct.unpack("<i", chunk)[0]
                val_f = struct.unpack("<f", chunk)[0]

                match = False
                if is_whole and val_i == target_int:
                    match = True
                elif not math.isnan(val_f) and abs(val_f - target_float) <= 0.5:
                    match = True

                if match:
                    addr = base + off
                    label, is_static = self.format_address(addr)
                    found.append(
                        {
                            "addr": addr,
                            "label": label,
                            "is_static": is_static,
                            "old_bytes": chunk,
                            "new_bytes": chunk,
                            "old_i": val_i,
                            "new_i": val_i,
                            "old_f": val_f,
                            "new_f": val_f,
                            "text": self._extract_text(raw, off),
                        }
                    )
                    if len(found) >= max_items:
                        break
            if len(found) >= max_items:
                break

        found.sort(key=lambda item: (not item["is_static"], item["addr"]))
        self.results = found
        return found

    def diff_from_snapshot(self, max_items=1500):
        if not self.h_process or not self.snapshot_pages:
            return []

        changed = []
        for page_addr, old_page in self.snapshot_pages.items():
            new_page = self.read_bytes(page_addr, len(old_page))
            if not new_page or old_page == new_page:
                continue

            limit = min(len(old_page), len(new_page)) - 4
            for off in range(0, limit + 1, 4):
                old_b = old_page[off : off + 4]
                new_b = new_page[off : off + 4]
                if old_b == new_b:
                    continue

                addr = page_addr + off
                old_i = struct.unpack("<i", old_b)[0]
                new_i = struct.unpack("<i", new_b)[0]
                old_f = struct.unpack("<f", old_b)[0]
                new_f = struct.unpack("<f", new_b)[0]

                text_preview = self._extract_text(new_page, off)
                if not text_preview and abs(new_i) > 100_000_000:
                    continue

                label, is_static = self.format_address(addr)
                changed.append(
                    {
                        "addr": addr,
                        "label": label,
                        "is_static": is_static,
                        "old_bytes": old_b,
                        "new_bytes": new_b,
                        "old_i": old_i,
                        "new_i": new_i,
                        "old_f": old_f,
                        "new_f": new_f,
                        "text": text_preview,
                    }
                )
                if len(changed) >= max_items:
                    break
            if len(changed) >= max_items:
                break

        changed.sort(key=lambda item: (not item["is_static"], item["addr"]))
        self.results = changed
        return changed

    def filter_existing(self, mode="unchanged"):
        kept = []
        for item in self.results:
            cur_b = self.read_bytes(item["addr"], 4)
            if not cur_b:
                continue
            if mode == "unchanged" and cur_b == item["new_bytes"]:
                kept.append(item)
            elif mode == "changed" and cur_b != item["new_bytes"]:
                item["old_bytes"] = item["new_bytes"]
                item["new_bytes"] = cur_b
                item["old_i"] = item["new_i"]
                item["new_i"] = struct.unpack("<i", cur_b)[0]
                item["old_f"] = item["new_f"]
                item["new_f"] = struct.unpack("<f", cur_b)[0]
                kept.append(item)
        self.results = kept
        return kept

    @staticmethod
    def _extract_text(page_bytes, offset):
        chunk = page_bytes[offset : offset + 16]
        chars = []
        for b in chunk:
            if 32 <= b <= 126:
                chars.append(chr(b))
            else:
                break
        return "".join(chars) if len(chars) >= 3 else ""


class ProcessInspectorGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("Trình Kiểm Tra Tiến Trình & Bộ Nhớ Game (Tích hợp Cheat Engine)")
        self.root.geometry("980x700+80+40")
        self.root.configure(bg="#0f172a")

        self.engine = EmbeddedMemoryEngine()
        self.process_list = []
        self.target_hwnd = None
        self.target_pid = None

        self.topmost_var = tk.BooleanVar(value=True)
        self.auto_click_diff_var = tk.BooleanVar(value=True)
        self.only_static_var = tk.BooleanVar(value=False)
        self.prev_lbutton_down = False
        self.watch_list = {}  # {addr: label}

        self.root.attributes("-topmost", True)
        self._configure_styles()
        self._build_ui()
        self.refresh_processes(auto_attach_first=True)
        self._poll_loop()

    def _configure_styles(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure(
            "Treeview",
            background="#1e293b",
            foreground="#f1f5f9",
            fieldbackground="#1e293b",
            rowheight=24,
            font=("Consolas", 9),
        )
        style.configure(
            "Treeview.Heading",
            background="#0f766e",
            foreground="white",
            font=("Segoe UI", 9, "bold"),
        )
        style.map("Treeview", background=[("selected", "#0284c7")])

    def _build_ui(self):
        # 1. Thanh chọn tiến trình (Teal Header)
        header = tk.Frame(self.root, bg="#115e59", pady=8, padx=12)
        header.pack(fill=tk.X)

        tk.Label(
            header, text="TIẾN TRÌNH:", fg="#ccfbf1", bg="#115e59",
            font=("Segoe UI", 9, "bold")
        ).pack(side=tk.LEFT, padx=(0, 6))

        self.proc_combo = ttk.Combobox(
            header, state="readonly", width=52, font=("Segoe UI", 9)
        )
        self.proc_combo.pack(side=tk.LEFT, padx=(0, 6))

        btn_hdr = {"relief": tk.FLAT, "font": ("Segoe UI", 8, "bold"), "padx": 10, "pady": 4}
        tk.Button(
            header, text="↻ Làm mới", bg="#0f766e", fg="white",
            command=lambda: self.refresh_processes(auto_attach_first=False), **btn_hdr
        ).pack(side=tk.LEFT, padx=3)

        tk.Button(
            header, text="✔ Gắn tiến trình", bg="#059669", fg="white",
            command=self.attach_selected_process, **btn_hdr
        ).pack(side=tk.LEFT, padx=3)

        tk.Checkbutton(
            header, text="Luôn nổi trên cùng", variable=self.topmost_var,
            command=lambda: self.root.attributes("-topmost", self.topmost_var.get()),
            fg="#fef08a", bg="#115e59", selectcolor="#0f172a",
            activebackground="#115e59", activeforeground="#fef08a",
            font=("Segoe UI", 8, "bold")
        ).pack(side=tk.RIGHT)

        # 2. Thanh trạng thái kết nối & Tọa độ Click gần nhất
        status_card = tk.Frame(self.root, bg="#1e293b", pady=8, padx=12)
        status_card.pack(fill=tk.X, padx=10, pady=(8, 4))

        self.lbl_attached = tk.Label(
            status_card, text="Chưa gắn tiến trình nào.",
            fg="#34d399", bg="#1e293b", font=("Segoe UI", 9, "bold"), anchor="w"
        )
        self.lbl_attached.pack(fill=tk.X)

        self.lbl_click = tk.Label(
            status_card,
            text="Hãy click vào nút 'Tạo phòng' hoặc bất kỳ vị trí nào trên cửa sổ đang theo dõi...",
            fg="#38bdf8", bg="#1e293b", font=("Consolas", 9, "bold"), anchor="w"
        )
        self.lbl_click.pack(fill=tk.X, pady=(3, 0))

        # 3. Thanh công cụ quét & lọc bộ nhớ
        toolbar = tk.Frame(self.root, bg="#0f172a", pady=4, padx=10)
        toolbar.pack(fill=tk.X)

        btn_tool = {"relief": tk.FLAT, "font": ("Segoe UI", 8, "bold"), "padx": 8, "pady": 4}
        tk.Button(
            toolbar, text="1. Chụp mốc RAM", bg="#0284c7", fg="white",
            command=self.do_snapshot, **btn_tool
        ).pack(side=tk.LEFT, padx=2)

        tk.Button(
            toolbar, text="2. Soi biến vừa đổi", bg="#0d9488", fg="white",
            command=self.do_diff, **btn_tool
        ).pack(side=tk.LEFT, padx=2)

        tk.Button(
            toolbar, text="Lọc: Đứng yên (=)", bg="#475569", fg="white",
            command=lambda: self.do_filter("unchanged"), **btn_tool
        ).pack(side=tk.LEFT, padx=2)

        tk.Button(
            toolbar, text="Lọc: Đổi tiếp (!=)", bg="#d97706", fg="white",
            command=lambda: self.do_filter("changed"), **btn_tool
        ).pack(side=tk.LEFT, padx=2)

        # Ô tìm số trực tiếp
        tk.Label(
            toolbar, text="Tìm số:", fg="#cbd5e1", bg="#0f172a", font=("Segoe UI", 8, "bold")
        ).pack(side=tk.LEFT, padx=(10, 3))

        self.entry_val = tk.Entry(toolbar, width=10, font=("Consolas", 9))
        self.entry_val.pack(side=tk.LEFT, padx=2)
        self.entry_val.bind("<Return>", lambda _e: self.do_exact_scan())

        tk.Button(
            toolbar, text="Quét số", bg="#7c3aed", fg="white",
            command=self.do_exact_scan, **btn_tool
        ).pack(side=tk.LEFT, padx=2)

        tk.Checkbutton(
            toolbar, text="Tự soi RAM khi Click", variable=self.auto_click_diff_var,
            fg="#fde047", bg="#0f172a", selectcolor="#1e293b",
            activebackground="#0f172a", font=("Segoe UI", 8, "bold")
        ).pack(side=tk.RIGHT, padx=4)

        tk.Checkbutton(
            toolbar, text="Chỉ hiện địa chỉ tĩnh", variable=self.only_static_var,
            command=self.render_results, fg="#34d399", bg="#0f172a",
            selectcolor="#1e293b", activebackground="#0f172a", font=("Segoe UI", 8, "bold")
        ).pack(side=tk.RIGHT, padx=4)

        # 4. Bảng kết quả quét RAM chính
        table_frame = tk.Frame(self.root, bg="#0f172a", padx=10)
        table_frame.pack(fill=tk.BOTH, expand=True)

        tk.Label(
            table_frame,
            text="KẾT QUẢ BỘ NHỚ (Nhấp đúp vào dòng để đưa xuống bảng Theo Dõi Trực Tiếp):",
            fg="#94a3b8", bg="#0f172a", font=("Segoe UI", 8, "bold")
        ).pack(anchor="w", pady=(2, 2))

        cols = ("address", "kind", "old_i", "new_i", "float_v", "text_v")
        self.tree = ttk.Treeview(table_frame, columns=cols, show="headings", height=11)
        self.tree.heading("address", text="Địa chỉ / Offset")
        self.tree.heading("kind", text="Loại")
        self.tree.heading("old_i", text="Giá trị cũ (Int)")
        self.tree.heading("new_i", text="Giá trị mới (Int)")
        self.tree.heading("float_v", text="Số thực (Float)")
        self.tree.heading("text_v", text="Chuỗi ký tự (Text)")

        self.tree.column("address", width=230)
        self.tree.column("kind", width=80, anchor="center")
        self.tree.column("old_i", width=115, anchor="e")
        self.tree.column("new_i", width=115, anchor="e")
        self.tree.column("float_v", width=120, anchor="e")
        self.tree.column("text_v", width=240)

        self.tree.tag_configure("static", foreground="#34d399")
        self.tree.pack(fill=tk.BOTH, expand=True)
        self.tree.bind("<Double-1>", self.on_result_double_click)

        # 5. Khu vực phía dưới: Bảng Live Watch (Trái) + Nhật ký Click (Phải)
        bottom = tk.Frame(self.root, bg="#0f172a", padx=10, pady=8)
        bottom.pack(fill=tk.X)

        # Cột trái: Live Watch
        left_bot = tk.Frame(bottom, bg="#0f172a")
        left_bot.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 6))

        watch_hdr = tk.Frame(left_bot, bg="#0f172a")
        watch_hdr.pack(fill=tk.X)
        tk.Label(
            watch_hdr, text="THEO DÕI TRỰC TIẾP (LIVE WATCH):",
            fg="#facc15", bg="#0f172a", font=("Segoe UI", 8, "bold")
        ).pack(side=tk.LEFT)

        tk.Button(
            watch_hdr, text="Xóa hết", bg="#dc2626", fg="white",
            relief=tk.FLAT, font=("Segoe UI", 7, "bold"), padx=6,
            command=self.clear_watch
        ).pack(side=tk.RIGHT, padx=2)

        tk.Button(
            watch_hdr, text="Copy Offset", bg="#0284c7", fg="white",
            relief=tk.FLAT, font=("Segoe UI", 7, "bold"), padx=6,
            command=self.copy_selected_watch
        ).pack(side=tk.RIGHT, padx=2)

        w_cols = ("w_addr", "w_int", "w_float", "w_text")
        self.watch_tree = ttk.Treeview(left_bot, columns=w_cols, show="headings", height=6)
        self.watch_tree.heading("w_addr", text="Địa chỉ")
        self.watch_tree.heading("w_int", text="Int32")
        self.watch_tree.heading("w_float", text="Float")
        self.watch_tree.heading("w_text", text="Text")
        self.watch_tree.column("w_addr", width=180)
        self.watch_tree.column("w_int", width=90, anchor="e")
        self.watch_tree.column("w_float", width=90, anchor="e")
        self.watch_tree.column("w_text", width=140)
        self.watch_tree.pack(fill=tk.BOTH, expand=True, pady=(3, 0))

        # Cột phải: Nhật ký thao tác (Log)
        right_bot = tk.Frame(bottom, bg="#0f172a", width=400)
        right_bot.pack(side=tk.RIGHT, fill=tk.BOTH)
        right_bot.pack_propagate(False)

        log_hdr = tk.Frame(right_bot, bg="#0f172a")
        log_hdr.pack(fill=tk.X)
        tk.Label(
            log_hdr, text="NHẬT KÝ SỰ KIỆN & CLICK:",
            fg="#38bdf8", bg="#0f172a", font=("Segoe UI", 8, "bold")
        ).pack(side=tk.LEFT)
        tk.Button(
            log_hdr, text="Xóa Log", bg="#334155", fg="white",
            relief=tk.FLAT, font=("Segoe UI", 7), padx=6,
            command=lambda: self.log_text.delete("1.0", tk.END)
        ).pack(side=tk.RIGHT)

        self.log_text = tk.Text(
            right_bot, height=7, bg="#1e293b", fg="#e2e8f0",
            font=("Consolas", 8), relief=tk.FLAT, padx=6, pady=4
        )
        self.log_text.pack(fill=tk.BOTH, expand=True, pady=(3, 0))

    def log(self, message):
        now = datetime.now().strftime("%H:%M:%S")
        self.log_text.insert(tk.END, f"[{now}] {message}\n")
        self.log_text.see(tk.END)

    def refresh_processes(self, auto_attach_first=False):
        self.process_list = get_running_window_processes()
        displays = [p["display"] for p in self.process_list]
        self.proc_combo["values"] = displays
        if displays:
            self.proc_combo.current(0)
            self.log(f"Đã tải {len(displays)} cửa sổ tiến trình đang chạy.")
            if auto_attach_first:
                # Tự gắn nếu tìm thấy game Boom / Sặc Nước ở đầu danh sách
                first_low = displays[0].lower()
                if any(k in first_low for k in ("boom", "sac nuoc", "sặc nước")):
                    self.attach_selected_process()
        else:
            self.log("Không tìm thấy cửa sổ nào đang mở.")

    def attach_selected_process(self):
        idx = self.proc_combo.current()
        if idx < 0 or idx >= len(self.process_list):
            return
        proc = self.process_list[idx]
        if self.engine.attach(proc["pid"]):
            self.target_hwnd = proc["hwnd"]
            self.target_pid = proc["pid"]
            self.watch_list.clear()
            self.render_results()
            self.lbl_attached.config(
                text=f"Đang theo dõi: {proc['exe']} (PID: {proc['pid']}) — \"{proc['title']}\"",
                fg="#34d399"
            )
            self.log(f"Gắn thành công PID {proc['pid']} ({proc['exe']}).")
        else:
            self.lbl_attached.config(
                text=f"Lỗi: Không thể đọc RAM của PID {proc['pid']} (Hãy chạy bằng quyền Administrator!)",
                fg="#f87171"
            )
            self.log(f"Thất bại khi mở RAM PID {proc['pid']} — thiếu quyền Admin.")

    def do_snapshot(self):
        if not self.engine.h_process:
            self.log("Vui lòng chọn và gắn tiến trình trước!")
            return
        pages = self.engine.capture_snapshot()
        self.log(f"Đã chụp mốc {pages} trang nhớ RAM.")

    def do_diff(self):
        if not self.engine.snapshot_pages:
            self.log("Chưa có mốc RAM! Hãy bấm '1. Chụp mốc RAM' trước.")
            return
        changed = self.engine.diff_from_snapshot()
        self.render_results()
        self.log(f"Soi RAM hoàn tất: phát hiện {len(changed)} địa chỉ thay đổi.")

    def do_filter(self, mode):
        kept = self.engine.filter_existing(mode)
        self.render_results()
        self.log(f"Lọc ({mode}): còn lại {len(kept)} địa chỉ.")

    def do_exact_scan(self):
        if not self.engine.h_process:
            self.log("Vui lòng gắn tiến trình trước khi quét số!")
            return
        raw_str = self.entry_val.get().strip()
        try:
            val = float(raw_str)
        except ValueError:
            self.log(f"Giá trị '{raw_str}' không phải số hợp lệ.")
            return
        found = self.engine.scan_exact_number(val)
        self.render_results()
        self.log(f"Quét số {raw_str}: tìm thấy {len(found)} địa chỉ khớp.")

    @staticmethod
    def _fmt_float(val):
        if math.isnan(val) or math.isinf(val) or abs(val) > 1e7 or (0 < abs(val) < 1e-4):
            return "-"
        return f"{val:.2f}"

    def render_results(self):
        for row in self.tree.get_children():
            self.tree.delete(row)

        only_static = self.only_static_var.get()
        for item in self.engine.results:
            if only_static and not item["is_static"]:
                continue
            tag = ("static",) if item["is_static"] else ()
            kind = "TĨNH" if item["is_static"] else "Động"
            self.tree.insert(
                "",
                tk.END,
                iid=str(item["addr"]),
                values=(
                    item["label"],
                    kind,
                    item["old_i"],
                    item["new_i"],
                    self._fmt_float(item["new_f"]),
                    item["text"],
                ),
                tags=tag,
            )

    def on_result_double_click(self, _event):
        sel = self.tree.selection()
        if not sel:
            return
        addr = int(sel[0])
        label, _ = self.engine.format_address(addr)
        self.watch_list[addr] = label
        self.log(f"Đã ghim theo dõi: {label}")

    def copy_selected_watch(self):
        sel = self.watch_tree.selection()
        if not sel:
            return
        vals = self.watch_tree.item(sel[0], "values")
        if vals:
            self.root.clipboard_clear()
            self.root.clipboard_append(vals[0])
            self.log(f"Đã copy địa chỉ: {vals[0]}")

    def clear_watch(self):
        self.watch_list.clear()
        for row in self.watch_tree.get_children():
            self.watch_tree.delete(row)

    def _update_watch_table(self):
        if not self.watch_list or not self.engine.h_process:
            return
        for row in self.watch_tree.get_children():
            self.watch_tree.delete(row)

        for addr, label in list(self.watch_list.items()):
            raw = self.engine.read_bytes(addr, 16)
            if not raw:
                continue
            val_i = struct.unpack("<i", raw[:4])[0]
            val_f = struct.unpack("<f", raw[:4])[0]
            txt = self.engine._extract_text(raw, 0)
            self.watch_tree.insert(
                "", tk.END, values=(label, val_i, self._fmt_float(val_f), txt)
            )

    def _handle_target_click(self, cx, cy, cw, ch):
        rx = (cx / cw) * 100.0
        ry = (cy / ch) * 100.0

        # Quy đổi ra ô bàn đấu 15x13 (nếu cú click nằm trong khu vực sàn đấu)
        gx1, gy1 = cw * (20.0 / 800.0), ch * (40.0 / 600.0)
        gw, gh = cw * (600.0 / 800.0), ch * (520.0 / 600.0)
        grid_info = ""
        if gx1 <= cx <= gx1 + gw and gy1 <= cy <= gy1 + gh:
            col = int((cx - gx1) // (gw / 15.0)) + 1
            row = int((cy - gy1) // (gh / 13.0)) + 1
            grid_info = f" | Ô ({row}, {col})"

        summary = f"Click tại ({cx}, {cy}) [{rx:.1f}%, {ry:.1f}%]{grid_info}"
        self.lbl_click.config(text=summary, fg="#38bdf8")
        self.log(summary)

        if self.auto_click_diff_var.get() and self.engine.snapshot_pages:
            self.root.after(150, self._finish_auto_diff)

    def _finish_auto_diff(self):
        changed = self.engine.diff_from_snapshot()
        self.render_results()
        self.log(f"-> Sau click: {len(changed)} biến RAM thay đổi.")

    def _poll_loop(self):
        if self.target_hwnd and self.engine.h_process:
            if not user32.IsWindow(self.target_hwnd):
                self.lbl_attached.config(
                    text="Cửa sổ tiến trình đã đóng. Hãy bấm 'Làm mới' để chọn lại.",
                    fg="#f87171"
                )
                self.target_hwnd = None
                self.engine.close()
            else:
                lbutton_down = bool(user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000)
                if lbutton_down and not self.prev_lbutton_down:
                    # Chỉ xử lý khi cửa sổ đang được focus chính là cửa sổ mục tiêu
                    fg_hwnd = user32.GetForegroundWindow()
                    fg_pid = wintypes.DWORD()
                    user32.GetWindowThreadProcessId(fg_hwnd, ctypes.byref(fg_pid))

                    if fg_pid.value == self.target_pid:
                        rect = wintypes.RECT()
                        user32.GetClientRect(self.target_hwnd, ctypes.byref(rect))
                        cw, ch = rect.right, rect.bottom

                        pt = POINT()
                        user32.GetCursorPos(ctypes.byref(pt))
                        user32.ScreenToClient(self.target_hwnd, ctypes.byref(pt))

                        if 0 <= pt.x <= cw and 0 <= pt.y <= ch:
                            if self.auto_click_diff_var.get():
                                self.engine.capture_snapshot()
                            self._handle_target_click(pt.x, pt.y, cw, ch)

                self.prev_lbutton_down = lbutton_down
                self._update_watch_table()

        self.root.after(30, self._poll_loop)


if __name__ == "__main__":
    root = tk.Tk()
    app = ProcessInspectorGUI(root)
    root.mainloop()