import email
import http.server
import json
import re
import threading
from datetime import datetime, timedelta
from email import policy

import pytest
from werkzeug.datastructures import MultiDict

from zoeker import bronnen, config, db, filters, meldingen, model, sync
from zoeker.web import code_hash, maak_app

VANDAAG = model.nu()[:10]


def woning(**k):
    return model.maak_woning({"straat": "Kerkstraat", "huisnummer": "12", "postcode": "3511 AB", "plaats": "Utrecht",
                              "prijs": "€ 425.000 k.k.", "m2": "95 m²", "type": "Appartement"} | k)


def filt(*paren, **k):
    return filters.uit_formulier(MultiDict([*paren, *k.items()]))


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "VAR", tmp_path)
    monkeypatch.setattr(config, "DB_PAD", tmp_path / "t.db")
    monkeypatch.setattr(config, "SMTP_HOST", "")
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


def mails(app):
    return [email.message_from_bytes(p.read_bytes(), policy=policy.default)
            for p in sorted((config.VAR / "uitgaand").glob("*.eml"))]


def ronde(app, moment=None):
    with app.app_context():
        return meldingen.verstuur_alles(moment)


def bewaar(eid="1", bron="b", bestaand=False, **k):
    with db.verbinding() as c:
        db.bewaar_woning(c, bron, eid, woning(**k), bestaand)


def abonneer(app, freq="direct", **velden):
    c = app.test_client()
    r = c.post("/melding", data={"email": "ik@example.com", "akkoord": "1", "frequentie": freq} | velden)
    assert r.status_code == 200
    pad = re.search(r"/melding/\S+", mails(app)[-1].get_body(("plain",)).get_content())[0]
    c.post(pad, data={"actie": "bevestig"})
    return pad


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


def test_filter_gebied():
    assert filters.past(woning(), filt())
    assert filters.past(woning(), filt(plaats="utrecht"))
    assert not filters.past(woning(), filt(plaats="Zeist"))
    assert filters.past(woning(), filt(plaats="Zeist", straal="15"))
    assert filters.past(woning(), filt(plaats="Zeist", provincie="Utrecht"))
    assert filters.past(woning(), filt(postcode="1011, 35"))
    assert filters.past(woning(plaats="Den Bosch"), filt(plaats="'s-Hertogenbosch"))
    ov = woning(plaats="Hengelo", provincie="Overijssel")
    assert filters.past(ov, filt(plaats="Hengelo (Overijssel)"))
    assert not filters.past(ov, filt(plaats="Hengelo (Gelderland)", straal="10"))


def test_filter_wensen():
    assert filters.past(woning(), filt(prijs_max="450000", m2_min="90", type="appartement"))
    assert not filters.past(woning(), filt(m2_min="100"))
    assert not filters.past(woning(), filt(type="vrijstaand"))
    assert not filters.past(woning(), filt(transactie="huur"))
    assert not filters.past(woning(energielabel="C"), filt(label_min="B"))
    assert filters.past(woning(kenmerken=["tuin", "garage"]), filt(kenmerk="tuin"))
    assert not filters.past(woning(kenmerken=["balkon"]), filt(kenmerk="tuin"))


def test_onvolledige_woning_alleen_weg_bij_streng():
    w = woning(m2=None, type="woonhuis")
    assert filters.past(w, filt(m2_min="100", type="hoekwoning"))
    assert not filters.past(w, filt(m2_min="100", type="hoekwoning", streng="1"))


def test_query_heen_en_terug():
    f = filt(("plaats", "Zeist"), ("plaats", "Hengelo (Overijssel)"), ("type", "studio"), straal="5", postcode="35 1011",
             prijs_max="300000", fase="voor", streng="1", label_min="A++")
    assert filters.uit_formulier(MultiDict(filters.naar_query(f))) == f


def test_melding_van_aanmelden_tot_afmelden(app):
    c = app.test_client()
    c.post("/melding", data={"email": "ik@example.com", "akkoord": "1", "plaats": "Utrecht"})
    bewaar(funda="nee")
    assert ronde(app) == (0, 0)  # niet bevestigd, dus geen woningmail
    pad = re.search(r"/melding/\S+", mails(app)[0].get_body(("plain",)).get_content())[0]
    c.get(pad)
    assert ronde(app) == (0, 0)  # alleen openen (mailscanner) bevestigt niet
    c.post(pad, data={"actie": "bevestig"})
    assert ronde(app) == (1, 0)
    m = mails(app)[-1]
    assert "Kerkstraat 12" in m["Subject"] and "Nog niet op funda" in m.get_body(("html",)).get_content()
    assert m["List-Unsubscribe"] == f"<{config.BASE_URL}{pad}/afmelden>"
    assert ronde(app) == (0, 0)  # nooit dubbel
    c.post(pad + "/afmelden", data={"List-Unsubscribe": "One-Click"})
    assert c.get(pad).status_code == 404
    with db.verbinding() as con:
        assert con.execute("SELECT count(*) FROM verzonden").fetchone()[0] == 0


