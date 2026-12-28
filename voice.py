import ctypes, threading, time
from ctypes import POINTER, byref, c_int, c_uint, c_void_p, wintypes
import orca

TYPIST = "textinputhost.exe"
SCREENS = ("orca.exe", "chrome.exe", "msedge.exe")
JUST_NOW = 3
FOCUS_SETTLES = 0.15
OLD_TALK_ENDS = 0.7
STARTS = 4.0
STOPS = 1.5
CAPTURE, PRESENT, ACTIVE = 1, 1, 1
WIN, H, UP, EXTENDED = 0x5B, 0x48, 2, 1
turning = threading.Lock()


class Guid(ctypes.Structure):
    _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]


class Key(ctypes.Structure):
    _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", c_void_p)]


class Room(ctypes.Union):
    _fields_ = [("key", Key), ("size", ctypes.c_ubyte * 32)]


class Input(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("room", Room)]


def guid(text):
    g = Guid()
    ctypes.oledll.ole32.CLSIDFromString(ctypes.c_wchar_p(text), byref(g))
    return g


def method(p, slot, *types, result=ctypes.HRESULT):
    table = ctypes.cast(p, POINTER(POINTER(c_void_p))).contents
    return lambda *a: ctypes.WINFUNCTYPE(result, c_void_p, *types)(table[slot])(p, *a)


class Held:
    def __init__(self):
        self.all = []

    def __enter__(self):
        ctypes.windll.ole32.CoInitializeEx(None, 0)
        return self

    def __exit__(self, *a):
        for p in reversed(self.all):
            method(p, 2, result=ctypes.c_ulong)()
        ctypes.windll.ole32.CoUninitialize()

    def get(self, fetch):
        p = c_void_p()
        fetch(byref(p))
        self.all.append(p)
        return p


def talkers():
    pids = set()
    with Held() as held:
        make = ctypes.oledll.ole32.CoCreateInstance
        clsid, wanted = guid("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), guid("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        manager, detail = guid("{77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F}"), guid("{BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D}")
        devices = held.get(lambda out: make(byref(clsid), None, 1, byref(wanted), out))
        mics = held.get(lambda out: method(devices, 3, c_int, wintypes.DWORD, c_void_p)(CAPTURE, PRESENT, out))
        n = c_uint()
        method(mics, 3, c_void_p)(byref(n))
        for i in range(n.value):
            mic = held.get(lambda out: method(mics, 4, c_uint, c_void_p)(i, out))
            desk = held.get(lambda out: method(mic, 3, c_void_p, wintypes.DWORD, c_void_p, c_void_p)(byref(manager), 1, None, out))
            lines = held.get(lambda out: method(desk, 5, c_void_p)(out))
            m = c_int()
            method(lines, 3, c_void_p)(byref(m))
            for j in range(m.value):
                line = held.get(lambda out: method(lines, 4, c_int, c_void_p)(j, out))
                state, pid = c_int(), wintypes.DWORD()
                method(line, 3, c_void_p)(byref(state))
                if state.value == ACTIVE:
                    more = held.get(lambda out: method(line, 0, c_void_p, c_void_p)(byref(detail), out))
                    method(more, 14, c_void_p)(byref(pid))
                    pids.add(pid.value)
    return pids


def listening():
    try:
        return any(orca.program(p) == TYPIST for p in talkers())
    except OSError:
        return False


def press():
    keys = [(WIN, EXTENDED), (H, 0), (H, UP), (WIN, EXTENDED | UP)]
    row = (Input * len(keys))()
    for slot, (vk, flags) in zip(row, keys):
        slot.type = 1
        slot.room.key = Key(vk, ctypes.windll.user32.MapVirtualKeyW(vk, 0), flags, 0, None)
    return ctypes.windll.user32.SendInput(len(keys), row, ctypes.sizeof(Input)) == len(keys)


def recent_click():
    return orca.idle() < JUST_NOW and orca.in_front() in SCREENS


def until(on, seconds):
    end = time.monotonic() + seconds
    while True:
        if listening() == on:
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(0.05)


def turn(on):
    with turning:
        start = time.monotonic()
        if on:
            time.sleep(FOCUS_SETTLES)
            if listening() and not until(False, OLD_TALK_ENDS):
                return True, "was listening already"
        elif not listening():
            return False, "had stopped already"
        if not press():
            return listening(), "Windows took no key press"
        done = until(on, STARTS if on else STOPS)
        took = f"{time.monotonic() - start:.1f} s"
        return on if done else not on, f"after {took}" if done else f"NOT within {took}"
