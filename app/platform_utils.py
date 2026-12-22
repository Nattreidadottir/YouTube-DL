"""平台差异层：单实例、进程清理、窗口激活、路径与外观。"""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

IS_WIN = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"
APP_NAME = "YouTube-DL"

_MUTEX_HANDLE = None
_JOB_HANDLE = None


# ------------------------------------------------------------------ 基础路径
def support_dir() -> Path:
    if IS_WIN:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / APP_NAME
    return Path.home() / "Library" / "Application Support" / APP_NAME


def default_out_dir() -> Path:
    return Path.home() / "Downloads" / APP_NAME


def log_path() -> Path:
    if IS_WIN:
        return support_dir() / "app.log"
    return Path.home() / "Library" / "Logs" / f"{APP_NAME}.log"


# ------------------------------------------------------------------ 进程准备
def prepare_process():
    """在创建 Tk 之前调用：Windows 下启用高 DPI 与任务栏标识。"""
    if not IS_WIN:
        return
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        # PER_MONITOR_AWARE_V2
        if not user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            try:
                shcore = ctypes.WinDLL("shcore", use_last_error=True)
                shcore.SetProcessDpiAwareness(1)
            except Exception:
                pass
    except Exception:
        pass
    try:
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        shell32.SetCurrentProcessExplicitAppUserModelID.argtypes = [ctypes.c_wchar_p]
        shell32.SetCurrentProcessExplicitAppUserModelID("com.local.ytdl.h265")
    except Exception:
        pass


def apply_dark_titlebar(root):
    if not IS_WIN:
        return
    try:
        root.update_idletasks()
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        dwm = ctypes.WinDLL("dwmapi", use_last_error=True)
        user32.GetParent.argtypes = [wintypes.HWND]
        user32.GetParent.restype = wintypes.HWND
        hwnd = user32.GetParent(wintypes.HWND(root.winfo_id()))
        if not hwnd:
            return
        dwm.DwmSetWindowAttribute.argtypes = [
            wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD
        ]
        value = ctypes.c_int(1)
        for attr in (20, 19):  # Win11 / Win10 1809+
            if dwm.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)
            ) == 0:
                break
    except Exception:
        pass


def ui_font(_root=None) -> str:
    """界面字体族（Qt 版：通过 QFontDatabase 查询系统已安装字体）。"""
    try:
        from PySide6.QtGui import QFontDatabase

        families = set(QFontDatabase.families())
    except Exception:
        families = set()
    if IS_WIN:
        for name in ("Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI"):
            if name in families:
                return name
        return "Microsoft YaHei UI"
    for name in ("PingFang SC", "Helvetica Neue", "Helvetica"):
        if name in families:
            return name
    return "Helvetica"


# ------------------------------------------------------------------ 单实例
class InstanceLock:
    def __init__(self, ok: bool, pid: int = 0, handle=None):
        self.ok = ok
        self.pid = pid
        self.handle = handle


def _read_pid(path: Path) -> int:
    try:
        return int(path.read_text("utf-8").strip() or 0)
    except Exception:
        return 0


def _write_pid(path: Path, pid: int):
    try:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(str(pid), "utf-8")
        os.replace(tmp, path)
    except Exception:
        pass


def acquire_instance() -> InstanceLock:
    global _MUTEX_HANDLE
    supp = support_dir()
    supp.mkdir(parents=True, exist_ok=True)
    if IS_WIN:
        try:
            from ctypes import wintypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
            kernel32.CreateMutexW.restype = ctypes.c_void_p
            handle = kernel32.CreateMutexW(None, False, "Local\\YouTubeDL.H265.SingleInstance")
            err = ctypes.get_last_error()
            _MUTEX_HANDLE = handle
            if err == 183:  # ERROR_ALREADY_EXISTS
                return InstanceLock(False, _read_pid(supp / "instance.pid"), handle)
            _write_pid(supp / "instance.pid", os.getpid())
            return InstanceLock(True, os.getpid(), handle)
        except Exception:
            # 极端情况下退回“仅检查 pid 文件”，避免直接无法启动
            pid = _read_pid(supp / "instance.pid")
            if pid and _pid_alive(pid):
                return InstanceLock(False, pid, None)
            _write_pid(supp / "instance.pid", os.getpid())
            return InstanceLock(True, os.getpid(), None)

    import fcntl

    lock_path = supp / "instance.lock"
    fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        pid = 0
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            pid = int(os.read(fd, 32).decode().strip() or 0)
        except Exception:
            pass
        os.close(fd)
        return InstanceLock(False, pid, None)
    os.ftruncate(fd, 0)
    os.write(fd, str(os.getpid()).encode())
    os.fsync(fd)
    return InstanceLock(True, os.getpid(), fd)


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if IS_WIN:
        try:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.OpenProcess.restype = ctypes.c_void_p
            kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
            kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            h = kernel32.OpenProcess(0x1000, False, int(pid))
            if h:
                kernel32.CloseHandle(h)
                return True
        except Exception:
            pass
        return False
    try:
        os.kill(pid, 0)
        return True
    except Exception:
        return False


