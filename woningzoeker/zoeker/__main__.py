"""Beheer via de opdrachtregel: python -m zoeker <opdracht>"""
import argparse
import fcntl
import logging
import secrets
import sys
import time

from . import bronnen, config, db, demo, export, sync
from .web import code_hash, maak_app


def ronde():
    """Bronnen ophalen; nooit twee rondes tegelijk."""
    db.init()
    with open(config.VAR / "ronde.lock", "w") as slot:
        try:
            fcntl.flock(slot, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            logging.warning("Er loopt al een ronde")
            return True
        uitslagen = []
        for b in bronnen.laad_config():
            uitslagen.append(sync.sync_bron(b))
        sync.ruim_op()
        return all(uitslagen)


def main():
    p = argparse.ArgumentParser(prog="python -m zoeker")
    s = p.add_subparsers(dest="opdracht", required=True)
    s.add_parser("web", help="lokale testserver (gebruik gunicorn in productie)").add_argument("--poort", type=int, default=8000)
    s.add_parser("ronde", help="bronnen eenmalig ophalen")
    s.add_parser("werker", help="blijf rondes draaien").add_argument("--minuten", type=float, default=10)
    s.add_parser("export", help="maak de losse site met actuele woningen").add_argument("map")
    s.add_parser("status", help="toon bronnen en aantallen")
    s.add_parser("makelaar", help="maak een toegangscode voor een makelaar").add_argument("naam")
    s.add_parser("demo", help="vul met verzonnen woningen").add_argument("--wissen", action="store_true")
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    db.init()

    if a.opdracht == "web":
        maak_app().run(port=a.poort)
    elif a.opdracht == "ronde":
        sys.exit(0 if ronde() else 1)
    elif a.opdracht == "werker":
        while True:
            try:
                ronde()
            except Exception:
                logging.exception("Ronde mislukt")
            time.sleep(a.minuten * 60)
    elif a.opdracht == "export":
        print(export.exporteer(a.map), "woningen geschreven naar", a.map)
    elif a.opdracht == "makelaar":
        code = secrets.token_urlsafe(24)
        with db.verbinding() as c:
            c.execute("""INSERT INTO makelaars (naam, code_hash) VALUES (?,?)
                         ON CONFLICT (naam) DO UPDATE SET code_hash=excluded.code_hash""", (a.naam, code_hash(code)))
        print(f"Toegangscode voor {a.naam} (wordt maar één keer getoond): {code}")
    elif a.opdracht == "demo":
        demo.wissen() if a.wissen else demo.vullen()
    elif a.opdracht == "status":
        with db.verbinding() as c:
            for r in c.execute("SELECT * FROM bronnen ORDER BY naam"):
                print(f"{r['naam']}: laatst gelukt {r['laatste_ok'] or 'nooit'}" + (f" | FOUT: {r['fout']}" if r["fout"] else ""))
            print("Actieve woningen:", c.execute("SELECT count(*) FROM woningen WHERE actief=1").fetchone()[0])


if __name__ == "__main__":
    main()
