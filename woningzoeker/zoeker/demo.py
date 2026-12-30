"""Verzonnen woningen om de site te bekijken zonder echte bronnen."""
from datetime import date, timedelta

from . import db
from .model import dagen_geleden, maak_woning

PLEKKEN = [("Utrecht", "3511"), ("Amersfoort", "3811"), ("Zeist", "3701"), ("Haarlem", "2011"), ("Zwolle", "8011"),
           ("Eindhoven", "5611"), ("Breda", "4811"), ("Groningen", "9711"), ("Nijmegen", "6511"), ("Leiden", "2311")]
SOORTEN = [("appartement", 68, 325_000, ["balkon", "lift"]), ("tussenwoning", 112, 450_000, ["tuin", "schuur"]),
           ("hoekwoning", 124, 495_000, ["tuin", "zonnepanelen"]), ("twee-onder-een-kap", 141, 615_000, ["tuin", "garage"]),
           ("vrijstaand", 178, 845_000, ["tuin", "garage", "parkeren"])]


def vullen():
    wissen()
    fundas = ["nee", date.today().isoformat(), None, (date.today() - timedelta(days=3)).isoformat()]
    with db.verbinding() as c:
        for i in range(40):
            plaats, pc = PLEKKEN[i % 10]
            soort, m2, prijs, kenmerken = SOORTEN[(i * 3 + i // 10) % 5]
            huur = i % 8 == 7
            db.bewaar_woning(c, "demo", str(i), maak_woning({
                "straat": "Voorbeeldstraat", "huisnummer": str(i + 1), "postcode": f"{pc} ZZ", "plaats": plaats,
                "transactie": "huur" if huur else "koop", "type": soort, "m2": m2 + i,
                "prijs": 1100 + i * 20 if huur else prijs + i * 5000, "kamers": 2 + m2 // 35, "slaapkamers": 1 + m2 // 45,
                "bouwjaar": 1930 + i * 2, "energielabel": "ABCD"[i % 4], "kenmerken": kenmerken,
                "makelaar": "Demo Makelaardij", "funda": fundas[i % 4],
                "omschrijving": "Verzonnen woning om de site te laten zien."}))
            # Verspreid over de tijd; een deel is al in prijs verlaagd.
            c.execute("UPDATE woningen SET eerst_gezien=? WHERE bron='demo' AND extern_id=?", (dagen_geleden(i * 0.6), str(i)))
            if i % 9 == 4:
                c.execute("""UPDATE woningen SET vorige_prijs=prijs+20000, prijs_verlaagd_op=?
                             WHERE bron='demo' AND extern_id=?""", (dagen_geleden(i * 0.2), str(i)))
    print("40 demowoningen geplaatst")


def wissen():
    with db.verbinding() as c:
        print(c.execute("DELETE FROM woningen WHERE bron='demo'").rowcount, "demowoningen verwijderd")