# ------------------------------------------------------------------ 激活已有窗口
def activate_instance(pid: int):
    if IS_WIN:
        if _activate_window_win(pid):
            return
        _message_box("视频转 H.265", "已有窗口在运行，请在任务栏中切换。")
        return

    if pid:
        _run_quiet([
            "osascript", "-e",
            f'tell application "System Events" to set frontmost of '
            f'(first process whose unix id is {pid}) to true',
        ], timeout=1.2)
    _run_quiet(["osascript", "-e", 'tell application id "com.local.ytdl.h265" to activate'], timeout=1.2)
    _notify_mac("已有窗口在运行，已切换到现有实例。")


def _run_quiet(cmd: list[str], timeout: float = 2.0):
    """运行辅助命令并严格限时：DEVNULL + 独立进程组，超时整组 SIGKILL。

    不能用 subprocess.run(capture_output=True, timeout=...)：当 osascript 触发系统权限
    对话框（如 System Events 自动化授权）或子进程继承管道时，kill 掉 osascript 之后
    communicate() 仍会等待管道 EOF，第二实例会永久挂起。DEVNULL 没有管道，超时后整组杀即可返回。
    """
    proc = None
    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=_no_window_flag(),
            start_new_session=not IS_WIN,
        )
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            if proc is not None:
                if not IS_WIN:
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                else:
                    proc.kill()
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        try:
            if proc is not None:
                proc.wait(timeout=0.3)
        except Exception:
            pass
    except Exception:
        pass
    finally:
        if proc is not None and proc.poll() is None:
            try:
                if not IS_WIN:
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                else:
                    proc.kill()
            except Exception:
                pass


def _notify_mac(text: str):
    _run_quiet([
        "osascript", "-e",
        f'display notification "{text}" with title "视频下载器"',
    ], timeout=1.0)


def _activate_window_win(pid: int) -> bool:
    try:
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.IsWindowVisible.restype = wintypes.BOOL
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        found = {"hwnd": 0}

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def enum_proc(hwnd, lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            wpid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
            if wpid.value == pid:
                found["hwnd"] = hwnd
                return False
            return True

        user32.EnumWindows(enum_proc, 0)
        hwnd = found["hwnd"]
        if not hwnd:
            return False
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)
        return True
    except Exception:
        return False


def _message_box(title: str, text: str):
    if IS_WIN:
        try:
            from ctypes import wintypes

            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR,
                                           wintypes.LPCWSTR, wintypes.UINT]
            user32.MessageBoxW(0, text, title, 0x40)
            return
        except Exception:
            pass
    _notify_mac(text)


# ------------------------------------------------------------------ 子进程
def _no_window_flag() -> int:
    return 0x08000000 if IS_WIN else 0  # CREATE_NO_WINDOW


def popen_kwargs() -> dict:
    if IS_WIN:
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0  # SW_HIDE
        return {
            "creationflags": 0x08000000 | 0x00000200,  # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
            "startupinfo": si,
        }
    return {"start_new_session": True}


