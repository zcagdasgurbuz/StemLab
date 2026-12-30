"""Tell Explorer how to pin and reopen our Python-hosted Windows window."""
import ctypes as ct
from uuid import UUID

APP_ID = "StemLab.Desktop"
MARKER = APP_ID + ".MainWindow"
IID = UUID("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99").bytes_le  # IPropertyStore
FMTID = UUID("9f4c2855-9f79-4b39-a8d0-e1d42de1d5f3").bytes_le
COMMAND, ICON, NAME, ID = 2, 3, 4, 5


class Key(ct.Structure):
    _fields_ = [("fmtid", ct.c_ubyte * 16), ("pid", ct.c_uint32)]


class Variant(ct.Structure):
    # PROPVARIANT with VT_LPWSTR or VT_EMPTY, including the union's full size.
    _fields_ = [("vt", ct.c_ushort), ("reserved", ct.c_ushort * 3),
                ("value", ct.c_wchar_p), ("padding", ct.c_void_p)]


def properties(hwnd, values):
    store = ct.c_void_p()
    shell = ct.OleDLL("shell32")
    shell.SHGetPropertyStoreForWindow(ct.c_void_p(hwnd), IID, ct.byref(store))
    table = ct.cast(store, ct.POINTER(ct.POINTER(ct.c_void_p))).contents
    release = ct.WINFUNCTYPE(ct.c_ulong, ct.c_void_p)(table[2])
    try:
        set_value = ct.WINFUNCTYPE(ct.HRESULT, ct.c_void_p, ct.POINTER(Key), ct.POINTER(Variant))(table[6])
        for pid, text in values:
            key = Key((ct.c_ubyte * 16).from_buffer_copy(FMTID), pid)
            value = Variant()
            if text is not None:
                value.vt, value.value = 31, text
            set_value(store, ct.byref(key), ct.byref(value))
    finally:
        release(store)


def configure(window, root, testing=False):
    launcher = root / "StemLab.exe"
    if not launcher.is_file():
        return

    def attach():
        form = window.native
        hwnd = form.Handle.ToInt64()
        if not testing:
            ct.windll.user32.SetPropW(ct.c_void_p(hwnd), MARKER, ct.c_void_p(1))
        # Set the relaunch properties before the window ID, which notifies Explorer.
        values = [(COMMAND, f'"{launcher}"'), (ICON, str(root / "frontend/StemLab.ico") + ",0"),
                  (NAME, "StemLab"), (ID, APP_ID)]
        properties(hwnd, values)

        def clear(sender, event):
            properties(hwnd, [(pid, None) for pid, _ in reversed(values)])

        form.FormClosed += clear

    window.events.before_show += attach
