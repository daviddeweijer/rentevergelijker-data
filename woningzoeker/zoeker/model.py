"""Eén vaste vorm voor een woning, ongeacht de bron."""
import math
import re
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit

from . import config, plaatsen
from .plaatsen import norm

TYPES = {
    "appartement": "Appartement", "studio": "Studio", "tussenwoning": "Tussenwoning",
    "hoekwoning": "Hoekwoning", "twee-onder-een-kap": "Twee-onder-een-kap",
    "geschakeld": "Geschakelde woning", "vrijstaand": "Vrijstaande woning",
    "huis": "Woonhuis (soort onbekend)", "woonboot": "Woonboot of woonwagen",
    "bouwgrond": "Bouwgrond", "overig": "Overig",
}
HUISTYPES = {"tussenwoning", "hoekwoning", "twee-onder-een-kap", "geschakeld", "vrijstaand"}
KENMERKEN = {
    "tuin": "Tuin", "balkon": "Balkon of dakterras", "garage": "Garage", "parkeren": "Eigen parkeerplaats",
    "schuur": "Schuur of berging", "lift": "Lift", "gelijkvloers": "Alles gelijkvloers",
    "zonnepanelen": "Zonnepanelen", "nieuwbouw": "Nieuwbouw", "kluswoning": "Kluswoning",
}
LABELS = ["A++++", "A+++", "A++", "A+", "A", "B", "C", "D", "E", "F", "G"]

_TYPE_REGELS = [  # volgorde telt: 'halfvrijstaand' moet vóór 'vrijstaand'
    (r"onder (1|een) kap|halfvrijstaand|semi detached", "twee-onder-een-kap"),
    (r"geschakeld", "geschakeld"),
    (r"vrijstaand|villa|bungalow|landhuis|boerderij|woonboerderij|^detached", "vrijstaand"),
    (r"hoek(woning|huis)|eindwoning", "hoekwoning"),
    (r"tussen(woning|huis)|rijtjes", "tussenwoning"),
    (r"studio", "studio"),
    (r"appartement|apartment|flat|penthouse|maisonnette|portiek|bovenwoning|benedenwoning|galerij", "appartement"),
    (r"woonboot|woonwagen|stacaravan|woonark", "woonboot"),
    (r"bouwgrond|bouwkavel|kavel", "bouwgrond"),
    (r"huis|woning|house|singlefamilyresidence|residence", "huis"),
]


def nu():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def dagen_geleden(n):
    return (datetime.now(timezone.utc) - timedelta(days=n)).strftime("%Y-%m-%dT%H:%M:%SZ")


def getal(x):
    """'€ 425.000 k.k.' -> 425000, '112,5 m²' -> 112. Geen getal of nul -> None."""
    if isinstance(x, bool) or x is None:
        return None
    if isinstance(x, (int, float)):
        return int(x) if math.isfinite(x) and x > 0 else None
    m = re.search(r"\d[\d.,]*", str(x))
    if not m:
        return None
    s = m[0].rstrip(".,")
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+([.,]\d{1,2})?", s):
        s = re.sub(r"[.,]\d{1,2}$", "", s)
        s = re.sub(r"[.,]", "", s)
    s = re.split(r"[.,]", s)[0]
    return int(s[:12]) or None


def type_van(tekst):
    if tekst in TYPES:
        return tekst
    t = norm(tekst)
    if not t:
        return None
    return next((soort for patroon, soort in _TYPE_REGELS if re.search(patroon, t)), "overig")


def webadres(u):
    """Alleen http(s): deze links komen op de site terecht."""
    u = str(u or "").strip()
    try:
        d = urlsplit(u)
    except ValueError:
        return None
    return u if d.scheme in ("http", "https") and d.netloc and not re.search(r"\s", u) else None


def _tekst(x, maximum=200):
    if isinstance(x, (dict, list)) or x is None:
        return None
    return re.sub(r"\s+", " ", str(x)).strip()[:maximum] or None


def _coord(x, laag, hoog):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if laag <= x <= hoog else None


def _funda(x):
    """'nee', 'ja', een datum (sinds wanneer) of None als de bron het niet zegt."""
    if x is None or x == "":
        return None
    if isinstance(x, bool):
        return "ja" if x else "nee"
    t = str(x).strip().lower()
    if t in ("nee", "ja"):
        return t
    try:
        return date.fromisoformat(t[:10]).isoformat()
    except ValueError:
        raise ValueError("funda moet 'ja', 'nee' of een datum (JJJJ-MM-DD) zijn") from None


