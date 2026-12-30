"""Mailmeldingen: aanmelden, matchen en versturen."""
import json
import logging
import secrets
from datetime import datetime, timedelta
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from flask import render_template

from . import config, db, filters, mail, model
from .model import nu

log = logging.getLogger("woningzoeker")
FREQUENTIES = {"direct": "Direct bij een nieuwe woning", "dagelijks": "Eén keer per dag", "wekelijks": "Eén keer per week"}
NL = ZoneInfo("Europe/Amsterdam")


def link(token, actie=""):
    return f"{config.BASE_URL}/melding/{token}{actie}"


def _verstuur(sjabloon, naar, onderwerp, afmeld_url=None, **ctx):
    mail.verstuur(naar, onderwerp, render_template(f"mail/{sjabloon}.txt", **ctx),
                  render_template(f"mail/{sjabloon}.html", **ctx), afmeld_url)


def aanmelden(email, f, frequentie):
    """Dubbele opt-in: er gaat pas woningmail uit na bevestiging."""
    token = secrets.token_urlsafe(32)
    with db.verbinding() as c:
        c.execute("INSERT INTO meldingen (email, token, filter, frequentie, gemaakt) VALUES (?,?,?,?,?)",
                  (email, token, json.dumps(f, ensure_ascii=False), frequentie, nu()))
    try:
        _verstuur("bevestig", email, "Bevestig je woningmelding", samenvatting=filters.samenvatting(f), link=link(token))
    except Exception:
        with db.verbinding() as c:
            c.execute("DELETE FROM meldingen WHERE token=?", (token,))
        raise


def aan_de_beurt(m, moment):
    """moment: Nederlandse tijd. Verzamelmails gaan vanaf 8 uur 's ochtends."""
    if m["frequentie"] == "direct" or not m["laatst_verwerkt"]:
        return True
    laatst = datetime.fromisoformat(m["laatst_verwerkt"]).astimezone(NL).date()
    dagen = 7 if m["frequentie"] == "wekelijks" else 1
    return moment.hour >= 8 and moment.date() >= laatst + timedelta(days=dagen)


def verstuur_alles(moment=None):
    """Mailt iedereen die aan de beurt is; geeft (verstuurd, mislukt) terug."""
    moment = moment or datetime.now(NL)
    with db.verbinding() as c:
        nieuws = [w for w in db.actieve_woningen(c) if w["nieuw"] or w["verlaagd"]]
        lijst = c.execute("SELECT * FROM meldingen WHERE bevestigd=1 AND gepauzeerd=0").fetchall()
    goed = fout = 0
    for m in lijst:
        if not aan_de_beurt(m, moment):
            continue
        f = json.loads(m["filter"])
        with db.verbinding() as c:
            gehad = {r["sleutel"] for r in c.execute("SELECT sleutel FROM verzonden WHERE melding_id=?", (m["id"],))}
        treffers = [w for w in nieuws if w["sleutel"] not in gehad and filters.past(w, f)]
        treffers.sort(key=lambda w: w["fase"] != "voor")  # vroegste kansen bovenaan
        if treffers:
            n = len(treffers)
            onderwerp = (f"Nieuw: {model.adres(treffers[0])}, {treffers[0]['plaats']}" if n == 1
                         else f"{n} nieuwe woningen voor je zoekopdracht")
            try:
                _verstuur("nieuw", m["email"], onderwerp, link(m["token"], "/afmelden"),
                          woningen=treffers[:config.MAX_IN_MAIL], totaal=n, beheer=link(m["token"]),
                          afmelden=link(m["token"], "/afmelden"), samenvatting=filters.samenvatting(f),
                          zoeklink=f"{config.BASE_URL}/?{urlencode(filters.naar_query(f))}")
            except Exception as e:  # niet als verzonden noteren: volgende ronde opnieuw
                log.error("Mail voor melding %s mislukt: %s", m["id"], e)
                fout += 1
                continue
            goed += 1
        with db.verbinding() as c:
            # De melding kan intussen zijn verwijderd.
            if c.execute("UPDATE meldingen SET laatst_verwerkt=? WHERE id=?", (nu(), m["id"])).rowcount:
                c.executemany("INSERT OR IGNORE INTO verzonden VALUES (?,?,?)",
                              [(m["id"], w["sleutel"], nu()) for w in treffers])
    return goed, fout
