"""Bronnen bijwerken en opruimen."""
import logging

from . import bronnen, config, db
from .model import dagen_geleden, nu

log = logging.getLogger("woningzoeker")


def sync_bron(cfg):
    naam = cfg["naam"]
    try:
        with db.verbinding() as c:
            eerder = c.execute("SELECT laatste_ok FROM bronnen WHERE naam=?", (naam,)).fetchone()
            eerste_keer = not (eerder and eerder["laatste_ok"])
            res = bronnen.SOORTEN[cfg["soort"]](cfg, c)
            oud = {r["extern_id"] for r in c.execute(
                "SELECT extern_id FROM woningen WHERE bron=? AND actief=1", (naam,))}
            if not res.actief and len(oud) > 3:
                raise ValueError("Bron is ineens leeg; bestaande woningen blijven staan")
            nieuw = 0
            for eid, w, bestaand in res.woningen:
                b = eerste_keer if bestaand is None else bestaand
                nieuw += db.bewaar_woning(c, naam, eid, w, b) == "nieuw"
            weg = oud - res.actief
            c.executemany("UPDATE woningen SET actief=0 WHERE bron=? AND extern_id=?", [(naam, e) for e in weg])
            c.execute("""INSERT INTO bronnen VALUES (?,?,?,NULL) ON CONFLICT (naam) DO UPDATE
                         SET laatste_ok=excluded.laatste_ok, laatste_poging=excluded.laatste_poging, fout=NULL""",
                      (naam, nu(), nu()))
        for m in res.waarschuwingen[:10]:
            log.warning("%s: %s", naam, m)
        log.info("%s: %d gelezen, %d nieuw, %d verdwenen", naam, len(res.woningen), nieuw, len(weg))
        return True
    except Exception as e:  # één kapotte bron mag de andere niet tegenhouden
        log.error("%s mislukt: %s", naam, e)
        with db.verbinding() as c:
            c.execute("""INSERT INTO bronnen VALUES (?,NULL,?,?) ON CONFLICT (naam) DO UPDATE
                         SET laatste_poging=excluded.laatste_poging, fout=excluded.fout""",
                      (naam, nu(), str(e)[:500]))
        return False


def ruim_op():
    with db.verbinding() as c:
        c.execute("UPDATE woningen SET actief=0 WHERE bron LIKE 'makelaar:%' AND laatst_gezien < ?",
                  (dagen_geleden(config.MAKELAAR_VERLOOPT),))
        c.execute("DELETE FROM woningen WHERE actief=0 AND laatst_gezien < ?", (dagen_geleden(365),))
        c.execute("DELETE FROM meldingen WHERE bevestigd=0 AND gemaakt < ?", (dagen_geleden(7),))
