"""Nederlandse plaatsen met provincie en coördinaten (GeoNames, CC BY 4.0)."""
import json
import re
import unicodedata
from math import asin, cos, radians, sin, sqrt
from pathlib import Path

PROVINCIES = ["Drenthe", "Flevoland", "Friesland", "Gelderland", "Groningen", "Limburg",
              "Noord-Brabant", "Noord-Holland", "Overijssel", "Utrecht", "Zeeland", "Zuid-Holland"]
ALIASSEN = {"den bosch": "s hertogenbosch", "s gravenhage": "den haag"}


def norm(tekst):
    t = unicodedata.normalize("NFKD", str(tekst or "")).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"[^a-z0-9]+", " ", t).strip()
    return ALIASSEN.get(t, t)


_PROV = {norm(p): p for p in PROVINCIES} | {"fryslan": "Friesland", "brabant": "Noord-Brabant"}
_OP_NAAM = {}
for _n, _p, _lat, _lng in json.loads((Path(__file__).parent / "data/plaatsen.json").read_text("utf-8")):
    _OP_NAAM.setdefault(norm(_n), []).append((_n, _p, _lat, _lng))

# Labels voor de suggestielijst; alleen dubbele namen krijgen de provincie erbij.
LABELS = sorted(n if len(v) == 1 else f"{n} ({p})" for v in _OP_NAAM.values() for n, p, _, _ in v)


def provincie(tekst):
    return _PROV.get(norm(tekst))


def splits(label):
    """'Hengelo (Overijssel)' -> ('Hengelo', 'Overijssel')"""
    m = re.fullmatch(r"\s*(.+?)\s*\(([^)]+)\)\s*", label)
    if m and provincie(m[2]):
        return m[1], provincie(m[2])
    return label.strip(), None


def zoek(naam, prov=None):
    """Alle bekende plaatsen met deze naam, eventueel binnen één provincie."""
    return [p for p in _OP_NAAM.get(norm(naam), []) if prov is None or p[1] == prov]


def afstand_km(a, b):
    la1, lo1, la2, lo2 = map(radians, (*a, *b))
    h = sin((la2 - la1) / 2) ** 2 + cos(la1) * cos(la2) * sin((lo2 - lo1) / 2) ** 2
    return 12742 * asin(sqrt(h))
