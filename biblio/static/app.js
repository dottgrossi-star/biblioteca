// App della biblioteca per iPad e telefoni: funziona anche senza il Mac e si sincronizza quando lo ritrova.
//
// Sul dispositivo restano (IndexedDB): l'elenco delle biblioteche e la copia del catalogo di ciascuna
// scaricata dal Mac, i libri inseriti qui e non ancora registrati («da inviare», ognuno con la sua
// biblioteca) e l'esito degli ultimi invii.
(function () {
  'use strict';
  const $ = id => document.getElementById(id);
  const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
  // campi del modulo quando non c'è ancora la copia del catalogo (le colonne di sempre)
  const MODULO_BASE = [
    ['Autore', 'Autore', 'largo'], ['Titolo', 'Titolo', 'largo'], ['Editore', 'Editore', 'largo'], ['ISBN', 'ISBN'],
    ['Data', 'Anno (Data)'], ['Npag', 'Pagine (Npag)'], ['Lingua', 'Lingua'], ['Serie', 'Serie'],
    ['Posizione', 'Posizione', 'importante'], ['Inventario', 'Inventario', 'importante'], ['Dispnbl', 'Disponibilità (Dispnbl)'],
    ['Note 1', 'Note 1 (es. «Op. orig. …»)', 'largo', 'testo_lungo'], ['Note 2', 'Note 2 (es. «Traduzione a cura di …»)', 'largo', 'testo_lungo'],
  ].map(([c, etichetta, classe, tipo]) => ({c, etichetta, classe: classe || '', tipo: tipo || 'testo', valori: []}));
  const CON_SUGGERIMENTI = ['Editore', 'Lingua', 'Posizione', 'Serie', 'Dispnbl'];
  const modulo = () => (stato.copia && stato.copia.modulo) || MODULO_BASE;
  const CAMPI = () => modulo().map(d => d.c);
  const usa = c => CAMPI().includes(c);
  const nomeCampo = c => {
    const d = ((stato.copia && stato.copia.campi) || []).find(x => x.c === c);
    return d ? d.nome : ({Data: 'Anno', Npag: 'Pagine', Dispnbl: 'Disponibilità'}[c] || c);
  };
  const idLista = c => 'lista-' + c.normalize('NFD').replace(/[^A-Za-z0-9]+/g, '-');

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

  const stato = {biblioteche: [{id: '1', nome: 'Biblioteca'}], scelta: '1', copie: {}, copia: null, catalogo: [],
    coda: [], registrati: [], mac: null, sincronizzando: false};
  const nomeBiblioteca = id => (stato.biblioteche.find(b => b.id === id) || {}).nome;
  const piuBiblioteche = () => stato.biblioteche.length > 1;

  function daCopia(copia) {
    if (!copia) return [];
    return copia.libri.map(riga => Object.fromEntries(copia.colonne.map((c, i) => [c, riga[i]])));
  }
  const codaScelta = () => stato.coda.filter(v => v.biblioteca === stato.scelta);
  const inCoda = () => codaScelta().map(v => v.campi);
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
    const n = stato.catalogo.length;
    if (stato.copia) parti.push(`${n} ${n === 1 ? 'libro' : 'libri'}, copia del ${data(stato.copia.aggiornata)}`);
    else if (stato.mac && piuBiblioteche()) parti.push('Questa biblioteca sul Mac non ha ancora un catalogo');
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
        body: JSON.stringify({versione: 5, biblioteche: stato.coda.reduce((per, v) => {
          (per[v.biblioteca] = per[v.biblioteca] || []).push(Object.assign({uuid: v.uuid, proposto: !!v.proposto}, v.campi));
          return per;
        }, {})}),
      }, 20);
      const j = await r.json();
      if (!r.ok || j.errore) throw new Error(j.errore || 'risposta non valida');
      stato.mac = true;
      const registrati = new Set();
      const cambiati = [];
      const risposte = j.biblioteche || [{id: '1', nome: null, esiti: j.esiti, copia: j.copia}];
      const esiti = [];
      for (const b of risposte) for (const e of b.esiti || []) esiti.push(Object.assign(e, {biblioteca: b.id}));
      for (const e of esiti) {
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
      const elenco = risposte.filter(b => b.nome).map(b => ({id: b.id, nome: b.nome}));
      if (elenco.length) stato.biblioteche = elenco;
      for (const b of risposte) {
        if (!b.nome) continue;
        stato.copie[b.id] = b.copia;
        await scrivi('copia-' + b.id, b.copia);
      }
      await scrivi('biblioteche', stato.biblioteche);
      if (!nomeBiblioteca(stato.scelta)) await scegli(stato.biblioteche[0].id);
      usaCopia();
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
      if (!scheda.elements.uuid.value) costruisciModulo();
      mostraStato(); disegnaBiblioteche(); disegnaLista(); disegnaCoda(); riempiSuggerimenti();
    }
  }

  // ---------------------------------------------------------------- biblioteche
  function usaCopia() {
    stato.copia = stato.copie[stato.scelta] || null;
    stato.catalogo = daCopia(stato.copia);
  }

  async function scegli(id) {
    stato.scelta = id;
    await scrivi('scelta', id);
    usaCopia();
  }

  function disegnaBiblioteche() {
    const sel = $('scelta-biblioteca');
    sel.hidden = !piuBiblioteche();
    $('nome-biblioteca').hidden = piuBiblioteche();
    $('nome-biblioteca').textContent = nomeBiblioteca(stato.scelta) || 'Biblioteca';
    sel.innerHTML = stato.biblioteche.map(b =>
      `<option value="${esc(b.id)}"${b.id === stato.scelta ? ' selected' : ''}>${esc(b.nome)}</option>`).join('');
  }

  $('scelta-biblioteca').addEventListener('change', async e => {
    if (scheda.elements.uuid.value) svuota();          // una modifica in corso resta nella sua biblioteca
    await scegli(e.target.value);
    $('cerca').value = '';
    mostraStato(); disegnaBiblioteche(); disegnaLista(); disegnaCoda(); riempiSuggerimenti();
    svuota();
  });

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
  const testoLibro = l => piega(Object.values(l).filter(Boolean).join(' '));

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
        ${rigaPosizione(v.l)}
      </li>`).join('');
    $('lista').onclick = e => {
      const li = e.target.closest('li'); if (!li) return;
      const v = mostrati[Number(li.dataset.i)];
      if (v.nuovo) modifica(stato.coda.find(x => x.campi === v.l).uuid);
      else apriLibro(v.l);
    };
  }
  $('cerca').addEventListener('input', disegnaLista);

  function rigaPosizione(l) {
    const parti = [];
    if (usa('Posizione')) parti.push(`${esc(nomeCampo('Posizione'))} <strong>${esc(l.Posizione || '—')}</strong>`);
    if (usa('Inventario')) parti.push(`inv. ${esc(l.Inventario || 'da assegnare')}`);
    return parti.length ? `<div class="riga2">${parti.join(' · ')}</div>` : '';
  }

  function collegamento(v) {
    v = String(v || '').trim();
    if (/^(https?|kindle|ibooks|zotero):\/\//i.test(v)) return v;
    if (/^www\./i.test(v)) return 'https://' + v;
    if (/^10\.\d{4,}\/\S+$/.test(v)) return 'https://doi.org/' + v;
    if (v.startsWith('documenti/')) return '/documenti/' + v.slice(10).split('/').map(encodeURIComponent).join('/') +
      '?biblioteca=' + encodeURIComponent(stato.scelta);
    return null;
  }

  function apriLibro(l) {
    const descr = (stato.copia && stato.copia.campi) || [];
    const campi = descr.length ? descr.filter(d => d.visibile && d.c !== 'N. voci con stesso titolo')
      : CAMPI().concat(['Tipo relazione', 'Altre voci collegate']).map(c => ({c, nome: nomeCampo(c), tipo: 'testo'}));
    $('dettaglio').innerHTML = campi.filter(d => l[d.c]).map(d => {
      let v = esc(l[d.c]);
      if (d.tipo === 'valutazione' && /^[1-5]$/.test(l[d.c])) v = '★'.repeat(+l[d.c]) + '☆'.repeat(5 - l[d.c]);
      const link = d.tipo === 'collegamento' && collegamento(l[d.c]);
      if (link) v = `<a href="${esc(link)}" target="_blank" rel="noopener">${v}</a>`;
      return `<dt>${esc(d.nome)}</dt><dd>${v}</dd>`;
    }).join('');
    vai('libro');
  }

  // ---------------------------------------------------------------- nuovo acquisto
  const scheda = $('scheda');

  // il modulo si costruisce con le colonne della biblioteca scelta
  let firmaModulo = '';
  function campoHtml(d) {
    const n = esc(d.c);
    let input;
    if (d.tipo === 'testo_lungo') input = `<textarea name="${n}" rows="${['Note 1', 'Note 2'].includes(d.c) ? 2 : 4}"></textarea>`;
    else if (d.tipo === 'si_no') input = `<select name="${n}"><option value="">—</option><option>sì</option><option>no</option></select>`;
    else if (d.tipo === 'valutazione') input = `<select name="${n}"><option value="">—</option>` +
      [1, 2, 3, 4, 5].map(k => `<option value="${k}">${'★'.repeat(k)}${'☆'.repeat(5 - k)}</option>`).join('') + '</select>';
    else if (d.tipo === 'elenco') input = `<select name="${n}"><option value="">—</option>` +
      d.valori.map(v => `<option>${esc(v)}</option>`).join('') + '</select>';
    else if (d.tipo === 'data') input = `<input type="date" name="${n}">`;
    else if (d.tipo === 'collegamento') input = `<input name="${n}" inputmode="url" autocapitalize="off" placeholder="https://… o DOI">`;
    else {
      const num = ['ISBN', 'Data', 'Npag'].includes(d.c) || d.tipo === 'numero';
      const lista = CON_SUGGERIMENTI.includes(d.c) || (d.tipo === 'testo' && d.c !== 'ISBN' && !['Autore', 'Titolo', 'Inventario', 'Data', 'Npag'].includes(d.c));
      input = `<input name="${n}"${num ? ' inputmode="numeric"' : ''}${lista ? ` list="${idLista(d.c)}"` : ''}${d.c === 'Titolo' ? ' required' : ''}>`;
    }
    const per = d.per ? ` data-per="${esc(d.per)}"` : '';
    let html = `<label class="campo ${esc(d.classe || '')}"${per}><span>${esc(d.etichetta)}</span>${input}</label>`;
    if (d.c === 'Inventario') html += `<p class="nota largo-nota"${per}>Il numero di inventario è proposto dall'app: puoi scriverne un altro o lasciarlo
          vuoto e completarlo dopo dal Mac.</p>`;
    return html;
  }
  function costruisciModulo() {
    const firma = JSON.stringify(modulo());
    if (firma === firmaModulo) return;
    const prima = {};
    if (firmaModulo) for (const c of CAMPI()) if (scheda.elements[c]) prima[c] = scheda.elements[c].value;
    firmaModulo = firma;
    $('campi-scheda').innerHTML = modulo().map(campoHtml).join('');
    campiTipo();
    for (const [c, v] of Object.entries(prima)) if (scheda.elements[c] && v) scheda.elements[c].value = v;
    $('suggerimenti').innerHTML = modulo().filter(d => scheda.elements[d.c] && scheda.elements[d.c].getAttribute('list'))
      .map(d => `<datalist id="${idLista(d.c)}"></datalist>`).join('');
    riempiSuggerimenti();
  }
  let confermaDoppione = null;
  let propostoCorrente = null;     // numero proposto dall'app per il libro nel modulo

  function aggiornaInventarioProposto() {
    if (scheda.elements.uuid.value) return;   // in modifica il numero non si tocca
    if (!scheda.elements.Inventario) { propostoCorrente = null; return; }
    propostoCorrente = Regole.prossimoInventario(tuttiILibri());
    scheda.elements.Inventario.value = propostoCorrente;
    scheda.elements.Inventario.dataset.proposto = propostoCorrente || '';
    campiTipo();
  }

  // campi del libro o dell'articolo secondo il «Tipo» (per_tipo.js)
  var aggiornaTipo = null;    // «var»: si può chiamare campiTipo anche prima che questa riga sia eseguita
  function campiTipo() {
    if (!window.campiPerTipo) return;
    if (!aggiornaTipo) aggiornaTipo = window.campiPerTipo(document.getElementById('scheda'));
    else aggiornaTipo();
  }

  function svuota(tieni) {
    costruisciModulo();
    scheda.reset();
    scheda.elements.uuid.value = '';
    scheda.querySelectorAll('.compilato').forEach(el => el.classList.remove('compilato'));
    scheda.elements.Lingua.value = (tieni && tieni.Lingua) || 'Italiano';
    if (scheda.elements.Posizione) scheda.elements.Posizione.value = (tieni && tieni.Posizione) || '';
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
    for (const c of CAMPI()) {
      if (!scheda.elements[c]) continue;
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
    campiTipo();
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
      const r = await chiedi('/api/isbn?isbn=' + encodeURIComponent(codice) + '&biblioteca=' + encodeURIComponent(stato.scelta), {}, 12);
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
    dati.append('biblioteca', stato.scelta);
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
    if (!usa('Inventario')) { /* questa biblioteca non usa i numeri di inventario */ }
    else if (!campi.Inventario) avvisi.push('Nessun numero di inventario: il libro si salva lo stesso e lo completi dopo dal Mac.');
    else if (!/^\d+[A-Za-z]?-\d{4}( \/ \d+[A-Za-z]?-\d{4})*$/.test(campi.Inventario))
      avvisi.push(`Il numero «${esc(campi.Inventario)}» non ha la forma abituale «progressivo-anno» (per esempio 2038-2026).`);
    const usato = campi.Inventario && tuttiILibri().find(l => l !== (stato.coda.find(v => v.uuid === uuid) || {}).campi &&
      (l.Inventario || '').trim() === campi.Inventario);
    if (usato) errori.push(`L'inventario ${esc(campi.Inventario)} è già usato da «${esc(usato.Titolo)}».`);
    if (campi.ISBN) {
      for (const p of campi.ISBN.split('/')) { const v = Regole.isbnValido(p); if (v.errore) avvisi.push('ISBN: ' + esc(v.errore)); }
    }
    if (usa('Posizione') && !campi.Posizione) avvisi.push(nomeCampo('Posizione') === 'Posizione'
      ? 'Manca la posizione sullo scaffale.' : `Manca «${esc(nomeCampo('Posizione'))}».`);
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
        v.campi = Object.assign({}, v.campi, campi); delete v.motivo;   // i campi non nel modulo restano
      }
    } else {
      // «proposto»: il numero è quello suggerito dall'app, quindi il Mac può cambiarlo se nel frattempo è stato usato
      stato.coda.push({uuid: (crypto.randomUUID ? crypto.randomUUID() : String(Date.now()) + Math.random()), campi,
        biblioteca: stato.scelta,
        proposto: !!campi.Inventario && campi.Inventario === propostoCorrente, creato: new Date().toISOString()});
    }
    await salvaStato();
    const dettagli = [];
    if (usa('Inventario')) dettagli.push(`inv. <strong>${esc(campi.Inventario || 'da assegnare')}</strong>`);
    if (usa('Posizione')) dettagli.push(`${esc(nomeCampo('Posizione').toLowerCase())} ${esc(campi.Posizione || '—')}`);
    messaggio(`Salvato «${esc(campi.Titolo)}»${dettagli.length ? ', ' + dettagli.join(', ') : ''}. Verrà registrato nel ` +
      `catalogo${piuBiblioteche() ? ' «' + esc(nomeBiblioteca(stato.scelta)) + '»' : ''} alla prossima sincronizzazione con il Mac.`);
    svuota(campi);
    mostraStato(); disegnaLista(); disegnaCoda();
    if (uuid) vai('coda');
    sincronizza(true);
  });

  async function modifica(uuid) {
    const v = stato.coda.find(x => x.uuid === uuid);
    if (!v) return;
    if (v.biblioteca !== stato.scelta && nomeBiblioteca(v.biblioteca)) {
      await scegli(v.biblioteca);
      mostraStato(); disegnaBiblioteche(); disegnaLista(); riempiSuggerimenti();
    }
    svuota();
    for (const c of CAMPI()) if (scheda.elements[c]) scheda.elements[c].value = v.campi[c] || '';
    scheda.elements.uuid.value = uuid;
    if (scheda.elements.Inventario) delete scheda.elements.Inventario.dataset.proposto;   // in modifica conta il valore
    campiTipo();
    $('annulla-modifica').hidden = false;
    $('salva').textContent = 'Salva le modifiche';
    vai('nuovo');
  }
  $('annulla-modifica').addEventListener('click', () => { svuota(); vai('coda'); });

  // ---------------------------------------------------------------- da inviare
  function disegnaCoda() {
    const sposta = v => nomeBiblioteca(v.biblioteca) ? '' : `<div class="riga2">Sposta in
        <select data-sposta="${esc(v.uuid)}"><option value="">scegli…</option>${stato.biblioteche.map(b =>
          `<option value="${esc(b.id)}">${esc(b.nome)}</option>`).join('')}</select></div>`;
    $('coda').innerHTML = stato.coda.length ? stato.coda.map(v => `
      <li>
        <div class="riga1"><strong>${esc(v.campi.Titolo)}</strong>${piuBiblioteche() || !nomeBiblioteca(v.biblioteca)
          ? ` <span class="etichetta">${esc(nomeBiblioteca(v.biblioteca) || 'biblioteca tolta dal Mac')}</span>` : ''}</div>
        <div class="riga2">${esc(v.campi.Autore || '')}</div>${rigaPosizione(v.campi)}
        ${v.motivo ? `<div class="riga2 rosso">Il Mac non l'ha registrato: ${esc(v.motivo)}</div>` : ''}
        ${sposta(v)}
        <div class="azioni-voce">
          <button class="bottone" data-modifica="${esc(v.uuid)}">Modifica</button>
          <button class="bottone pericolo" data-elimina="${esc(v.uuid)}">Elimina</button>
        </div>
      </li>`).join('') : '<li class="vuoto">Niente da inviare.</li>';
    const recenti = stato.registrati.slice(0, 10);
    $('registrati').innerHTML = recenti.length ? '<h2>Registrati di recente</h2><ul class="lista">' + recenti.map(e => `
      <li><div class="riga1">${esc(e.titolo)}${piuBiblioteche() && nomeBiblioteca(e.biblioteca)
        ? ` <span class="etichetta">${esc(nomeBiblioteca(e.biblioteca))}</span>` : ''}</div>
      <div class="riga2">inv. <strong>${esc(e.inventario || 'da assegnare')}</strong>${e.inventario_richiesto && e.inventario_richiesto !== e.inventario
        ? ` <span class="rosso">(${e.inventario ? 'numero cambiato' : 'numero già usato'}: era ${esc(e.inventario_richiesto)})</span>` : ''} · ${esc(data(e.registrato_il))}</div></li>`).join('') + '</ul>' : '';
  }
  $('coda').addEventListener('change', async e => {
    const u = e.target.dataset.sposta;
    if (!u || !e.target.value) return;
    const v = stato.coda.find(x => x.uuid === u);
    if (!v) return;
    v.biblioteca = e.target.value; v.proposto = false; delete v.motivo;
    await salvaStato();
    disegnaCoda(); disegnaLista(); mostraStato();
    sincronizza(true);
  });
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
    for (const d of modulo()) {
      const c = d.c, lista = $(idLista(c));
      if (!lista) continue;
      const conta = new Map();
      for (const l of tuttiILibri()) if (l[c]) conta.set(l[c], (conta.get(l[c]) || 0) + 1);
      let valori = [...conta.entries()].sort((a, b) => b[1] - a[1]).map(x => x[0]);
      if (c === 'Posizione') valori.sort();
      lista.innerHTML = valori.map(v => `<option value="${esc(v)}">`).join('');
    }
  }

  $('sincronizza').addEventListener('click', () => sincronizza(false));

  // ---------------------------------------------------------------- avvio
  async function avvio() {
    if ('serviceWorker' in navigator) {
      try { await navigator.serviceWorker.register('/app/sw.js', {scope: '/app/'}); } catch (e) { /* senza https non c'è */ }
    }
    if (navigator.storage && navigator.storage.persist) { try { await navigator.storage.persist(); } catch (e) {} }
    stato.biblioteche = await leggi('biblioteche') || stato.biblioteche;
    const vecchia = await leggi('copia');                     // app della versione precedente: una biblioteca
    if (vecchia && !(await leggi('copia-1'))) await scrivi('copia-1', vecchia);
    for (const b of stato.biblioteche) stato.copie[b.id] = await leggi('copia-' + b.id) || null;
    stato.scelta = await leggi('scelta') || '1';
    if (!nomeBiblioteca(stato.scelta)) stato.scelta = stato.biblioteche[0].id;
    usaCopia();
    stato.coda = (await leggi('coda') || []).map(v => Object.assign({biblioteca: '1'}, v));
    stato.registrati = await leggi('registrati') || [];
    svuota();
    mostraStato(); disegnaBiblioteche(); disegnaLista(); disegnaCoda(); riempiSuggerimenti();
    sincronizza(true);
  }
  // quando l'app torna in primo piano prova a inviare quello che è in attesa
  document.addEventListener('visibilitychange', () => { if (!document.hidden) sincronizza(true); });
  avvio();
})();
