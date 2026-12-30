"""Woningen ophalen. Twee soorten bronnen, ingesteld in bronnen.json:

feed  een JSON- of XML-bestand dat een makelaar of softwareleverancier aanbiedt
site  de eigen website van een makelaar: sitemap + schema.org-gegevens (JSON-LD)
"""
import json
import os
import re
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zlib
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from . import config
from .model import dagen_geleden, maak_woning, nu, webadres

AGENT = "WoningzoekerBot"
MAX_BYTES = 30_000_000
VELDEN = ["straat", "adres", "huisnummer", "toevoeging", "postcode", "plaats", "provincie", "lat", "lng",
          "transactie", "type", "prijs", "m2", "perceel", "kamers", "slaapkamers", "bouwjaar", "energielabel",
          "kenmerken", "url", "foto", "omschrijving", "makelaar", "funda"]


@dataclass
class Resultaat:
    woningen: list = field(default_factory=list)  # (extern_id, woning, bestaand of None)
    actief: set | None = None                     # alle id's die nog te koop staan
    waarschuwingen: list = field(default_factory=list)


def haal(url, headers=None):
    if not webadres(url):
        raise ValueError(f"Ongeldig adres: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": f"{AGENT}/1.0 (+{config.BASE_URL})", **(headers or {})})
    with urllib.request.urlopen(req, timeout=20) as r:
        data = r.read(MAX_BYTES + 1)
    if data[:2] == b"\x1f\x8b":
        d = zlib.decompressobj(31)
        data = d.decompress(data, MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError(f"Antwoord te groot: {url}")
    return data


def pad(obj, route):
    """pad({'a': {'b': [1]}}, 'a.b.0') -> 1"""
    for deel in route.split(".") if route else []:
        if isinstance(obj, dict):
            obj = obj.get(deel)
        elif isinstance(obj, list) and deel.isdigit() and int(deel) < len(obj):
            obj = obj[int(deel)]
        else:
            return None
    return obj


def _xml(el):
    """XML-element als dict; herhaalde tags worden een lijst, attributen krijgen een @."""
    uit = {"@" + k: v for k, v in el.attrib.items()}
    for kind in el:
        tag, waarde = kind.tag.split("}")[-1], _xml(kind)
        if tag in uit:
            uit[tag] = (uit[tag] if isinstance(uit[tag], list) else [uit[tag]]) + [waarde]
        else:
            uit[tag] = waarde
    tekst = (el.text or "").strip()
    if not uit:
        return tekst
    return uit | ({"#": tekst} if tekst else {})


def lees_feed(cfg, c=None):
    headers = {k: os.path.expandvars(v) for k, v in cfg.get("headers", {}).items()}
    data = haal(os.path.expandvars(cfg["url"]), headers)
    if data.lstrip()[:1] == b"<":
        inhoud = _xml(ET.fromstring(data))
    else:
        inhoud = json.loads(data)
    items = pad(inhoud, cfg.get("items", ""))
    items = [items] if isinstance(items, dict) else items
    if not isinstance(items, list):
        raise ValueError(f"Geen lijst gevonden op '{cfg.get('items', '')}'")

    velden, vast = cfg.get("velden", {}), cfg.get("vast", {})
    weg = {str(x).lower() for x in cfg.get("status_overslaan", [])}
    res = Resultaat(actief=set())
    for item in items:
        eid = pad(item, cfg.get("id", "id"))
        if eid in (None, "") or isinstance(eid, (dict, list)):
            res.waarschuwingen.append("Item zonder id overgeslagen")
            continue
        eid = str(eid)
        if weg and str(pad(item, cfg.get("status", "status"))).lower() in weg:
            continue
        res.actief.add(eid)
        ruw = dict(vast) | {v: pad(item, velden.get(v, v)) for v in VELDEN
                            if pad(item, velden.get(v, v)) not in (None, "")}
        ruw.setdefault("makelaar", cfg["naam"])
        try:
            res.woningen.append((eid, maak_woning(ruw), None))
        except ValueError as e:
            res.waarschuwingen.append(f"{eid}: {e}")
    return res


class _JsonLd(HTMLParser):
    def __init__(self):
        super().__init__()
        self.blokken, self.aan, self.meta = [], False, {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "script" and (a.get("type") or "").lower().strip() == "application/ld+json":
            self.aan = True
            self.blokken.append("")
        elif tag == "meta" and a.get("property"):
            self.meta[a["property"]] = a.get("content")

    def handle_endtag(self, tag):
        if tag == "script":
            self.aan = False

    def handle_data(self, data):
        if self.aan:
            self.blokken[-1] += data


def _knopen(x):
    if isinstance(x, dict):
        yield x
        x = list(x.values())
    if isinstance(x, list):
        for y in x:
            yield from _knopen(y)


def _eerste(x):
    return x[0] if isinstance(x, list) and x else x


def _waarde(x):
    """schema.org-getal: 100, '100' of {'@type': 'QuantitativeValue', 'value': 100}"""
    x = _eerste(x)
    return x.get("value") if isinstance(x, dict) else x


WOONTYPES = {"Apartment", "House", "SingleFamilyResidence", "Residence", "Accommodation", "RealEstateListing"}


def woning_uit_html(html, url, makelaar=None):
    """Woning uit JSON-LD. None = geen (beschikbare) woningpagina."""
    p = _JsonLd()
    p.feed(html)
    knopen = []
    for blok in p.blokken:
        try:
            knopen += _knopen(json.loads(blok, strict=False))
        except (ValueError, RecursionError):
            continue

    def soorten(k):
        t = k.get("@type")
        return {str(x).split("/")[-1] for x in (t if isinstance(t, list) else [t])}

    huizen = [k for k in knopen if soorten(k) & WOONTYPES]
    if not huizen:
        return None
    # Het adres moet van de woning zijn, niet van het makelaarskantoor.
    met_adres = [k for k in huizen if isinstance(_eerste(k.get("address")), dict)]
    if not met_adres:
        return None
    a = _eerste(met_adres[0]["address"])

    def zoek(*namen):
        for n in namen:
            for k in huizen:
                v = _waarde(k.get(n))
                if v not in (None, "") and not isinstance(v, (dict, list)):
                    return v
        return None

    aanbod = [k for k in knopen if soorten(k) & {"Offer", "AggregateOffer"}]
    status = " ".join(str(k.get("availability", "")) for k in aanbod)
    if re.search(r"SoldOut|OutOfStock|Discontinued", status):
        return None
    spec = [_eerste(k.get("priceSpecification")) for k in aanbod]
    prijs = next((v for k in aanbod for v in (k.get("price"), k.get("lowPrice")) if v), None) or next(
        (s["price"] for s in spec if isinstance(s, dict) and s.get("price")), None)
    huur = any("LeaseOut" in str(k.get("businessFunction")) for k in aanbod) or re.search(
        r"te-huur|/huur|/rent", urlsplit(url).path)
    soort = sorted(soorten(met_adres[0]) & {"Apartment", "House", "SingleFamilyResidence"})
    geo = next((g for k in huizen if isinstance(g := _eerste(k.get("geo")), dict)), {})
    foto = _eerste(zoek("image")) or next(
        (i.get("url") for k in huizen if isinstance(i := _eerste(k.get("image")), dict)), None) or p.meta.get("og:image")
    return maak_woning({
        "adres": a.get("streetAddress"), "postcode": a.get("postalCode"), "plaats": a.get("addressLocality"),
        "provincie": a.get("addressRegion"), "lat": geo.get("latitude"), "lng": geo.get("longitude"),
        "transactie": "huur" if huur else "koop", "type": zoek("accommodationCategory") or (soort[0] if soort else None),
        "prijs": prijs, "m2": zoek("floorSize"), "perceel": zoek("lotSize"),
        "kamers": zoek("numberOfRooms"), "slaapkamers": zoek("numberOfBedrooms"), "bouwjaar": zoek("yearBuilt"),
        "omschrijving": zoek("description"), "url": url, "foto": urljoin(url, str(foto)) if foto else None,
        "makelaar": makelaar,
    })


def _sitemap(url, mag, wacht, diepte=0, teller=None):
    teller = teller if teller is not None else [0]
    teller[0] += 1
    if teller[0] > 50:
        raise ValueError("Te veel sitemaps; geef een specifiekere sitemap op")
    if not mag(url):
        raise ValueError(f"robots.txt staat {url} niet toe")
    if teller[0] > 1:
        time.sleep(wacht)
    wortel = ET.fromstring(haal(url))
    locs = [(e.text or "").strip() for e in wortel.findall("./{*}*/{*}loc")]
    if wortel.tag.endswith("sitemapindex"):
        if diepte >= 2:
            return []
        return [u for s in locs for u in _sitemap(s, mag, wacht, diepte + 1, teller)]
    return locs


def lees_site(cfg, c):
    """Bezoekt per ronde een beperkt aantal pagina's: eerst nieuwe, dan de voorraad."""
    naam, start = cfg["naam"], cfg["sitemap"]
    host = urlsplit(start).netloc
    robots = RobotFileParser()
    try:
        robots.parse(haal(urljoin(start, "/robots.txt")).decode("utf-8", "replace").splitlines())
    except urllib.error.HTTPError as e:
        if e.code not in (404, 410):  # zonder duidelijk antwoord blijven we weg
            raise
        robots.parse([])

    def mag(u):
        return urlsplit(u).netloc == host and robots.can_fetch(AGENT, u)

    wacht = max(float(cfg.get("wachttijd", 2)), float(robots.crawl_delay(AGENT) or 0))
    patroon = re.compile(cfg["url_patroon"])
    urls = {u for u in _sitemap(start, mag, wacht) if patroon.search(u) and mag(u)}
    if not urls:
        raise ValueError("Geen woningpagina's in de sitemap; klopt url_patroon?")

    bekend = {r["url"] for r in c.execute("SELECT url FROM paginas WHERE bron=?", (naam,))}
    c.executemany("INSERT INTO paginas (bron, url, basis) VALUES (?,?,?)",
                  [(naam, u, int(not bekend)) for u in urls - bekend])
    c.executemany("DELETE FROM paginas WHERE bron=? AND url=?", [(naam, u) for u in bekend - urls])
    c.commit()  # geen schrijfslot vasthouden tijdens het ophalen
    rij = c.execute("""SELECT url, basis FROM paginas WHERE bron=? AND (opgehaald IS NULL OR opgehaald < ?)
                       ORDER BY opgehaald IS NOT NULL, basis, opgehaald LIMIT ?""",
                    (naam, dagen_geleden(1), int(cfg.get("max_per_ronde", 40)))).fetchall()
    res = Resultaat(actief=set(urls))
    gedaan = []
    for r in rij:
        time.sleep(wacht)
        try:
            w = woning_uit_html(haal(r["url"]).decode("utf-8", "replace"), r["url"], cfg.get("makelaar", naam))
        except urllib.error.HTTPError as e:
            if e.code in (403, 429, 503):
                res.waarschuwingen.append(f"Site weigert ({e.code}); deze ronde gestopt")
                break
            w = None
            res.waarschuwingen.append(f"{r['url']}: {e}")
        except (OSError, ValueError) as e:
            res.waarschuwingen.append(f"{r['url']}: {e}")
            if isinstance(e, OSError):
                continue  # tijdelijk netwerkprobleem: volgende ronde opnieuw
            w = None
        gedaan.append((nu(), naam, r["url"]))
        if w:
            res.woningen.append((r["url"], w, bool(r["basis"])))
        else:
            res.actief.discard(r["url"])
    c.executemany("UPDATE paginas SET opgehaald=? WHERE bron=? AND url=?", gedaan)
    return res


SOORTEN = {"feed": lees_feed, "site": lees_site}
VERPLICHT = {"feed": ["naam", "url"], "site": ["naam", "sitemap", "url_patroon"]}


def laad_config():
    if not config.BRONNEN_PAD.exists():
        return []
    lijst = json.loads(config.BRONNEN_PAD.read_text("utf-8"))
    namen = set()
    for b in lijst:
        if b.get("soort") not in SOORTEN:
            raise ValueError(f"Onbekende soort bron: {b.get('soort')}")
        mist = [v for v in VERPLICHT[b["soort"]] if not b.get(v)]
        if mist or b["naam"] in namen or b["naam"].startswith("makelaar:"):
            raise ValueError(f"Bron {b.get('naam')}: {'mist ' + ', '.join(mist) if mist else 'naam niet toegestaan of dubbel'}")
        namen.add(b["naam"])
    return [b for b in lijst if b.get("aan", True)]
