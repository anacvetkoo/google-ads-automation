"""Odjemalec tehničnega pregleda za gRPC strežnik."""
from time import monotonic, sleep

import pywintypes
import win32con
import win32file
import winerror

from pipe_protokol import IME_CEVI, poslji_json, prejmi_json, zapri_rocaj


def preveri_prek_cevi(podatki, ime_cevi=IME_CEVI, timeout=2.5):
    rok = monotonic() + timeout
    #če cev še ne obstaja ali je zasedena, poskusi znova znotraj istega roka
    for poskus in range(12):
        if monotonic() >= rok:
            return None
        try:
            cev = win32file.CreateFile(
                ime_cevi, win32con.GENERIC_READ | win32con.GENERIC_WRITE,
                0, None, win32con.OPEN_EXISTING, win32con.FILE_FLAG_OVERLAPPED, None,
            )
            break
        except pywintypes.error as napaka:
            if napaka.winerror not in (winerror.ERROR_FILE_NOT_FOUND, winerror.ERROR_PIPE_BUSY):
                return None
            preostanek = rok - monotonic()
            if preostanek <= 0 or poskus == 11:
                return None
            sleep(min(0.23, preostanek))

    try:
        with zapri_rocaj(cev):
            poslji_json(cev, podatki, rok)
            rezultat = prejmi_json(cev, rok)
        if not isinstance(rezultat, dict):
            return None
        napake = rezultat.get("napake")
        if isinstance(napake, list) and all(isinstance(n, str) for n in napake):
            if rezultat.get("ustrezen") is (not napake):
                return rezultat
    except (pywintypes.error, OSError, EOFError, ValueError, RecursionError):
        pass
    return None
