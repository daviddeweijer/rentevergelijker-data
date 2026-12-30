# Woningzoeker

Website met nieuwe koop- en huurwoningen, in de stijl van de Rentevergelijker.

- Tab **Nieuwe woningen**: nieuw of in prijs verlaagd in de laatste 14 dagen, per dag, nieuwste altijd bovenaan.
- Tab **Alle woningen**: nieuwe bovenaan, daaronder de rest. Sorteren kan binnen elke groep.
- **Voorkeuren**: koop/huur, plaatsen met straal, provincie, postcode, prijs, m², perceel, kamers, bouwjaar, type, energielabel, kenmerken en 'nog niet op funda'. Ze blijven bewaard in de browser. Er is geen account en er gaat geen mail uit.

- **Zoek ook op funda**: opent funda in een nieuw tabblad met plaats en prijs ingevuld. Er worden geen gegevens van funda overgenomen.

## Proberen

```bash
cd woningzoeker
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m zoeker demo          # 40 verzonnen woningen (weg met: demo --wissen)
python -m zoeker web           # http://localhost:8000
```

Tests: `pip install pytest && python -m pytest`, en met Playwright `node tests/site.test.js`.

## Online zetten

**Losse site (eenvoudigst).** Maak een map die elke host voor gewone webpagina's kan tonen, zoals een Claude-artefact of GitHub Pages:

```bash
python -m zoeker ronde         # woningen ophalen uit de bronnen
python -m zoeker export uit    # map 'uit' met de hele site
```

Herhaal dit om bij te werken; alleen `woningen.json` verandert dan. Bewaar de map `var/`: daarin staat wanneer een woning voor het eerst is gezien. Zonder die map geldt alles weer als beginvoorraad.

In een Claude-artefact zijn foto's van andere sites geblokkeerd. De woning staat er dan zonder foto.

**Eigen server.** Alleen nodig als makelaars zelf moeten inloggen (`/makelaar`). Draai achter https:

```bash
gunicorn -w 2 -b 127.0.0.1:8000 wsgi:app
python -m zoeker werker --minuten 10
```

Variabelen: `BASE_URL` (https-adres), `DATA_MAP` (database, maak back-ups), `CONTACT_EMAIL`, `ACHTER_PROXY=1` achter nginx of Caddy.

## Waar komen de woningen vandaan?

Zonder bronnen is de site leeg. De site leest funda zelf niet uit.

| Bron | Hoe | Vóór funda? |
|---|---|---|
| Feed (JSON of XML) | `bronnen.json`, soort `feed` | Als de makelaar daar eerder publiceert |
| Eigen website van makelaar | `bronnen.json`, soort `site` | Idem |
| Makelaar voert zelf in (eigen server) | `/makelaar` of `POST /api/woningen` | Ja, als de makelaar dat vooraf doet |

- Kopieer `bronnen.voorbeeld.json` naar `bronnen.json`, vul echte adressen in en zet `aan` op `true`.
- `velden` koppelt onze veldnamen (`VELDEN` in `zoeker/bronnen.py`) aan het pad in de feed, bijvoorbeeld `adres.straat` of `fotos.0.url`. Sleutels zet je in een omgevingsvariabele: `${NAAM}`.
- `site` leest de sitemap en de schema.org-gegevens (JSON-LD) op woningpagina's. Heeft een site die niet, dan werkt deze bron daar niet. De lezer volgt `robots.txt` en wacht tussen pagina's.
- **Vraag makelaars om toestemming** voordat je hun site of foto's gebruikt.
- 'Nog niet op funda' en 'Net op funda' tonen we alleen als de bron dat meldt (veld `funda`: `nee`, `ja` of een datum). Anders staat er 'Via makelaar'.
- De voorraad bij de eerste keer ophalen geldt niet als nieuw.

### Makelaars op een eigen server

```bash
python -m zoeker makelaar "Naam Makelaardij"    # toont eenmalig een toegangscode; opnieuw = nieuwe code
curl -X POST https://jouwsite.nl/api/woningen -H "Authorization: Bearer CODE" -H "Content-Type: application/json" \
  -d '{"id":"A1","straat":"Dorpsstraat","huisnummer":"3","postcode":"3701AA","plaats":"Zeist","prijs":425000,"m2":95,"type":"hoekwoning","funda":"nee"}'
curl -X DELETE https://jouwsite.nl/api/woningen/A1 -H "Authorization: Bearer CODE"
```

Zo'n woning vervalt 60 dagen na de laatste update.

Plaatsgegevens: [GeoNames](https://www.geonames.org/), CC BY 4.0.
