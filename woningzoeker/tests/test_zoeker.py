import http.server
import json
import re
import threading

import pytest

from zoeker import bronnen, config, db, export, model, sync
from zoeker.web import code_hash, maak_app

VANDAAG = model.nu()[:10]


def woning(**k):
    return model.maak_woning({"straat": "Kerkstraat", "huisnummer": "12", "postcode": "3511 AB", "plaats": "Utrecht",
                              "prijs": "€ 425.000 k.k.", "m2": "95 m²", "type": "Appartement"} | k)


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "VAR", tmp_path)
    monkeypatch.setattr(config, "DB_PAD", tmp_path / "t.db")
    return maak_app()


@pytest.fixture
def server():
    paginas, gezien = {}, []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            gezien.append(self.path)
            body = paginas.get(self.path)
            self.send_response(200 if body is not None else 404)
            self.end_headers()
            self.wfile.write((body or "").encode())

        def log_message(self, *a):
            pass

    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    s.paginas, s.gezien, s.basis = paginas, gezien, f"http://127.0.0.1:{s.server_port}"
    yield s
    s.shutdown()


def bewaar(eid="1", bron="b", bestaand=False, **k):
    with db.verbinding() as c:
        db.bewaar_woning(c, bron, eid, woning(**k), bestaand)


def lijst():
    with db.verbinding() as c:
        return db.actieve_woningen(c)


@pytest.mark.parametrize("ruw,uit", [("€ 425.000 k.k.", 425000), ("€ 425.000,-", 425000), ("1.450,50", 1450), ("112,5 m²", 112),
                                     ("425000.00", 425000), (99.7, 99), ("n.o.t.k.", None), (0, None), (float("nan"), None), (True, None)])
def test_getal(ruw, uit):
    assert model.getal(ruw) == uit


@pytest.mark.parametrize("ruw,uit", [("2-onder-1-kapwoning", "twee-onder-een-kap"), ("Halfvrijstaande woning", "twee-onder-een-kap"),
                                     ("Vrijstaande villa", "vrijstaand"), ("Eengezinswoning, hoekwoning", "hoekwoning"),
                                     ("SingleFamilyResidence", "huis"), ("Bovenwoning", "appartement"), (None, None)])
def test_type(ruw, uit):
    assert model.type_van(ruw) == uit


def test_adres_en_onveilige_link():
    w = model.maak_woning({"adres": "Lange Nieuwstraat 12-A", "plaats": "Utrecht", "url": "javascript:alert(1)"})
    assert (w["straat"], w["huisnummer"], w["toevoeging"]) == ("Lange Nieuwstraat", "12", "A")
    assert w["url"] is None and w["provincie"] == "Utrecht"


def test_fase():
    assert model.fase({"funda": "nee"}) == "voor"
    assert model.fase({"funda": "2999-01-01"}) == "voor"
    assert model.fase({"funda": VANDAAG}) == "net"
    assert model.fase({"funda": "2020-01-01"}) == "oud"
    assert model.fase({"funda": None}) == "onbekend"


def test_nieuwste_bovenaan_en_oud_is_geen_nieuws(app):
    for eid, nr in (("1", "1"), ("2", "2"), ("3", "3")):
        bewaar(eid, huisnummer=nr)
    bewaar("4", huisnummer="4", bestaand=True)
    with db.verbinding() as c:
        c.execute("UPDATE woningen SET eerst_gezien=? WHERE extern_id='1'", (model.dagen_geleden(1),))
        c.execute("UPDATE woningen SET eerst_gezien=? WHERE extern_id='2'", (model.dagen_geleden(40),))
    assert [(w["huisnummer"], w["nieuws"]) for w in lijst()] == [("3", True), ("1", True), ("4", False), ("2", False)]


def test_dubbel_adres_en_bestaande_voorraad(app):
    bewaar("1", "a", bestaand=True)
    bewaar("x", "b")  # zelfde adres, al bekend via bron a
    assert [w["nieuws"] for w in lijst()] == [False]


def test_prijsverlaging_is_nieuws(app):
    bewaar("1", bestaand=True)
    bewaar("1", prijs=395000)
    w = lijst()[0]
    assert (w["nieuws"], w["verlaagd"], w["vorige_prijs"]) == (True, True, 425000)
    bewaar("1", prijs=410000)
    assert not lijst()[0]["nieuws"]


def test_export(app, tmp_path):
    bewaar(omschrijving='</script>"', funda="nee")
    assert export.exporteer(tmp_path / "uit") == 1
    d = json.loads((tmp_path / "uit/woningen.json").read_text())
    assert d["woningen"][0]["fase"] == "voor" and "bron" not in d["woningen"][0] and not d["demo"]
    assert (tmp_path / "uit/index.html").exists() and (tmp_path / "uit/plaatsen.json").exists()
    with db.verbinding() as c:
        c.execute("DELETE FROM woningen")
    assert export.exporteer(tmp_path / "uit") == 0
    assert json.loads((tmp_path / "uit/woningen.json").read_text())["woningen"] == []


def test_server_toont_site(app):
    c = app.test_client()
    for pad in ("/", "/app.js", "/stijl.css", "/plaatsen.json", "/woningen.json"):
        assert c.get(pad).status_code == 200
    assert c.get("/bestaat-niet").status_code == 404


