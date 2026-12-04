"""Lokalna shramba obdelanih obvestil."""
from contextlib import closing
from pathlib import Path
import sqlite3

BAZA = Path(__file__).resolve().with_name("obvestila.sqlite3")


def shrani_obvestilo(dogodek, besedilo):
    with closing(sqlite3.connect(BAZA, timeout=2)) as baza, baza:
        baza.execute("""
            CREATE TABLE IF NOT EXISTS obvestila (
                event_id TEXT PRIMARY KEY NOT NULL,
                campaign_id TEXT NOT NULL,
                occurred_at TEXT NOT NULL,
                ad_group_name TEXT NOT NULL,
                besedilo TEXT NOT NULL
            )
        """)
        #ponovna dostava istega dogodka ohrani eno obvestilo
        baza.execute("""
            INSERT INTO obvestila VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(event_id) DO NOTHING
        """, (dogodek["event_id"], dogodek["campaign_id"], dogodek["occurred_at"],
              dogodek["ad_group_name"], besedilo))


def preberi_obvestila(id_kampanje):
    try:
        baza = sqlite3.connect(BAZA.as_uri() + "?mode=ro", uri=True, timeout=0.25)
    except sqlite3.OperationalError:
        if not BAZA.exists():
            return []
        raise
    with closing(baza):
        #tabela nastane ob prvem veljavnem dogodku
        if not baza.execute("SELECT 1 FROM sqlite_master WHERE name = 'obvestila'").fetchone():
            return []
        return baza.execute("""
            SELECT occurred_at, ad_group_name, besedilo
            FROM obvestila WHERE campaign_id = ? ORDER BY occurred_at DESC, event_id
        """, (id_kampanje,)).fetchall()
