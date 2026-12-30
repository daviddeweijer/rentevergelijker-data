"""Zoekvoorkeuren: uitlezen uit een formulier en vergelijken met een woning."""
import re

from . import plaatsen
from .model import HUISTYPES, KENMERKEN, LABELS, TYPES, euro, fase, getal
from .plaatsen import norm

STRALEN = [0, 2, 5, 10, 15, 25, 50]
GETALLEN = ["prijs_min", "prijs_max", "m2_min", "m2_max", "perceel_min", "kamers_min",
            "slaapkamers_min", "bouwjaar_min", "bouwjaar_max"]


def uit_formulier(form):
    """form: een werkzeug MultiDict. Onbekende waarden vallen weg."""
    def lijst(naam, toegestaan):
        return [x for x in dict.fromkeys(form.getlist(naam)) if x in toegestaan]

    plaats = []
    for veld in form.getlist("plaats")[:20]:
        for deel in veld.split(","):
            naam, prov = plaatsen.splits(deel[:80])
            if naam:
                gevonden = plaatsen.zoek(naam, prov)
                naam = gevonden[0][0] if gevonden else naam
                plaats.append(f"{naam} ({prov})" if prov else naam)
    f = {
        "transactie": "huur" if form.get("transactie") == "huur" else "koop",
        "plaats": list(dict.fromkeys(plaats))[:20],
        "straal": next((s for s in STRALEN if str(s) == form.get("straal")), 0),
        "provincie": lijst("provincie", plaatsen.PROVINCIES),
        "postcode": list(dict.fromkeys(re.findall(r"\b[1-9]\d{1,3}\b", form.get("postcode", ""))))[:20],
        "type": lijst("type", TYPES), "kenmerk": lijst("kenmerk", KENMERKEN),
        "label_min": form.get("label_min") if form.get("label_min") in LABELS else None,
        "fase": "voor" if form.get("fase") == "voor" else "alles",
        "streng": form.get("streng") == "1",
    }
    for g in GETALLEN:
        f[g] = getal(form.get(g))
    return f


def naar_query(f):
    """Filter als lijst van (naam, waarde), voor een deelbare zoeklink."""
    uit = []
    for k, v in f.items():
        if isinstance(v, bool):
            uit += [(k, "1")] if v else []
        elif isinstance(v, list):
            uit += [(k, " ".join(v))] if k == "postcode" and v else [(k, x) for x in v]
        elif v and not (k == "fase" and v == "alles"):
            uit.append((k, str(v)))
    return uit


def onbekende_plaatsen(f):
    return [p for p in f["plaats"] if not plaatsen.zoek(*plaatsen.splits(p))]


def _in_gebied(w, f):
    if not (f["plaats"] or f["provincie"] or f["postcode"]):
        return True
    if w["provincie"] in f["provincie"]:
        return True
    if w["postcode"] and any(w["postcode"].startswith(p) for p in f["postcode"]):
        return True
    for label in f["plaats"]:
        naam, prov = plaatsen.splits(label)
        if norm(naam) == norm(w["plaats"]) and (not prov or not w["provincie"] or prov == w["provincie"]):
            return True
        if f["straal"] and w["lat"] is not None and any(
                plaatsen.afstand_km((p[2], p[3]), (w["lat"], w["lng"])) <= f["straal"]
                for p in plaatsen.zoek(naam, prov)):
            return True
    return False


def past(w, f):
    """Past de woning? Ontbrekende gegevens tellen als 'misschien', tenzij streng:
    juist vroege aankondigingen zijn vaak nog onvolledig."""
    if w["transactie"] != f["transactie"] or not _in_gebied(w, f):
        return False
    if f["fase"] == "voor" and fase(w) != "voor":
        return False
    misschien = not f["streng"]

    for veld in ("prijs", "m2", "perceel", "kamers", "slaapkamers", "bouwjaar"):
        laag, hoog = f.get(veld + "_min"), f.get(veld + "_max")
        if not (laag or hoog):
            continue
        if w[veld] is None:
            if not misschien:
                return False
        elif (laag and w[veld] < laag) or (hoog and w[veld] > hoog):
            return False
    if f["type"] and w["type"] not in f["type"]:
        onzeker = w["type"] is None or (w["type"] == "huis" and HUISTYPES & set(f["type"]))
        if not (misschien and onzeker):
            return False
    if f["label_min"]:
        if w["energielabel"] is None:
            if not misschien:
                return False
        elif LABELS.index(w["energielabel"]) > LABELS.index(f["label_min"]):
            return False
    if f["kenmerk"] and not set(f["kenmerk"]) <= set(w["kenmerken"]):
        # Noemt de bron wél kenmerken maar niet deze, dan gaan we uit van 'nee'.
        if w["kenmerken"] or not misschien:
            return False
    return True


def samenvatting(f):
    """Leesbare regels, voor de mail en de beheerpagina."""
    def bereik(veld, fmt):
        laag, hoog = f.get(veld + "_min"), f.get(veld + "_max")
        if laag and hoog:
            return f"{fmt(laag)} tot {fmt(hoog)}"
        return f"vanaf {fmt(laag)}" if laag else f"tot {fmt(hoog)}" if hoog else None

    waar = []
    if f["plaats"]:
        waar.append(", ".join(f["plaats"]) + (f" (+{f['straal']} km)" if f["straal"] else ""))
    waar += f["provincie"]
    if f["postcode"]:
        waar.append("postcode " + ", ".join(f["postcode"]))
    regels = [
        ("Zoekt", "Koopwoning" if f["transactie"] == "koop" else "Huurwoning"),
        ("Waar", " of ".join(waar) or "Heel Nederland"),
        ("Prijs", bereik("prijs", euro)),
        ("Woonoppervlakte", bereik("m2", lambda n: f"{n} m²")),
        ("Perceel", bereik("perceel", lambda n: f"{n} m²")),
        ("Kamers", bereik("kamers", str)),
        ("Slaapkamers", bereik("slaapkamers", str)),
        ("Bouwjaar", bereik("bouwjaar", str)),
        ("Type", ", ".join(TYPES[t] for t in f["type"])),
        ("Energielabel", f["label_min"] and f"{f['label_min']} of beter"),
        ("Kenmerken", ", ".join(KENMERKEN[k] for k in f["kenmerk"])),
        ("Fase", "Alleen nog niet op funda" if f["fase"] == "voor" else None),
        ("Onvolledige woningen", "Overslaan" if f["streng"] else None),
    ]
    return [(k, v) for k, v in regels if v]
