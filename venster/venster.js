// Het venster van de QR2VR. Alle logica zit in vr_starter.pyw; dit bestand toont enkel de staat.
const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)], sleutel = location.hash.slice(1);
const esc = t => String(t ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const VORM = {
  VR: 'M4 7.5h16A1.5 1.5 0 0 1 21.500 9v6a1.500 1.500 0 0 1-1.500 1.500h-4.200L13 14.300h-2l-2.800 2.200H4A1.500 1.500 0 0 1 2.500 15V9A1.500 1.500 0 0 1 4 7.500z',
  AR: 'M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4M12 7.500l4 2.200v4.600l-4 2.200-4-2.200V9.700zM8 9.700l4 2.200 4-2.200M12 11.900v4.600',
  alles: 'M4 5h6.500v6H4zM13.500 5H20v6h-6.500zM4 14h6.500v5H4zM13.500 14H20v5h-6.500z', map: 'M3.500 18.500v-13h6l2 2.500h9v10.500z', brug: 'M2.500 16h19M2.500 16l4.700-7h9.600l4.700 7M7.200 9l4.800 7 4.800-7M12 16V9' };
const vorm = k => `<svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><path d="${VORM[k]}"/></svg>`;
let S = null, meldId = 0, vraagId = 0, groot = false, docent = false;

async function vraagKern(naam, data = {}) {
  const r = await fetch('/doe/' + naam, { method: 'POST', headers: { 'X-Sleutel': sleutel, 'Content-Type': 'application/json' }, body: JSON.stringify(data) });
  if (!r.ok) throw Error(r.status);
  return r.json();
}
const doe = (naam, data) => vraagKern(naam, data).then(toon).catch(() => {});
(async function volg() {
  let mis = 0;
  for (;;) {
    try { toon(await vraagKern('staat', { nr: S ? S.nr : 0 })); mis = 0; }
    catch { if (++mis > 3) { $('#weg').hidden = false; return; } await new Promise(r => setTimeout(r, 400)); }
  }
})();

// enkel vervangen wat veranderde, zodat overgangen en invoervelden blijven staan
const vorig = {};
function zet(sel, html) { if (vorig[sel] === html) return false; vorig[sel] = html; const e = $(sel), f = e.contains(document.activeElement) && document.activeElement.dataset.fk; e.innerHTML = html; if (f) e.querySelector(`[data-fk="${CSS.escape(f)}"]`)?.focus(); return true; }
function qrSvg(rijen) { const n = rijen.length + 4; let p = ''; rijen.forEach((r, y) => { for (const m of r.matchAll(/1+/g)) p += `M${m.index + 2} ${y + 2}h${m[0].length}v1h-${m[0].length}z`; }); return `<svg viewBox="0 0 ${n} ${n}" shape-rendering="crispEdges" role="img" aria-label="QR-code"><path d="${p}"/></svg>`; }
const kort = l => l.replace(/^https:\/\//, '').replace(/\/$/, '');

function toon(s) {
  if (S && s.nr < S.nr) return;
  const eerst = !S; S = s;
  $('#versie').textContent = 'Versie ' + s.versie; $('#afsluiten').hidden = s.venster !== 'browser';
  $('#update').hidden = !s.update; $('#update p').textContent = `Versie ${s.update} is beschikbaar.`;
  $('#mapnaam').textContent = s.is_voorbeeld ? 'Voorbeeld' : s.map ? s.map.split(/[\\/]/).filter(Boolean).pop() || s.map : 'Welkom'; $('#mappad').textContent = s.is_voorbeeld ? 'Een stalen vakwerkbrug van 20 m om alles uit te proberen' : s.map || 'Kies een map of probeer eerst het voorbeeld'; $('#mappad').title = s.map;
  $('.kop [data-doe=vernieuw]').hidden = !s.map; $('.kop [data-doe=kies_map]').hidden = !s.map;
  begin(s); lijst(); deel(); soort(); if (groot) toonGroot(); if (eerst) pil();
  if (s.vraag && s.vraag.id !== vraagId) stel(s.vraag); else if (!s.vraag && $('#vraag').open) $('#vraag').close();
  if (s.melding && s.melding.id !== meldId) { meldId = s.melding.id; if (!eerst) meld(s.melding.tekst); }
}
let meldT; function meld(t) { const m = $('#meld'); m.textContent = t; m.hidden = true; void m.offsetWidth; m.hidden = false; clearTimeout(meldT); meldT = setTimeout(() => m.hidden = true, 4500); }

// De startpagina: verder werken, een andere map kiezen of het voorbeeld proberen.
let kaart = null; function begin(s) {
  const naam = s.is_voorbeeld ? 'het voorbeeld' : $('#mapnaam').textContent, tegel = (doen, fk, v, t, u) => `<button class="tile" ${doen} data-fk="${fk}"><i>${vorm(v)}</i><span><b>${t}</b><small>${u}</small></span></button>`, h = `<div class="leeg${s.modellen.length ? ' drie' : ''}">${s.modellen.length ? tegel('data-pane="modellen"', 'bv', 'VR', `Verder met ${esc(naam)}`, s.modellen.length === 1 ? '1 model' : s.modellen.length + ' modellen') : ''}${tegel('data-doe="kies_map"', 'bk', 'map', s.map ? 'Kies een andere map' : 'Kies je map met modellen', 'De app vindt ook modellen in submappen')}${s.heeft_voorbeeld ? tegel('data-doe="voorbeeld"', 'bb', 'brug', 'Probeer het voorbeeld', 'Een testbrug om te zien of alles werkt') : ''}</div>`;
  zet('#begin', h); if (kaart === null ? s.modellen.length : kaart !== s.map && s.map && $('#app').dataset.pane === 'start') pane('modellen'); kaart = s.map;
}
function lijst() {
  if (!S.modellen.length) return zet('#lijst', `<div class="leeg">${S.map ? '<p>In deze map staan nog geen VR-pagina’s (.html). Zet er een in en ze verschijnt hier vanzelf.</p>' : ''}<button class="tile" data-doe="kies_map" data-fk="km"><i>${vorm('map')}</i><span><b>${S.map ? 'Kies een andere map' : 'Kies je map met modellen'}</b><small>De app vindt ook modellen in submappen</small></span></button>${S.heeft_voorbeeld ? `<button class="tile" data-doe="voorbeeld" data-fk="vb"><i>${vorm('brug')}</i><span><b>Probeer het voorbeeld</b><small>Een testbrug om te zien of alles werkt</small></span></button>` : ''}</div>`);
  const rij = (rel, titel, plek, k) => `<button class="model${k === 'AR' ? ' ar' : ''}" role="radio" aria-checked="${S.keuze === rel}" data-doe="kies" data-arg="${esc(JSON.stringify({ rel }))}" data-fk="${esc('m' + rel)}"><span class="vak">${vorm(k)}</span><span><b>${esc(titel)}</b><small>${esc(plek)}</small></span><i class="keus"></i></button>`;
  const h = `<div class="kader">${rij('', 'Overzicht', S.modellen.length === 1 ? 'Toont het model als grote knop' : `Studenten kiezen zelf uit ${S.modellen.length} modellen`, 'alles')}${S.modellen.map(m => rij(m.rel, m.titel, (m.soort === 'AR' ? 'AR, ' : '') + m.plek, m.soort)).join('')}</div>`;
  const zonder = h.replace(/aria-checked="\w+"/g, ''); if (vorig.lz === zonder) { for (const b of $$('.model')) b.setAttribute('aria-checked', JSON.parse(b.dataset.arg).rel === S.keuze); return; } vorig.lz = zonder; vorig['#lijst'] = null; zet('#lijst', h);
}

const FASEN = { server: ['Modellen klaarzetten', 0], tunnel: ['Beveiligde link maken', 1], verbinden: ['Verbinding testen', 2] };
function deel() {
  const s = S, bezig = s.fase in FASEN, gekozen = s.modellen.find(m => m.rel === s.keuze);
  const soortTekst = s.tunnel === 'ngrok' ? (s.adres ? `Vaste link: ${esc(s.adres)}` : 'Link via ngrok') : 'Snellink, geen account nodig';
  const titel = gekozen ? esc(gekozen.titel) : 'Overzicht', wat = gekozen ? titel : s.modellen.length === 1 ? 'Overzicht met één model' : `Overzicht met ${s.modellen.length} modellen`;
  let h; $('#app').dataset.fase = s.fase === 'aan' ? 'aan' : bezig ? 'bezig' : 'uit';
  if (s.fase === 'aan') h = `<div class="podium"><button class="qr" data-ui="groot" data-fk="qr" aria-label="QR-code groot tonen">${qrSvg(s.qr)}</button>
    <div class="info"><p class="stand"><i></i>Staat online</p><h2>${titel}</h2><p class="adres"><small>Of typ in de browser van de VR-bril</small>${esc(kort(s.link))}</p>
    <div class="drie"><button class="btn geel" data-ui="groot" data-i="big" data-fk="g">Groot tonen</button><button class="btn" data-ui="kopieer" data-i="copy" data-fk="k">Kopieer link</button><button class="btn" data-doe="bewaar_qr" data-i="export" data-fk="b">QR bewaren</button><button class="btn" data-ui="docent" data-i="user" data-fk="dq">Docent-QR</button></div>
    <dl class="klas"><div><dt>Docent-PIN</dt><dd>${esc(s.pin)}</dd></div><div><dt>Studenten in Samen</dt><dd id="aantal">${s.studenten}</dd></div></dl>
    <button class="schakel" role="switch" aria-checked="${s.samen}" data-ui="samen" data-fk="s"><span>Meteen in Samen<small>${s.keuze ? 'Studenten volgen de docent' : 'Werkt als je één model kiest'}</small></span><span class="sw"></span></button>
    <button class="btn" data-doe="stop" data-i="stop" data-fk="ss">Les stoppen</button></div></div>`;
  else if (s.fase === 'download') h = `<div class="balk"><div class="wat"><b>Eenmalig downloaden</b><small>De app haalt het gratis programma cloudflared op (ongeveer 55 MB). Daarna start alles vanzelf. ${s.voortgang ?? 0} %</small><div class="voort"><i style="width:${s.voortgang ?? 2}%"></i></div></div></div>`;
  else if (bezig) { const nu = FASEN[s.fase][1]; h = `<div class="balk"><ol class="fasen">${Object.values(FASEN).map(([t, i]) => `<li class="${i < nu ? 'ok' : i === nu ? 'nu' : ''}"><i></i>${t}</li>`).join('')}</ol><button class="btn" data-doe="stop" data-fk="ss">Annuleren</button></div>`; }
  else h = `<div class="balk"><div class="wat">${s.modellen.length ? `<small>De QR-code opent</small><b>${wat}</b>` : '<b>Kies eerst een map of het voorbeeld</b>'}<button class="soort" data-ui="link">${soortTekst}. <u>Wijzig</u></button></div>
    <button class="btn" data-doe="test_lokaal" data-i="pc" data-fk="t" ${s.modellen.length ? '' : 'disabled'}>Test op deze computer</button>${s.tunnel === 'ngrok' && !(s.ngrok && s.token) ? '<button class="btn geel hoofd" data-ui="link" data-i="link" data-fk="ss">Vaste link instellen</button>' : `<button class="btn geel hoofd" data-doe="start" data-i="play" data-fk="ss" ${s.modellen.length ? '' : 'disabled'}>Start</button>`}</div>`;
  const oud = $('#aantal')?.textContent, bijna = h.replace(/id="aantal">\d+/, ''); if (vorig.dz === bijna && s.fase === 'aan') { const a = $('#aantal'); if (oud !== String(s.studenten)) { a.textContent = s.studenten; a.classList.remove('op'); void a.offsetWidth; a.classList.add('op'); } return; } vorig.dz = bijna; zet('#deel', h);
}

function soort() {
  const s = S, ng = s.tunnel === 'ngrok', weg = (k, t, u) => `<button class="weg1" role="radio" aria-checked="${s.tunnel === k}" data-doe="zet_tunnel" data-arg='{"soort":"${k}"}' data-fk="${k}"><span><b>${t}</b><small>${u}</small></span><i class="keus"></i></button>`;
  const h = weg('cloudflare', 'Snellink', 'Geen account nodig. Bij elke start krijg je een nieuwe link, dus toon telkens de QR-code. Goed voor een gewone les.') + weg('ngrok', 'Vaste link', 'Blijft altijd dezelfde. Nodig voor een afgedrukte QR-code in het lokaal of een bladwijzer op de bril. Vraagt een gratis account bij ngrok.')
    + (ng ? `<ol class="stappen"><li><i class="nr ${s.ngrok ? 'ok' : ''}">1</i><div><b>${s.ngrok ? 'ngrok staat klaar' : 'Haal ngrok op'}</b>${s.ngrok ? '' : s.bezig === 'ngrok' ? `<p>Bezig met downloaden.</p><div class="voort"><i style="width:${s.voortgang ?? 2}%"></i></div>` : `<p>Een gratis programma van ongeveer 10 MB, van de website van ngrok.</p><div class="rij"><button class="btn primary" data-doe="download_ngrok" data-fk="dn">Downloaden</button><button class="btn" data-doe="kies_ngrok" data-fk="kn">Ik heb ngrok al…</button></div>`}</div></li>
      <li><i class="nr ${s.token ? 'ok' : ''}">2</i><div><b>${s.token ? 'Je account is gekoppeld' : 'Koppel je account'}</b><p>${s.token ? 'Je hoeft dit niet opnieuw te doen. Een andere token plakken kan altijd.' : 'Maak een gratis account, kopieer je authtoken en plak hem hier.'}</p><form class="invoer" data-form="zet_token" data-veld="token"><input type="password" autocomplete="off" aria-label="Authtoken" placeholder="Plak je authtoken" data-fk="it"><button class="btn">Bewaar</button></form><div class="rij"><button class="btn small ghost" data-doe="pagina" data-arg='{"welke":"account"}'>Account maken</button><button class="btn small ghost" data-doe="pagina" data-arg='{"welke":"token"}'>Naar mijn authtoken</button></div></div></li>
      <li><i class="nr ${s.adres ? 'ok' : ''}">3</i><div><b>${s.adres ? 'Je vaste adres is ingesteld' : 'Stel je vaste adres in'}</b><p>Je krijgt er één gratis. Je vindt het in je ngrok-dashboard bij Domains.</p><form class="invoer" data-form="zet_adres" data-veld="adres"><input aria-label="Vast adres" placeholder="jouw-naam.ngrok-free.app" value="${esc(s.adres)}" spellcheck="false" data-fk="ia"><button class="btn">Bewaar</button></form><div class="rij"><button class="btn small ghost" data-doe="pagina" data-arg='{"welke":"adres"}'>Naar mijn adressen</button></div></div></li></ol>` : '')
    + (s.tunnel_nu && s.tunnel_nu !== s.tunnel ? '<p><b>Klik op Stop en daarna opnieuw op Start om dit soort link te gebruiken.</b></p>' : '');
  zet('#soort', h);
}

function toonGroot() {
  const g = $('#groot'); if (!S.link || docent && !S.docent_qr) { groot = docent = false; g.hidden = true; vorig['#groot'] = ''; return; }
  const m = S.modellen.find(m => m.rel === S.keuze);
  g.hidden = false; g.classList.toggle('docent', docent); g.setAttribute('aria-label', docent ? 'Docent-QR' : 'QR-code groot');
  if (docent) return zet('#groot', `<div class="gqr">${qrSvg(S.docent_qr)}</div><div><h2>Docent-QR, alleen voor jou</h2><ol><li>Scan deze code met je eigen bril.</li><li>Je opent ${m ? esc(m.titel) : 'het model'} en leidt meteen de groep. Een PIN is niet nodig.</li></ol><p class="pas">Toon deze code niet op de beamer. Wie hem scant, wordt docent. De code verandert elke keer dat je de app opent.</p></div><button class="sluit" data-ui="klein" data-i="close" aria-label="Sluiten" data-fk="x"></button>`);
  zet('#groot', `<div class="gqr">${qrSvg(S.qr)}</div><div><h2>Scan met je <span class="heel">VR-bril</span></h2><ol><li>Open de QR-scanner op de bril en kijk naar de code.</li><li>Open de link${S.tunnel_nu === 'ngrok' ? ' en klik op Visit Site' : ''}.</li><li>${m ? `Druk op Start ${m.soort}.` : 'Kies een model en druk op Start.'}</li></ol><p class="adres"><small>Of typ in de browser van de bril</small>${esc(kort(S.link))}</p></div><button class="sluit" data-ui="klein" data-i="close" aria-label="Sluiten" data-fk="x"></button>`);
}
function stel(v) {
  vraagId = v.id; const d = $('#vraag');
  d.innerHTML = `<div><h2>${esc(v.titel)}</h2><p>${esc(v.tekst)}</p>${v.details ? `<pre>${esc(v.details)}</pre>` : ''}<div class="rij">${v.knoppen.map(([k, t], i) => `<button class="btn ${i ? '' : 'primary'}" data-antw="${esc(k)}">${esc(t)}</button>`).join('')}</div></div>`; if (!d.open) d.showModal();
}
const antwoord = k => { if (k === 'link') pane('link'); $('#vraag').close(); doe('antwoord', { id: vraagId, keuze: k }); };
$('#vraag').addEventListener('click', e => { const b = e.target.closest('[data-antw]'); if (b) antwoord(b.dataset.antw); });
$('#vraag').addEventListener('cancel', e => { e.preventDefault(); antwoord('ok'); });

function pil() { const b = $('.rail [aria-current]'), p = $('.pill'); p.style.cssText = `width:${b.offsetWidth}px;height:${b.offsetHeight}px;transform:translate(${b.offsetLeft}px,${b.offsetTop}px)`; }
new ResizeObserver(pil).observe($('.rail'));
document.fonts?.ready.then(pil);
function pane(k) { $('#app').dataset.pane = k; for (const b of $$('.rail [data-pane]')) b.dataset.pane === k ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current'); for (const p of $$('.pane')) p.hidden = p.id !== 'pane-' + k; pil(); }
async function kopieer() { try { await navigator.clipboard.writeText(S.link); } catch { const t = document.createElement('textarea'); t.value = S.link; document.body.append(t); t.select(); document.execCommand('copy'); t.remove(); } meld('Link gekopieerd.'); }
let voor; const UI = { docent() { if (!S.keuze) return meld('Kies eerst één model. De docent-QR opent dat model met jou als docent.'); docent = true; UI.groot(); }, groot() { voor = document.activeElement; groot = true; toonGroot(); $('#groot .sluit').focus(); }, klein() { groot = docent = false; $('#groot').hidden = true; vorig['#groot'] = ''; if (voor?.isConnected) voor.focus(); }, kopieer, link: () => pane('link'), samen: () => doe('zet_samen', { aan: !S.samen }) };
document.addEventListener('click', e => {
  const b = e.target.closest('button'); if (!b || b.disabled) return; const d = b.dataset;
  if (d.doe === 'voorbeeld' && S.is_voorbeeld) return pane('modellen'); if (d.pane) pane(d.pane); else if (d.ui) UI[d.ui](); else if (d.doe) { if (d.doe === 'vernieuw') meld('De lijst is bijgewerkt.'); doe(d.doe, d.arg ? JSON.parse(d.arg) : {}); }
  else if (b.id === 'afsluiten') { doe('afsluiten'); $('#weg').hidden = false; }
});
document.addEventListener('submit', e => { e.preventDefault(); const f = e.target, i = f.querySelector('input'); doe(f.dataset.form, { [f.dataset.veld]: i.value }); if (f.dataset.form === 'zet_token') i.value = ''; });
document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && groot) UI.klein();
  if (e.key === 'F5' || e.key === 'r' && e.ctrlKey) { e.preventDefault(); doe('vernieuw'); }
  if (/^Arrow(Up|Down|Left|Right)$/.test(e.key) && e.target.matches('[role=radio]')) { e.preventDefault(); const l = [...e.target.parentElement.querySelectorAll('[role=radio]')], n = l[(l.indexOf(e.target) + (e.key === 'ArrowDown' || e.key === 'ArrowRight' ? 1 : -1) + l.length) % l.length]; n.focus(); n.click(); }
});
$('.merk').onclick = () => pane('start');
addEventListener('contextmenu', e => { if (!e.target.closest('input,.adres,pre,details')) e.preventDefault(); });
