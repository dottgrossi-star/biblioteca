// App della biblioteca per iPad e telefoni: funziona anche senza il Mac e si sincronizza quando lo ritrova.
//
// Sul dispositivo restano (IndexedDB): la copia del catalogo scaricata dal Mac, i libri inseriti qui e
// non ancora registrati («da inviare») e l'esito degli ultimi invii.
(function () {
  'use strict';
  const $ = id => document.getElementById(id);
  const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
  const CAMPI = ['Autore', 'Titolo', 'Editore', 'ISBN', 'Data', 'Npag', 'Lingua', 'Posizione', 'Inventario',
    'Serie', 'Dispnbl', 'Note 1', 'Note 2'];

  // ---------------------------------------------------------------- archivio sul dispositivo
  const DB = new Promise((ok, ko) => {
    const r = indexedDB.open('biblioteca', 1);
    r.onupgradeneeded = () => r.result.createObjectStore('kv');
    r.onsuccess = () => ok(r.result);
    r.onerror = () => ko(r.error);
  });
  async function leggi(chiave) {
    const db = await DB;
    return new Promise((ok, ko) => {
      const r = db.transaction('kv').objectStore('kv').get(chiave);
      r.onsuccess = () => ok(r.result); r.onerror = () => ko(r.error);
    });
  }
  async function scrivi(chiave, valore) {
    const db = await DB;
    return new Promise((ok, ko) => {
      const t = db.transaction('kv', 'readwrite');
      t.objectStore('kv').put(valore, chiave);
      t.oncomplete = () => ok(); t.onerror = () => ko(t.error);
    });
  }

  const stato = {copia: null, catalogo: [], coda: [], registrati: [], mac: null, sincronizzando: false};

  function daCopia(copia) {
    if (!copia) return [];
    return copia.libri.map(riga => Object.fromEntries(copia.colonne.map((c, i) => [c, riga[i]])));
  }
  const inCoda = () => stato.coda.map(v => v.campi);
  const tuttiILibri = () => stato.catalogo.concat(inCoda());

  async function salvaStato() {
    await scrivi('coda', stato.coda);
    await scrivi('registrati', stato.registrati.slice(0, 50));
  }

  // ---------------------------------------------------------------- messaggi e stato
  function messaggio(html, tipo, durata) {
    const el = document.createElement('div');
    el.className = 'avviso ' + (tipo || 'ok');
    el.innerHTML = html;
    $('messaggi').prepend(el);
    if (durata !== 0) setTimeout(() => el.remove(), durata || 6000);
    return el;
  }

  function data(iso) {
    if (!iso) return '';
    const d = new Date(iso);
    return d.toLocaleDateString('it-IT', {day: 'numeric', month: 'short'}) + ' alle ' +
      d.toLocaleTimeString('it-IT', {hour: '2-digit', minute: '2-digit'});
  }

  function mostraStato() {
    const parti = [];
    if (stato.copia) parti.push(`${stato.catalogo.length} libri, copia del ${data(stato.copia.aggiornata)}`);
    else parti.push('Nessuna copia del catalogo');
    if (stato.sincronizzando) parti.push('sincronizzo…');
    else if (stato.mac === true) parti.push('Mac collegato');
    else if (stato.mac === false) parti.push('Mac non raggiungibile');
    $('stato').textContent = parti.join(' · ');
    $('n-coda').textContent = stato.coda.length ? `(${stato.coda.length})` : '';
  }

  // ---------------------------------------------------------------- collegamento con il Mac
  async function chiedi(url, opzioni, secondi) {
    const ctl = new AbortController();
    const t = setTimeout(() => ctl.abort(), (secondi || 8) * 1000);
    try {
      return await fetch(url, Object.assign({cache: 'no-store', signal: ctl.signal}, opzioni || {}));
    } finally { clearTimeout(t); }
  }

  async function sincronizza(silenzioso) {
    if (stato.sincronizzando) return;
    stato.sincronizzando = true; mostraStato();
    try {
      const r = await chiedi('/app/sincronizza', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({libri: stato.coda.map(v => Object.assign({uuid: v.uuid, proposto: !!v.proposto}, v.campi))}),
      }, 20);
      const j = await r.json();
      if (!r.ok || j.errore) throw new Error(j.errore || 'risposta non valida');
      stato.mac = true;
      const registrati = new Set();
      const cambiati = [];
      for (const e of j.esiti || []) {
        if (e.stato === 'registrato') {
          registrati.add(e.uuid);
          stato.registrati.unshift(e);
          if (e.nota || (e.inventario_richiesto && e.inventario_richiesto !== e.inventario)) cambiati.push(e);
        } else {
          const v = stato.coda.find(x => x.uuid === e.uuid);
          if (v) v.motivo = e.motivo;
        }
      }
      stato.coda = stato.coda.filter(v => !registrati.has(v.uuid));
      stato.copia = j.copia;
      stato.catalogo = daCopia(j.copia);
      await scrivi('copia', j.copia);
      await salvaStato();
      if (registrati.size) messaggio(registrati.size === 1 ? 'Registrato nel catalogo del Mac: <strong>1</strong> libro.'
        : `Registrati nel catalogo del Mac: <strong>${registrati.size}</strong> libri.`);
      for (const e of cambiati) {
        if (e.nota) messaggio(`«${esc(e.titolo)}»: ${esc(e.nota)}`, 'attenzione', 0);
        else messaggio(`<strong>Correggi l'etichetta</strong> di «${esc(e.titolo)}»: il numero ${esc(e.inventario_richiesto)} ` +
          `era già stato usato, il libro ha ricevuto il numero <strong>${esc(e.inventario)}</strong>.`, 'attenzione', 0);
      }
      if (!silenzioso && !registrati.size) messaggio('Copia del catalogo aggiornata dal Mac.');
      aggiornaInventarioProposto();
    } catch (e) {
      stato.mac = false;
      if (!silenzioso) {
        messaggio('Il Mac non è raggiungibile: serve lo stesso Wi-Fi e il programma aperto sul Mac. ' +
          'Puoi continuare a lavorare: i libri inseriti restano qui e verranno inviati alla prossima sincronizzazione.',
          'attenzione', 9000);
      }
    } finally {
      stato.sincronizzando = false;
      mostraStato(); disegnaLista(); disegnaCoda(); riempiSuggerimenti();
    }
  }

  // ---------------------------------------------------------------- catalogo
  let vistaPrecedente = 'catalogo';
  function vai(vista) {
    for (const v of ['catalogo', 'nuovo', 'coda', 'libro']) $('vista-' + v).hidden = v !== vista;
    document.querySelectorAll('.schede button').forEach(b => b.classList.toggle('attiva', b.dataset.vista === vista));
    if (vista !== 'libro') vistaPrecedente = vista;
    window.scrollTo(0, 0);
  }
  document.querySelectorAll('.schede button').forEach(b => b.addEventListener('click', () => vai(b.dataset.vista)));
  $('torna').addEventListener('click', () => vai(vistaPrecedente));

  const piega = s => String(s || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
  const testoLibro = l => piega([l.Autore, l.Titolo, l.Editore, l.ISBN, l.Inventario, l.Serie, l['Note 1'], l['Note 2'], l.Data]
    .filter(Boolean).join(' '));

  function disegnaLista() {
    const parole = piega($('cerca').value).split(/\s+/).filter(Boolean);
    const voci = inCoda().map(l => ({l, nuovo: true})).concat(stato.catalogo.map(l => ({l, nuovo: false})));
    const trovati = parole.length ? voci.filter(v => { const t = testoLibro(v.l); return parole.every(p => t.includes(p)); }) : voci;
    const mostrati = trovati.slice(0, 150);
    $('conteggio').textContent = !stato.copia
      ? "Per avere il catalogo apri l'app la prima volta collegato allo stesso Wi-Fi del Mac, con il programma aperto."
      : (trovati.length === 1 ? '1 libro' : `${trovati.length} libri`) + (trovati.length > mostrati.length ? ` (i primi ${mostrati.length}: scrivi per restringere)` : '');
    $('lista').innerHTML = mostrati.map((v, i) => `
      <li data-i="${i}">
        <div class="riga1"><strong>${esc(v.l.Titolo)}</strong>${v.nuovo ? ' <span class="etichetta">da inviare</span>' : ''}</div>
        <div class="riga2">${esc(v.l.Autore || '')}${v.l.Data ? ' · ' + esc(v.l.Data) : ''}</div>
        <div class="riga2">Posizione <strong>${esc(v.l.Posizione || '—')}</strong> · inv. ${esc(v.l.Inventario || '')}</div>
      </li>`).join('');
    $('lista').onclick = e => {
      const li = e.target.closest('li'); if (!li) return;
      const v = mostrati[Number(li.dataset.i)];
      if (v.nuovo) modifica(stato.coda.find(x => x.campi === v.l).uuid);
      else apriLibro(v.l);
    };
  }
  $('cerca').addEventListener('input', disegnaLista);

  function apriLibro(l) {
    const nomi = {Data: 'Anno', Npag: 'Pagine'};
    const campi = CAMPI.concat(['Tipo relazione', 'Altre voci collegate']).filter(c => l[c]);
    $('dettaglio').innerHTML = campi.map(c => `<dt>${esc(nomi[c] || c)}</dt><dd>${esc(l[c])}</dd>`).join('');
    vai('libro');
  }

  // ---------------------------------------------------------------- nuovo acquisto
  const scheda = $('scheda');
  let confermaDoppione = null;
  let propostoCorrente = null;     // numero proposto dall'app per il libro nel modulo

  function aggiornaInventarioProposto() {
    if (scheda.elements.uuid.value) return;   // in modifica il numero non si tocca
    propostoCorrente = Regole.prossimoInventario(tuttiILibri());
    scheda.elements.Inventario.value = propostoCorrente;
  }

  function svuota(tieni) {
    scheda.reset();
    scheda.elements.uuid.value = '';
    scheda.querySelectorAll('.compilato').forEach(el => el.classList.remove('compilato'));
    scheda.elements.Lingua.value = (tieni && tieni.Lingua) || 'Italiano';
    scheda.elements.Posizione.value = (tieni && tieni.Posizione) || '';
    $('annulla-modifica').hidden = true;
    $('salva').textContent = 'Salva';
    $('avvisi-scheda').innerHTML = '';
    $('esito').hidden = true;
    $('isbn').value = '';
    confermaDoppione = null;
    aggiornaInventarioProposto();
  }

  function leggiScheda() {
    const campi = {};
    for (const c of CAMPI) {
      const v = (scheda.elements[c].value || '').trim();
      campi[c] = v || null;
    }
    if (campi.ISBN) campi.ISBN = campi.ISBN.replace(/\s+/g, '');
    return campi;
  }

  function compila(campi) {
    scheda.querySelectorAll('.compilato').forEach(el => el.classList.remove('compilato'));
    for (const [nome, valore] of Object.entries(campi || {})) {
      if (['Inventario', 'Posizione'].includes(nome) || !valore || !scheda.elements[nome]) continue;
      scheda.elements[nome].value = valore;
      scheda.elements[nome].classList.add('compilato');
    }
    confermaDoppione = null;
  }

  function doppioniDi(campi, escludiUuid) {
    const altri = stato.catalogo.map(l => ({l, nuovo: false}))
      .concat(stato.coda.filter(v => v.uuid !== escludiUuid).map(v => ({l: v.campi, nuovo: true})));
    const ris = Regole.possibiliDoppioni(altri.map(a => a.l), campi);
    return ris.map(d => Object.assign(d, {nuovo: altri.find(a => a.l === d.libro).nuovo}));
  }

  function descriviDoppioni(d) {
    if (!d.length) return '';
    return '<div class="avviso attenzione"><strong>Attenzione, forse è già in catalogo:</strong><ul>' +
      d.map(x => `<li>${esc(x.motivo)}: «${esc(x.libro.Titolo)}» – ${esc(x.libro.Autore || '')}, ${esc(x.libro.Data || 's.d.')}, ` +
        `inv. ${esc(x.libro.Inventario)}, posizione ${esc(x.libro.Posizione || '—')}${x.nuovo ? ' (inserito in questa app)' : ''}</li>`).join('') +
      '</ul></div>';
  }

  function mostraEsito(html, tipo) {
    $('esito').hidden = false;
    $('esito').className = 'esito ' + (tipo || '');
    $('esito').innerHTML = html;
  }

  function risultato(r) {
    const campi = r.ok ? r.campi : (r.isbn ? {ISBN: r.isbn} : {});
    compila(campi);
    const dopp = descriviDoppioni(doppioniDi(Object.assign(leggiScheda(), campi), scheda.elements.uuid.value));
    if (!r.ok) { mostraEsito(`<p>${esc(r.errore)}</p>` + dopp, 'errore'); return; }
    const cop = r.copertina ? `<img class="copertina" src="${esc(String(r.copertina).replace('http:', 'https:'))}" alt="">` : '';
    mostraEsito(`${cop}<p><strong>Dati trovati</strong> (${esc(r.fonte)}). Controlla i campi evidenziati, scegli la ` +
      `<strong>posizione</strong> e salva.</p>` + dopp, 'ok');
  }

  const editori = () => stato.catalogo.map(l => l.Editore);

  async function cercaIsbn(codice) {
    codice = String(codice || '').trim();
    if (!codice) return;
    $('isbn').value = codice;
    mostraEsito('<p>Cerco ' + esc(codice) + '…</p>');
    try {
      const r = await chiedi('/api/isbn?isbn=' + encodeURIComponent(codice), {}, 12);
      const j = await r.json();
      stato.mac = true; mostraStato();
      risultato(j);
      return;
    } catch (e) {
      stato.mac = false; mostraStato();
    }
    // senza il Mac: si chiede direttamente a Google Books e Open Library
    const ottieni = async url => {
      const r = await chiedi(url, {}, 10);
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.json();
    };
    risultato(await Regole.cercaInInternet(codice, editori(), ottieni));
  }

  $('modulo-isbn').addEventListener('submit', e => { e.preventDefault(); cercaIsbn($('isbn').value); });

  $('foto-codice').addEventListener('change', async e => {
    const f = e.target.files[0]; e.target.value = '';
    if (!f) return;
    mostraEsito('<p>Leggo il codice a barre nella foto…</p>');
    const codice = await Codici.daImmagine(f);
    if (codice) cercaIsbn(codice);
    else mostraEsito('<p>Non trovo il codice a barre nella foto. Riprova da più vicino, con il codice dritto e ben ' +
      'illuminato, oppure scrivi le cifre sotto il codice.</p>', 'errore');
  });

  if (Codici.cameraDisponibile) $('avvia-camera').hidden = false;
  $('avvia-camera').addEventListener('click', async () => {
    $('camera').hidden = false;
    try {
      await Codici.avviaCamera($('video'), codice => { $('camera').hidden = true; cercaIsbn(codice); });
    } catch (e) {
      Codici.fermaCamera(); $('camera').hidden = true;
      mostraEsito('<p>Non riesco ad accendere la fotocamera (permesso negato?). Usa «Foto del codice».</p>', 'errore');
    }
  });
  $('ferma-camera').addEventListener('click', () => { Codici.fermaCamera(); $('camera').hidden = true; });

  $('foto-libro').addEventListener('change', async e => {
    const files = Array.from(e.target.files).slice(0, 3); e.target.value = '';
    if (!files.length) return;
    mostraEsito('<p>Leggo i dati dalle foto… (qualche secondo)</p>');
    const dati = new FormData();
    for (const f of files) dati.append('foto', await Codici.comeJpeg(f), 'foto.jpg');
    try {
      const r = await chiedi('/api/foto', {method: 'POST', body: dati}, 90);
      stato.mac = true; mostraStato();
      risultato(await r.json());
    } catch (err) {
      stato.mac = false; mostraStato();
      mostraEsito('<p>La lettura dalla foto del libro passa dal Mac: riprova quando sei collegato allo stesso Wi-Fi ' +
        'del Mac. Intanto puoi scrivere i dati a mano.</p>', 'errore');
    }
  });

  scheda.addEventListener('submit', async e => {
    e.preventDefault();
    const campi = leggiScheda();
    const uuid = scheda.elements.uuid.value;
    const errori = [], avvisi = [];
    if (!campi.Titolo) errori.push('Il titolo è obbligatorio.');
    if (!campi.Inventario) avvisi.push('Nessun numero di inventario: il libro si salva lo stesso e lo completi dopo dal Mac.');
    else if (!/^\d+[A-Za-z]?-\d{4}( \/ \d+[A-Za-z]?-\d{4})*$/.test(campi.Inventario))
      avvisi.push(`Il numero «${esc(campi.Inventario)}» non ha la forma abituale «progressivo-anno» (per esempio 2038-2026).`);
    const usato = campi.Inventario && tuttiILibri().find(l => l !== (stato.coda.find(v => v.uuid === uuid) || {}).campi &&
      (l.Inventario || '').trim() === campi.Inventario);
    if (usato) errori.push(`L'inventario ${esc(campi.Inventario)} è già usato da «${esc(usato.Titolo)}».`);
    if (campi.ISBN) {
      for (const p of campi.ISBN.split('/')) { const v = Regole.isbnValido(p); if (v.errore) avvisi.push('ISBN: ' + esc(v.errore)); }
    }
    if (!campi.Posizione) avvisi.push('Manca la posizione sullo scaffale.');
    const dopp = doppioniDi(campi, uuid);
    const firma = JSON.stringify(campi);
    if (errori.length || ((avvisi.length || dopp.length) && confermaDoppione !== firma)) {
      confermaDoppione = errori.length ? null : firma;
      $('avvisi-scheda').innerHTML = errori.map(x => `<div class="avviso errore">${x}</div>`).join('') +
        avvisi.map(x => `<div class="avviso attenzione">${x}</div>`).join('') + descriviDoppioni(dopp) +
        (errori.length ? '' : '<p class="nota">Se va bene così, tocca di nuovo «Salva».</p>');
      $('avvisi-scheda').scrollIntoView({block: 'center'});
      return;
    }
    if (uuid) {
      const v = stato.coda.find(x => x.uuid === uuid);
      if (v) {
        v.proposto = !!v.proposto && v.campi.Inventario === campi.Inventario;
        v.campi = campi; delete v.motivo;
      }
    } else {
      // «proposto»: il numero è quello suggerito dall'app, quindi il Mac può cambiarlo se nel frattempo è stato usato
      stato.coda.push({uuid: (crypto.randomUUID ? crypto.randomUUID() : String(Date.now()) + Math.random()), campi,
        proposto: !!campi.Inventario && campi.Inventario === propostoCorrente, creato: new Date().toISOString()});
    }
    await salvaStato();
    messaggio(`Salvato «${esc(campi.Titolo)}», inv. <strong>${esc(campi.Inventario || 'da assegnare')}</strong>, posizione ` +
      `${esc(campi.Posizione || '—')}. Verrà registrato nel catalogo alla prossima sincronizzazione con il Mac.`);
    svuota(campi);
    mostraStato(); disegnaLista(); disegnaCoda();
    if (uuid) vai('coda');
    sincronizza(true);
  });

  function modifica(uuid) {
    const v = stato.coda.find(x => x.uuid === uuid);
    if (!v) return;
    svuota();
    for (const c of CAMPI) scheda.elements[c].value = v.campi[c] || '';
    scheda.elements.uuid.value = uuid;
    $('annulla-modifica').hidden = false;
    $('salva').textContent = 'Salva le modifiche';
    vai('nuovo');
  }
  $('annulla-modifica').addEventListener('click', () => { svuota(); vai('coda'); });

  // ---------------------------------------------------------------- da inviare
  function disegnaCoda() {
    $('coda').innerHTML = stato.coda.length ? stato.coda.map(v => `
      <li>
        <div class="riga1"><strong>${esc(v.campi.Titolo)}</strong></div>
        <div class="riga2">${esc(v.campi.Autore || '')} · posizione <strong>${esc(v.campi.Posizione || '—')}</strong> · inv. ${esc(v.campi.Inventario || 'da assegnare')}</div>
        ${v.motivo ? `<div class="riga2 rosso">Il Mac non l'ha registrato: ${esc(v.motivo)}</div>` : ''}
        <div class="azioni-voce">
          <button class="bottone" data-modifica="${esc(v.uuid)}">Modifica</button>
          <button class="bottone pericolo" data-elimina="${esc(v.uuid)}">Elimina</button>
        </div>
      </li>`).join('') : '<li class="vuoto">Niente da inviare.</li>';
    const recenti = stato.registrati.slice(0, 10);
    $('registrati').innerHTML = recenti.length ? '<h2>Registrati di recente</h2><ul class="lista">' + recenti.map(e => `
      <li><div class="riga1">${esc(e.titolo)}</div>
      <div class="riga2">inv. <strong>${esc(e.inventario || 'da assegnare')}</strong>${e.inventario_richiesto && e.inventario_richiesto !== e.inventario
        ? ` <span class="rosso">(${e.inventario ? 'numero cambiato' : 'numero già usato'}: era ${esc(e.inventario_richiesto)})</span>` : ''} · ${esc(data(e.registrato_il))}</div></li>`).join('') + '</ul>' : '';
  }
  $('coda').addEventListener('click', async e => {
    const m = e.target.dataset.modifica, d = e.target.dataset.elimina;
    if (m) modifica(m);
    if (d && confirm('Eliminare questo libro dall\'elenco da inviare?')) {
      stato.coda = stato.coda.filter(v => v.uuid !== d);
      await salvaStato();
      mostraStato(); disegnaCoda(); disegnaLista(); aggiornaInventarioProposto();
    }
  });

  function riempiSuggerimenti() {
    for (const c of ['Editore', 'Lingua', 'Posizione', 'Serie', 'Dispnbl']) {
      const conta = new Map();
      for (const l of tuttiILibri()) if (l[c]) conta.set(l[c], (conta.get(l[c]) || 0) + 1);
      let valori = [...conta.entries()].sort((a, b) => b[1] - a[1]).map(x => x[0]);
      if (c === 'Posizione') valori.sort();
      $('lista-' + c).innerHTML = valori.map(v => `<option value="${esc(v)}">`).join('');
    }
  }

  $('sincronizza').addEventListener('click', () => sincronizza(false));

  // ---------------------------------------------------------------- avvio
  async function avvio() {
    if ('serviceWorker' in navigator) {
      try { await navigator.serviceWorker.register('/app/sw.js', {scope: '/app/'}); } catch (e) { /* senza https non c'è */ }
    }
    if (navigator.storage && navigator.storage.persist) { try { await navigator.storage.persist(); } catch (e) {} }
    stato.copia = await leggi('copia') || null;
    stato.catalogo = daCopia(stato.copia);
    stato.coda = await leggi('coda') || [];
    stato.registrati = await leggi('registrati') || [];
    svuota();
    mostraStato(); disegnaLista(); disegnaCoda(); riempiSuggerimenti();
    sincronizza(true);
  }
  // quando l'app torna in primo piano prova a inviare quello che è in attesa
  document.addEventListener('visibilitychange', () => { if (!document.hidden) sincronizza(true); });
  avvio();
})();
