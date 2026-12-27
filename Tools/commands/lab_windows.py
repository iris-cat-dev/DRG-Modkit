"""Identify a live Win64 process by image + creation FILETIME, not PID alone."""
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import struct
import zlib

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
    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data))

    # A top-down 32-bit BI_RGB DIB is BGRX, not RGBA. Do not export its padding byte.
    data = bytearray()
    stride = width * 4
    for offset in range(0, len(pixels), stride):
        row = pixels[offset:offset + stride]
        rgb = bytearray(width * 3)
        rgb[0::3], rgb[1::3], rgb[2::3] = row[2::4], row[1::4], row[0::4]
        data.append(0)
        data.extend(rgb)
    check(any(data), '窗口只返回黑屏，改用窗口模式并恢复前台，未保存截图。')
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)) +
            chunk(b'IDAT', zlib.compress(data, 4)) + chunk(b'IEND', b''))


def screenshot(pid, created, exe):
    user, gdi = c.WinDLL('user32'), c.WinDLL('gdi32')
    api(user, 'SetProcessDPIAware', w.BOOL)()
    hwnd = api(user, 'GetForegroundWindow', w.HWND)()
    owner = w.DWORD()
    owner_of = api(user, 'GetWindowThreadProcessId', w.DWORD, w.HWND, c.POINTER(w.DWORD))

    def verify():
        check(hwnd and owner_of(hwnd, c.byref(owner)) and owner.value == pid and
              process_created(pid, exe) == created, '前台不是本次实验窗口。请切到游戏后再捕获。')

    verify()
    rect = w.RECT()
    check(api(user, 'GetClientRect', w.BOOL, w.HWND, c.POINTER(w.RECT))(hwnd, c.byref(rect)) and
          not api(user, 'IsIconic', w.BOOL, w.HWND)(hwnd), '目标窗口不可见。')
    width, height = rect.right, rect.bottom
    check(0 < width * height <= 8192 * 8192, '窗口尺寸无效。')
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
        verify()
        return png(width, height, c.string_at(bits, width * height * 4))
    finally:
        if previous:
            select(dc, previous)
        if bitmap:
            api(gdi, 'DeleteObject', w.BOOL, w.HANDLE)(bitmap)
        api(gdi, 'DeleteDC', w.BOOL, w.HDC)(dc)
