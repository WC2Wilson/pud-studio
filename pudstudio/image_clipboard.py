"""Publish real PNG and Windows DIB image data to the system clipboard."""
from __future__ import annotations
import ctypes
from ctypes import wintypes
from io import BytesIO
import sys
import time

def image_payloads(image):
    # PNG preserves exact pixels. CF_DIB supports older Windows image editors.
    rgb = image if image.mode == "RGB" else image.convert("RGB")
    with BytesIO() as stream:
        rgb.save(stream, format="PNG")
        png = stream.getvalue()
    with BytesIO() as stream:
        rgb.save(stream, format="BMP")
        # A clipboard DIB omits the 14-byte BMP file header.
        stream.seek(14)
        dib = stream.read()
    return png, dib

def copy_image(image, hwnd):
    if sys.platform != "win32":
        raise OSError("Image clipboard export is available on Windows.")
    user = ctypes.WinDLL("user32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    def bind(dll, name, args, result):
        fn = getattr(dll, name)
        fn.argtypes = args
        fn.restype = result
        return fn
    handle = wintypes.HANDLE
    alloc = bind(kernel,"GlobalAlloc",[wintypes.UINT,ctypes.c_size_t],handle)
    lock = bind(kernel,"GlobalLock",[handle],ctypes.c_void_p)
    unlock = bind(kernel,"GlobalUnlock",[handle],wintypes.BOOL)
    free = bind(kernel,"GlobalFree",[handle],handle)
    register = bind(user,"RegisterClipboardFormatW",[wintypes.LPCWSTR],wintypes.UINT)
    open_clip = bind(user,"OpenClipboard",[wintypes.HWND],wintypes.BOOL)
    empty = bind(user,"EmptyClipboard",[],wintypes.BOOL)
    set_data = bind(user,"SetClipboardData",[wintypes.UINT,handle],handle)
    close = bind(user,"CloseClipboard",[],wintypes.BOOL)
    def fail(message):
        return OSError(ctypes.get_last_error(),message)
    png_format = register("PNG")
    if not png_format:
        raise fail("Could not register PNG clipboard format.")
    png,dib = image_payloads(image)
    pending = []
    opened = False
    try:
        # Prepare both movable blocks before clearing the user's clipboard.
        for fmt,data in ((png_format,png),(8,dib)):
            h = alloc(0x0002,len(data))  # GMEM_MOVEABLE
            if not h:
                raise fail("Not enough memory to copy the full map.")
            pending.append([fmt,h])
            ptr = lock(h)
            if not ptr:
                raise fail("Could not lock clipboard memory.")
            try:
                ctypes.memmove(ptr,data,len(data))
            finally:
                unlock(h)
        del png,dib,data
        for attempt in range(12):
            if open_clip(hwnd):
                opened = True
                break
            time.sleep(0.025)
        if not opened:
            raise fail("Clipboard is busy. Please try again.")
        if not empty():
            raise fail("Could not clear the clipboard.")
        published = []
        for item in pending:
            fmt,h=item
            if set_data(fmt,h):
                item[1]=None  # Windows owns the block now.
                published.append(fmt)
        if not published:
            raise fail("Could not publish the map image.")
        return tuple("PNG" if f==png_format else "DIB" for f in published)
    finally:
        if opened:
            close()
        for _,h in pending:
            if h:
                free(h)