def test_dubbel_adres_en_bestaande_voorraad(app):
    abonneer(app)
    bewaar("1", "a", bestaand=True)
    bewaar("x", "b")  # zelfde adres, al bekend via bron a
    assert ronde(app) == (0, 0)
    bewaar("2", "a", huisnummer="14")
    bewaar("y", "b", huisnummer="14")
    ronde(app)
    assert "Kerkstraat 14" in mails(app)[-1]["Subject"]


def test_prijsverlaging_binnen_budget_geeft_mail(app):
    abonneer(app, prijs_max="400000")
    bewaar(bestaand=True)
    assert ronde(app) == (0, 0)
    bewaar(prijs=395000)
    assert ronde(app) == (1, 0)
    assert "Prijs verlaagd" in mails(app)[-1].get_body(("html",)).get_content()


def test_mislukte_mail_wordt_opnieuw_geprobeerd(app, monkeypatch):
    abonneer(app)
    bewaar()
    echt = meldingen.mail.verstuur
    monkeypatch.setattr(meldingen.mail, "verstuur", lambda *a, **k: (_ for _ in ()).throw(OSError("plat")))
    assert ronde(app) == (0, 1)
    monkeypatch.setattr(meldingen.mail, "verstuur", echt)
    assert ronde(app) == (1, 0)


def test_dagelijks(app):
    abonneer(app, "dagelijks")
    ronde(app)
    bewaar()
    nu = datetime.now(meldingen.NL)
    morgen = nu + timedelta(days=1)
    assert ronde(app, nu.replace(hour=23)) == (0, 0)
    assert ronde(app, morgen.replace(hour=7)) == (0, 0)
    assert ronde(app, morgen.replace(hour=8)) == (1, 0)


def test_ongeldige_aanmelding_en_misbruik(app):
    c = app.test_client()
    assert c.post("/melding", data={"email": "a@b.nl\nBcc: x@y.nl", "akkoord": "1"}).status_code == 400
    assert c.post("/melding", data={"email": "a@b.nl"}).status_code == 400
    codes = [c.post("/melding", data={"email": "a@example.com", "akkoord": "1"}).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 400]


def test_makelaar(app):
    with db.verbinding() as con:
        con.execute("INSERT INTO makelaars (naam, code_hash) VALUES ('M', ?)", (code_hash("geheim"),))
    c = app.test_client()
    assert c.get("/makelaar").status_code == 302
    c.post("/makelaar/login", data={"code": "geheim"})
    c.post("/makelaar", data={"straat": "Dorpsstraat", "huisnummer": "3", "postcode": "3701AA", "plaats": "Zeist",
                              "prijs": "300000", "funda": "nee", "omschrijving": "<script>x"})
    assert "Dorpsstraat 3" in c.get("/?plaats=Zeist&fase=voor").text
    eid = re.search(r'name="id" value="([^"]+)"', c.get("/makelaar").text)[1]
    c.post("/makelaar", data={"actie": "funda", "id": eid})
    assert "Net op funda" in c.get("/?plaats=Zeist").text
    c.post("/makelaar", data={"actie": "intrekken", "id": eid})
    assert "Dorpsstraat 3" not in c.get("/").text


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
    def lijst():
        with db.verbinding() as c:
            return {w["huisnummer"]: w["nieuw"] for w in db.actieve_woningen(c)}
    zet()
    assert sync.sync_bron(cfg)
    assert lijst() == {str(i): False for i in range(1, 6)}  # beginvoorraad is geen nieuws
    items[0]["st"] = "verkocht"
    items.append({"code": 6, "a": {"s": "Laan", "n": 6}, "p": 1})
    zet()
    assert sync.sync_bron(cfg)
    assert lijst() == {"2": False, "3": False, "4": False, "5": False, "6": True}
    items.clear()
    zet()
    assert not sync.sync_bron(cfg)  # lege feed wist de voorraad niet
    assert len(lijst()) == 5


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
    assert {k: w["nieuw"] for k, w in ws.items()} == {"1": False, "2": False, "3": True}
    assert (ws["3"]["m2"], ws["3"]["prijs"], ws["3"]["plaats"]) == (120, 450000, "Zeist")
    assert "/aanbod/geheim" not in server.gezien and "/contact" not in server.gezien


def test_robots_verbiedt_alles(app, server):
    server.paginas |= {"/robots.txt": "User-agent: *\nDisallow: /"}
    assert not sync.sync_bron({"naam": "S", "soort": "site", "sitemap": server.basis + "/s.xml", "url_patroon": "x"})
    assert server.gezien == ["/robots.txt"]
