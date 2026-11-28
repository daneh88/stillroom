"""Read a thumbnail using Windows' installed Shell thumbnail providers."""

import ctypes as c
from ctypes import wintypes as w
from uuid import UUID
import pythoncom
from PIL import Image


class Bitmap(c.Structure):
    _fields_ = [
        ("type", w.LONG),
        ("width", w.LONG),
        ("height", w.LONG),
        ("row_bytes", w.LONG),
        ("planes", w.WORD),
        ("depth", w.WORD),
        ("bits", c.c_void_p),
    ]


class InfoHeader(c.Structure):
    _fields_ = [
        ("size", w.DWORD),
        ("width", w.LONG),
        ("height", w.LONG),
        ("planes", w.WORD),
        ("depth", w.WORD),
        ("compression", w.DWORD),
        ("image_size", w.DWORD),
        ("xppm", w.LONG),
        ("yppm", w.LONG),
        ("colours", w.DWORD),
        ("important", w.DWORD),
    ]


def thumbnail(path):
    shell = c.WinDLL("shell32")
    gdi = c.WinDLL("gdi32")
    create = shell.SHCreateItemFromParsingName
    create.argtypes = [w.LPCWSTR, c.c_void_p, c.c_void_p, c.POINTER(c.c_void_p)]
    iid = (c.c_byte * 16).from_buffer_copy(UUID("bcc18b79-ba16-442f-80c4-8a59c30c463b").bytes_le)
    factory = c.c_void_p()
    pythoncom.CoInitialize()
    try:
        if create(str(path), None, c.byref(iid), c.byref(factory)) != 0:
            return None
        vtable = c.cast(factory, c.POINTER(c.POINTER(c.c_void_p))).contents
        get_image = c.WINFUNCTYPE(w.LONG, c.c_void_p, w.SIZE, w.DWORD, c.POINTER(w.HBITMAP))(
            vtable[3]
        )
        try:
            bitmap = w.HBITMAP()
            if get_image(factory, w.SIZE(1024, 1024), 8, c.byref(bitmap)) != 0:
                return None
            try:
                return bitmap_image(gdi, bitmap)
            finally:
                gdi.DeleteObject(bitmap)
        finally:
            c.WINFUNCTYPE(w.ULONG, c.c_void_p)(vtable[2])(factory)
    finally:
        pythoncom.CoUninitialize()


def bitmap_image(gdi, handle):
    dimensions = Bitmap()
    if not gdi.GetObjectW(handle, c.sizeof(dimensions), c.byref(dimensions)):
        return None
    width, height = dimensions.width, dimensions.height
    if not 0 < width <= 1024 or not 0 < height <= 1024:
        return None
    header = InfoHeader(
        c.sizeof(InfoHeader), width, -height, 1, 32, 0, width * height * 4, 0, 0, 0, 0
    )
    pixels = c.create_string_buffer(width * height * 4)
    gdi.CreateCompatibleDC.restype = w.HDC
    dc = w.HDC(gdi.CreateCompatibleDC(None))
    try:
        if gdi.GetDIBits(dc, handle, 0, height, pixels, c.byref(header), 0) != height:
            return None
        return Image.frombytes("RGB", (width, height), pixels.raw, "raw", "BGRX")
    finally:
        gdi.DeleteDC(dc)
