"""Prenos enega okvirja JSON v vsako smer po Windows poimenovani cevi."""
from contextlib import contextmanager
import json
from struct import pack, unpack
from time import monotonic

import pywintypes
import win32event
import win32file
import winerror

IME_CEVI = r"\\.\pipe\google_ads_validation"
MAX_VELIKOST = 1024 * 1024


@contextmanager
def zapri_rocaj(rocaj):
    try:
        yield rocaj
    finally:
        rocaj.Close()


def izvedi_io(cev, operacija, rok):
    #dogodek in medpomnilnik ostaneta živa, dokler se operacija ne zaključi
    if rok is not None and monotonic() >= rok:
        raise TimeoutError()
    io = pywintypes.OVERLAPPED()
    with zapri_rocaj(win32event.CreateEvent(None, True, False, None)) as dogodek:
        io.hEvent = dogodek
        koda = operacija(io)
        if koda == winerror.ERROR_PIPE_CONNECTED:
            return 0
        if koda not in (0, winerror.ERROR_IO_PENDING):
            raise OSError(koda, "Operacija na cevi ni uspela.")
        if koda == winerror.ERROR_IO_PENDING:
            try:
                while True:
                    preostanek = 0.2 if rok is None else rok - monotonic()
                    if preostanek <= 0:
                        raise TimeoutError()
                    if win32event.WaitForSingleObject(dogodek, max(1, int(min(0.2, preostanek) * 1000))) == win32event.WAIT_OBJECT_0:
                        break
            except BaseException:
                #CancelIo prekliče čakajoči I/O, ki ga je začela ta nit
                win32file.CancelIo(cev)
                try:
                    win32file.GetOverlappedResult(cev, io, True)
                except pywintypes.error:
                    pass
                raise
        return win32file.GetOverlappedResult(cev, io, False)


def preberi_bajte(cev, velikost, rok):
    rezultat = bytearray()
    while len(rezultat) < velikost:
        medpomnilnik = win32file.AllocateReadBuffer(min(4096, velikost - len(rezultat)))
        stevilo = izvedi_io(cev, lambda io: win32file.ReadFile(cev, medpomnilnik, io)[0], rok)
        if not stevilo:
            raise EOFError("Povezava je bila zaprta.")
        rezultat.extend(medpomnilnik[:stevilo])
    return rezultat


def prejmi_json(cev, rok):
    #štirje bajti dolžine omogočajo branje JSON v več delih
    velikost, = unpack("!I", preberi_bajte(cev, 4, rok))
    if not 0 < velikost <= MAX_VELIKOST:
        raise ValueError("Neveljavna dolžina sporočila.")
    return json.loads(preberi_bajte(cev, velikost, rok).decode("utf-8"))


def poslji_json(cev, podatki, rok):
    vsebina = json.dumps(podatki, ensure_ascii=False).encode("utf-8")
    if len(vsebina) > MAX_VELIKOST:
        raise ValueError("Sporočilo je preveliko.")
    okvir = pack("!I", len(vsebina)) + vsebina
    stevilo = izvedi_io(cev, lambda io: win32file.WriteFile(cev, okvir, io)[0], rok)
    if stevilo != len(okvir):
        raise OSError("Pošiljanje sporočila ni bilo dokončano.")
