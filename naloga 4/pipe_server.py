"""Ločen proces za tehnični pregled predloga oglasne skupine."""
from time import monotonic

from pydantic import ValidationError
import pywintypes
import win32con
import win32pipe
import winerror

from modeli import GeneriranaSkupina, PredlogSkupine
from pipe_protokol import IME_CEVI, izvedi_io, poslji_json, preberi_bajte, prejmi_json, zapri_rocaj

OMEJITVE_KLJUCNIH_BESED = GeneriranaSkupina.model_json_schema()["properties"]["kljucne_besede"]


def preveri_podatke(podatki):
    napake = []
    #ponovna uporaba sheme za tipe, število elementov in dolžine posameznih polj
    try:
        skupina = PredlogSkupine.model_validate(podatki)
    except ValidationError as napaka:
        for podrobnost in napaka.errors(include_input=False, include_url=False):
            pot = ".".join(map(str, podrobnost["loc"])) or "skupina"
            napake.append(f"{pot}: {podrobnost['msg']}")
        return {"ustrezen": False, "napake": napake}

    najmanj = OMEJITVE_KLJUCNIH_BESED["minItems"]
    najvec = OMEJITVE_KLJUCNIH_BESED["maxItems"]
    if not najmanj <= len(skupina.kljucne_besede) <= najvec:
        napake.append(f"Število ključnih besed mora biti med {najmanj} in {najvec}.")

    #pri dvojnikih prezremo velike črke ter odvečne presledke
    naslovi = set()
    for naslov in skupina.oglasi[0].naslovi:
        primerjava = " ".join(naslov.casefold().split())
        if primerjava in naslovi:
            napake.append(f"Podvojen naslov: {naslov}")
        naslovi.add(primerjava)
    kljucne_besede = set()
    for beseda in skupina.kljucne_besede:
        primerjava = (" ".join(beseda.besedilo.casefold().split()), beseda.ujemanje)
        if primerjava in kljucne_besede:
            napake.append(f"Podvojena ključna beseda: {beseda.besedilo} ({beseda.ujemanje})")
        kljucne_besede.add(primerjava)
    return {"ustrezen": not napake, "napake": napake}


def posluzuj(ime_cevi=IME_CEVI):
    #lokalna dvosmerna cev v bajtnem načinu; 0x8 pomeni PIPE_REJECT_REMOTE_CLIENTS
    cev = win32pipe.CreateNamedPipe(
        ime_cevi, win32pipe.PIPE_ACCESS_DUPLEX | win32con.FILE_FLAG_OVERLAPPED,
        win32pipe.PIPE_TYPE_BYTE | win32pipe.PIPE_READMODE_BYTE | win32pipe.PIPE_WAIT | 0x8,
        1, 4096, 4096, 0, None,
    )
    with zapri_rocaj(cev):
        while True:
            try:
                try:
                    izvedi_io(cev, lambda io: win32pipe.ConnectNamedPipe(cev, io), None)
                except pywintypes.error as napaka:
                    if napaka.winerror != winerror.ERROR_NO_DATA:
                        raise
                    #odjemalec se je odklopil še pred sprejemom povezave
                    continue
                try:
                    rok = monotonic() + 3
                    try:
                        rezultat = preveri_podatke(prejmi_json(cev, rok))
                    except (ValueError, RecursionError):
                        rezultat = {"ustrezen": False, "napake": ["Zahtevek ni veljavno sporočilo JSON."]}
                    poslji_json(cev, rezultat, rok)
                    #odjemalec po branju zapre cev; prehitri Disconnect bi zavrgel odgovor
                    preberi_bajte(cev, 1, rok)
                except (pywintypes.error, OSError, EOFError, ValueError):
                    pass
            finally:
                try:
                    win32pipe.DisconnectNamedPipe(cev)
                except pywintypes.error as napaka:
                    if napaka.winerror != winerror.ERROR_PIPE_NOT_CONNECTED:
                        raise


if __name__ == "__main__":
    print(f"Tehnični pregled posluša na {IME_CEVI}", flush=True)
    try:
        posluzuj()
    except KeyboardInterrupt:
        pass
