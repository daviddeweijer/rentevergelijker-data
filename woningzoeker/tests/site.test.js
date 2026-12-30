// Browsertest van de site met vaste gegevens: node tests/site.test.js
const { chromium } = require('playwright');
const assert = require('assert');
const fs = require('fs');
const path = require('path');

const SITE = path.join(__dirname, '../zoeker/site');
const geleden = (uur) => new Date(Date.now() - uur * 36e5).toISOString().slice(0, 19) + 'Z';
let id = 0;
const w = (straat, x) => ({ id: ++id, straat, huisnummer: '1', toevoeging: null, postcode: '3511AB', plaats: 'Utrecht', provincie: 'Utrecht', lat: 52.0908, lng: 5.1222, transactie: 'koop', type: 'appartement', prijs: 400000, vorige_prijs: null, m2: 90, perceel: null, kamers: 3, slaapkamers: 2, bouwjaar: 1990, energielabel: 'C', kenmerken: ['balkon'], url: null, foto: null, makelaar: 'M', fase: 'onbekend', verlaagd: false, nieuws: true, moment: geleden(1), ...x });
const woningen = [
  w('Oud', { nieuws: false, moment: geleden(900), prijs: 100000 }),
  w('Eergisteren', { moment: geleden(50), prijs: 500000 }),
  w('Net', { moment: geleden(0), fase: 'voor' }),
  w('Zeister', { plaats: 'Zeist', postcode: '3701AA', lat: 52.09, lng: 5.2333, type: 'huis', m2: null, kenmerken: [], moment: geleden(30) }),
  w('HengeloO', { plaats: 'Hengelo', provincie: 'Overijssel', postcode: '7551AA', lat: 52.2658, lng: 6.7931, moment: geleden(31) }),
  w('Huur', { transactie: 'huur', prijs: 1200 }),
  w('<img src=x onerror=window.lek=1>', { moment: geleden(300), url: 'javascript:alert(1)', prijs: 900000 }),
];

(async () => {
  const b = await chromium.launch();
  const p = await (await b.newContext()).newPage();
  p.setDefaultTimeout(5000);
  const fouten = [];
  p.on('pageerror', (e) => fouten.push(e.message));
  await p.route('**/*', (r) => {
    const u = new URL(r.request().url());
    if (u.host !== 'site.test') return r.abort();
    if (u.pathname === '/woningen.json') return r.fulfill({ json: { bijgewerkt: geleden(0), demo: false, dagen: 14, woningen } });
    const f = u.pathname === '/plaatsen.json' ? path.join(SITE, '../data/plaatsen.json') : path.join(SITE, u.pathname === '/' ? 'index.html' : u.pathname);
    return fs.existsSync(f) ? r.fulfill({ path: f }) : r.fulfill({ status: 404 });
  });
  const lijst = () => p.$$eval('ul.w h3', (x) => x.map((h) => h.textContent.replace(/ 1$/, '')));
  const ververs = async () => { await p.goto('http://site.test/'); await p.waitForSelector('#bij:not(:empty)'); await p.click('#voorkeuren > summary'); };
  const tab = async (t, titel) => { await p.click(`[data-tab=${t}]`); await p.waitForFunction((x) => document.querySelector('#titel').textContent === x, titel); };
  const plaats = async (t) => { await p.fill('#plaats', t); await p.press('#plaats', 'Enter'); };
  const X = '<img src=x onerror=window.lek=1>';

  await ververs();
  assert.deepEqual(await lijst(), ['Net', 'Zeister', 'HengeloO', 'Eergisteren', X], 'nieuwste bovenaan, zonder oud');
  assert.equal(await p.evaluate(() => window.lek), undefined);
  assert.equal(await p.$('ul.w a'), null, 'geen javascript-link');

  await tab('alle', 'Alle woningen');
  assert.equal((await lijst()).at(-1), 'Oud');
  await p.selectOption('#sorteer', 'prijs_op');
  assert.equal((await lijst()).at(-1), 'Oud', 'nieuw blijft bovenaan, ook als oud goedkoper is');
  await tab('nieuw', 'Nieuwe woningen');

  await plaats('utrecht');
  assert.deepEqual(await lijst(), ['Net', 'Eergisteren', X]);
  await p.selectOption('#straal', '15');
  assert.deepEqual(await lijst(), ['Net', 'Zeister', 'Eergisteren', X]);
  await ververs();
  assert.deepEqual(await lijst(), ['Net', 'Zeister', 'Eergisteren', X], 'voorkeuren blijven bewaard');
  await p.fill('#m2_min', '80');
  await p.fill('#prijs_max', '€ 450.000');
  assert.deepEqual(await lijst(), ['Net', 'Zeister'], 'onbekende m2 telt als misschien');
  await p.check('#streng');
  assert.deepEqual(await lijst(), ['Net']);
  await p.click('#wis');

  await plaats('Hengelo (Gelderland)');
  assert.deepEqual(await lijst(), []);
  await p.click('#chips button');
  await plaats('Hengelo (Overijssel)');
  assert.deepEqual(await lijst(), ['HengeloO']);
  await p.click('#wis');
  await p.selectOption('#provincie', 'Overijssel');
  assert.deepEqual(await lijst(), ['HengeloO']);
  await p.click('#wis');
  await p.check('#t_hoekwoning');
  assert.deepEqual(await lijst(), ['Zeister'], 'woonhuis van onbekende soort kan een hoekwoning zijn');
  await p.click('#wis');
  await p.check('#voor');
  assert.deepEqual(await lijst(), ['Net']);
  await p.click('#wis');
  await p.click('.seg label:nth-child(2)');
  assert.deepEqual(await lijst(), ['Huur']);
  await p.click('#wis');
  await p.click('#meer summary');
  await p.fill('#postcode', '1011, 37');
  assert.deepEqual(await lijst(), ['Zeister']);
  await p.fill('#postcode', '');
  await p.check('#k_tuin');
  assert.deepEqual(await lijst(), ['Zeister'], 'zonder kenmerken telt als misschien');
  await p.click('#wis');
  await p.click('#meer summary');
  await p.selectOption('#label_min', 'B');
  assert.deepEqual(await lijst(), []);

  await p.click('#wis');
  const funda = () => p.$eval('#funda', (a) => decodeURIComponent(a.href));
  assert.equal(await funda(), 'https://www.funda.nl/zoeken/koop');
  await plaats('Den Haag');
  await plaats('Hengelo (Overijssel)');
  await p.fill('#prijs_max', '450.000');
  assert.equal(await funda(), 'https://www.funda.nl/zoeken/koop?selected_area=["den-haag"]&price="0-450000"');
  assert.match(await p.textContent('#fundauitleg'), /Neemt mee: Den Haag, je prijs\./);
  await p.click('.seg label:nth-child(2)');
  assert.match(await funda(), /zoeken\/huur\?/);

  assert.deepEqual(fouten, []);
  await b.close();
  console.log('Site: alles goed');
})().catch((e) => { console.error(e); process.exit(1); });
