// Scheda di un libro o di un articolo: i campi che riguardano un solo tipo (data-per="libri" o "articoli")
// si mostrano secondo il «Tipo» scelto. I capitoli di libro li hanno tutti; un campo già compilato si vede sempre,
// e i campi nascosti restano nel modulo: nessun dato si perde.
window.campiPerTipo = function (modulo) {
  function genere(t) {
    t = (t || '').trim().toLowerCase();
    if (!t || t.startsWith('libr')) return 'libri';
    return t.includes('capitol') ? 'capitoli' : 'articoli';
  }
  function aggiorna() {
    const tipo = modulo.elements['Tipo'];
    if (!tipo || !tipo.tagName) return;
    const g = genere(tipo.value);
    modulo.querySelectorAll('[data-per]').forEach(el => {
      const campo = el.querySelector('input, select, textarea');
      // il numero di inventario proposto per un nuovo inserimento non conta come «già compilato»
      const proposto = campo && campo.dataset.proposto;
      const pieno = campo && campo.type !== 'file' && campo.value.trim() !== '' && campo.value !== proposto;
      el.hidden = !(g === 'capitoli' || el.dataset.per === g || pieno);
      if (proposto) {
        if (el.hidden && campo.value === proposto) campo.value = '';          // un articolo non prende il numero
        else if (!el.hidden && !campo.value) campo.value = proposto;
      }
    });
  }
  modulo.addEventListener('change', aggiorna);
  modulo.addEventListener('input', e => { if (e.target.name === 'Tipo') aggiorna(); });
  aggiorna();
  return aggiorna;
};
