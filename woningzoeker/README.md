# Woningzoeker

Website waarop bezoekers koop- en huurwoningen zoeken en hun voorkeuren bewaren. Past een nieuwe woning, dan krijgen ze mail: direct, dagelijks of wekelijks.

**Voorkeuren:** koop/huur, woonplaatsen met straal, provincie, postcodegebied, prijs, woonoppervlakte, perceel, kamers, slaapkamers, bouwjaar, type, energielabel, kenmerken zoals tuin of garage, en 'alleen nog niet op funda'.

## Proberen

```bash
cd woningzoeker
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m zoeker demo          # 40 verzonnen woningen (weg met: demo --wissen)
python -m zoeker web           # http://localhost:8000
python -m zoeker ronde         # bronnen ophalen en mails versturen
```

Zonder `SMTP_HOST` worden mails niet verstuurd, maar als `.eml` in `var/uitgaand/` gezet. Tests: `pip install pytest && python -m pytest`.

## Waar komen de woningen vandaan?

Zonder bronnen is de site leeg. De site leest funda zelf niet uit. Er zijn drie manieren om woningen binnen te krijgen:

| Bron | Hoe | Vóór funda? |
|---|---|---|
| Makelaar voert zelf in | `/makelaar`, of `POST /api/woningen` | Ja, als de makelaar dat vooraf doet |
| Feed (JSON of XML) | `bronnen.json`, soort `feed` | Als de makelaar daar eerder publiceert |
| Eigen website van makelaar | `bronnen.json`, soort `site` | Idem |

- Kopieer `bronnen.voorbeeld.json` naar `bronnen.json`, vul echte adressen in en zet `aan` op `true`.
- `velden` koppelt onze veldnamen (`VELDEN` in `zoeker/bronnen.py`) aan het pad in de feed, bijvoorbeeld `adres.straat` of `fotos.0.url`. Sleutels zet je in een omgevingsvariabele: `${NAAM}`.
- `site` leest de sitemap en de schema.org-gegevens (JSON-LD) op woningpagina's. Heeft een site die niet, dan werkt deze bron daar niet. De lezer volgt `robots.txt` en wacht tussen pagina's.
- **Vraag makelaars om toestemming** voordat je hun site of foto's gebruikt.
- 'Nog niet op funda' en 'Net op funda' tonen we alleen als de bron dat meldt (veld `funda`: `nee`, `ja` of een datum). Anders staat er 'Via makelaar'.
- De voorraad bij de eerste keer ophalen geldt niet als nieuw. Zo krijgt niemand in één keer honderden oude woningen.

### Makelaars

```bash
python -m zoeker makelaar "Naam Makelaardij"    # toont eenmalig een toegangscode; opnieuw = nieuwe code
```

```bash
curl -X POST https://jouwsite.nl/api/woningen -H "Authorization: Bearer CODE" -H "Content-Type: application/json" \
  -d '{"id":"A1","straat":"Dorpsstraat","huisnummer":"3","postcode":"3701AA","plaats":"Zeist","prijs":425000,"m2":95,"type":"hoekwoning","funda":"nee"}'
curl -X DELETE https://jouwsite.nl/api/woningen/A1 -H "Authorization: Bearer CODE"
```

Zo'n woning vervalt 60 dagen na de laatste update.

## Online zetten

Nodig: een Linux-server met Python 3.11+, een domein met https en een mailaccount (SMTP). GitHub Pages is niet genoeg, want er draait een programma met een database.

| Variabele | Betekenis |
|---|---|
| `BASE_URL` | `https://jouwsite.nl`, staat in alle maillinks |
| `SITE_NAAM`, `CONTACT_EMAIL` | naam en contactadres op de site |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS` | mailserver; poort 587 (standaard) of 465 |
| `MAIL_VAN` | `Woningzoeker <info@jouwsite.nl>` |
| `DATA_MAP` | map voor de database (standaard `var/`), maak hier back-ups van |
| `ACHTER_PROXY` | `1` achter nginx of Caddy |

Laat twee processen draaien met dezelfde variabelen:

```bash
gunicorn -w 2 -b 127.0.0.1:8000 wsgi:app
python -m zoeker werker --minuten 10
```

`python -m zoeker status` toont of de bronnen werken. Stel SPF, DKIM en DMARC in voor je domein, anders komt mail vaak in de spam. Laat de privacytekst (`zoeker/templates/privacy.html`) nakijken en vul je bedrijfsgegevens aan.

Plaatsgegevens: [GeoNames](https://www.geonames.org/), CC BY 4.0.
