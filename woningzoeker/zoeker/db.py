"""SQLite-opslag."""
import json
import sqlite3
from contextlib import contextmanager

from . import config
from .model import adres_sleutel, dagen_geleden, fase, nu

SCHEMA = """
CREATE TABLE IF NOT EXISTS woningen (
  id INTEGER PRIMARY KEY, bron TEXT NOT NULL, extern_id TEXT NOT NULL,
  sleutel TEXT NOT NULL, transactie TEXT NOT NULL, prijs INTEGER, vorige_prijs INTEGER,
  data TEXT NOT NULL, eerst_gezien TEXT NOT NULL, laatst_gezien TEXT NOT NULL,
  prijs_verlaagd_op TEXT, bestaand INTEGER NOT NULL, actief INTEGER NOT NULL DEFAULT 1,
  UNIQUE (bron, extern_id));
CREATE INDEX IF NOT EXISTS woningen_actief ON woningen (actief, transactie);
CREATE INDEX IF NOT EXISTS woningen_sleutel ON woningen (sleutel);
CREATE TABLE IF NOT EXISTS bronnen (
  naam TEXT PRIMARY KEY, laatste_ok TEXT, laatste_poging TEXT, fout TEXT);
CREATE TABLE IF NOT EXISTS paginas (
  bron TEXT NOT NULL, url TEXT NOT NULL, basis INTEGER NOT NULL, opgehaald TEXT,
  PRIMARY KEY (bron, url));
CREATE TABLE IF NOT EXISTS meldingen (
  id INTEGER PRIMARY KEY, email TEXT NOT NULL, token TEXT NOT NULL UNIQUE, filter TEXT NOT NULL,
  frequentie TEXT NOT NULL, bevestigd INTEGER NOT NULL DEFAULT 0, gepauzeerd INTEGER NOT NULL DEFAULT 0,
  gemaakt TEXT NOT NULL, laatst_verwerkt TEXT);
CREATE TABLE IF NOT EXISTS verzonden (
  melding_id INTEGER NOT NULL REFERENCES meldingen(id) ON DELETE CASCADE,
  sleutel TEXT NOT NULL, op TEXT NOT NULL, PRIMARY KEY (melding_id, sleutel));
CREATE TABLE IF NOT EXISTS makelaars (
  id INTEGER PRIMARY KEY, naam TEXT NOT NULL UNIQUE, code_hash TEXT NOT NULL UNIQUE);
"""


@contextmanager
def verbinding():
    """Eén transactie: commit bij succes, rollback bij een fout."""
    config.VAR.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(config.DB_PAD, timeout=30)
    c.row_factory = sqlite3.Row
    try:
        c.execute("PRAGMA foreign_keys = ON")
        with c:
            yield c
    finally:
        c.close()


def init():
    with verbinding() as c:
        c.execute("PRAGMA journal_mode = WAL")
        c.executescript(SCHEMA)


def bewaar_woning(c, bron, extern_id, w, bestaand=False):
    """Voegt toe of werkt bij. bestaand = stond er al toen we de bron leerden kennen."""
    t, sleutel = nu(), adres_sleutel(w, bron, extern_id)
    oud = c.execute("SELECT * FROM woningen WHERE bron=? AND extern_id=?", (bron, extern_id)).fetchone()
    data = json.dumps(w, ensure_ascii=False)
    if oud is None:
        c.execute("""INSERT INTO woningen (bron, extern_id, sleutel, transactie, prijs, data,
                     eerst_gezien, laatst_gezien, bestaand) VALUES (?,?,?,?,?,?,?,?,?)""",
                  (bron, extern_id, sleutel, w["transactie"], w["prijs"], data, t, t, int(bestaand)))
        return "nieuw"
    vorige, verlaagd = oud["vorige_prijs"], oud["prijs_verlaagd_op"]
    if oud["prijs"] and w["prijs"] and oud["prijs"] != w["prijs"]:
        gedaald = w["prijs"] < oud["prijs"]
        vorige, verlaagd = (oud["prijs"], t) if gedaald else (None, None)
    c.execute("""UPDATE woningen SET sleutel=?, transactie=?, prijs=?, vorige_prijs=?, prijs_verlaagd_op=?,
                 data=?, laatst_gezien=?, actief=1 WHERE id=?""",
              (sleutel, w["transactie"], w["prijs"], vorige, verlaagd, data, t, oud["id"]))
    return "bijgewerkt"


def _voeg_samen(rijen):
    """Meerdere bronnen voor hetzelfde adres worden één woning."""
    eerste = rijen[0]
    w = json.loads(eerste["data"])
    w |= {"id": eerste["id"], "bron": eerste["bron"], "sleutel": eerste["sleutel"],
          "vorige_prijs": eerste["vorige_prijs"], "eerst_gezien": eerste["eerst_gezien"],
          "prijs_verlaagd_op": eerste["prijs_verlaagd_op"], "bestaand": any(r["bestaand"] for r in rijen)}
    if len(rijen) > 1:
        rest = [json.loads(r["data"]) for r in rijen]
        for veld, waarde in w.items():
            if waarde in (None, []):
                w[veld] = next((r[veld] for r in rest if r.get(veld)), waarde)
        funda = [r["funda"] for r in rest if r["funda"]]
        datums = sorted(x for x in funda if x not in ("ja", "nee"))
        w["funda"] = datums[0] if datums else "ja" if "ja" in funda else "nee" if funda else None
    w["fase"] = fase(w)
    grens = dagen_geleden(config.NIEUWS_DAGEN)
    w["verlaagd"] = bool(w["prijs_verlaagd_op"] and w["prijs_verlaagd_op"] >= grens)
    w["nieuw"] = (w["eerst_gezien"] >= grens and w["fase"] != "oud"
                  and (not w["bestaand"] or w["fase"] == "voor"))
    return w


def actieve_woningen(c, transactie=None):
    """Alle actieve woningen, ontdubbeld op adres, nieuwste eerst."""
    sql, args = "SELECT * FROM woningen WHERE actief=1", ()
    if transactie:
        sql, args = sql + " AND transactie=?", (transactie,)
    groepen = {}
    for r in c.execute(sql + " ORDER BY id", args):
        groepen.setdefault(r["sleutel"], []).append(r)
    uit = [_voeg_samen(r) for r in groepen.values()]
    uit.sort(key=lambda w: (w["nieuw"] or w["verlaagd"], w["prijs_verlaagd_op"] or w["eerst_gezien"], w["id"]),
             reverse=True)
    return uit