def process_guard_init():
    """Windows：Job Object 保证应用退出时内核顺带杀掉所有子进程。"""
    global _JOB_HANDLE
    if not IS_WIN:
        return
    try:
        from ctypes import wintypes

        class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_longlong),
                ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class IO_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("ReadOperationCount", ctypes.c_ulonglong),
                ("WriteOperationCount", ctypes.c_ulonglong),
                ("OtherOperationCount", ctypes.c_ulonglong),
                ("ReadTransferCount", ctypes.c_ulonglong),
                ("WriteTransferCount", ctypes.c_ulonglong),
                ("OtherTransferCount", ctypes.c_ulonglong),
            ]

        class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateJobObjectW.restype = ctypes.c_void_p
        kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
        kernel32.SetInformationJobObject.argtypes = [
            ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32
        ]
        kernel32.SetInformationJobObject.restype = ctypes.c_int
        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return
        info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
        if kernel32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            _JOB_HANDLE = job
    except Exception:
        _JOB_HANDLE = None


def assign_process(proc):
    if not IS_WIN or not _JOB_HANDLE:
        return
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        kernel32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        h = kernel32.OpenProcess(0x0101, False, int(proc.pid))  # SET_QUOTA | TERMINATE
        if h:
            kernel32.AssignProcessToJobObject(_JOB_HANDLE, h)
            kernel32.CloseHandle(h)
    except Exception:
        pass


def terminate_process(proc, force: bool = False):
    if proc is None:
        return
    if IS_WIN:
        terminate_pid(proc.pid)
        try:
            proc.wait(timeout=2)
        except Exception:
            pass
        return
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM if not force else signal.SIGKILL)
    except Exception:
        try:
            proc.terminate()
        except Exception:
            return
    if force:
        return
    try:
        proc.wait(timeout=2.0)
    except Exception:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except Exception:
            pass


def terminate_pid(pid: int):
    if pid <= 0:
        return
    if IS_WIN:
        try:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                capture_output=True, timeout=8, creationflags=0x08000000,
            )
        except Exception:
            pass
        return
    try:
        if os.getpgid(pid) == pid:
            os.killpg(pid, signal.SIGKILL)
        else:
            os.kill(pid, signal.SIGKILL)
    except Exception:
        try:
            os.kill(pid, signal.SIGKILL)
        except Exception:
            pass


def pid_executable(pid: int) -> str:
    if pid <= 0:
        return ""
    if IS_WIN:
        try:
            from ctypes import wintypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.OpenProcess.restype = ctypes.c_void_p
            kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
            kernel32.QueryFullProcessImageNameW.argtypes = [
                ctypes.c_void_p, ctypes.c_uint32, ctypes.c_wchar_p, ctypes.POINTER(wintypes.DWORD)
            ]
            kernel32.QueryFullProcessImageNameW.restype = ctypes.c_int
            kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            h = kernel32.OpenProcess(0x1000, False, int(pid))  # QUERY_LIMITED_INFORMATION
            if not h:
                return ""
            try:
                size = wintypes.DWORD(1024)
                buf = ctypes.create_unicode_buffer(1024)
                if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                    return buf.value
                return ""
            finally:
                kernel32.CloseHandle(h)
        except Exception:
            return ""

    lib = _libproc()
    if not lib:
        return ""
    buf = ctypes.create_string_buffer(4096)
    try:
        if lib.proc_pidpath(int(pid), buf, ctypes.sizeof(buf)) <= 0:
            return ""
        return buf.value.decode("utf-8", "replace")
    except Exception:
        return ""


_LIBPROC = None


def _libproc():
    global _LIBPROC
    if _LIBPROC is None:
        try:
            _LIBPROC = ctypes.CDLL(ctypes.util.find_library("proc") or "/usr/lib/libproc.dylib")
            _LIBPROC.proc_pidpath.restype = ctypes.c_int
        except Exception:
            _LIBPROC = False
    return _LIBPROC


# ------------------------------------------------------------------ 文件/界面
def reveal(path: Path):
    path = Path(path)
    if not path.exists():
        path = path.parent
    if IS_WIN:
        try:
            subprocess.Popen(["explorer", f"/select,{path}"], creationflags=0x08000000)
        except Exception:
            try:
                os.startfile(str(path.parent))
            except Exception:
                pass
        return
    try:
        subprocess.Popen(["open", "-R", str(path)])
    except Exception:
        pass


