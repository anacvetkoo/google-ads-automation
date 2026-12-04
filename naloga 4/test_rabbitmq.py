"""Preizkusi objave, obdelave in trajne deduplikacije brez delujočega brokerja."""
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

import pika

import obvestila
import rabbitmq_consumer as consumer
import rabbitmq_publisher as publisher


class TestRabbitMQ(unittest.TestCase):
    def setUp(self):
        mapa = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(obvestila, "BAZA", Path(mapa) / "obvestila.sqlite3"))
        self.kampanja = str(uuid4())
        self.kanal = Mock()
        self.dostava = Mock(delivery_tag=1)

    def test_objava_in_vec_dostav(self):
        povezava = self.enterContext(patch.object(publisher, "povezi"))
        povezava.return_value.__enter__.return_value.channel.return_value = self.kanal
        self.assertTrue(publisher.objavi_skupino("Promocijske majice", self.kampanja))
        prva = self.kanal.basic_publish.call_args.kwargs
        self.assertEqual(prva["exchange"], "")
        self.assertEqual(prva["routing_key"], publisher.VRSTA)
        self.assertTrue(prva["mandatory"])
        self.assertEqual(prva["properties"].delivery_mode, 2)
        self.kanal.confirm_delivery.assert_called_once()
        self.kanal.queue_declare.assert_called_once_with(queue=publisher.VRSTA, durable=True)
        self.assertTrue(publisher.objavi_skupino("Športna obutev", self.kampanja))
        druga = self.kanal.basic_publish.call_args.kwargs
        self.assertNotEqual(prva["properties"].message_id, druga["properties"].message_id)

        self.assertEqual(obvestila.preberi_obvestila(self.kampanja), [])
        for dostava in (prva, prva, druga):
            consumer.obdelaj(self.kanal, self.dostava, dostava["properties"], dostava["body"])
        self.assertEqual(self.kanal.basic_ack.call_count, 3)
        vrstice = obvestila.preberi_obvestila(self.kampanja)
        self.assertEqual({ime for _, ime, _ in vrstice}, {"Promocijske majice", "Športna obutev"})
        self.assertEqual(len(vrstice), 2)
        self.assertEqual(obvestila.preberi_obvestila(str(uuid4())), [])

    def test_nedosegljiv_broker(self):
        with patch.object(publisher, "povezi", side_effect=pika.exceptions.AMQPConnectionError):
            with self.assertLogs(level="WARNING"):
                self.assertFalse(publisher.objavi_skupino("Skupina", self.kampanja))

    def test_neveljavno_sporocilo(self):
        with self.assertLogs(level="WARNING"):
            consumer.obdelaj(self.kanal, self.dostava, None, b"{}")
        self.kanal.basic_reject.assert_called_once_with(delivery_tag=1, requeue=False)
        self.kanal.basic_ack.assert_not_called()

    def test_zacasna_napaka_baze(self):
        telo = json.dumps({
            "event_id": str(uuid4()),
            "event_type": publisher.TIP_DOGODKA,
            "occurred_at": datetime.now(timezone.utc).isoformat(),
            "ad_group_name": "Skupina",
            "campaign_id": self.kampanja,
        }).encode("utf-8")
        with patch.object(consumer, "shrani_obvestilo", side_effect=sqlite3.OperationalError):
            with self.assertLogs(level="ERROR"):
                consumer.obdelaj(self.kanal, self.dostava, None, telo)
        self.kanal.basic_nack.assert_called_once_with(delivery_tag=1, requeue=True)
        self.kanal.stop_consuming.assert_called_once()
        self.kanal.basic_ack.assert_not_called()
