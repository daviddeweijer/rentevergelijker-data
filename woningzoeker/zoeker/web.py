"""Eigen server: dezelfde site, plus het makelaarsdeel."""
import hashlib
import json
import time
from collections import defaultdict, deque
from functools import wraps

from flask import Flask, abort, flash, jsonify, redirect, render_template, request, send_from_directory, session, url_for
from werkzeug.datastructures import MultiDict
from werkzeug.middleware.proxy_fix import ProxyFix

from . import config, db, export, model


def code_hash(code):
    return hashlib.sha256(code.encode()).hexdigest()


class Limiet:
    """Eenvoudige rem per sleutel, per serverproces."""
    def __init__(self, aantal, seconden):
        self.aantal, self.seconden, self.tijden = aantal, seconden, defaultdict(deque)

    def mag(self, sleutel):
        t = time.monotonic()
        if len(self.tijden) > 10_000:
            self.tijden = defaultdict(deque, {k: q for k, q in self.tijden.items() if q and q[-1] > t - self.seconden})
        q = self.tijden[sleutel]
        while q and q[0] < t - self.seconden:
            q.popleft()
        if len(q) >= self.aantal:
            return False
        q.append(t)
        return True


def maak_app():
    db.init()
    app = Flask(__name__, static_folder=None)
    app.config.update(SECRET_KEY=config.geheime_sleutel(), MAX_CONTENT_LENGTH=1_000_000,
                      SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_HTTPONLY=True,
                      SESSION_COOKIE_SECURE=config.BASE_URL.startswith("https"))
    if config.ACHTER_PROXY:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
    inlog = Limiet(10, 900)

    app.jinja_env.filters.update(prijs=model.prijs, adres=model.adres, euro=model.euro)
    app.jinja_env.globals.update(
        TYPES=model.TYPES, KENMERKEN=model.KENMERKEN, LABELS=model.LABELS, FASE_TEKST=model.FASE_TEKST,
        SITE=config.SITE_NAAM, CONTACT=config.CONTACT)

    @app.after_request
    def beveilig(r):
        r.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' https://fonts.googleapis.com; "
            "font-src https://fonts.gstatic.com; img-src 'self' https: data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        r.headers["Referrer-Policy"] = "no-referrer"
        r.headers["X-Content-Type-Options"] = "nosniff"
        if request.path.startswith("/makelaar"):
            r.headers["Cache-Control"] = "no-store"
            r.headers["X-Robots-Tag"] = "noindex"
        return r

    def bericht(titel, tekst, status=200):
        return render_template("bericht.html", titel=titel, tekst=tekst), status

    @app.errorhandler(404)
    def niet_gevonden(e):
        return bericht("Pagina niet gevonden", "Deze link bestaat niet of is verlopen.", 404)

    @app.get("/")
    def zoeken():
        return send_from_directory(export.SITE, "index.html")

    @app.get("/woningen.json")
    def woningen():
        return jsonify(db.publiek() | {"portaal": True})

    @app.get("/<any('app.js', 'stijl.css'):naam>")
    def bestand(naam):
        return send_from_directory(export.SITE, naam)

    @app.get("/plaatsen.json")
    def plaatsen_json():
        return send_from_directory(export.PLAATSEN.parent, export.PLAATSEN.name)

    # --- Makelaars: woningen aanleveren vóór publicatie op funda ---

    def makelaar_met_code(code):
        with db.verbinding() as c:
            return c.execute("SELECT * FROM makelaars WHERE code_hash=?", (code_hash(code),)).fetchone()

    def ingelogd(fn):
        @wraps(fn)
        def binnen(*a, **k):
            with db.verbinding() as c:
                mk = c.execute("SELECT * FROM makelaars WHERE id=?", (session.get("makelaar"),)).fetchone()
            # Een nieuwe toegangscode maakt oude sessies ongeldig.
            geldig = mk and session.get("code") == mk["code_hash"][:16]
            return fn(mk, *a, **k) if geldig else redirect(url_for("makelaar_login"))
        return binnen

    def plaats_woning(mk, ruw):
        w = model.maak_woning(ruw | {"makelaar": mk["naam"]})
        if not w["prijs"] and not w["m2"]:
            raise ValueError("Vul minstens een prijs of woonoppervlakte in")
        bron = f"makelaar:{mk['id']}"
        eid = str(ruw.get("id") or "").strip()[:100] or model.adres_sleutel(w, bron, "")
        if eid == f"{bron}|":
            raise ValueError("Vul een huisnummer in, of geef een eigen id mee")
        with db.verbinding() as c:
            db.bewaar_woning(c, bron, eid, w)
        return eid

    @app.route("/makelaar/login", methods=["GET", "POST"])
    def makelaar_login():
        if request.method == "POST":
            if not inlog.mag(request.remote_addr):
                flash("Te veel pogingen. Probeer het over een kwartier opnieuw.", "fout")
            elif mk := makelaar_met_code(request.form.get("code", "").strip()):
                session["makelaar"], session["code"] = mk["id"], mk["code_hash"][:16]
                return redirect(url_for("makelaar"))
            else:
                flash("Deze toegangscode klopt niet.", "fout")
        return render_template("makelaar_login.html")

    @app.post("/makelaar/uit")
    def makelaar_uit():
        session.clear()
        return redirect(url_for("zoeken"))

    @app.route("/makelaar", methods=["GET", "POST"])
    @ingelogd
    def makelaar(mk):
        bron, form = f"makelaar:{mk['id']}", MultiDict()
        if request.method == "POST":
            actie, eid = request.form.get("actie"), request.form.get("id")
            if actie in ("intrekken", "funda"):
                with db.verbinding() as c:
                    r = c.execute("SELECT data FROM woningen WHERE bron=? AND extern_id=? AND actief=1", (bron, eid)).fetchone()
                    if r and actie == "intrekken":
                        c.execute("UPDATE woningen SET actief=0 WHERE bron=? AND extern_id=?", (bron, eid))
                        flash("Woning ingetrokken.")
                    elif r:
                        db.bewaar_woning(c, bron, eid, json.loads(r["data"]) | {"funda": model.nu()[:10]})
                        flash("Gemarkeerd als net op funda.")
                return redirect(url_for("makelaar"))
            form = request.form
            try:
                plaats_woning(mk, {k: v for k, v in form.items() if k != "id"} | {"kenmerken": form.getlist("kenmerken")})
                flash("Woning geplaatst. Hij staat nu bovenaan bij Nieuwe woningen.")
                return redirect(url_for("makelaar"))
            except ValueError as e:
                flash(str(e), "fout")
        with db.verbinding() as c:
            eigen = [json.loads(r["data"]) | {"id": r["extern_id"]} for r in c.execute(
                "SELECT * FROM woningen WHERE bron=? AND actief=1 ORDER BY id DESC", (bron,))]
        return render_template("makelaar.html", mk=mk, eigen=[w | {"fase": model.fase(w)} for w in eigen], form=form)

    @app.route("/api/woningen", methods=["POST"])
    @app.route("/api/woningen/<path:eid>", methods=["DELETE"])
    def api(eid=None):
        code = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
        mk = makelaar_met_code(code) if code else None
        if not mk:
            return jsonify(fout="Ongeldige toegangscode"), 401
        if eid:
            with db.verbinding() as c:
                n = c.execute("UPDATE woningen SET actief=0 WHERE bron=? AND extern_id=? AND actief=1",
                              (f"makelaar:{mk['id']}", eid)).rowcount
            return ("", 204) if n else (jsonify(fout="Niet gevonden"), 404)
        ruw = request.get_json(silent=True)
        if not isinstance(ruw, dict):
            return jsonify(fout="Stuur één woning als JSON-object"), 400
        try:
            return jsonify(id=plaats_woning(mk, ruw)), 201
        except ValueError as e:
            return jsonify(fout=str(e)), 400

    return app