def test_makelaar(app):
    with db.verbinding() as con:
        con.execute("INSERT INTO makelaars (naam, code_hash) VALUES ('M', ?)", (code_hash("geheim"),))
    c = app.test_client()
    assert c.get("/makelaar").status_code == 302
    c.post("/makelaar/login", data={"code": "geheim"})
    c.post("/makelaar", data={"straat": "Dorpsstraat", "huisnummer": "3", "postcode": "3701AA", "plaats": "Zeist",
                              "prijs": "300000", "funda": "nee"})
    assert [w["fase"] for w in c.get("/woningen.json").get_json()["woningen"]] == ["voor"]
    eid = re.search(r'name="id" value="([^"]+)"', c.get("/makelaar").text)[1]
    c.post("/makelaar", data={"actie": "funda", "id": eid})
    assert "Net op funda" in c.get("/makelaar").text
    c.post("/makelaar", data={"actie": "intrekken", "id": eid})
    assert c.get("/woningen.json").get_json()["woningen"] == []


def test_api(app):
    with db.verbinding() as con:
        con.execute("INSERT INTO makelaars (naam, code_hash) VALUES ('M', ?)", (code_hash("geheim"),))
    c, h = app.test_client(), {"Authorization": "Bearer geheim"}
    w = {"id": "a/1", "straat": "Plein", "plaats": "Zeist", "prijs": 1}
    assert c.post("/api/woningen", json=w).status_code == 401
    assert c.post("/api/woningen", json=w, headers=h).get_json() == {"id": "a/1"}
    assert c.post("/api/woningen", json={"prijs": 1}, headers=h).status_code == 400
    assert c.delete("/api/woningen/a/1", headers=h).status_code == 204
    assert c.delete("/api/woningen/a/1", headers=h).status_code == 404


def test_feed_json(app, server):
    items = [{"code": i, "st": "beschikbaar", "a": {"s": "Laan", "n": i}, "p": 300000} for i in range(1, 6)]
    cfg = {"naam": "F", "soort": "feed", "url": server.basis + "/f", "items": "r", "id": "code", "status": "st",
           "status_overslaan": ["Verkocht"], "velden": {"straat": "a.s", "huisnummer": "a.n", "prijs": "p"}, "vast": {"plaats": "Zeist"}}
    def zet():
        server.paginas["/f"] = json.dumps({"r": items})
    def stand():
        return {w["huisnummer"]: w["nieuws"] for w in lijst()}
    zet()
    assert sync.sync_bron(cfg)
    assert stand() == {str(i): False for i in range(1, 6)}  # beginvoorraad is geen nieuws
    items[0]["st"] = "verkocht"
    items.append({"code": 6, "a": {"s": "Laan", "n": 6}, "p": 1})
    zet()
    assert sync.sync_bron(cfg)
    assert stand() == {"2": False, "3": False, "4": False, "5": False, "6": True}
    items.clear()
    zet()
    assert not sync.sync_bron(cfg)  # lege feed wist de voorraad niet
    assert len(stand()) == 5


def test_feed_xml(server):
    server.paginas["/x"] = '<r xmlns="urn:x"><o nr="7"><plaats>Zeist</plaats><straat>Laan 3</straat><f><u>https://a.nl/1.jpg</u><u>b</u></f></o></r>'
    res = bronnen.lees_feed({"naam": "X", "url": server.basis + "/x", "items": "o", "id": "@nr", "velden": {"foto": "f.u.0"}})
    eid, w, _ = res.woningen[0]
    assert (eid, w["huisnummer"], w["foto"]) == ("7", "3", "https://a.nl/1.jpg")


def pagina(nr, extra=""):
    return '<script type="application/ld+json">' + json.dumps({"@context": "https://schema.org", "@graph": [
        {"@type": "RealEstateAgent", "address": {"@type": "PostalAddress", "streetAddress": "Kantoor 1", "addressLocality": "Breda"}},
        {"@type": "House", "address": {"@type": "PostalAddress", "streetAddress": f"Laan {nr}", "postalCode": "3701 AA", "addressLocality": "Zeist"},
         "floorSize": {"@type": "QuantitativeValue", "value": 120}, "offers": {"@type": "Offer", "price": "450000", "availability": extra}}]}) + "</script>"


def test_site(app, server):
    def kaart(*urls):
        server.paginas["/s.xml"] = '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + "".join(
            f"<url><loc>{server.basis}{u}</loc></url>" for u in urls) + "</urlset>"
    server.paginas |= {"/robots.txt": "User-agent: *\nDisallow: /aanbod/geheim", "/aanbod/1": pagina(1), "/aanbod/2": pagina(2),
                       "/aanbod/3": pagina(3), "/aanbod/4": pagina(4, "https://schema.org/SoldOut"), "/aanbod/geheim": pagina(9)}
    cfg = {"naam": "S", "soort": "site", "sitemap": server.basis + "/s.xml", "url_patroon": "/aanbod/", "wachttijd": 0, "max_per_ronde": 1}
    kaart("/aanbod/1", "/aanbod/2", "/aanbod/geheim", "/contact")
    assert sync.sync_bron(cfg)
    kaart("/aanbod/1", "/aanbod/2", "/aanbod/3", "/aanbod/4", "/aanbod/geheim")
    for _ in range(3):
        assert sync.sync_bron(cfg)
    with db.verbinding() as c:
        ws = {w["huisnummer"]: w for w in db.actieve_woningen(c)}
    assert {k: w["nieuws"] for k, w in ws.items()} == {"1": False, "2": False, "3": True}
    assert (ws["3"]["m2"], ws["3"]["prijs"], ws["3"]["plaats"]) == (120, 450000, "Zeist")
    assert "/aanbod/geheim" not in server.gezien and "/contact" not in server.gezien


def test_robots_verbiedt_alles(app, server):
    server.paginas |= {"/robots.txt": "User-agent: *\nDisallow: /"}
    assert not sync.sync_bron({"naam": "S", "soort": "site", "sitemap": server.basis + "/s.xml", "url_patroon": "x"})
    assert server.gezien == ["/robots.txt"]
