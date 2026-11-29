"""Preizkusi tehničnega pregleda in prave Windows poimenovane cevi."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import subprocess
import sys
from time import monotonic
import unittest
from unittest.mock import patch
from uuid import uuid4

import grpc
import google_ads_pb2_grpc as rpc
import grpc_client
import grpc_server
from modeli import PredlogSkupine
from pipe_client import preveri_prek_cevi
from pipe_server import preveri_podatke
from test_grpc import generiraj, kontekst


def podatki():
    skupina = generiraj(kontekst()).model_dump(mode="json")
    skupina["kljucne_besede"].extend([
        {"besedilo": "Ponudba", "ujemanje": "PHRASE", "razlog": "Druga vrsta ujemanja"},
        {"besedilo": "Čevlji", "ujemanje": "EXACT", "razlog": "Ustreza ponudbi"},
        {"besedilo": "Športna obutev", "ujemanje": "BROAD", "razlog": "Širše iskanje"},
    ])
    return skupina


class TestValidacija(unittest.TestCase):
    def test_pravilni_podatki(self):
        self.assertEqual(preveri_podatke(podatki()), {"ustrezen": True, "napake": []})

    def test_dvojniki(self):
        skupina = podatki()
        skupina["oglasi"][0]["naslovi"][1] = " PRVI  NASLOV "
        skupina["kljucne_besede"][2]["besedilo"] = " PONUDBA "
        rezultat = preveri_podatke(skupina)
        self.assertFalse(rezultat["ustrezen"])
        self.assertEqual(len(rezultat["napake"]), 2)
        self.assertIn("Podvojen naslov", rezultat["napake"][0])
        self.assertIn("Podvojena ključna beseda", rezultat["napake"][1])

    def test_dolzine_in_stevilo(self):
        skupina = podatki()
        skupina["oglasi"][0].update(
            naslovi=["ž" * 31, "Naslov", "Drug naslov"],
            opisi=["č" * 91, "Opis"],
            prikazna_pot1="x" * 16,
            prikazna_pot2="š" * 16,
        )
        self.assertEqual(len(preveri_podatke(skupina)["napake"]), 4)
        for polje, vrednosti in [("naslovi", [[], ["x"] * 16]), ("opisi", [[], ["x"] * 5])]:
            for vrednost in vrednosti:
                skupina = podatki()
                skupina["oglasi"][0][polje] = vrednost
                self.assertIn(polje, preveri_podatke(skupina)["napake"][0])
        skupina = podatki()
        skupina["oglasi"] = []
        self.assertIn("oglasi", preveri_podatke(skupina)["napake"][0])
        self.assertFalse(preveri_podatke(generiraj(kontekst()).model_dump())["ustrezen"])


class TestCev(unittest.TestCase):
    def setUp(self):
        self.ime = rf"\\.\pipe\google_ads_test_{uuid4().hex}"

    def zazeni(self, koda):
        proces = subprocess.Popen(
            [sys.executable, "-c", koda, self.ime],
            cwd=Path(__file__).resolve().parent,
        )
        self.addCleanup(proces.wait, timeout=5)
        self.addCleanup(proces.terminate)
        return proces

    def test_vec_zahtev_in_veliko_sporocilo(self):
        proces = self.zazeni("import sys; from pipe_server import posluzuj; posluzuj(sys.argv[1])")
        skupina = podatki()
        skupina["kljucne_besede"][0]["razlog"] = "Športna obutev " * 3000
        self.assertEqual(preveri_prek_cevi(skupina, self.ime), {"ustrezen": True, "napake": []})
        skupina["kljucne_besede"][1] = skupina["kljucne_besede"][0].copy()
        rezultat = preveri_prek_cevi(skupina, self.ime)
        self.assertFalse(rezultat["ustrezen"])
        self.assertIn("Podvojena ključna beseda", rezultat["napake"][0])
        self.assertTrue(preveri_prek_cevi(podatki(), self.ime)["ustrezen"])
        self.assertIsNone(proces.poll())

    def test_nedosegljiv_streznik(self):
        zacetek = monotonic()
        self.assertIsNone(preveri_prek_cevi(podatki(), self.ime))
        self.assertLess(monotonic() - zacetek, 3)

    def test_zakasnjen_zagon(self):
        self.zazeni("import sys, time; from pipe_server import posluzuj; time.sleep(0.65); posluzuj(sys.argv[1])")
        self.assertTrue(preveri_prek_cevi(podatki(), self.ime)["ustrezen"])

    def test_grpc_s_pravo_cevjo(self):
        self.zazeni("import sys; from pipe_server import posluzuj; posluzuj(sys.argv[1])")
        streznik = grpc.server(ThreadPoolExecutor(max_workers=2))
        rpc.add_GoogleAdsServiceServicer_to_server(grpc_server.GoogleAdsService(), streznik)
        vrata = streznik.add_insecure_port("127.0.0.1:0")
        streznik.start()
        self.addCleanup(lambda: streznik.stop(0).wait())
        naslov = f"127.0.0.1:{vrata}"
        skupina = PredlogSkupine.model_validate(podatki())
        with patch.object(grpc_server, "generiraj_oglase", return_value=skupina) as generator:
            with patch.object(grpc_server, "preveri_prek_cevi", side_effect=lambda s: preveri_prek_cevi(s, self.ime)):
                predlog, pregled = grpc_client.generiraj_skupino(kontekst(), naslov=naslov, s_pregledom=True)
                self.assertEqual(predlog, skupina)
                self.assertTrue(pregled.izveden and pregled.ustrezen)
                predlog.oglasi[0].naslovi[1] = predlog.oglasi[0].naslovi[0]
                pregled = grpc_client.preveri_skupino(predlog, naslov=naslov)
                self.assertTrue(pregled.izveden)
                self.assertFalse(pregled.ustrezen)
                self.assertIn("Podvojen naslov", pregled.napake[0])
                generator.assert_called_once()

    def test_streznik_brez_odgovora(self):
        proces = self.zazeni(
            "import sys, time, win32pipe; from pipe_protokol import prejmi_json; "
            "cev = win32pipe.CreateNamedPipe(sys.argv[1], 0x40000003, 0, 1, 4096, 4096, 0, None); "
            "from pipe_protokol import izvedi_io; "
            "izvedi_io(cev, lambda io: win32pipe.ConnectNamedPipe(cev, io), None); "
            "prejmi_json(cev, None); time.sleep(3)"
        )
        zacetek = monotonic()
        self.assertIsNone(preveri_prek_cevi(podatki(), self.ime))
        trajanje = monotonic() - zacetek
        self.assertGreaterEqual(trajanje, 2.3)
        self.assertLess(trajanje, 3)
        self.assertIsNone(proces.poll())
        self.assertEqual(proces.wait(timeout=3), 0)


if __name__ == "__main__":
    unittest.main()
