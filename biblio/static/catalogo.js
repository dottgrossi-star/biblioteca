// Pagina Catalogo: ordinamento per colonne (anche più di una), filtri per colonna, colonne a scelta,
// come i filtri di Excel. Cambia solo la vista: il file del catalogo resta ordinato per autore e titolo.
(function () {
  const D = JSON.parse(document.getElementById('dati-catalogo').textContent);
  const COL = D.colonne;
  const INFO = Object.fromEntries((D.campi || []).map(d => [d.c, d]));
  const tipo = c => (INFO[c] || {}).tipo || 'testo';
  const PREDEFINITE = (D.predefinite || []).filter(c => COL.includes(c));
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
    return {i: r[0], v, t: piega(Object.values(v).join(' '))};
  });

  // stato della vista, ricordato tornando dalla scheda di un libro
  const chiave = 'vista-catalogo-' + D.biblioteca;
  let stato = {colonne: PREDEFINITE.slice(), ordine: [], filtri: {}, cerca: ''};
  try {
    const c = JSON.parse(localStorage.getItem(chiave + '-colonne'));
    if (Array.isArray(c) && c.every(x => COL.includes(x)) && c.length) stato.colonne = c;
    Object.assign(stato, JSON.parse(sessionStorage.getItem(chiave)) || {});
    stato.colonne = stato.colonne.filter(x => COL.includes(x));
  } catch (e) { /* vista predefinita */ }
  if (!stato.colonne.length) stato.colonne = PREDEFINITE.length ? PREDEFINITE.slice() : COL.slice(0, 6);
  const salva = () => {
    localStorage.setItem(chiave + '-colonne', JSON.stringify(stato.colonne));
    sessionStorage.setItem(chiave, JSON.stringify({ordine: stato.ordine, filtri: stato.filtri, cerca: stato.cerca}));
  };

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
  function intestazioni() {
    $('intestazioni').innerHTML = stato.colonne.map(c => {
      const k = stato.ordine.findIndex(o => o.c === c);
      let segno = '';
      if (k >= 0) segno = `<span class="freccia">${stato.ordine[k].giu ? '▼' : '▲'}${stato.ordine.length > 1 ? k + 1 : ''}</span>`;
      return `<th data-c="${esc(c)}" class="ordinabile${k >= 0 ? ' ordinata' : ''}" title="Ordina per ${esc(nome(c))}">${esc(nome(c))}${segno}</th>`;
    }).join('');
    $('filtri-colonne').innerHTML = stato.colonne.map(c => {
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
    visibili = libri.filter(l => parole.every(w => l.t.includes(w)) && filtri.every(([c, f]) => {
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
      return `<tr id="libro-${l.i}" data-i="${l.i}"${l.i === D.evidenzia ? ' class="evidenziato"' : ''}>${celle}</tr>`;
    }).join('');
    const n = visibili.length;
    $('conteggio').textContent = n === libri.length ? `${n} ${n === 1 ? 'libro' : 'libri'}`
      : `${n} ${n === 1 ? 'libro' : 'libri'} su ${libri.length}`;
    $('nessuno').hidden = n > 0;
    $('descrizione-ordine').textContent = descrizione();
    $('azzera').hidden = !stato.ordine.length && !filtri.length && !stato.cerca;
  }

  function descrizione() {
    const parti = [];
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
    const th = e.target.closest('th'); if (!th) return;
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
    stato.colonne = PREDEFINITE.slice(); menuColonne(); tutto();
  });
  $('azzera').addEventListener('click', () => {
    stato.ordine = []; stato.filtri = {}; stato.cerca = ''; $('cerca').value = ''; tutto();
  });
  $('corpo').addEventListener('click', e => {
    if (e.target.closest('a')) return;
    const r = e.target.closest('tr'); if (r) location.href = D.base_libro + r.dataset.i;
  });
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
