// Pagina Catalogo: ordinamento per colonne (anche più di una), filtri per colonna, colonne a scelta,
// come i filtri di Excel. Cambia solo la vista: il file del catalogo resta ordinato per autore e titolo.
(function () {
  const D = JSON.parse(document.getElementById('dati-catalogo').textContent);
  const COL = D.colonne;
  const INFO = Object.fromEntries((D.campi || []).map(d => [d.c, d]));
  const tipo = c => (INFO[c] || {}).tipo || 'testo';
  // linguette «Tutti · Libri · Articoli» quando la biblioteca ha la colonna «Tipo»: ognuna con le sue colonne
  const GENERI = !!D.per_tipo && COL.includes('Tipo');
  const PRED = {tutti: D.predefinite, libri: D.predefinite_libri, articoli: D.predefinite_articoli};
  const predefinite = g => ((GENERI && PRED[g]) || D.predefinite || []).filter(c => COL.includes(c));
  const base = g => predefinite(g).join('|') + '#' + COL.join('|');
  const NOMI_GENERE = {tutti: 'Tutti', libri: 'Libri', articoli: 'Articoli e capitoli'};
  function genereDi(t) {                                     // come genere() in colonne.py; vuoto vale libro
    t = String(t || '').trim().toLowerCase();
    return !t || t.startsWith('libr') ? 'libri' : 'articoli';
  }
  // colonne con pochi valori diversi: filtro a tendina (valore esatto), le altre «contiene»
  const A_TENDINA = COL.filter(c => ['Posizione', 'Lingua', 'Dispnbl', 'Tipo relazione', 'Serie',
    'N. voci con stesso titolo'].includes(c) || ['si_no', 'valutazione', 'elenco'].includes(tipo(c)));
  const VUOTE = '\u0000vuote';
  const nome = c => (INFO[c] || {}).nome || c;
  const $ = id => document.getElementById(id);
  const esc = s => String(s).replace(/[&<>"]/g, ch => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[ch]));
  const piega = s => String(s ?? '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
  const confronta = new Intl.Collator('it', {numeric: true, sensitivity: 'base'}).compare;

  // libri: {i: indice nel file, v: {colonna: valore}, t: testo per la ricerca}
  const libri = D.righe.map(r => {
    const v = {};
    COL.forEach((c, k) => { v[c] = r[k + 1] === null || r[k + 1] === undefined ? '' : String(r[k + 1]); });
    return {i: r[0], v, t: piega(Object.values(v).join(' ')), g: genereDi(v.Tipo)};
  });

  // stato della vista, ricordato tornando dalla scheda di un libro
  const chiave = 'vista-catalogo-' + D.biblioteca;
  const chiaveColonne = g => chiave + '-colonne' + (g === 'tutti' ? '' : '-' + g);
  // la scelta delle colonne fatta qui vale finché le colonne del catalogo non cambiano nelle Impostazioni
  function colonneDi(g) {
    try {
      const c = JSON.parse(localStorage.getItem(chiaveColonne(g)));
      if (c && c.base === base(g) && Array.isArray(c.colonne) && c.colonne.length && c.colonne.every(x => COL.includes(x))) return c.colonne;
    } catch (e) { /* vista predefinita */ }
    const p = predefinite(g);
    return p.length ? p.slice() : COL.slice(0, 6);
  }
  let stato = {linguetta: 'tutti', ordine: [], filtri: {}, cerca: ''};
  try { Object.assign(stato, JSON.parse(sessionStorage.getItem(chiave)) || {}); } catch (e) { /* da capo */ }
  if (['tutti', 'libri', 'articoli'].includes(D.genere)) stato.linguetta = D.genere;
  if (!GENERI || !NOMI_GENERE[stato.linguetta]) stato.linguetta = 'tutti';
  if (GENERI && D.evidenzia !== null && stato.linguetta !== 'tutti') {   // tornando dalla scheda, la sua linguetta
    const l = libri.find(x => x.i === D.evidenzia);
    if (l) stato.linguetta = l.g;
  }
  stato.colonne = colonneDi(stato.linguetta);
  const salva = () => {
    localStorage.setItem(chiaveColonne(stato.linguetta), JSON.stringify({colonne: stato.colonne, base: base(stato.linguetta)}));
    sessionStorage.setItem(chiave, JSON.stringify({linguetta: stato.linguetta, ordine: stato.ordine, filtri: stato.filtri, cerca: stato.cerca}));
  };
  const parola = (n, g) => g === 'articoli' ? (n === 1 ? 'articolo' : 'articoli') : (n === 1 ? 'libro' : 'libri');

  // valori per le tendine
  const valori = {};
  for (const c of A_TENDINA) {
    const insieme = new Set(libri.map(l => l.v[c]).filter(Boolean));
    valori[c] = [...insieme].sort(confronta);
  }

  // collegamenti: indirizzi internet, DOI e file salvati nella cartella della biblioteca
  function collegamento(v) {
    v = v.trim();
    if (/^(https?|kindle|ibooks|zotero):\/\//i.test(v)) return v;
    if (/^www\./i.test(v)) return 'https://' + v;
    if (/^10\.\d{4,}\/\S+$/.test(v)) return 'https://doi.org/' + v;
    if (v.startsWith('documenti/')) return D.base_documenti + v.slice(10).split('/').map(encodeURIComponent).join('/');
    return null;
  }

  // il numero di inventario si ordina per progressivo («992-2012» prima di «1756-2018»)
  const progressivo = s => { const m = /(?:^|\/)\s*(\d+)/.exec(s); return m ? parseInt(m[1], 10) : null; };
  function paragona(a, b, c) {
    const x = a.v[c], y = b.v[c];
    if (!x || !y) return x ? -1 : (y ? 1 : 0);                // i vuoti sempre in fondo
    if (c === 'Inventario') {
      const px = progressivo(x), py = progressivo(y);
      if (px !== null && py !== null && px !== py) return px - py;
    }
    return confronta(x, y);
  }

  // ------------------------------------------------------------ disegno
  // libri scelti con le caselle (indici nel file)
  const scelti = new Set();
  let ultimoScelto = null;

  function intestazioni() {
    $('intestazioni').innerHTML = '<th class="casella"><input type="checkbox" id="scegli-tutti" title="Scegli tutti i libri mostrati"></th>' + stato.colonne.map(c => {
      const k = stato.ordine.findIndex(o => o.c === c);
      let segno = '';
      if (k >= 0) segno = `<span class="freccia">${stato.ordine[k].giu ? '▼' : '▲'}${stato.ordine.length > 1 ? k + 1 : ''}</span>`;
      return `<th data-c="${esc(c)}" class="ordinabile${k >= 0 ? ' ordinata' : ''}" title="Ordina per ${esc(nome(c))}">${esc(nome(c))}${segno}</th>`;
    }).join('');
    $('filtri-colonne').innerHTML = '<th class="casella"></th>' + stato.colonne.map(c => {
      const f = stato.filtri[c] || '';
      if (A_TENDINA.includes(c)) {
        return `<th><select data-c="${esc(c)}" class="${f ? 'attivo' : ''}"><option value="">tutte</option>` +
          `<option value="${VUOTE}"${f === VUOTE ? ' selected' : ''}>(vuote)</option>` +
          valori[c].map(v => `<option${v === f ? ' selected' : ''}>${esc(v)}</option>`).join('') + '</select></th>';
      }
      return `<th><input data-c="${esc(c)}" value="${esc(f)}" placeholder="contiene…" class="${f ? 'attivo' : ''}"></th>`;
    }).join('');
  }

  let visibili = [];
  function corpo() {
    const parole = piega(stato.cerca).split(/\s+/).filter(Boolean);
    const filtri = Object.entries(stato.filtri).filter(([c, f]) => f && COL.includes(c));
    const g = stato.linguetta;
    const delGenere = g === 'tutti' ? libri : libri.filter(l => l.g === g);
    visibili = delGenere.filter(l => parole.every(w => l.t.includes(w)) && filtri.every(([c, f]) => {
      if (f === VUOTE) return !l.v[c];
      if (A_TENDINA.includes(c)) return l.v[c] === f;
      return piega(l.v[c]).includes(piega(f));
    }));
    if (stato.ordine.length) {
      visibili.sort((a, b) => {
        for (const o of stato.ordine) {
          const r = paragona(a, b, o.c);
          if (r) return o.giu && a.v[o.c] && b.v[o.c] ? -r : r;
        }
        return a.i - b.i;                                     // a parità, l'ordine del file
      });
    }
    $('corpo').innerHTML = visibili.map(l => {
      const celle = stato.colonne.map(c => {
        let v = esc(l.v[c]);
        const t = tipo(c);
        if (t === 'valutazione' && /^[1-5]$/.test(l.v[c])) {
          v = `<span class="stelle" title="${v} su 5">${'★'.repeat(+l.v[c])}${'☆'.repeat(5 - l.v[c])}</span>`;
        } else if (t === 'collegamento' && l.v[c]) {
          const link = collegamento(l.v[c]);
          if (link) v = `<a href="${esc(link)}" target="_blank" rel="noopener" title="${v}">${link.startsWith(D.base_documenti) ? 'apri il file' : 'apri'}</a>`;
        } else if (t === 'testo_lungo' && l.v[c].length > 140) {
          v = `<span title="${v}">${esc(l.v[c].slice(0, 130))}…</span>`;
        }
        if (c === 'Titolo') {
          v = `<a href="${D.base_libro}${l.i}">${v}</a>`;
          const n = parseInt(l.v['N. voci con stesso titolo'], 10);
          if (n > 1) v += ` <span class="etichetta" title="${esc(l.v['Tipo relazione'] + ': ' + l.v['Altre voci collegate'])}">${n} voci</span>`;
        }
        return `<td${c === 'Inventario' ? ' class="nowrap"' : ''}>${v}</td>`;
      }).join('');
      const classi = [l.i === D.evidenzia ? 'evidenziato' : '', scelti.has(l.i) ? 'scelto' : ''].filter(Boolean).join(' ');
      return `<tr id="libro-${l.i}" data-i="${l.i}"${classi ? ` class="${classi}"` : ''}><td class="casella">` +
        `<input type="checkbox" data-scegli="${l.i}"${scelti.has(l.i) ? ' checked' : ''} aria-label="Scegli"></td>${celle}</tr>`;
    }).join('');
    const n = visibili.length;
    const tot = delGenere.length;
    $('conteggio').textContent = g === 'tutti' && GENERI
      ? (n === tot ? `${n} ${n === 1 ? 'voce' : 'voci'}` : `${n} ${n === 1 ? 'voce' : 'voci'} su ${tot}`)
      : (n === tot ? `${n} ${parola(n, g)}` : `${n} ${parola(n, g)} su ${tot}`);
    $('testo-nessuno').textContent = tot ? 'Nessuna voce corrisponde alla ricerca.'
      : (g === 'articoli' ? 'Nessun articolo in questa biblioteca.' : 'Nessun libro in questa biblioteca.');
    linguette();
    $('nessuno').hidden = n > 0;
    $('descrizione-ordine').textContent = descrizione();
    $('azzera').hidden = !stato.ordine.length && !filtri.length && !stato.cerca;
    mostraScelti();
  }

  function mostraScelti() {
    const n = scelti.size;
    $('barra-scelti').hidden = !n;
    const sceltaTipo = document.querySelector('#modulo-tipo select');
    if (sceltaTipo && !n) {                     // proposta utile: dai libri agli articoli e viceversa
      const opz = [...sceltaTipo.options].map(o => o.value);
      const verso = stato.linguetta === 'articoli' ? opz.find(t => genereDi(t) === 'libri')
        : stato.linguetta === 'libri' ? opz.find(t => genereDi(t) === 'articoli') : null;
      if (verso) sceltaTipo.value = verso;
    }
    const mostrati = visibili.filter(l => scelti.has(l.i)).length;
    $('n-scelti').textContent = `${n} ${n === 1 ? 'libro scelto' : 'libri scelti'}` +
      (mostrati < n ? ` (${n - mostrati} non mostrati dai filtri)` : '');
    const tutti = $('scegli-tutti');
    if (tutti) {
      tutti.checked = visibili.length > 0 && mostrati === visibili.length;
      tutti.indeterminate = mostrati > 0 && mostrati < visibili.length;
    }
  }

  function voci() { return JSON.stringify([...scelti].sort((a, b) => a - b).map(i => [i, D.firme[i]])); }
  const titolo = i => (libri.find(l => l.i === i) || {v: {}}).v.Titolo || '';
  function elencoScelti() {
    const t = [...scelti].slice(0, 5).map(i => '«' + titolo(i) + '»');
    return t.join('\n') + (scelti.size > 5 ? `\n… e altri ${scelti.size - 5}` : '');
  }

  function linguette() {
    const nav = $('linguette');
    nav.hidden = !GENERI;
    if (!GENERI) return;
    const conta = {tutti: libri.length, libri: 0, articoli: 0};
    for (const l of libri) conta[l.g]++;
    nav.innerHTML = ['tutti', 'libri', 'articoli'].map(g =>
      `<button type="button" data-g="${g}" class="${g === stato.linguetta ? 'attiva' : ''}" aria-pressed="${g === stato.linguetta}">` +
      `${NOMI_GENERE[g]} <span class="conteggio">${conta[g]}</span></button>`).join('');
  }

  function descrizione() {
    const parti = [];
    if (GENERI && stato.linguetta !== 'tutti') parti.push(stato.linguetta === 'libri' ? 'Solo libri' : 'Solo articoli e capitoli');
    parti.push(stato.ordine.length
      ? 'Ordinato per ' + stato.ordine.map(o => nome(o.c) + (o.giu ? ' (decrescente)' : '')).join(', poi ')
      : 'Ordine del catalogo (autore e titolo)');
    const f = Object.entries(stato.filtri).filter(([c, v]) => v && stato.colonne.includes(c));
    if (f.length) parti.push('filtri: ' + f.map(([c, v]) => `${nome(c)} ${A_TENDINA.includes(c) ? '=' : 'contiene'} ${v === VUOTE ? '(vuote)' : '«' + v + '»'}`).join('; '));
    if (stato.cerca) parti.push(`ricerca: «${stato.cerca}»`);
    return parti.join(' · ');
  }

  function menuColonne() {
    $('menu-colonne').innerHTML = COL.map(c =>
      `<label><input type="checkbox" value="${esc(c)}"${stato.colonne.includes(c) ? ' checked' : ''}> ${esc(nome(c))}</label>`
    ).join('') + '<button type="button" class="bottone piccolo" id="predefinite">Colonne di base</button>' +
      `<p class="menu-nota"><a href="${esc(D.url_colonne)}">Rinomina, nascondi o aggiungi colonne…</a></p>`;
  }

  function tutto() { intestazioni(); corpo(); salva(); }

  // ------------------------------------------------------------ eventi
  $('intestazioni').addEventListener('click', e => {
    const th = e.target.closest('th'); if (!th || !th.dataset.c) return;     // la casella «tutti» non ordina
    const c = th.dataset.c, k = stato.ordine.findIndex(o => o.c === c);
    if (e.shiftKey) {                                         // aggiunge (o cambia) una colonna di ordinamento
      if (k < 0) stato.ordine.push({c, giu: false});
      else if (!stato.ordine[k].giu) stato.ordine[k].giu = true;
      else stato.ordine.splice(k, 1);
    } else if (k < 0 || stato.ordine.length > 1) {
      stato.ordine = [{c, giu: k >= 0 ? !stato.ordine[k].giu : false}];
    } else if (!stato.ordine[0].giu) {
      stato.ordine[0].giu = true;
    } else {
      stato.ordine = [];
    }
    tutto();
  });
  $('filtri-colonne').addEventListener('input', e => {
    const c = e.target.dataset.c; if (!c) return;
    stato.filtri[c] = e.target.value;
    e.target.classList.toggle('attivo', !!e.target.value);
    corpo(); salva();
  });
  $('cerca').value = stato.cerca;
  $('cerca').addEventListener('input', e => { stato.cerca = e.target.value; corpo(); salva(); });
  $('menu-colonne').addEventListener('change', e => {
    const c = e.target.value;
    if (e.target.checked) stato.colonne = COL.filter(x => x === c || stato.colonne.includes(x));
    else if (stato.colonne.length > 1) { stato.colonne = stato.colonne.filter(x => x !== c); delete stato.filtri[c]; }
    else e.target.checked = true;
    tutto();
  });
  $('menu-colonne').addEventListener('click', e => {
    if (e.target.id !== 'predefinite') return;
    stato.colonne = predefinite(stato.linguetta).length ? predefinite(stato.linguetta) : COL.slice(0, 6);
    menuColonne(); tutto();
  });
  $('linguette').addEventListener('click', e => {
    const b = e.target.closest('button[data-g]'); if (!b || b.dataset.g === stato.linguetta) return;
    stato.linguetta = b.dataset.g;
    stato.colonne = colonneDi(stato.linguetta);
    // filtri e ordinamenti su colonne che qui non si vedono non devono restare nascosti
    for (const c of Object.keys(stato.filtri)) if (!stato.colonne.includes(c)) delete stato.filtri[c];
    stato.ordine = stato.ordine.filter(o => stato.colonne.includes(o.c));
    menuColonne(); tutto();
  });
  $('azzera').addEventListener('click', () => {
    stato.ordine = []; stato.filtri = {}; stato.cerca = ''; $('cerca').value = ''; tutto();
  });
  $('corpo').addEventListener('click', e => {
    if (e.target.closest('a')) return;
    const casella = e.target.closest('td.casella');
    if (casella) {
      const box = casella.querySelector('input');
      if (e.target !== box) box.checked = !box.checked;
      const i = Number(box.dataset.scegli);
      // con Maiuscole: tutto l'intervallo dall'ultimo scelto, nell'ordine mostrato
      let gruppo = [i];
      if (e.shiftKey && ultimoScelto !== null) {
        const a = visibili.findIndex(l => l.i === ultimoScelto), b = visibili.findIndex(l => l.i === i);
        if (a >= 0 && b >= 0) gruppo = visibili.slice(Math.min(a, b), Math.max(a, b) + 1).map(l => l.i);
      }
      for (const k of gruppo) {
        if (box.checked) scelti.add(k); else scelti.delete(k);
        const riga = document.getElementById('libro-' + k);
        if (riga) { riga.classList.toggle('scelto', box.checked); riga.querySelector('td.casella input').checked = box.checked; }
      }
      ultimoScelto = i;
      mostraScelti();
      return;
    }
    const r = e.target.closest('tr'); if (r) location.href = D.base_libro + r.dataset.i;
  });
  $('intestazioni').addEventListener('change', e => {
    if (e.target.id !== 'scegli-tutti') return;
    for (const l of visibili) { if (e.target.checked) scelti.add(l.i); else scelti.delete(l.i); }
    corpo();
  });
  $('deseleziona').addEventListener('click', () => { scelti.clear(); corpo(); });
  $('modulo-elimina').addEventListener('submit', e => {
    const n = scelti.size;
    if (!confirm(`Eliminare ${n === 1 ? 'questo libro' : 'questi ' + n + ' libri'} dal catalogo?\n\n${elencoScelti()}\n\n` +
      'Il catalogo di prima resta tra le copie di sicurezza.')) { e.preventDefault(); return; }
    e.target.elements.scelti.value = voci();
  });
  const cambiaTipo = $('modulo-tipo');
  if (cambiaTipo) {
    cambiaTipo.addEventListener('submit', e => {
      const n = scelti.size, tipo = cambiaTipo.elements.tipo.value;
      if (!confirm(`Segnare ${n === 1 ? 'questa voce' : 'queste ' + n + ' voci'} come «${tipo}»?\n\n${elencoScelti()}\n\n` +
        'Gli altri dati restano come sono.')) { e.preventDefault(); return; }
      cambiaTipo.elements.scelti.value = voci();
    });
  }
  const sposta = $('modulo-sposta');
  if (sposta) {
    const aggiornaInventario = () => {
      const opz = sposta.elements.destinazione.selectedOptions[0];
      sposta.querySelector('.scelta-inventario').hidden = !(opz && opz.dataset.inventario);
    };
    sposta.elements.destinazione.addEventListener('change', aggiornaInventario);
    aggiornaInventario();
    sposta.addEventListener('submit', e => {
      const n = scelti.size, dove = sposta.elements.destinazione.selectedOptions[0].textContent;
      if (!confirm(`Spostare ${n === 1 ? 'questo libro' : 'questi ' + n + ' libri'} in «${dove}»?\n\n${elencoScelti()}`)) {
        e.preventDefault(); return;
      }
      sposta.elements.scelti.value = voci();
    });
  }
  $('scarica-vista').addEventListener('click', () => {
    const m = $('modulo-vista');
    m.elements.colonne.value = JSON.stringify(stato.colonne);
    m.elements.righe.value = JSON.stringify(visibili.map(l => l.i));
    m.elements.descrizione.value = descrizione();
    m.submit();
  });

  menuColonne();
  tutto();
  const ev = document.querySelector('.evidenziato');
  if (ev) ev.scrollIntoView({block: 'center'});
})();