def open_path(path: Path):
    if IS_WIN:
        try:
            os.startfile(str(path))
        except Exception:
            pass
    else:
        try:
            subprocess.Popen(["open", str(path)])
        except Exception:
            pass


# ------------------------------------------------------------------ 可访问性偏好（Liquid Glass 规范）
_ACCESS_CACHE: dict[str, bool] = {}


def _defaults_bool(key: str) -> bool:
    """读取 macOS 通用辅助功能偏好（defaults read com.apple.universalaccess <key>）。"""
    try:
        out = subprocess.run(
            ["defaults", "read", "com.apple.universalaccess", key],
            capture_output=True, text=True, timeout=1.5,
        ).stdout.strip().lower()
        return out in ("1", "true", "yes")
    except Exception:
        return False


def _spi_flag(action: int, default: bool = False) -> bool:
    try:
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        val = wintypes.BOOL(0)
        if user32.SystemParametersInfoW(action, 0, ctypes.byref(val), 0):
            return bool(val.value)
    except Exception:
        pass
    return default


def prefers_reduced_motion() -> bool:
    """系统“降低动态效果”：应关闭弹性/回弹/位移动画，改用即时或淡入反馈。"""
    if "motion" in _ACCESS_CACHE:
        return _ACCESS_CACHE["motion"]
    val = False
    if IS_MAC:
        val = _defaults_bool("reduceMotion")
    elif IS_WIN:
        # SPI_GETCLIENTAREAANIMATION：为 0 表示关闭了窗口动画
        val = not _spi_flag(0x1042, True)
    _ACCESS_CACHE["motion"] = val
    return val


def prefers_reduced_transparency() -> bool:
    """系统“降低透明度”：玻璃应更磨砂、更不透明。"""
    if "transparency" in _ACCESS_CACHE:
        return _ACCESS_CACHE["transparency"]
    val = False
    if IS_MAC:
        val = _defaults_bool("reduceTransparency")
    elif IS_WIN:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
                v, _ = winreg.QueryValueEx(k, "EnableTransparency")
                val = int(v) == 0
        except Exception:
            val = False
    _ACCESS_CACHE["transparency"] = val
    return val


def prefers_increase_contrast() -> bool:
    if "contrast" in _ACCESS_CACHE:
        return _ACCESS_CACHE["contrast"]
    val = False
    if IS_MAC:
        val = _defaults_bool("increaseContrast")
    elif IS_WIN:
        try:
            from ctypes import wintypes

            class HIGHCONTRASTW(ctypes.Structure):
                _fields_ = [("cbSize", wintypes.UINT), ("dwFlags", wintypes.DWORD),
                            ("lpszDefaultScheme", wintypes.LPWSTR)]

            hc = HIGHCONTRASTW()
            hc.cbSize = ctypes.sizeof(hc)
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            if user32.SystemParametersInfoW(0x0042, ctypes.sizeof(hc), ctypes.byref(hc), 0):
                val = bool(hc.dwFlags & 1)  # HCF_HIGHCONTRASTON
        except Exception:
            val = False
    _ACCESS_CACHE["contrast"] = val
    return val



