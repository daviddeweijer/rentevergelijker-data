'use strict';
{
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const LS = {
  get(k) { try { return JSON.parse(localStorage.getItem(k)); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* privémodus: niet bewaren */ } },
};
const euro = (n) => '€ ' + new Intl.NumberFormat('nl-NL').format(n);

const TYPES = { appartement: 'Appartement', studio: 'Studio', tussenwoning: 'Tussenwoning', hoekwoning: 'Hoekwoning', 'twee-onder-een-kap': 'Twee-onder-een-kap', geschakeld: 'Geschakeld', vrijstaand: 'Vrijstaand', huis: 'Woonhuis (soort onbekend)', woonboot: 'Woonboot of woonwagen', bouwgrond: 'Bouwgrond', overig: 'Overig' };
const HUIS = ['tussenwoning', 'hoekwoning', 'twee-onder-een-kap', 'geschakeld', 'vrijstaand'];
const KENMERKEN = { tuin: 'Tuin', balkon: 'Balkon of dakterras', garage: 'Garage', parkeren: 'Eigen parkeerplaats', schuur: 'Schuur of berging', lift: 'Lift', gelijkvloers: 'Alles gelijkvloers', zonnepanelen: 'Zonnepanelen', nieuwbouw: 'Nieuwbouw', kluswoning: 'Kluswoning' };
const LABELS = ['A++++', 'A+++', 'A++', 'A+', 'A', 'B', 'C', 'D', 'E', 'F', 'G'];
const PROVINCIES = ['Drenthe', 'Flevoland', 'Friesland', 'Gelderland', 'Groningen', 'Limburg', 'Noord-Brabant', 'Noord-Holland', 'Overijssel', 'Utrecht', 'Zeeland', 'Zuid-Holland'];
const FASE = { voor: 'Nog niet op funda', net: 'Net op funda', op: 'Staat op funda', oud: 'Staat op funda', onbekend: 'Via makelaar' };
const VELDEN = ['straal', 'provincie', 'prijs_min', 'prijs_max', 'm2_min', 'm2_max', 'slaapkamers_min', 'postcode', 'perceel_min', 'kamers_min', 'bouwjaar_min', 'bouwjaar_max', 'label_min', 'sorteer'];
const PER_KEER = 50;

/* ---------- Plaatsen ---------- */
const ALIAS = { 'den bosch': 's hertogenbosch', 's gravenhage': 'den haag' };
const norm = (t) => {
  const x = String(t ?? '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
  return ALIAS[x] || x;
};
const plaatsen = new Map();
const splits = (label) => {
  const m = label.match(/^(.+?)\s*\(([^)]+)\)$/);
  const prov = m && PROVINCIES.find((p) => norm(p) === norm(m[2]));
  return prov ? [m[1], prov] : [label, null];
};
const zoekPlaats = (label) => {
  const [naam, prov] = splits(label);
  return (plaatsen.get(norm(naam)) || []).filter((p) => !prov || p[1] === prov);
};
const km = (a, b, c, d) => {
  const r = Math.PI / 180;
  const h = Math.sin((c - a) * r / 2) ** 2 + Math.cos(a * r) * Math.cos(c * r) * Math.sin((d - b) * r / 2) ** 2;
  return 12742 * Math.asin(Math.sqrt(h));
};

/* ---------- Filteren ---------- */
const getal = (id) => parseInt($('#' + id).value.replace(/[.,]\d{1,2}$/, '').replace(/\D/g, ''), 10) || 0;
let gekozen = [];

function filter() {
  const aan = (vak) => [...document.querySelectorAll(vak + ' input:checked')].map((i) => i.value);
  const f = { transactie: $('#tr_huur').checked ? 'huur' : 'koop', provincie: $('#provincie').value, straal: +$('#straal').value,
    postcode: $('#postcode').value.match(/\b[1-9]\d{1,3}\b/g) || [], types: aan('#types'), kenmerken: aan('#kenmerken'),
    label: $('#label_min').value, voor: $('#voor').checked, streng: $('#streng').checked,
    plaatsen: gekozen.map((l) => ({ naam: norm(splits(l)[0]), prov: splits(l)[1], punten: zoekPlaats(l) })) };
  f.bereik = ['prijs', 'm2', 'perceel', 'kamers', 'slaapkamers', 'bouwjaar'].map((v) => [v, getal(v + '_min'), $(`#${v}_max`) ? getal(v + '_max') : 0]).filter(([, a, b]) => a || b);
  return f;
}

function inGebied(w, f) {
  if (!f.plaatsen.length && !f.provincie && !f.postcode.length) return true;
  if (f.provincie && w.provincie === f.provincie) return true;
  if (w.postcode && f.postcode.some((p) => w.postcode.startsWith(p))) return true;
  return f.plaatsen.some((p) => (p.naam === norm(w.plaats) && (!p.prov || !w.provincie || p.prov === w.provincie))
    || (f.straal && w.lat != null && p.punten.some((q) => km(q[2], q[3], w.lat, w.lng) <= f.straal)));
}

// Ontbrekende gegevens tellen als 'misschien': vroege aankondigingen zijn vaak onvolledig.
function past(w, f) {
  if (w.transactie !== f.transactie || !inGebied(w, f) || (f.voor && w.fase !== 'voor')) return false;
  const misschien = !f.streng;
  for (const [veld, laag, hoog] of f.bereik) {
    if (w[veld] == null) { if (!misschien) return false; } else if ((laag && w[veld] < laag) || (hoog && w[veld] > hoog)) return false;
  }
  if (f.types.length && !f.types.includes(w.type)
    && !(misschien && (!w.type || (w.type === 'huis' && f.types.some((t) => HUIS.includes(t)))))) return false;
  if (f.label) {
    if (!w.energielabel) { if (!misschien) return false; } else if (LABELS.indexOf(w.energielabel) > LABELS.indexOf(f.label)) return false;
  }
  if (!f.kenmerken.every((k) => w.kenmerken.includes(k)) && (w.kenmerken.length || !misschien)) return false;
  return true;
}

/* ---------- Link naar funda ---------- */
// Alleen een zoeklink; er worden geen gegevens van funda overgenomen. We geven alleen plaats
// en prijs mee: van andere filters (en van dubbele plaatsnamen) is de schrijfwijze niet zeker.
function fundaLink(f) {
  const mee = gekozen.filter((l) => { const p = plaatsen.get(norm(splits(l)[0])); return p?.length === 1 && !/^'/.test(p[0][0]); });
  const [, laag, hoog] = f.bereik.find(([v]) => v === 'prijs') || [];
  const q = [];
  if (mee.length) q.push('selected_area=' + encodeURIComponent(JSON.stringify(mee.map((l) => norm(l).replace(/ /g, '-')))));
  if (laag || hoog) q.push('price=' + encodeURIComponent(`"${laag || 0}-${hoog || ''}"`));
  const delen = [...mee, ...(laag || hoog ? ['je prijs'] : [])];
  return { url: `https://www.funda.nl/zoeken/${f.transactie}` + (q.length ? '?' + q.join('&') : ''),
    uitleg: delen.length ? `Neemt mee: ${delen.join(', ')}. Andere voorkeuren stel je op funda zelf in.` : 'Opent funda in een nieuw tabblad. Je voorkeuren stel je daar zelf in.' };
}

/* ---------- Tonen ---------- */
let D = null;
let max = PER_KEER;
const tab = () => (location.hash === '#alle' ? 'alle' : 'nieuw');

// Vorig bezoek: pas na een half uur weg telt het als een nieuw bezoek.
const bezoek = LS.get('wz-bezoek') || {};
if (bezoek.laatste && Date.now() - bezoek.laatste > 18e5) bezoek.vorige = bezoek.laatste;
bezoek.laatste = Date.now();
LS.set('wz-bezoek', bezoek);
const nieuwVoorJou = (w) => w.nieuws && bezoek.vorige && Date.parse(w.moment) > bezoek.vorige;

function dag(iso) {
  const d = new Date(iso), nu = new Date();
  const n = Math.round((new Date(nu.getFullYear(), nu.getMonth(), nu.getDate()) - new Date(d.getFullYear(), d.getMonth(), d.getDate())) / 864e5);
  if (n <= 0) return 'Vandaag';
  return n === 1 ? 'Gisteren' : d.toLocaleDateString('nl-NL', { weekday: 'long', day: 'numeric', month: 'long' }).replace(/^./, (c) => c.toUpperCase());
}
const veilig = (u) => (/^https?:\/\//i.test(u || '') ? u : null);

function rij(w) {
  const adres = w.straat ? [w.straat, w.huisnummer, w.toevoeging].filter(Boolean).join(' ') : 'Adres op aanvraag';
  const url = veilig(w.url), foto = veilig(w.foto);
  const feiten = [TYPES[w.type], w.m2 && w.m2 + ' m²', w.perceel && w.perceel + ' m² perceel', w.slaapkamers && w.slaapkamers + (w.slaapkamers === 1 ? ' slaapkamer' : ' slaapkamers'), w.energielabel && 'Label ' + w.energielabel, w.bouwjaar && 'Bouwjaar ' + w.bouwjaar].filter(Boolean);
  return `<li class="${foto ? 'foto' : ''}">${foto ? `<img src="${esc(foto)}" alt="" loading="lazy">` : ''}<div>
    <h3>${url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(adres)}</a>` : esc(adres)}</h3>
    <p>${esc([(w.postcode || '').replace(/^(\d{4})/, '$1 ').trim(), w.plaats].filter(Boolean).join(' '))}</p>
    <p class="feiten">${feiten.map((x) => `<span>${esc(x)}</span>`).join('')}</p>
    <p class="pills">${nieuwVoorJou(w) ? '<span class="pill nw">Sinds je vorige bezoek</span>' : ''}<span class="pill ${esc(w.fase)}">${esc(FASE[w.fase])}</span>${w.verlaagd ? '<span class="pill lager">Prijs verlaagd</span>' : ''}</p>
    ${w.makelaar ? `<p class="note">${esc(w.makelaar)}</p>` : ''}</div>
    <div class="prijs">${w.prijs ? euro(w.prijs) + (w.transactie === 'huur' ? ' p/m' : '') : 'Prijs op aanvraag'}${w.verlaagd && w.vorige_prijs ? `<s>${euro(w.vorige_prijs)}</s>` : ''}</div></li>`;
}

const nieuwste = (a, b) => (a.moment < b.moment ? 1 : a.moment > b.moment ? -1 : b.id - a.id);
const SORTEER = {
  prijs_op: (a, b) => (a.prijs || Infinity) - (b.prijs || Infinity) || nieuwste(a, b),
  prijs_af: (a, b) => (b.prijs || 0) - (a.prijs || 0) || nieuwste(a, b),
  m2: (a, b) => (b.m2 || 0) - (a.m2 || 0) || nieuwste(a, b),
};

function toon() {
  if (!D) return;
  const t = tab(), f = filter(), passend = D.woningen.filter((w) => past(w, f)), nieuws = passend.filter((w) => w.nieuws).sort(nieuwste);
  const op = SORTEER[$('#sorteer').value] || nieuwste;
  // In 'Alle woningen' staan de nieuwe ook bovenaan; de sortering geldt binnen elke groep.
  const groepen = [];
  if (t === 'nieuw') {
    for (const w of nieuws) {
      const d = dag(w.moment);
      if (groepen.at(-1)?.[0] !== d) groepen.push([d, []]);
      groepen.at(-1)[1].push(w);
    }
  } else {
    groepen.push(['Nieuw', [...nieuws].sort(op)], ['Eerder geplaatst', passend.filter((w) => !w.nieuws).sort(op)]);
  }
  const n = $('#chips').childElementCount + [...document.querySelectorAll('#filter input[type=checkbox]:checked')].length
    + VELDEN.filter((v) => v !== 'sorteer' && v !== 'straal' && $('#' + v).value).length;
  $('#gekozen').textContent = (f.transactie === 'huur' ? 'Huur' : 'Koop') + (gekozen.length ? ' in ' + gekozen.join(', ') : f.provincie ? ' in ' + f.provincie : f.postcode.length ? ' in postcode ' + f.postcode.join(', ') : ' in heel Nederland')
    + (gekozen.length && f.straal ? ` (+${f.straal} km)` : '') + (n ? `, ${n} ${n === 1 ? 'voorkeur' : 'voorkeuren'} ingesteld` : '');
  const totaal = t === 'nieuw' ? nieuws.length : passend.length;

  document.querySelectorAll('.rtab').forEach((a) => {
    const aan = a.dataset.tab === t;
    a.classList.toggle('on', aan);
    if (aan) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
    a.textContent = a.dataset.tab === 'nieuw' ? `Nieuwe woningen (${nieuws.length})` : `Alle woningen (${passend.length})`;
  });
  $('#titel').textContent = t === 'nieuw' ? 'Nieuwe woningen' : 'Alle woningen';
  $('#sorteervak').hidden = t === 'nieuw';
  $('#aantal').textContent = totaal + (t === 'nieuw' ? (totaal === 1 ? ' nieuwe woning past' : ' nieuwe woningen passen') : (totaal === 1 ? ' woning past' : ' woningen passen')) + ' bij jou';
  const onbekend = gekozen.filter((p) => !zoekPlaats(p).length);
  $('#uitleg').textContent = (t === 'nieuw' ? `Nieuw of in prijs verlaagd in de laatste ${D.dagen} dagen. De nieuwste staat bovenaan.` : 'Nieuwe woningen staan altijd bovenaan.')
    + (onbekend.length ? ` We kennen ${onbekend.join(', ')} niet en zoeken daar alleen op de exacte naam.` : '');
  const funda = fundaLink(f);
  $('#funda').href = funda.url;
  $('#fundauitleg').textContent = funda.uitleg;
  const vandaag = nieuws.filter((w) => dag(w.moment) === 'Vandaag').length;
  $('#tegels').innerHTML = [[vandaag, 'Vandaag nieuw', 'hl'], [nieuws.filter((w) => w.fase === 'voor').length, 'Nog niet op funda'], [nieuws.filter((w) => w.verlaagd).length, 'Prijs verlaagd']]
    .map(([v, l, k]) => `<div class="tile ${k || ''}"><span class="v">${v}</span><span class="l">${l}</span></div>`).join('');

  let over = max;
  let html = '';
  for (const [kop, ws] of groepen) {
    if (!ws.length || over <= 0) continue;
    html += `<h3 class="dag">${esc(kop)}</h3><ul class="w">${ws.slice(0, over).map(rij).join('')}</ul>`;
    over -= ws.length;
  }
  $('#lijst').innerHTML = html ? html + (totaal > max ? '<button type="button" class="pdfb meer" id="meerknop">Toon meer woningen</button>' : '')
    : `<div class="leeg"><h3>${D.woningen.length ? 'Nog niets dat past' : 'Er staan nog geen woningen'}</h3><p>${!D.woningen.length ? 'Koppel eerst een makelaar of feed.' : t === 'nieuw' && passend.length ? `Er is niets nieuws, maar ${passend.length} eerder geplaatste ${passend.length === 1 ? 'woning past' : 'woningen passen'} wel. <a href="#alle">Bekijk alle woningen</a>` : 'Kies ruimere voorkeuren, bijvoorbeeld een grotere straal of hogere prijs.'}</p></div>`;
  $('#bij').textContent = 'Bijgewerkt op ' + new Date(D.bijgewerkt).toLocaleString('nl-NL', { dateStyle: 'long', timeStyle: 'short' });
}

/* ---------- Voorkeuren bewaren ---------- */
function bewaar() {
  const s = { plaatsen: gekozen, vinkjes: [...document.querySelectorAll('#filter input:checked')].map((i) => i.id) };
  for (const v of VELDEN) s[v] = $('#' + v).value;
  LS.set('wz-voorkeuren', s);
}
function herstel(s) {
  for (const v of VELDEN) if (typeof s[v] === 'string') $('#' + v).value = s[v];
  for (const i of document.querySelectorAll('#filter input[id][type=checkbox], #filter input[type=radio]')) i.checked = (s.vinkjes || ['tr_koop']).includes(i.id);
  gekozen = (s.plaatsen || []).map(String);
  $('#meer').open = ['postcode', 'm2_max', 'perceel_min', 'kamers_min', 'bouwjaar_min', 'bouwjaar_max', 'label_min'].some((v) => $('#' + v).value) || !!$('#kenmerken input:checked');
  chips();
}
const gewijzigd = () => { max = PER_KEER; bewaar(); toon(); };

function chips() {
  $('#chips').innerHTML = gekozen.map((p, i) => `<button type="button" data-i="${i}" aria-label="${esc(p)} verwijderen">${esc(p)} ×</button>`).join('');
}
function plaatsErbij() {
  const veld = $('#plaats');
  for (const deel of veld.value.split(',')) {
    const [naam, prov] = splits(deel.trim());
    if (!naam) continue;
    const label = (zoekPlaats(deel.trim())[0]?.[0] || naam) + (prov ? ` (${prov})` : '');
    if (!gekozen.includes(label)) gekozen.push(label);
  }
  veld.value = '';
  chips();
  gewijzigd();
}

/* ---------- Start ---------- */
const vink = (groep) => ([k, l]) => `<label><input type="checkbox" id="${groep}_${k}" value="${k}"> ${l}</label>`;
$('#types').innerHTML = Object.entries(TYPES).map(vink('t')).join('');
$('#kenmerken').innerHTML = Object.entries(KENMERKEN).map(vink('k')).join('');
$('#provincie').insertAdjacentHTML('beforeend', PROVINCIES.map((p) => `<option>${p}</option>`).join(''));
$('#label_min').insertAdjacentHTML('beforeend', LABELS.map((l, i) => `<option value="${l}">${l}${i ? ' of beter' : ''}</option>`).join(''));
herstel(LS.get('wz-voorkeuren') || {});

$('#filter').addEventListener('submit', (e) => e.preventDefault());
$('#filter').addEventListener('input', (e) => { if (e.target.id !== 'plaats') gewijzigd(); });
$('#sorteer').addEventListener('change', gewijzigd);
$('#plaats').addEventListener('keydown', (e) => {
  if ((e.key === 'Enter' || e.key === ',') && e.target.value.trim()) { e.preventDefault(); plaatsErbij(); }
});
$('#plaats').addEventListener('input', (e) => {
  // Alleen bij een klik in de suggestielijst, niet terwijl iemand nog typt.
  if ((!e.inputType || e.inputType === 'insertReplacementText') && zoekPlaats(e.target.value).length) plaatsErbij();
});
$('#plaats').addEventListener('change', (e) => { if (e.target.value.trim()) plaatsErbij(); });
$('#chips').addEventListener('click', (e) => {
  const b = e.target.closest('button');
  if (b) { gekozen.splice(+b.dataset.i, 1); chips(); gewijzigd(); $('#plaats').focus(); }
});
$('#wis').addEventListener('click', () => {
  herstel(Object.fromEntries(VELDEN.map((v) => [v, v === 'straal' ? '0' : ''])));
  gewijzigd();
});
$('#lijst').addEventListener('click', (e) => { if (e.target.id === 'meerknop') { max += PER_KEER; toon(); } });
$('#lijst').addEventListener('error', (e) => { if (e.target.tagName === 'IMG') { e.target.closest('li').classList.remove('foto'); e.target.remove(); } }, true);
addEventListener('hashchange', () => { max = PER_KEER; toon(); });

async function json(pad) {
  const r = await fetch(pad, { cache: 'no-store' });
  if (!r.ok) throw new Error(pad + ': ' + r.status);
  return r.json();
}
async function laad() {
  try {
    if (!plaatsen.size) {
      const rijen = await json('plaatsen.json');
      for (const p of rijen) plaatsen.set(norm(p[0]), [...(plaatsen.get(norm(p[0])) || []), p]);
      $('#plaatsen').innerHTML = rijen.map((p) => `<option value="${esc(plaatsen.get(norm(p[0])).length > 1 ? `${p[0]} (${p[1]})` : p[0])}">`).join('');
    }
    D = await json('woningen.json');
    $('#demo').hidden = !D.demo;
    $('#portaal').hidden = !D.portaal;
    toon();
    return true;
  } catch (e) {
    console.error(e);
    if (!D) {
      $('#aantal').textContent = 'Woningen laden lukt niet';
      $('#lijst').innerHTML = '<p>Vernieuw de pagina of probeer het later opnieuw.</p>';
    }
    return false;
  }
}
$('#ververs').addEventListener('click', async (e) => {
  const b = e.currentTarget;
  b.disabled = true;
  b.textContent = 'Bezig met ophalen…';
  b.textContent = (await laad()) ? '✓ Woningen bijgewerkt' : 'Ophalen lukte niet';
  setTimeout(() => { b.textContent = '⟳ Laatste woningen ophalen'; b.disabled = false; }, 2500);
});
laad();
}
