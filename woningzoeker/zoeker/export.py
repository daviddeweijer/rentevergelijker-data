"""De losse site: een map met bestanden die elke eenvoudige host kan tonen."""
import json
import shutil
from pathlib import Path

from . import db

SITE = Path(__file__).parent / "site"
PLAATSEN = Path(__file__).parent / "data" / "plaatsen.json"


def exporteer(doel):
    doel = Path(doel)
    doel.mkdir(parents=True, exist_ok=True)
    for bron in (*SITE.iterdir(), PLAATSEN):
        shutil.copyfile(bron, doel / bron.name)
    inhoud = db.publiek()
    regels = ",\n".join(json.dumps(w, ensure_ascii=False) for w in inhoud.pop("woningen"))
    kop = json.dumps(inhoud, ensure_ascii=False)[:-1]
    # Eerst volledig wegschrijven, dan wisselen: bezoekers zien nooit een half bestand.
    tijdelijk = doel / "woningen.json.tmp"
    tijdelijk.write_text(f'{kop}, "woningen": [\n{regels}\n]}}\n', "utf-8")
    tijdelijk.replace(doel / "woningen.json")
    return regels.count("\n") + bool(regels)
