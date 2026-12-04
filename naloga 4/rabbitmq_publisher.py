"""Objava dogodka iz gRPC strežnika."""
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
from uuid import uuid4

import pika
from dotenv import load_dotenv

load_dotenv(Path(__file__).with_name(".env"))

TIP_DOGODKA = "AD_GROUP_GENERATED"
VRSTA = os.getenv("RABBITMQ_QUEUE", "google_ads_events")


def povezi():
    parametri = pika.URLParameters(os.getenv("RABBITMQ_URL", "amqp://guest:guest@localhost:5672/"))
    parametri.socket_timeout = 2
    parametri.stack_timeout = 4
    parametri.blocked_connection_timeout = 4
    parametri.heartbeat = 10
    return pika.BlockingConnection(parametri)


def objavi_skupino(ime_skupine, id_kampanje):
    dogodek = {
        "event_id": str(uuid4()),
        "event_type": TIP_DOGODKA,
        "occurred_at": datetime.now(timezone.utc).isoformat(),
        "ad_group_name": ime_skupine,
        "campaign_id": id_kampanje,
    }
    potrjeno = False
    try:
        with povezi() as povezava:
            kanal = povezava.channel()
            kanal.queue_declare(queue=VRSTA, durable=True)
            #potrditev potrjuje sprejem pri RabbitMQ, obdelava poteka ločeno
            kanal.confirm_delivery()
            kanal.basic_publish(
                exchange="", routing_key=VRSTA, mandatory=True,
                body=json.dumps(dogodek, ensure_ascii=False).encode("utf-8"),
                properties=pika.BasicProperties(
                    content_type="application/json", delivery_mode=2,
                    message_id=dogodek["event_id"],
                ),
            )
            potrjeno = True
    except (pika.exceptions.AMQPError, OSError, ValueError) as napaka:
        if potrjeno:
            logging.warning("Povezave z RabbitMQ po potrjeni objavi ni bilo mogoče zapreti (%s).",
                            type(napaka).__name__)
        else:
            logging.warning("RabbitMQ objava brez potrditve (%s).", type(napaka).__name__)
    return potrjeno