def maak_woning(d):
    """Maakt van ruwe brondata een schone woning; ValueError als het onbruikbaar is."""
    if not isinstance(d, dict):
        raise ValueError("Woning moet een object zijn")
    straat, nummer, toev = _tekst(d.get("straat")), _tekst(d.get("huisnummer"), 20), _tekst(d.get("toevoeging"), 20)
    if d.get("adres") and not straat:
        straat = _tekst(d["adres"])
    if straat and not nummer:
        m = re.fullmatch(r"(.*?\D)\s+(\d{1,5})\s*[-/ ]?\s*([A-Za-z0-9-]{0,8})", straat)
        if m:
            straat, nummer, toev = m[1].rstrip(" ,"), m[2], toev or m[3] or None
    elif nummer:
        m = re.fullmatch(r"(\d+)\s*[-/ ]?\s*(.*)", nummer)
        if m:
            nummer, toev = m[1], toev or m[2] or None

    pc = re.sub(r"\s", "", str(d.get("postcode") or "")).upper()
    plaats = _tekst(d.get("plaats"), 80)
    if not plaats:
        raise ValueError("Plaats ontbreekt")
    plaats, prov_uit_naam = plaatsen.splits(plaats)
    prov = plaatsen.provincie(d.get("provincie")) or prov_uit_naam
    bekend = plaatsen.zoek(plaats, prov)
    if len({p[1] for p in bekend}) == 1:
        prov = bekend[0][1]
    lat, lng = _coord(d.get("lat"), 50, 54), _coord(d.get("lng"), 3, 8)
    if lat is None or lng is None:
        lat = lng = None
        if len(bekend) == 1:
            lat, lng = bekend[0][2:]

    transactie = norm(d.get("transactie") or "koop")
    transactie = "huur" if re.search(r"huur|rent|lease", transactie) else "koop"
    label = str(d.get("energielabel") or "").upper().replace(" ", "")
    kenmerken = d.get("kenmerken") or []
    if isinstance(kenmerken, str):
        kenmerken = kenmerken.split(",")
    kenmerken = {norm(k) for k in kenmerken if isinstance(k, str)}
    bouwjaar = getal(d.get("bouwjaar"))
    return {
        "straat": straat, "huisnummer": nummer, "toevoeging": toev,
        "postcode": pc if re.fullmatch(r"[1-9]\d{3}([A-Z]{2})?", pc) else None,
        "plaats": plaats, "provincie": prov, "lat": lat, "lng": lng,
        "transactie": transactie, "type": type_van(d.get("type")),
        "prijs": getal(d.get("prijs")), "m2": getal(d.get("m2")), "perceel": getal(d.get("perceel")),
        "kamers": getal(d.get("kamers")), "slaapkamers": getal(d.get("slaapkamers")),
        "bouwjaar": bouwjaar if bouwjaar and 1000 < bouwjaar < 2100 else None,
        "energielabel": label if label in LABELS else None,
        "kenmerken": [k for k in KENMERKEN if k in kenmerken],
        "url": webadres(d.get("url")), "foto": webadres(d.get("foto")),
        "omschrijving": _tekst(d.get("omschrijving"), 600),
        "makelaar": _tekst(d.get("makelaar"), 100), "funda": _funda(d.get("funda")),
    }


def adres_sleutel(w, bron, extern_id):
    """Zelfde adres bij twee bronnen = zelfde sleutel, zodat de woning maar één keer in de lijst staat."""
    if w["huisnummer"]:
        nr = w["huisnummer"] + "-" + norm(w["toevoeging"]).replace(" ", "")
        if w["postcode"] and len(w["postcode"]) == 6:
            return f"{w['transactie']}|{w['postcode']}|{nr}"
        if w["straat"]:
            return f"{w['transactie']}|{norm(w['plaats'])}|{norm(w['straat'])}|{nr}"
    return f"{bron}|{extern_id}"


def fase(w):
    """voor = nog niet op funda, net = pas op funda, oud = al langer, op = datum onbekend."""
    f = w.get("funda")
    if f is None:
        return "onbekend"
    if f == "nee":
        return "voor"
    if f == "ja":
        return "op"
    if f > nu()[:10]:  # aangekondigde funda-datum ligt nog in de toekomst
        return "voor"
    return "net" if f >= dagen_geleden(config.NET_OP_FUNDA_DAGEN)[:10] else "oud"


FASE_TEKST = {"voor": "Nog niet op funda", "net": "Net op funda", "op": "Staat op funda",
              "oud": "Staat op funda", "onbekend": "Via makelaar"}


def adres(w):
    if not w.get("straat"):
        return "Adres op aanvraag"
    return " ".join(x for x in (w["straat"], w["huisnummer"], w["toevoeging"]) if x)


def euro(n):
    return "€ " + f"{n:,}".replace(",", ".")


def prijs(w):
    if not w.get("prijs"):
        return "Prijs op aanvraag"
    return euro(w["prijs"]) + (" p/m" if w["transactie"] == "huur" else "")
