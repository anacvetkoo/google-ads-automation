"""Ročno vklopljiv preizkus RabbitMQ, gRPC, consumerja in Streamlita v Chromiumu."""
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from unittest.mock import patch
from urllib.request import urlopen
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright

import grpc_server
import rabbitmq_publisher as publisher
from test_grpc import generiraj, stran


@unittest.skipUnless(os.getenv("TEST_RABBITMQ_BROWSER") == "1", "Potrebuje RabbitMQ in Chromium.")
class TestTokDogodkov(unittest.TestCase):
    def zazeni(self, argumenti, okolje, log):
        with log.open("wb") as izhod:
            proces = subprocess.Popen(
                [sys.executable, *argumenti], cwd=Path(__file__).resolve().parent,
                env=okolje, stdout=izhod, stderr=subprocess.STDOUT,
            )
        self.addCleanup(proces.wait, timeout=10)
        self.addCleanup(proces.terminate)
        return proces

    def test_tok_dogodkov(self):
        mapa = Path(self.enterContext(TemporaryDirectory()))
        baza = mapa / "test.sqlite3"
        vrsta = f"google_ads_test_{uuid4().hex}"
        self.enterContext(patch.object(publisher, "VRSTA", vrsta))
        with publisher.povezi() as povezava:
            povezava.channel().queue_declare(queue=vrsta, durable=True)

        def odstrani_vrsto():
            with publisher.povezi() as povezava:
                povezava.channel().queue_delete(queue=vrsta)

        def cakajoca_sporocila():
            with publisher.povezi() as povezava:
                odgovor = povezava.channel().queue_declare(queue=vrsta, passive=True)
                return odgovor.method.message_count

        self.addCleanup(odstrani_vrsto)

        self.enterContext(patch.object(grpc_server, "razcleni_stran", return_value=stran().model_dump()))
        self.enterContext(patch.object(grpc_server, "generiraj_oglase", side_effect=generiraj))
        self.enterContext(patch.object(grpc_server, "preveri_prek_cevi", return_value={"ustrezen": True, "napake": []}))
        streznik = grpc_server.ustvari_streznik()
        streznik.start()
        self.addCleanup(lambda: streznik.stop(0).wait())

        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            vrata = sock.getsockname()[1]
        url = f"http://127.0.0.1:{vrata}"
        okolje = dict(os.environ, RABBITMQ_QUEUE=vrsta)
        koda_baze = f"from pathlib import Path; import obvestila; obvestila.BAZA = Path({str(baza)!r}); "
        log_app = mapa / "streamlit.log"
        app = self.zazeni([
            "-c", koda_baze + "from streamlit.web.cli import main; main()",
            "run", "app.py", "--server.headless=true", "--server.address=127.0.0.1",
            f"--server.port={vrata}", "--browser.gatherUsageStats=false",
        ], okolje, log_app)
        rok = monotonic() + 20
        while True:
            try:
                with urlopen(f"{url}/_stcore/health", timeout=1):
                    break
            except OSError:
                if app.poll() is not None or monotonic() > rok:
                    self.fail(log_app.read_text(errors="replace"))
                sleep(0.1)

        with sync_playwright() as playwright:
            brskalnik = playwright.chromium.launch()
            stran_app = brskalnik.new_page()
            stran_app.goto(url)
            stran_app.get_by_label("Ime kampanje", exact=True).fill("Preizkus RabbitMQ")
            stran_app.get_by_role("button", name="Ustvari kampanjo").click()

            def dodaj(ime):
                stran_app.get_by_role("button", name="+ Dodaj skupino oglasov").click()
                stran_app.get_by_label("Ime skupine oglasov").fill(ime)
                stran_app.get_by_label("Končni URL oglasa / URL ponudbe").fill(stran().url)
                stran_app.get_by_role("button", name="Generiraj ključne besede in oglas").click()

            for stevilo, ime in enumerate(("Prva", "Druga"), start=1):
                dodaj(ime)
                expect(stran_app.get_by_text(f"Število skupin oglasov: {stevilo}", exact=True)).to_be_visible()
            self.assertEqual(cakajoca_sporocila(), 2)
            expect(stran_app.get_by_text("Za to kampanjo še ni obdelanih obvestil.")).to_be_visible()

            self.zazeni(["-c", koda_baze + "from rabbitmq_consumer import main; main()"],
                        okolje, mapa / "consumer.log")
            for ime in ("Prva", "Druga"):
                obvestilo = stran_app.get_by_text(f"Oglasna skupina '{ime}' je bila uspešno generirana.", exact=True)
                expect(obvestilo).to_have_count(1, timeout=15000)
                expect(obvestilo).to_be_visible()
            self.assertEqual(cakajoca_sporocila(), 0)

            with socket.socket() as nedosegljiv:
                nedosegljiv.bind(("127.0.0.1", 0))
                napacen_url = f"amqp://guest:guest@127.0.0.1:{nedosegljiv.getsockname()[1]}/"
                with patch.dict(os.environ, {"RABBITMQ_URL": napacen_url}):
                    dodaj("Tretja")
                    expect(stran_app.get_by_text("RabbitMQ ni potrdil objave dogodka za skupino »Tretja«.",
                                                 exact=True)).to_be_visible(timeout=15000)
            expect(stran_app.get_by_text("Število skupin oglasov: 3", exact=True)).to_be_visible()
            expect(stran_app.get_by_text("Oglasna skupina 'Tretja' je bila uspešno generirana.", exact=True)).to_have_count(0)
            stran_app.get_by_role("button", name="Začni novo kampanjo").click()
            stran_app.get_by_label("Ime kampanje", exact=True).fill("Preizkus RabbitMQ")
            stran_app.get_by_role("button", name="Ustvari kampanjo").click()
            expect(stran_app.get_by_text("Za to kampanjo še ni obdelanih obvestil.")).to_be_visible()
            brskalnik.close()
