"""Samostojen proces za obdelavo dogodkov RabbitMQ."""
from datetime import datetime, timezone
import json
import logging
import sqlite3
from time import sleep
from uuid import UUID

import pika

from obvestila import shrani_obvestilo
from rabbitmq_publisher import TIP_DOGODKA, VRSTA, povezi


def preberi_dogodek(telo):
    dogodek = json.loads(telo.decode("utf-8"))
    polja = ("event_id", "event_type", "occurred_at", "ad_group_name", "campaign_id")
    if not isinstance(dogodek, dict) or any(
        not isinstance(dogodek.get(polje), str) or not dogodek[polje].strip()
        for polje in polja
    ):
        raise ValueError("Manjkajo veljavna polja dogodka.")
    if dogodek["event_type"] != TIP_DOGODKA:
        raise ValueError("Neznan tip dogodka.")
    for polje in ("event_id", "campaign_id"):
        dogodek[polje] = str(UUID(dogodek[polje]))
    cas = datetime.fromisoformat(dogodek["occurred_at"])
    if cas.utcoffset() is None:
        raise ValueError("Manjka časovni odmik dogodka.")
    dogodek["occurred_at"] = cas.astimezone(timezone.utc).isoformat(timespec="microseconds")
    return dogodek


def obdelaj(kanal, dostava, lastnosti, telo):
    oznaka = dostava.delivery_tag
    logging.info("Prejeto sporočilo (dostava %s).", oznaka)
    try:
        dogodek = preberi_dogodek(telo)
    except (ValueError, OverflowError, RecursionError):
        logging.warning("Neveljavno sporočilo zavrženo.")
        kanal.basic_reject(delivery_tag=oznaka, requeue=False)
        return

    try:
        ime = dogodek["ad_group_name"]
        obvestilo = f"Oglasna skupina '{ime}' je bila uspešno generirana."
        shrani_obvestilo(dogodek, obvestilo)
    except UnicodeEncodeError:
        kanal.basic_reject(delivery_tag=oznaka, requeue=False)
        logging.warning("Sporočilo z neveljavnim besedilom zavrženo.")
        return
    except sqlite3.Error:
        #ponovna dostava po premoru, če zapis v bazo ne uspe
        logging.exception("Zapis obvestila ni uspel.")
        kanal.basic_nack(delivery_tag=oznaka, requeue=True)
        kanal.stop_consuming()
        return

    #potrditev šele po potrjenem zapisu v SQLite
    kanal.basic_ack(delivery_tag=oznaka)
    logging.info("Obdelan dogodek %s za skupino %r.", dogodek["event_id"], ime)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("pika").setLevel(logging.CRITICAL)
    try:
        while True:
            try:
                with povezi() as povezava:
                    kanal = povezava.channel()
                    kanal.queue_declare(queue=VRSTA, durable=True)
                    kanal.basic_qos(prefetch_count=1)
                    kanal.basic_consume(queue=VRSTA, on_message_callback=obdelaj, auto_ack=False)
                    logging.info("Čakam na dogodke v vrsti %s.", VRSTA)
                    kanal.start_consuming()
            except (pika.exceptions.AMQPError, OSError) as napaka:
                logging.warning("Povezava z RabbitMQ prekinjena (%s).", type(napaka).__name__)
            except ValueError:
                logging.error("Nastavitev RABBITMQ_URL ni veljavna.")
                return
            sleep(3)
    except KeyboardInterrupt:
        logging.info("Consumer ustavljen.")


if __name__ == "__main__":
    main()
