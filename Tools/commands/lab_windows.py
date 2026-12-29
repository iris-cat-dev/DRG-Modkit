"""Identify a live Win64 process by image + creation FILETIME, not PID alone."""
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import struct
import time

from commands import lab_pixels
from commands.lab_files import check, safe


def api(dll, name, result, *args):
    fn = getattr(dll, name)
    fn.argtypes = args
    fn.restype = result
    return fn


def process_created(pid, exe):
    kernel = c.WinDLL('kernel32', use_last_error=True)
    handle = api(kernel, 'OpenProcess', w.HANDLE, w.DWORD, w.BOOL, w.DWORD)(0x101000, False, pid)
    if not handle:
        raise c.WinError(c.get_last_error())
    try:
        image = c.create_unicode_buffer(32768)
        length = w.DWORD(len(image))
        query = api(kernel, 'QueryFullProcessImageNameW', w.BOOL, w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD))
        get_times = api(kernel, 'GetProcessTimes', w.BOOL, w.HANDLE, *([c.POINTER(w.FILETIME)] * 4))
        times = [w.FILETIME() for _ in range(4)]
        if not query(handle, 0, image, c.byref(length)) or not get_times(handle, *(c.byref(t) for t in times)):
            raise c.WinError(c.get_last_error())
        check(safe(Path(image.value)) == exe and
              api(kernel, 'WaitForSingleObject', w.DWORD, w.HANDLE, w.DWORD)(handle, 0) == 258,
              '目标进程已退出或重定向到其他安装。')
        return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
    finally:
        api(kernel, 'CloseHandle', w.BOOL, w.HANDLE)(handle)


