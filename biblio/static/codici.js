// Lettura del codice a barre (EAN-13 = ISBN) da foto o dalla fotocamera dal vivo.
// Usa il lettore del browser quando c'è (Chrome, Android), altrimenti ZXing (Safari, iPad, iPhone).
window.Codici = (function () {
  'use strict';
  let rilevatore = null;

  async function nativo() {
    if (rilevatore) return rilevatore;
    if (!('BarcodeDetector' in window)) return null;
    try {
      const formati = await BarcodeDetector.getSupportedFormats();
      if (!formati.includes('ean_13')) return null;
      rilevatore = new BarcodeDetector({formats: ['ean_13']});
      return rilevatore;
    } catch (e) { return null; }
  }

  // ZXing su una parte dell'immagine (sorgente: immagine, video o canvas), ingrandita di «scala»
  const HINTS = (() => {
    const h = new Map();
    h.set(ZXing.DecodeHintType.POSSIBLE_FORMATS, [ZXing.BarcodeFormat.EAN_13]);
    h.set(ZXing.DecodeHintType.TRY_HARDER, true);
    return h;
  })();
  const tela = document.createElement('canvas');
  function zxingSu(sorgente, W, H, riquadro, larghezza) {
    const [x, y, w, h] = riquadro.map((v, k) => v * (k % 2 ? H : W));
    const scala = larghezza / w;
    tela.width = Math.round(w * scala); tela.height = Math.round(h * scala);
    const g = tela.getContext('2d', {willReadFrequently: true});
    g.imageSmoothingQuality = 'high';
    g.drawImage(sorgente, x, y, w, h, 0, 0, tela.width, tela.height);
    try {
      const lum = new ZXing.HTMLCanvasElementLuminanceSource(tela);
      return new ZXing.MultiFormatReader().decode(new ZXing.BinaryBitmap(new ZXing.HybridBinarizer(lum)), HINTS).getText();
    } catch (e) { return null; }
  }
  // intera, poi il centro (dove di solito si inquadra il codice), poi le due metà
  const RIQUADRI = [[0, 0, 1, 1], [0.15, 0.3, 0.7, 0.4], [0.2, 0.2, 0.6, 0.6], [0, 0, 1, 0.6], [0, 0.4, 1, 0.6]];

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

  // foto del telefono (grande) → JPEG più leggero, per inviarla
  async function comeJpeg(file, lato) {
    const url = URL.createObjectURL(file);
    try {
      const img = await caricaImmagine(url);
      return await new Promise(ok => ridimensiona(img, lato || 1800).toBlob(ok, 'image/jpeg', 0.88));
    } finally { URL.revokeObjectURL(url); }
  }

  async function daImmagine(file) {
    const url = URL.createObjectURL(file);
    try {
      const r = await nativo();
      if (r) {
        try {
          const codici = await r.detect(await createImageBitmap(file));
          if (codici.length) return codici[0].rawValue;
        } catch (e) { /* si prova con ZXing */ }
      }
      const img = await caricaImmagine(url);
      const W = img.naturalWidth, H = img.naturalHeight;
      for (const larghezza of [1600, 1000, 2400]) {
        for (const r of RIQUADRI) {
          const ris = zxingSu(img, W, H, r, larghezza);
          if (ris) return ris;
        }
      }
      return null;
    } finally {
      URL.revokeObjectURL(url);
    }
  }

  // fotocamera dal vivo: serve un indirizzo sicuro (https, oppure il computer stesso)
  const cameraDisponibile = !!(window.isSecureContext && navigator.mediaDevices && navigator.mediaDevices.getUserMedia);
  let flusso = null, attivo = false;

  // si chiede l'immagine più definita possibile: a 640×480 (quella predefinita) il codice di un libro è troppo
  // piccolo per essere letto. Ogni fotogramma si prova con il lettore del browser (se c'è) e con ZXing.
  async function avviaCamera(video, trovato) {
    attivo = true;
    const r = await nativo();
    const richiesta = {facingMode: 'environment', width: {ideal: 1920}, height: {ideal: 1080}};
    try {
      flusso = await navigator.mediaDevices.getUserMedia({video: Object.assign({advanced: [{focusMode: 'continuous'}]}, richiesta)});
    } catch (e) {
      flusso = await navigator.mediaDevices.getUserMedia({video: richiesta});
    }
    if (!attivo) { fermaCamera(); return; }
    const traccia = flusso.getVideoTracks()[0];
    const impostazioni = traccia && traccia.getSettings ? traccia.getSettings() : {};
    // la fotocamera del computer (o quella frontale) si vede come in uno specchio, più naturale da usare
    video.classList.toggle('specchio', impostazioni.facingMode !== 'environment');
    video.srcObject = flusso;
    await video.play();
    let giro_n = 0;
    const giro = async () => {
      if (!attivo) return;
      const W = video.videoWidth, H = video.videoHeight;
      if (W && H) {
        let codice = null;
        if (r) {
          try { const c = await r.detect(video); if (c.length) codice = c[0].rawValue; } catch (e) { /* fotogramma non pronto */ }
        }
        if (!codice) {
          // a turno: l'immagine intera e il riquadro del mirino, ingrandito
          const riquadro = RIQUADRI[giro_n % 3];
          codice = zxingSu(video, W, H, riquadro, Math.min(1600, Math.max(1000, W * riquadro[2] * 2)));
        }
        giro_n++;
        if (codice && attivo) { fermaCamera(); trovato(codice); return; }
      }
      setTimeout(giro, 120);
    };
    giro();
  }

  function fermaCamera() {
    attivo = false;
    if (flusso) { flusso.getTracks().forEach(t => t.stop()); flusso = null; }
  }

  return {daImmagine, comeJpeg, avviaCamera, fermaCamera, cameraDisponibile};
})();