# ------------------------------------------------------------------ 原生透明/玻璃背景（Qt 窗口）
def _mac_attach_glass(window, radius: float = 32.0):
    """macOS：把窗口内容视图包进 NSGlassEffectView（macOS 26+/27 原生液态玻璃）。

    返回生效的实现名称："nsglass" / "nsvisual" / "none"。
    说明：Qt 的 QNSView 先作为 contentView 存在，这里把它移入玻璃视图的 contentView，
    并把玻璃视图放进一个新的 container 作为 NSWindow.contentView；随后恢复原窗口 frame，
    否则 QCocoaWindow 会把窗口挪到 (0, -height)。窗口外观设为 DarkAqua，让玻璃呈深色
    磨砂（白字可读）；effectIsInteractive 让玻璃响应点击产生系统级光效。
    """
    try:
        import objc  # type: ignore
        import AppKit  # type: ignore
    except Exception:
        return "none"
    try:
        wid = int(window.winId())
        view = objc.objc_object(c_void_p=wid)
        nswin = view.window()
        if nswin is None:
            return "none"
        try:
            nswin.setAppearance_(AppKit.NSAppearance.appearanceNamed_("NSAppearanceNameDarkAqua"))
        except Exception:
            pass
        content = nswin.contentView()
        saved_frame = nswin.frame()
        try:
            qt_pos = window.pos()
        except Exception:
            qt_pos = None
        superview = content.superview()
        container = AppKit.NSView.alloc().initWithFrame_(content.frame())
        # NSViewWidthSizable=2, NSViewHeightSizable=16
        container.setAutoresizingMask_(2 | 16)
        content.removeFromSuperview()
        glass_cls = getattr(AppKit, "NSGlassEffectView", None)
        kind = "none"
        if glass_cls is not None:
            bg = glass_cls.alloc().initWithFrame_(container.bounds())
            try:
                bg.setStyle_(0)  # NSGlassEffectViewStyleRegular
            except Exception:
                pass
            try:
                bg.setCornerRadius_(float(radius))
            except Exception:
                pass
            try:
                bg.setEffectIsInteractive_(True)
            except Exception:
                pass
            try:
                bg.setAutoresizingMask_(2 | 16 | 1 | 4)  # width|height|minX|minY
            except Exception:
                pass
            container.addSubview_(bg)
            try:
                bg.setContentView_(content)
            except Exception:
                container.addSubview_(content)
            content.setFrame_(container.bounds())
            content.setAutoresizingMask_(2 | 16 | 1 | 4)
            kind = "nsglass"
            window._backdrop_view = bg
        else:
            ve = AppKit.NSVisualEffectView.alloc().initWithFrame_(container.bounds())
            try:
                ve.setMaterial_(AppKit.NSVisualEffectMaterialHUDWindow)
            except Exception:
                pass
            try:
                ve.setBlendingMode_(AppKit.NSVisualEffectBlendingModeBehindWindow)
            except Exception:
                pass
            try:
                ve.setState_(AppKit.NSVisualEffectStateActive)
            except Exception:
                pass
            for obj in (ve,):
                try:
                    obj.setWantsLayer_(True)
                    obj.layer().setCornerRadius_(float(radius))
                    obj.layer().setMasksToBounds_(True)
                except Exception:
                    pass
            ve.setAutoresizingMask_(2 | 16 | 1 | 4)
            container.addSubview_(ve)
            container.addSubview_(content)
            content.setFrame_(container.bounds())
            content.setAutoresizingMask_(2 | 16 | 1 | 4)
            kind = "nsvisual"
            window._backdrop_view = ve
        if superview is not None:
            pass
        nswin.setContentView_(container)
        try:
            nswin.setFrame_display_(saved_frame, True)
        except Exception:
            pass
        try:
            container.setFrame_(nswin.contentView().bounds())
        except Exception:
            pass
        # 必须关闭原生窗口阴影：macOS 会给无边框透明窗口的阴影沿内容轮廓（含 32pt 圆角）
        # 合成一条 1px 的近黑描边，在浅色背景/圆角处非常明显（v1.3.0 已知瑕疵）。
        # 关闭后边缘改由 NSGlassEffectView 自带的高光棱线界定，画面干净；屏幕截图已对照验证。
        try:
            nswin.setHasShadow_(False)
        except Exception:
            pass
        nswin.orderFrontRegardless()
        # 关键：替换 contentView 会让 Qt 缓存的窗口位置错乱（真实 NSWindow frame 仍正确，
        # 但 Qt 认为窗口在 (0,-height)，winfo_rootx/弹窗定位/拖动全部偏移）。让 Qt 重新
        # 应用一次原位置，使 QCocoaWindow 的几何缓存与 NSWindow 同步。
        if qt_pos is not None:
            try:
                window.move(int(qt_pos.x()), int(qt_pos.y()))
            except Exception:
                pass
        try:
            AppKit.NSApp.activateIgnoringOtherApps_(True)
        except Exception:
            pass
        window._backdrop_kind = kind
        return kind
    except Exception:
        try:
            window._backdrop_kind = "none"
        except Exception:
            pass
        return "none"