def png(width, height, pixels):
    # A top-down 32-bit BI_RGB DIB is BGRX, not RGBA. Do not export its padding byte.
    rgb = bytearray(width * height * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = pixels[2::4], pixels[1::4], pixels[0::4]
    check(any(rgb), '窗口只返回黑屏，改用窗口模式并恢复前台，未保存截图。')
    return lab_pixels.png(width, height, rgb)


KEYS = {key: ord(key) for key in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789'}
KEYS.update(SPACE=0x20, TAB=9, ENTER=13, ESCAPE=27, SHIFT=16, CTRL=17)
MOUSE = {'LEFTMOUSE': (1, 0x201), 'RIGHTMOUSE': (2, 0x204)}


def activate(pid, created, exe):
    """Opt-in, once before recording. Do not regain focus after user input or a lost window."""
    user = c.WinDLL('user32', use_last_error=True)
    api(user, 'SetProcessDPIAware', w.BOOL)()
    owner = api(user, 'GetWindowThreadProcessId', w.DWORD, w.HWND, c.POINTER(w.DWORD))
    visible = api(user, 'IsWindowVisible', w.BOOL, w.HWND)
    class_name = api(user, 'GetClassNameW', c.c_int, w.HWND, w.LPWSTR, c.c_int)
    callback = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    windows = []

    @callback
    def find(hwnd, _):
        current = w.DWORD()
        name = c.create_unicode_buffer(256)
        if (owner(hwnd, c.byref(current)) and current.value == pid and visible(hwnd) and
                class_name(hwnd, name, len(name)) and name.value == 'UnrealWindow'):
            windows.append(hwnd)
        return True

    api(user, 'EnumWindows', w.BOOL, callback, w.LPARAM)(find, 0)
    check(len(windows) == 1, '未找到本次实例的唯一 UnrealWindow，请调整 --delay。')
    hwnd = windows[0]
    front = api(user, 'GetForegroundWindow', w.HWND)
    show = api(user, 'ShowWindowAsync', w.BOOL, w.HWND, c.c_int)
    current = w.DWORD()
    for mode in (6, 9):  # SW_MINIMIZE, SW_RESTORE: only the verified game, no desktop keys.
        if mode == 6 and front() == hwnd:
            return
        check(owner(hwnd, c.byref(current)) and current.value == pid and process_created(pid, exe) == created,
              '激活前实验窗口身份发生变化。')
        show(hwnd, mode)
        time.sleep(0.35 if mode == 6 else 1.25)
    check(front() == hwnd, '无法激活本次实验窗口，请切回后使用 lab-play。')


class Window:
    """Bind once. No desktop capture, global input injection, cursor warp or focus change."""
    def __init__(self, pid, created, exe):
        self.user = user = c.WinDLL('user32', use_last_error=True)
        self.gdi = c.WinDLL('gdi32')
        self.pid, self.created, self.exe = pid, created, exe
        self.foreground = api(user, 'GetForegroundWindow', w.HWND)
        self.hwnd = self.foreground()
        self.owner_of = api(user, 'GetWindowThreadProcessId', w.DWORD, w.HWND, c.POINTER(w.DWORD))
        self.rect = api(user, 'GetClientRect', w.BOOL, w.HWND, c.POINTER(w.RECT))
        self.minimized = api(user, 'IsIconic', w.BOOL, w.HWND)
        self.visible = api(user, 'IsWindowVisible', w.BOOL, w.HWND)
        self.post = api(user, 'PostMessageW', w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
        self.scan = api(user, 'MapVirtualKeyW', w.UINT, w.UINT, w.UINT)
        self.held = {}
        self.verify()
        # PrintWindow and WM_MOUSEMOVE use the game's own logical client coordinates.
        # The recording thread must use the same context as the input thread.
        self.dpi = api(user, 'GetWindowDpiAwarenessContext', w.HANDLE, w.HWND)(self.hwnd)
        self.set_dpi = api(user, 'SetThreadDpiAwarenessContext', w.HANDLE, w.HANDLE)
        self.size = self.dimensions()

    def dimensions(self):
        previous = self.set_dpi(self.dpi)
        check(previous, '无法匹配实验窗口 DPI。')
        try:
            rect = w.RECT()
            check(self.rect(self.hwnd, c.byref(rect)) and 0 < rect.right * rect.bottom <= lab_pixels.MAX_PIXELS and
                  max(rect.right, rect.bottom) < 32768, '无法获取有效客户区尺寸。')
            return rect.right, rect.bottom
        finally:
            self.set_dpi(previous)

    def verify(self, releasing=False):
        owner = w.DWORD()
        check(self.hwnd and self.owner_of(self.hwnd, c.byref(owner)) and owner.value == self.pid and
              process_created(self.pid, self.exe) == self.created, '窗口不属于本次运行的隔离进程。')
        if not releasing:
            check(self.foreground() == self.hwnd and self.visible(self.hwnd) and not self.minimized(self.hwnd),
                  '前台不是本次实验窗口，请切回游戏。')

    def send(self, message, key, data, releasing=False):
        self.verify(releasing)
        if not self.post(self.hwnd, message, key, data):
            raise c.WinError(c.get_last_error())

    def key(self, name, down, position=None, cleanup=False):
        check((name in self.held) != down, '按键状态不匹配：' + name)
        if name in MOUSE:
            mask, message = MOUSE[name]
            flags = sum(bit for button, (bit, _) in MOUSE.items() if button in self.held)
            if down:
                check(self.dimensions() == self.size, '窗口尺寸已变化。')
                x, y = position or (0.5, 0.5)
                point = int(self.size[0] * x) | (int(self.size[1] * y) << 16)
                if position:
                    self.send(0x200, flags, point)  # WM_MOUSEMOVE to this client only
            else:
                point = self.held[name]
            self.send(message + int(not down), flags ^ mask, point, cleanup)
        else:
            point = None
            vk = KEYS[name]
            data = 1 | (self.scan(vk, 0) << 16) | (0 if down else 0xc0000000)
            self.send(0x100 if down else 0x101, vk, data, cleanup)
        if down:
            self.held[name] = point
        else:
            del self.held[name]

    def release(self):
        # Even after focus loss, send only key-up to the pinned, still-owned HWND.
        errors = []
        for name in reversed(list(self.held)):
            try:
                self.key(name, False, cleanup=True)
            except (ValueError, OSError) as error:
                errors.append('{}: {}'.format(name, error))
        check(not errors, '无法向原窗口释放按键：' + '; '.join(errors))

    def capture(self):
        self.verify()
        check(self.dimensions() == self.size, '窗口尺寸已变化。')
        previous = self.set_dpi(self.dpi)
        check(previous, '无法匹配录制 DPI。')
        try:
            pixels = _capture(self.user, self.gdi, self.hwnd, *self.size)
        finally:
            self.set_dpi(previous)
        self.verify()
        return pixels


def screenshot(pid, created, exe):
    window = Window(pid, created, exe)
    return png(*window.size, window.capture())


def _capture(user, gdi, hwnd, width, height):
    dc = api(gdi, 'CreateCompatibleDC', w.HDC, w.HDC)(None)
    check(dc, '无法创建截图 DC。')
    bitmap = previous = None
    try:
        header = struct.pack('<IiiHHIIiiII', 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
        bits = c.c_void_p()
        create = api(gdi, 'CreateDIBSection', w.HANDLE, w.HDC, c.c_void_p, w.UINT,
                     c.POINTER(c.c_void_p), w.HANDLE, w.DWORD)
        bitmap = create(dc, header, 0, c.byref(bits), None, 0)
        check(bitmap and bits.value, '创建目标位图失败。')
        select = api(gdi, 'SelectObject', w.HANDLE, w.HDC, w.HANDLE)
        previous = select(dc, bitmap)
        # PW_CLIENTONLY | PW_RENDERFULLCONTENT. Never fall back to copying the desktop.
        check(previous and api(user, 'PrintWindow', w.BOOL, w.HWND, w.HDC, w.UINT)(hwnd, dc, 3),
              'PrintWindow 失败，请使用窗口模式。')
        api(gdi, 'GdiFlush', w.BOOL)()
        return c.string_at(bits, width * height * 4)
    finally:
        if previous:
            select(dc, previous)
        if bitmap:
            api(gdi, 'DeleteObject', w.BOOL, w.HANDLE)(bitmap)
        api(gdi, 'DeleteDC', w.BOOL, w.HDC)(dc)
