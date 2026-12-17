// Regole del catalogo per l'app di iPad e telefoni: le stesse di biblio/catalogo.py e
// biblio/ricerca_isbn.py, per lavorare anche quando il Mac non è raggiungibile.
(function (radice) {
  'use strict';

  const senzaAccenti = s => String(s || '').normalize('NFKD').replace(/[\u0300-\u036f]/g, '');
  const chiaveOrdinamento = s => senzaAccenti(s).toLowerCase().replace(/[^0-9a-z]+/g, ' ').trim();
  const titoloNormalizzato = t => senzaAccenti(t).toUpperCase().replace(/[^0-9A-Z]+/g, ' ').trim();
  const soloCifre = s => String(s || '').replace(/[^0-9Xx]/g, '').toUpperCase();

  function isbn13(s) {
    const c = soloCifre(s);
    if (c.length === 13 && /^\d+$/.test(c)) return c;
    if (c.length === 10) {
      const base = '978' + c.slice(0, 9);
      let somma = 0;
      for (let i = 0; i < 12; i++) somma += Number(base[i]) * (i % 2 ? 3 : 1);
      return base + ((10 - somma % 10) % 10);
    }
    return null;
  }

  // ISBN-13 valido (anche da ISBN-10 o EAN 978/979), oppure un messaggio d'errore
  function isbnValido(codice) {
    const c = soloCifre(codice);
    if (c.length === 10) {
      if (!/^\d{9}[\dX]$/.test(c)) return {errore: 'ISBN di 10 cifre non valido.'};
      let somma = 0;
      for (let i = 0; i < 10; i++) somma += (10 - i) * (c[i] === 'X' ? 10 : Number(c[i]));
      if (somma % 11) return {errore: "La cifra di controllo dell'ISBN non torna: ricontrolla il numero."};
      return {isbn: isbn13(c)};
    }
    if (c.length === 13 && /^\d+$/.test(c)) {
      if (!/^97[89]/.test(c)) return {errore: 'Questo codice a barre non è un ISBN (i libri cominciano con 978 o 979).'};
      let somma = 0;
      for (let i = 0; i < 12; i++) somma += Number(c[i]) * (i % 2 ? 3 : 1);
      if ((10 - somma % 10) % 10 !== Number(c[12])) return {errore: "La cifra di controllo dell'ISBN non torna: ricontrolla il numero."};
      return {isbn: c};
    }
    return {errore: 'Un ISBN ha 10 o 13 cifre.'};
  }

  const isbnDelLibro = l => new Set(String(l.ISBN || '').split(/[/;,]/).map(isbn13).filter(Boolean));

  function numeriInventario(inv) {
    const r = [], re = /(?:^|\/)\s*(\d+)[A-Za-z]?\s*-/g;
    let m;
    while ((m = re.exec(inv || ''))) r.push(Number(m[1]));
    return r;
  }

  function prossimoInventario(libri, anno) {
    let max = 0;
    for (const l of libri) for (const n of numeriInventario(l.Inventario)) if (n > max) max = n;
    return `${max + 1}-${anno || new Date().getFullYear()}`;
  }

  function possibiliDoppioni(libri, libro) {
    const isbn = isbnDelLibro(libro), tit = titoloNormalizzato(libro.Titolo), trovati = [];
    for (const l of libri) {
      if (l === libro) continue;
      if (isbn.size && [...isbnDelLibro(l)].some(i => isbn.has(i))) trovati.push({libro: l, motivo: 'stesso ISBN'});
      else if (tit && titoloNormalizzato(l.Titolo) === tit) trovati.push({libro: l, motivo: 'stesso titolo'});
    }
    return trovati;
  }

  // ---------------------------------------------------------------- stile del catalogo
  const PARTICELLE = new Set(['de', 'di', 'da', 'del', 'della', 'dei', 'van', 'von', 'der', 'le', 'la', 'du', 'des', 'lo']);

  function autoreCatalogo(nomi) {
    const ris = [];
    for (let nome of (nomi || []).slice(0, 3)) {
      nome = String(nome || '').trim();
      if (!nome) continue;
      let cognome, parole;
      if (nome.includes(',')) {
        const [a, b] = nome.split(/,(.*)/s);
        cognome = a.trim(); parole = b.trim().split(/\s+/);
      } else {
        parole = nome.split(/\s+/);
        if (parole.length === 1) { ris.push(parole[0]); continue; }
        let i = parole.length - 1;
        while (i > 1 && PARTICELLE.has(parole[i - 1].toLowerCase())) i--;
        cognome = parole.slice(i).join(' ');
        parole = parole.slice(0, i);
      }
      const iniziali = parole.join(' ').split(/[\s-]+/).filter(p => p && /\p{L}/u.test(p[0]))
        .map(p => p[0].toUpperCase() + '.').join(' ');
      cognome = cognome ? cognome[0].toUpperCase() + cognome.slice(1) : cognome;
      ris.push((cognome + ' ' + iniziali).trim());
    }
    let testo = ris.join(' ');
    if ((nomi || []).length > 3) testo += ' e altri';
    return testo || null;
  }

  function titoloCatalogo(titolo, sottotitolo) {
    if (!titolo) return null;
    let t = String(titolo).trim();
    if (!sottotitolo && t.includes(':')) { const i = t.indexOf(':'); sottotitolo = t.slice(i + 1).trim(); t = t.slice(0, i).trim(); }
    t = t.toUpperCase();
    if (sottotitolo) { const s = String(sottotitolo).trim(); t += ': ' + s[0].toUpperCase() + s.slice(1); }
    return t;
  }

  const PAROLE_EDITORE = /\b(editore|editori|edizioni|editrice|ed|casa|s\.?p\.?a|s\.?r\.?l|libri|publishing|publishers|press|verlag)\b/g;
  const nucleoEditore = s => chiaveOrdinamento(s).replace(PAROLE_EDITORE, ' ').replace(/\s+/g, ' ').trim();

  // «Cortina» e «Raffaello Cortina ed. Milano», «Bollati Boringhieri» e «Boringhieri Ed. Torino» sono lo stesso editore
  function stessoEditore(nucleo, ne, paroleCitta) {
    if (ne.startsWith(nucleo) || (ne.length >= 4 && nucleo.startsWith(ne))) return 2;
    if (nucleo.replace(/ /g, '').length < 4 || !ne) return 0;
    const parole = nucleo.split(' ').filter(p => p.length > 1), esistenti = ne.split(' ');
    return (ne.replace(/ /g, '').includes(nucleo.replace(/ /g, '')) || parole.every(p => esistenti.includes(p)) ||
      esistenti.every(p => parole.includes(p) || paroleCitta.includes(p))) ? 1 : 0;
  }

  function editoreCatalogo(editore, citta, esistenti) {
    if (!editore) return null;
    const nucleo = nucleoEditore(editore);
    if (nucleo) {
      const paroleCitta = chiaveOrdinamento(citta || '').split(' ').filter(Boolean);
      const conta = new Map();
      for (const e of esistenti || []) if (e) conta.set(e, (conta.get(e) || 0) + 1);
      const punti = e => [nucleoEditore(e).split(' ').some(p => paroleCitta.includes(p)) ? 1 : 0,
        stessoEditore(nucleo, nucleoEditore(e), paroleCitta), conta.get(e), -e.length];
      const meglio = (a, b) => { for (let i = 0; i < 4; i++) if (a[i] !== b[i]) return a[i] > b[i]; return false; };
      let migliore = null;
      for (const e of conta.keys()) {
        if (stessoEditore(nucleo, nucleoEditore(e), paroleCitta) && (!migliore || meglio(punti(e), punti(migliore)))) migliore = e;
      }
      if (migliore) return migliore;
    }
    const e = String(editore).trim().replace(/\s+(editore|edizioni|editrice)$/i, '');
    return citta ? `${e} ed. ${citta}` : e;
  }

  const anno = d => { const m = /\b(1[5-9]\d\d|20\d\d)\b/.exec(d || ''); return m ? m[1] : null; };
  const LINGUE = {it: 'Italiano', ita: 'Italiano', en: 'English', eng: 'English', fr: 'Français', fre: 'Français',
    fra: 'Français', es: 'Espanol', spa: 'Espanol', de: 'Deutsch', ger: 'Deutsch', deu: 'Deutsch'};

  function converti(d, isbn, editori) {
    const lingua = String(d.lingua || '').toLowerCase();
    const campi = {
      Autore: autoreCatalogo(d.autori || []),
      Titolo: titoloCatalogo(d.titolo, d.sottotitolo),
      Editore: editoreCatalogo(d.editore, d.citta, editori),
      ISBN: isbn,
      Data: d.anno,
      Npag: d.pagine ? String(d.pagine) : null,
      Lingua: LINGUE[lingua] || d.lingua || null,
    };
    for (const k of Object.keys(campi)) if (!campi[k]) delete campi[k];
    return campi;
  }

  // ricerca diretta in internet (quando il Mac non risponde)
  async function daGoogle(isbn, ottieni) {
    const j = await ottieni('https://www.googleapis.com/books/v1/volumes?q=isbn:' + isbn);
    if (!j.items || !j.items.length) return null;
    const v = j.items[0].volumeInfo || {};
    return {autori: v.authors || [], titolo: v.title, sottotitolo: v.subtitle, editore: v.publisher, citta: null,
      anno: anno(v.publishedDate), pagine: v.pageCount || null, lingua: v.language,
      copertina: (v.imageLinks || {}).thumbnail, fonte: 'Google Books'};
  }
  async function daOpenLibrary(isbn, ottieni) {
    const k = 'ISBN:' + isbn;
    const j = await ottieni('https://openlibrary.org/api/books?bibkeys=' + k + '&format=json&jscmd=data');
    const v = j[k];
    if (!v) return null;
    return {autori: (v.authors || []).map(a => a.name).filter(Boolean), titolo: v.title, sottotitolo: v.subtitle,
      editore: ((v.publishers || [])[0] || {}).name, citta: ((v.publish_places || [])[0] || {}).name,
      anno: anno(v.publish_date), pagine: v.number_of_pages, lingua: null,
      copertina: (v.cover || {}).medium, fonte: 'Open Library'};
  }

  async function cercaInInternet(codice, editori, ottieni) {
    const v = isbnValido(codice);
    if (v.errore) return {ok: false, errore: v.errore};
    const risultati = [];
    let errori = 0;
    for (const fonte of [daGoogle, daOpenLibrary]) {
      try { risultati.push(await fonte(v.isbn, ottieni)); } catch (e) { errori++; }
    }
    const finale = {}, fonti = [];
    for (const r of risultati) {
      if (!r) continue;
      fonti.push(r.fonte);
      for (const [k, val] of Object.entries(r)) if (k !== 'fonte' && val && !finale[k]) finale[k] = val;
    }
    if (!fonti.length) {
      return {ok: false, isbn: v.isbn, errore: errori === 2
        ? 'Né il Mac né internet sono raggiungibili: scrivi i dati a mano (l\'ISBN è già nel modulo).'
        : 'Nessuna fonte conosce questo ISBN: compila il modulo a mano.'};
    }
    return {ok: true, campi: converti(finale, v.isbn, editori), fonte: fonti.join(' + '), copertina: finale.copertina};
  }

  const Regole = {chiaveOrdinamento, titoloNormalizzato, isbn13, isbnValido, numeriInventario, prossimoInventario,
    possibiliDoppioni, autoreCatalogo, titoloCatalogo, editoreCatalogo, converti, cercaInInternet};
  if (typeof module !== 'undefined' && module.exports) module.exports = Regole;
  else radice.Regole = Regole;
})(this);
