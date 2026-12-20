// Pagina «Nuovo acquisto» del programma sul Mac: codice a barre, ISBN e foto del libro.
(function () {
  'use strict';
  const $ = id => document.getElementById(id);
  const esito = $('esito');
  const scheda = $('scheda');
  const NON_TOCCARE = ['Inventario', 'Posizione'];   // li decide chi inserisce

  function mostra(html, tipo) {
    esito.hidden = false;
    esito.className = 'esito ' + (tipo || '');
    esito.innerHTML = html;
  }
  const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));

  function compila(campi) {
    scheda.querySelectorAll('.compilato').forEach(el => el.classList.remove('compilato'));
    for (const [nome, valore] of Object.entries(campi || {})) {
      if (NON_TOCCARE.includes(nome) || !valore) continue;
      const el = scheda.elements[nome];
      if (!el) continue;
      el.value = valore;
      el.classList.add('compilato');
    }
    if (window.aggiornaCampiPerTipo) window.aggiornaCampiPerTipo();   // campi del libro o dell'articolo
  }

  function descriviDoppioni(d) {
    if (!d || !d.length) return '';
    return '<div class="avviso attenzione"><strong>Attenzione, forse è già in catalogo:</strong><ul>' +
      d.map(x => `<li>${esc(x.motivo)}: <a href="/libro/${x.indice}" target="_blank">«${esc(x.titolo)}»</a> – ` +
        `${esc(x.autore || '')}, ${esc(x.data || 's.d.')}, inv. ${esc(x.inventario)}, posizione ${esc(x.posizione)}</li>`).join('') +
      '</ul></div>';
  }

  function risultato(r) {
    if (!r.ok) {
      if (r.isbn) compila({ISBN: r.isbn});
      mostra(`<p>${esc(r.errore)}</p>` + descriviDoppioni(r.doppioni), 'errore');
      return;
    }
    compila(r.campi);
    const cop = r.copertina ? `<img class="copertina" src="${esc(r.copertina.replace('http:', 'https:'))}" alt="">` : '';
    mostra(`${cop}<p><strong>Dati trovati</strong> (fonte: ${esc(r.fonte)}). I campi compilati sono evidenziati: ` +
      `controllali, scegli la <strong>posizione</strong> e salva.</p>` + descriviDoppioni(r.doppioni), 'ok');
    const pos = scheda.elements['Posizione'];
    if (pos && !pos.value) pos.focus();
  }

  async function cercaIsbn(codice) {
    codice = (codice || '').trim();
    if (!codice) return;
    $('isbn').value = codice;
    mostra('<p>Cerco ' + esc(codice) + '…</p>');
    try {
      const r = await fetch('/api/isbn?isbn=' + encodeURIComponent(codice));
      risultato(await r.json());
    } catch (e) {
      mostra('<p>Il programma non risponde: è ancora aperto sul computer?</p>', 'errore');
    }
  }

  $('modulo-isbn').addEventListener('submit', e => { e.preventDefault(); cercaIsbn($('isbn').value); });

  $('foto-codice').addEventListener('change', async e => {
    const f = e.target.files[0]; e.target.value = '';
    if (!f) return;
    mostra('<p>Leggo il codice a barre nella foto…</p>');
    const codice = await Codici.daImmagine(f);
    if (codice) cercaIsbn(codice);
    else mostra('<p>Non trovo il codice a barre nella foto. Riprova da più vicino, con il codice dritto e ben illuminato, ' +
      'oppure scrivi le cifre sotto il codice.</p>', 'errore');
  });

  if (Codici.cameraDisponibile) $('avvia-camera').hidden = false;
  $('avvia-camera').addEventListener('click', async () => {
    $('camera').hidden = false;
    try {
      await Codici.avviaCamera($('video'), codice => { $('camera').hidden = true; cercaIsbn(codice); });
    } catch (e) {
      Codici.fermaCamera(); $('camera').hidden = true;
      mostra('<p>Non riesco ad accendere la fotocamera (permesso negato o fotocamera assente). ' +
        'Usa «Foto del codice a barre».</p>', 'errore');
    }
  });
  $('ferma-camera').addEventListener('click', () => { Codici.fermaCamera(); $('camera').hidden = true; });

  const fotoLibro = $('foto-libro');
  if (fotoLibro) fotoLibro.addEventListener('change', async e => {
    const files = Array.from(e.target.files).slice(0, 3); e.target.value = '';
    if (!files.length) return;
    mostra('<p>Leggo i dati dalle foto… (qualche secondo)</p>');
    const dati = new FormData();
    for (const f of files) dati.append('foto', await Codici.comeJpeg(f), 'foto.jpg');
    try {
      const r = await fetch('/api/foto', {method: 'POST', body: dati});
      risultato(await r.json());
    } catch (err) {
      mostra('<p>Il programma non risponde: è ancora aperto sul computer?</p>', 'errore');
    }
  });
})();
