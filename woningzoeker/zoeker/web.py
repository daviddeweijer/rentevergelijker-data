"""De website."""
import hashlib
import json
import time
from collections import defaultdict, deque
from functools import wraps

from flask import Flask, abort, flash, jsonify, redirect, render_template, request, session, url_for
from werkzeug.datastructures import MultiDict
from werkzeug.middleware.proxy_fix import ProxyFix

from . import config, db, filters, mail, meldingen, model, plaatsen

PER_PAGINA = 24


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
    app = Flask(__name__)
    app.config.update(SECRET_KEY=config.geheime_sleutel(), MAX_CONTENT_LENGTH=1_000_000,
                      SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_HTTPONLY=True,
                      SESSION_COOKIE_SECURE=config.BASE_URL.startswith("https"))
    if config.ACHTER_PROXY:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)
    per_ip, per_mail, inlog = Limiet(20, 3600), Limiet(3, 3600), Limiet(10, 900)

    app.jinja_env.filters.update(prijs=model.prijs, adres=model.adres, euro=model.euro,
                                 postcode=lambda p: f"{p[:4]} {p[4:]}".strip() if p else "")
    app.jinja_env.globals.update(
        TYPES=model.TYPES, KENMERKEN=model.KENMERKEN, LABELS=model.LABELS, FASE_TEKST=model.FASE_TEKST,
        PROVINCIES=plaatsen.PROVINCIES, STRALEN=filters.STRALEN, FREQUENTIES=meldingen.FREQUENTIES,
        PLAATSEN=plaatsen.LABELS, SITE=config.SITE_NAAM, BASE_URL=config.BASE_URL, CONTACT=config.CONTACT)

    @app.after_request
    def beveilig(r):
        r.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' https: data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        r.headers["Referrer-Policy"] = "no-referrer"  # beheerlinks bevatten een geheim token
        r.headers["X-Content-Type-Options"] = "nosniff"
        if request.path.startswith(("/melding/", "/makelaar")):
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
        f = filters.uit_formulier(request.args)
        with db.verbinding() as c:
            alles = [w for w in db.actieve_woningen(c, f["transactie"]) if filters.past(w, f)]
        sortering = request.args.get("sorteer")
        if sortering in ("prijs_op", "prijs_af"):
            teken = 1 if sortering == "prijs_op" else -1
            alles.sort(key=lambda w: (w["prijs"] is None, teken * (w["prijs"] or 0)))
        elif sortering == "m2":
            alles.sort(key=lambda w: -(w["m2"] or 0))
        paginas = max(1, -(-len(alles) // PER_PAGINA))
        p = min(max(request.args.get("p", 1, int), 1), paginas)
        return render_template("zoeken.html", f=f, woningen=alles[(p - 1) * PER_PAGINA:p * PER_PAGINA],
                               totaal=len(alles), p=p, paginas=paginas, sorteer=sortering,
                               query=filters.naar_query(f), onbekend=filters.onbekende_plaatsen(f))

    def frequentie():
        x = request.form.get("frequentie")
        return x if x in meldingen.FREQUENTIES else "direct"

    @app.route("/melding", methods=["GET", "POST"])
    def nieuwe_melding():
        f = filters.uit_formulier(request.values)
        email = request.form.get("email", "").strip()
        ctx = dict(f=f, email=email, frequentie=frequentie(), onbekend=filters.onbekende_plaatsen(f))
        if request.method == "GET":
            return render_template("melding.html", **ctx)
        if request.form.get("website"):  # onzichtbaar veld, alleen bots vullen dit in
            return redirect(url_for("zoeken"))
        fout = None
        if not mail.geldig(email):
            fout = "Vul een geldig e-mailadres in, bijvoorbeeld naam@voorbeeld.nl."
        elif not request.form.get("akkoord"):
            fout = "Geef aan dat we je mogen mailen over nieuwe woningen."
        elif not per_ip.mag(request.remote_addr) or not per_mail.mag(email.lower()):
            fout = "Er zijn net al meerdere meldingen aangevraagd. Probeer het over een uur opnieuw."
        else:
            try:
                meldingen.aanmelden(email, f, frequentie())
            except Exception:
                app.logger.exception("Bevestigingsmail mislukt")
                fout = "De bevestigingsmail kon niet worden verstuurd. Probeer het later opnieuw."
        if fout:
            return render_template("melding.html", fout=fout, **ctx), 400
        return bericht("Check je mail", f"We hebben een link gestuurd naar {email}. "
                       "Klik daarop om je melding aan te zetten.")

    def melding_of_404(c, token):
        return c.execute("SELECT * FROM meldingen WHERE token=?", (token,)).fetchone() or abort(404)

    @app.route("/melding/<token>", methods=["GET", "POST"])
    def beheer(token):
        with db.verbinding() as c:
            m = melding_of_404(c, token)
            if request.method == "POST":
                actie = request.form.get("actie")
                if actie == "bevestig":
                    c.execute("UPDATE meldingen SET bevestigd=1 WHERE id=?", (m["id"],))
                    flash("Je melding staat aan. Je krijgt mail zodra er iets past.")
                elif actie in ("pauze", "hervat"):
                    c.execute("UPDATE meldingen SET gepauzeerd=? WHERE id=?", (int(actie == "pauze"), m["id"]))
                    flash("Melding gepauzeerd." if actie == "pauze" else "Melding staat weer aan.")
                elif actie == "wijzig":
                    f = filters.uit_formulier(request.form)
                    c.execute("UPDATE meldingen SET filter=?, frequentie=? WHERE id=?",
                              (json.dumps(f, ensure_ascii=False), frequentie(), m["id"]))
                    flash("Je voorkeuren zijn opgeslagen.")
                return redirect(url_for("beheer", token=token))
        f = json.loads(m["filter"])
        return render_template("beheer.html", m=m, f=f, samenvatting=filters.samenvatting(f),
                               frequentie=m["frequentie"], onbekend=filters.onbekende_plaatsen(f))

    @app.route("/melding/<token>/afmelden", methods=["GET", "POST"])
    def afmelden(token):
        # GET vraagt eerst om bevestiging: mailscanners openen links automatisch.
        with db.verbinding() as c:
            m = melding_of_404(c, token)
            if request.method == "GET":
                return render_template("afmelden.html", m=m)
            c.execute("DELETE FROM meldingen WHERE id=?", (m["id"],))
        return bericht("Je bent afgemeld", "Je melding en e-mailadres zijn verwijderd.")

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
                flash("Woning geplaatst. Passende zoekers krijgen bericht.")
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

    @app.get("/privacy")
    def privacy():
        return render_template("privacy.html")

    return app
