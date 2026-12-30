// Alles werkt ook zonder JavaScript; dit maakt het alleen prettiger.

// Woonplaatsen als losse labels, zodat de suggestielijst bij elke plaats werkt.
document.querySelectorAll('[data-plaatsen]').forEach((vak) => {
  const invoer = vak.querySelector('input');
  const opties = new Set([...vak.querySelectorAll('option')].map((o) => o.value));
  const lijst = document.createElement('div');
  lijst.className = 'chips';
  invoer.before(lijst);
  invoer.placeholder = 'Typ een plaats';

  const voegToe = (tekst) => {
    const naam = tekst.trim();
    if (!naam || [...lijst.querySelectorAll('input')].some((i) => i.value === naam)) return;
    const knop = document.createElement('button');
    knop.type = 'button';
    knop.textContent = naam + ' ×';
    knop.setAttribute('aria-label', naam + ' verwijderen');
    const veld = document.createElement('input');
    veld.type = 'hidden';
    veld.name = 'plaats';
    veld.value = naam;
    knop.append(veld);
    knop.addEventListener('click', () => { knop.remove(); invoer.focus(); });
    lijst.append(knop);
  };
  const verwerk = () => { invoer.value.split(',').forEach(voegToe); invoer.value = ''; };

  verwerk();
  invoer.addEventListener('keydown', (e) => {
    if ((e.key === 'Enter' || e.key === ',') && invoer.value.trim()) { e.preventDefault(); verwerk(); }
  });
  invoer.addEventListener('input', (e) => {
    // Alleen bij een klik in de lijst, niet terwijl iemand nog typt.
    if ((!e.inputType || e.inputType === 'insertReplacementText') && opties.has(invoer.value)) verwerk();
  });
  invoer.addEventListener('change', verwerk);
});

// Lege velden uit de link houden.
document.querySelectorAll('form[data-schoon]').forEach((form) => {
  form.addEventListener('formdata', (e) => {
    // Eerst alles eruit: delete() wist elke waarde met die naam, ook gevulde.
    const alles = [...e.formData.entries()];
    alles.forEach(([k]) => e.formData.delete(k));
    alles.filter(([k, v]) => v !== '' && !(k === 'straal' && v === '0')).forEach(([k, v]) => e.formData.append(k, v));
  });
});

document.querySelectorAll('[data-direct]').forEach((s) => s.addEventListener('change', () => s.form.requestSubmit()));

// Op een telefoon beginnen de filters ingeklapt.
const paneel = document.querySelector('[data-paneel]');
if (paneel && matchMedia('(max-width: 800px)').matches) paneel.open = false;
