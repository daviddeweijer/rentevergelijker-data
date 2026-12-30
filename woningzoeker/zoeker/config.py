"""Instellingen, allemaal via omgevingsvariabelen (zie README)."""
import os
import secrets
from pathlib import Path

BASIS = Path(__file__).resolve().parent.parent


def _env(naam, standaard=""):
    return os.environ.get(naam, standaard)


VAR = Path(_env("DATA_MAP", str(BASIS / "var")))
DB_PAD = VAR / "woningzoeker.db"
BRONNEN_PAD = Path(_env("BRONNEN", str(BASIS / "bronnen.json")))
BASE_URL = _env("BASE_URL", "http://localhost:8000").rstrip("/")
SITE_NAAM = _env("SITE_NAAM", "Woningzoeker")
CONTACT = _env("CONTACT_EMAIL")
ACHTER_PROXY = _env("ACHTER_PROXY") == "1"

NET_OP_FUNDA_DAGEN = 7   # zo lang noemen we een woning 'net op funda'
NIEUWS_DAGEN = 14        # zo lang staat een woning in de tab 'Nieuwe woningen'
MAKELAAR_VERLOOPT = 60   # dagen zonder update waarna een ingevoerde woning vervalt


def geheime_sleutel():
    """SECRET_KEY uit de omgeving, anders eenmalig gegenereerd en bewaard."""
    if _env("SECRET_KEY"):
        return _env("SECRET_KEY")
    VAR.mkdir(parents=True, exist_ok=True)
    pad = VAR / "secret_key"
    try:
        fd = os.open(pad, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_hex(32))
    except FileExistsError:
        pass
    return pad.read_text()
