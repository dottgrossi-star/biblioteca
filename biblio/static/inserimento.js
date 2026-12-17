// Inserimento automatico: codice a barre (lettore USB/Bluetooth, fotocamera, foto) e foto del libro.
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

  // ---------------------------------------------------------------- lettura del codice a barre
  const nativo = 'BarcodeDetector' in window;
  let rilevatore = null;
  async function preparaNativo() {
    if (!nativo) return null;
    try {
      const formati = await BarcodeDetector.getSupportedFormats();
      if (!formati.includes('ean_13')) return null;
      return new BarcodeDetector({formats: ['ean_13']});
    } catch (e) { return null; }
  }

  function lettoreZXing() {
    const hints = new Map();
    hints.set(ZXing.DecodeHintType.POSSIBLE_FORMATS, [ZXing.BarcodeFormat.EAN_13]);
    hints.set(ZXing.DecodeHintType.TRY_HARDER, true);
    return new ZXing.BrowserMultiFormatReader(hints);
  }

  async function leggiDaImmagine(file) {
    const url = URL.createObjectURL(file);
    try {
      rilevatore = rilevatore || await preparaNativo();
      if (rilevatore) {
        const img = await createImageBitmap(file);
        const codici = await rilevatore.detect(img);
        if (codici.length) return codici[0].rawValue;
      }
      // ZXing lavora meglio su immagini non enormi
      const img = await caricaImmagine(url);
      for (const lato of [1600, 1000, 2400]) {
        try {
          const ridotta = await caricaImmagine(ridimensiona(img, lato).toDataURL('image/jpeg', 0.92));
          const r = await lettoreZXing().decodeFromImageElement(ridotta);
          if (r) return r.getText();
        } catch (e) { /* prova un'altra dimensione */ }
      }
      return null;
    } finally {
      URL.revokeObjectURL(url);
    }
  }

  function caricaImmagine(src) {
    return new Promise((ok, ko) => { const i = new Image(); i.onload = () => ok(i); i.onerror = ko; i.src = src; });
  }
  function ridimensiona(img, lato) {
    const k = Math.min(1, lato / Math.max(img.naturalWidth, img.naturalHeight));
    const c = document.createElement('canvas');
    c.width = Math.round(img.naturalWidth * k); c.height = Math.round(img.naturalHeight * k);
    c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
    return c;
  }

  $('foto-codice').addEventListener('change', async e => {
    const f = e.target.files[0]; e.target.value = '';
    if (!f) return;
    mostra('<p>Leggo il codice a barre nella foto…</p>');
    const codice = await leggiDaImmagine(f);
    if (codice) cercaIsbn(codice);
    else mostra('<p>Non trovo il codice a barre nella foto. Riprova da più vicino, con il codice dritto e ben illuminato, ' +
      'oppure scrivi le cifre sotto il codice.</p>', 'errore');
  });

  // fotocamera dal vivo: serve un indirizzo sicuro (questo computer, oppure https)
  let flusso = null, zx = null, attivo = false;
  if (window.isSecureContext && navigator.mediaDevices && navigator.mediaDevices.getUserMedia) {
    $('avvia-camera').hidden = false;
  }
  async function avviaCamera() {
    $('camera').hidden = false;
    const video = $('video');
    attivo = true;
    rilevatore = rilevatore || await preparaNativo();
    try {
      if (rilevatore) {
        flusso = await navigator.mediaDevices.getUserMedia({video: {facingMode: 'environment'}});
        video.srcObject = flusso;
        await video.play();
        const giro = async () => {
          if (!attivo) return;
          try {
            const c = await rilevatore.detect(video);
            if (c.length) { fermaCamera(); cercaIsbn(c[0].rawValue); return; }
          } catch (e) { /* fotogramma non pronto */ }
          setTimeout(giro, 200);
        };
        giro();
      } else {
        zx = lettoreZXing();
        zx.decodeFromVideoDevice(undefined, video, (r) => {
          if (r && attivo) { fermaCamera(); cercaIsbn(r.getText()); }
        });
      }
    } catch (e) {
      fermaCamera();
      mostra('<p>Non riesco ad accendere la fotocamera (permesso negato o fotocamera assente). ' +
        'Usa «Foto del codice a barre».</p>', 'errore');
    }
  }
  function fermaCamera() {
    attivo = false;
    if (zx) { try { zx.reset(); } catch (e) {} zx = null; }
    if (flusso) { flusso.getTracks().forEach(t => t.stop()); flusso = null; }
    $('camera').hidden = true;
  }
  $('avvia-camera').addEventListener('click', avviaCamera);
  $('ferma-camera').addEventListener('click', fermaCamera);

  // ---------------------------------------------------------------- foto del libro (lettura con Claude)
  const fotoLibro = $('foto-libro');
  if (fotoLibro) fotoLibro.addEventListener('change', async e => {
    const files = Array.from(e.target.files).slice(0, 3); e.target.value = '';
    if (!files.length) return;
    mostra('<p>Leggo i dati dalle foto… (qualche secondo)</p>');
    const dati = new FormData();
    for (const f of files) {
      // le foto del telefono sono grandi: si riducono prima di inviarle
      const url = URL.createObjectURL(f);
      try {
        const img = await caricaImmagine(url);
        const blob = await new Promise(ok => ridimensiona(img, 1800).toBlob(ok, 'image/jpeg', 0.88));
        dati.append('foto', blob, f.name.replace(/\.\w+$/, '') + '.jpg');
      } finally { URL.revokeObjectURL(url); }
    }
    try {
      const r = await fetch('/api/foto', {method: 'POST', body: dati});
      risultato(await r.json());
    } catch (err) {
      mostra('<p>Il programma non risponde: è ancora aperto sul computer?</p>', 'errore');
    }
  });
})();
