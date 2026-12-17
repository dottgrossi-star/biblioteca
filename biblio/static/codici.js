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

  function lettoreZXing() {
    const hints = new Map();
    hints.set(ZXing.DecodeHintType.POSSIBLE_FORMATS, [ZXing.BarcodeFormat.EAN_13]);
    hints.set(ZXing.DecodeHintType.TRY_HARDER, true);
    return new ZXing.BrowserMultiFormatReader(hints);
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
      for (const lato of [1600, 1000, 2400]) {
        try {
          const ridotta = await caricaImmagine(ridimensiona(img, lato).toDataURL('image/jpeg', 0.92));
          const ris = await lettoreZXing().decodeFromImageElement(ridotta);
          if (ris) return ris.getText();
        } catch (e) { /* prova un'altra dimensione */ }
      }
      return null;
    } finally {
      URL.revokeObjectURL(url);
    }
  }

  // fotocamera dal vivo: serve un indirizzo sicuro (https, oppure il computer stesso)
  const cameraDisponibile = !!(window.isSecureContext && navigator.mediaDevices && navigator.mediaDevices.getUserMedia);
  let flusso = null, zx = null, attivo = false;

  async function avviaCamera(video, trovato) {
    attivo = true;
    const r = await nativo();
    if (r) {
      flusso = await navigator.mediaDevices.getUserMedia({video: {facingMode: 'environment'}});
      video.srcObject = flusso;
      await video.play();
      const giro = async () => {
        if (!attivo) return;
        try {
          const c = await r.detect(video);
          if (c.length) { fermaCamera(); trovato(c[0].rawValue); return; }
        } catch (e) { /* fotogramma non pronto */ }
        setTimeout(giro, 200);
      };
      giro();
    } else {
      zx = lettoreZXing();
      await zx.decodeFromConstraints({video: {facingMode: 'environment'}}, video, (ris) => {
        if (ris && attivo) { fermaCamera(); trovato(ris.getText()); }
      });
    }
  }

  function fermaCamera() {
    attivo = false;
    if (zx) { try { zx.reset(); } catch (e) {} zx = null; }
    if (flusso) { flusso.getTracks().forEach(t => t.stop()); flusso = null; }
  }

  return {daImmagine, comeJpeg, avviaCamera, fermaCamera, cameraDisponibile};
})();