def _win_attach_acrylic(window):
    """Windows：Qt 透明窗口 + SetWindowCompositionAttribute 亚克力模糊（Win10 1803+）。

    失败/不支持时返回 "none"：窗口仍是逐像素透明（桌面可见，仅无模糊）。
    """
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        hwnd = int(window.winId())
        parent = user32.GetParent(wintypes.HWND(hwnd))
        target = parent or hwnd

        class ACCENTPOLICY(ctypes.Structure):
            _fields_ = [
                ("AccentState", ctypes.c_int),
                ("AccentFlags", ctypes.c_int),
                ("GradientColor", ctypes.c_uint),
                ("AnimationId", ctypes.c_int),
            ]

        class WINCOMPATTRDATA(ctypes.Structure):
            _fields_ = [
                ("Attribute", ctypes.c_int),
                ("Data", ctypes.c_void_p),
                ("SizeOfData", ctypes.c_size_t),
            ]

        accent = ACCENTPOLICY()
        accent.AccentState = 4  # ACCENT_ENABLE_ACRYLICBLURBEHIND
        accent.AccentFlags = 2
        # ABGR：深色染 (10,16,30) + 不透明度 0xCC
        accent.GradientColor = 0xCC1E100A
        data = WINCOMPATTRDATA()
        data.Attribute = 19  # WCA_ACCENT_POLICY
        data.Data = ctypes.cast(ctypes.pointer(accent), ctypes.c_void_p)
        data.SizeOfData = ctypes.sizeof(accent)
        fn = getattr(user32, "SetWindowCompositionAttribute", None)
        if fn is not None:
            fn.argtypes = [wintypes.HWND, ctypes.POINTER(WINCOMPATTRDATA)]
            fn.restype = wintypes.BOOL
            ok = fn(wintypes.HWND(target), ctypes.byref(data))
            window._backdrop_kind = "win_acrylic" if ok else "none"
            return window._backdrop_kind
    except Exception:
        pass
    try:
        window._backdrop_kind = "none"
    except Exception:
        pass
    return "none"


def apply_window_backdrop(window, radius: float = 32.0) -> str:
    """给 Qt 顶层窗口挂上原生玻璃/亚克力背景；返回生效方式。"""
    if IS_MAC:
        return _mac_attach_glass(window, radius)
    if IS_WIN:
        return _win_attach_acrylic(window)
    return "none"


def set_backdrop_visible(window, visible: bool):
    """降低透明度模式下临时隐藏原生玻璃（底层改画不透明深色底）。"""
    try:
        view = getattr(window, "_backdrop_view", None)
        if view is not None:
            view.setHidden_(not visible)
    except Exception:
        pass


def move_window(window, x: int, y: int):
    """移动无边框顶层窗口到屏幕坐标 (x, y)（逻辑像素，左上角原点）。

    macOS 上包裹 NSGlassEffectView 后 Qt 的 QCocoaWindow 几何缓存不再可靠（window.move() 无效），
    这里直接改 NSWindow.frame（Cocoa 原点在左下，需要换算 y）；拖动窗口时 Qt 的 mapToGlobal /
    winfo_rootx 仍能正确反映真实位置。其他平台走 Qt 的 move()。
    """
    if IS_MAC:
        try:
            import objc  # type: ignore
            import AppKit  # type: ignore

            view = objc.objc_object(c_void_p=int(window.winId()))
            nsw = view.window()
            if nsw is None:
                return
            screens = AppKit.NSScreen.screens()
            # NSWindow.frame 以主屏左下为原点：换算 y 必须用主屏高度（不是当前所在屏的高度）
            if screens:
                screen_h = float(screens[0].frame().size.height)
            else:
                screen_h = float((nsw.screen() or AppKit.NSScreen.mainScreen()).frame().size.height)
            frame = nsw.frame()
            frame.origin.x = float(x)
            frame.origin.y = screen_h - float(y) - float(frame.size.height)
            nsw.setFrame_display_(frame, True)
            return
        except Exception:
            pass
    try:
        window.move(int(x), int(y))
    except Exception:
        pass


def window_visible_origin(window):
    """返回窗口左上角的屏幕逻辑坐标（不依赖 Qt 的 QWidget.pos 缓存）。"""
    try:
        return int(window.winfo_rootx()), int(window.winfo_rooty())
    except Exception:
        try:
            return int(window.x()), int(window.y())
        except Exception:
            return 0, 0
