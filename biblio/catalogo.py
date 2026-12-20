"""Il catalogo è il file Excel: questo modulo lo legge e lo riscrive mantenendo la stessa struttura.

Fogli gestiti:
- «Catalogo completo»: una riga per volume, tabella CatalogoLibri (A:P) + colonna Q di appoggio
  per la ricerca;
- «RICERCA LIBRI»: le formule di ricerca, allungate quando il catalogo cresce;
- «Titoli con più voci»: ricostruito a ogni salvataggio;
- «Legenda»: aggiornati i tre conteggi;
- «VERIFICA»: lasciato com'è (documenta un controllo fatto una volta).

Prima di ogni salvataggio viene fatta una copia del file in dati/copie.
"""
import bisect
import copy
import datetime as dt
import os
import re
import shutil
import tempfile
import threading
import unicodedata
from collections import Counter, defaultdict

import openpyxl
from openpyxl.utils import get_column_letter
from openpyxl.workbook.properties import CalcProperties

COLONNE = [
    "Autore", "Titolo", "N. voci con stesso titolo", "Editore", "ISBN", "Data", "Posizione",
    "Lingua", "Serie", "Inventario", "Npag", "Note 1", "Note 2", "Dispnbl", "Tipo relazione",
    "Altre voci collegate",
]
# campi che il programma calcola da solo
CALCOLATI = {"N. voci con stesso titolo", "Altre voci collegate"}

FOGLIO = "Catalogo completo"
FOGLIO_RICERCA = "RICERCA LIBRI"
FOGLIO_MULTI = "Titoli con più voci"
FOGLIO_LEGENDA = "Legenda"

TIPO_STESSA = "Probabile altra edizione/variante della stessa opera"
TIPO_OMONIMO = "Titolo omonimo: opere/autori diversi"
TIPI_RELAZIONE = [
    TIPO_STESSA, "Altra edizione/variante della stessa opera", TIPO_OMONIMO,
]

COLONNE_MULTI = ["Titolo", "Autore", "Editore", "Data", "ISBN", "Npag", "Inventario", "Posizione",
                 "N. voci con stesso titolo", "Tipo relazione", "Altre voci collegate"]

MAX_COPIE = 60


class CatalogoNonValido(Exception):
    pass


class CatalogoCambiato(Exception):
    """Il libro da modificare non è più dove ci si aspettava (il file è stato cambiato nel frattempo)."""


# ---------------------------------------------------------------- confronti di testo

def senza_accenti(s):
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in s if not unicodedata.combining(c))


def chiave_ordinamento(s):
    """Come ordina il foglio: maiuscole/minuscole, accenti e punteggiatura non contano."""
    return re.sub(r"[^0-9a-z]+", " ", senza_accenti(s).casefold()).strip()


def titolo_normalizzato(t):
    """Due titoli sono «lo stesso titolo» se coincidono a meno di punteggiatura e accenti."""
    return re.sub(r"[^0-9A-Z]+", " ", senza_accenti(t).upper()).strip()


def primo_cognome(autore):
    parole = chiave_ordinamento(autore).split()
    return parole[0] if parole else ""


def solo_cifre_isbn(s):
    return re.sub(r"[^0-9Xx]", "", s or "").upper()


def isbn13(s):
    """ISBN-13 senza trattini (anche da un ISBN-10), oppure None."""
    c = solo_cifre_isbn(s)
    if len(c) == 13 and c.isdigit():
        return c
    if len(c) == 10:
        base = "978" + c[:9]
        somma = sum(int(x) * (1 if i % 2 == 0 else 3) for i, x in enumerate(base))
        return base + str((10 - somma % 10) % 10)
    return None


def isbn_del_libro(libro):
    """Tutti gli ISBN-13 scritti nel campo ISBN (a volte ce ne sono due separati da «/»)."""
    return {i for i in (isbn13(p) for p in re.split(r"[/;,]", libro.get("ISBN") or "")) if i}


def _testo(v):
    if v is None:
        return None
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str(v).strip()
    return s or None


# ---------------------------------------------------------------- regole del catalogo

def numero_inventario(inv):
    """Numeri progressivi presenti in un campo Inventario («1997-2022 / 996-2012» → [1997, 996])."""
    return [int(m.group(1)) for m in re.finditer(r"(?:^|/)\s*(\d+)[A-Za-z]?\s*-", inv or "")]


def prossimo_inventario(libri, anno=None):
    anno = anno or dt.date.today().year
    numeri = [n for l in libri for n in numero_inventario(l.get("Inventario"))]
    return f"{(max(numeri) if numeri else 0) + 1}-{anno}"


def descrizione_breve(l):
    parti = [x for x in (l.get("Autore"), l.get("Data"), l.get("Editore")) if x]
    if l.get("ISBN"):
        parti.append("ISBN " + l["ISBN"])
    if l.get("Npag"):
        parti.append(l["Npag"] + " pp.")
    parti.append("inv. " + (l.get("Inventario") or ""))
    return " | ".join(parti)


def ricalcola(libri):
    """Aggiorna «N. voci con stesso titolo», «Tipo relazione» e «Altre voci collegate».

    Il tipo di relazione già scritto si conserva (può essere stato verificato a mano); per le
    voci nuove si propone «stessa opera» se l'autore coincide con un'altra voce, altrimenti
    «titolo omonimo», con la stessa prudenza della Legenda.
    """
    gruppi = defaultdict(list)
    for l in libri:
        gruppi[titolo_normalizzato(l.get("Titolo"))].append(l)
    for gruppo in gruppi.values():
        for l in gruppo:
            l["N. voci con stesso titolo"] = len(gruppo)
            if len(gruppo) == 1:
                l["Tipo relazione"] = None
                l["Altre voci collegate"] = None
                continue
            altri = [x for x in gruppo if x is not l]
            l["Altre voci collegate"] = " ; ".join(descrizione_breve(x) for x in altri)
            if not l.get("Tipo relazione"):
                stesso = any(primo_cognome(x.get("Autore")) == primo_cognome(l.get("Autore")) for x in altri)
                l["Tipo relazione"] = TIPO_STESSA if stesso else TIPO_OMONIMO
    return gruppi


def chiave_libro(l):
    return (chiave_ordinamento(l.get("Autore")), chiave_ordinamento(l.get("Titolo")))


def posizione_inserimento(libri, nuovo):
    """Dove va il nuovo libro, senza riordinare quelli già presenti (ordine per Autore, poi Titolo)."""
    chiavi = [chiave_libro(l) for l in libri]
    return bisect.bisect_right(chiavi, chiave_libro(nuovo))


def libro_vuoto(extra=()):
    return {c: None for c in list(COLONNE) + list(extra)}


def pulisci(dati, configurazione=None, precedente=None):
    """Dal modulo web (o dall'app) al libro: testo ripulito, solo le colonne del catalogo.

    Le colonne che il modulo non manda (per esempio quelle nascoste in questa biblioteca) tengono il
    valore che avevano prima.
    """
    extra = configurazione.extra if configurazione else ()
    libro = libro_vuoto(extra)
    for c in libro:
        if c in CALCOLATI:
            continue
        if c in dati:
            v = configurazione.normalizza(c, dati.get(c)) if configurazione else _testo(dati.get(c))
        else:
            v = (precedente or {}).get(c)
        libro[c] = _testo(v)
    if libro["ISBN"]:
        libro["ISBN"] = re.sub(r"\s+", "", libro["ISBN"])
    return libro


def possibili_doppioni(libri, libro, escludi=None):
    """Libri già in catalogo con lo stesso ISBN o lo stesso titolo."""
    isbn = isbn_del_libro(libro)
    tit = titolo_normalizzato(libro.get("Titolo"))
    trovati = []
    for i, l in enumerate(libri):
        if i == escludi:
            continue
        if isbn and isbn & isbn_del_libro(l):
            trovati.append((i, l, "stesso ISBN"))
        elif tit and titolo_normalizzato(l.get("Titolo")) == tit:
            trovati.append((i, l, "stesso titolo"))
    return trovati


def inventario_gia_usato(libri, inventario, escludi=None):
    if not inventario:
        return None
    for i, l in enumerate(libri):
        if i != escludi and (l.get("Inventario") or "").strip() == inventario.strip():
            return l
    return None


# ---------------------------------------------------------------- lettura e scrittura del file

def _formula_q(r):
    return ("=IF(AND(OR('RICERCA LIBRI'!$B$3=\"\",ISNUMBER(SEARCH('RICERCA LIBRI'!$B$3,A{r}))),"
            "OR('RICERCA LIBRI'!$B$4=\"\",ISNUMBER(SEARCH('RICERCA LIBRI'!$B$4,B{r}))),"
            "OR('RICERCA LIBRI'!$B$3<>\"\",'RICERCA LIBRI'!$B$4<>\"\")),ROW(),999999)").format(r=r)


def _stili_riga(ws, riga, ncol):
    return [copy.copy(ws.cell(riga, c)._style) for c in range(1, ncol + 1)]


def _svuota_da(ws, riga):
    if ws.max_row >= riga:
        ws.delete_rows(riga, ws.max_row - riga + 1)


def verifica_struttura(wb):
    if FOGLIO not in wb.sheetnames:
        raise CatalogoNonValido(f"Nel file manca il foglio «{FOGLIO}».")
    intest = [_testo(c.value) for c in wb[FOGLIO][1][:len(COLONNE)]]
    mancanti = [c for c in COLONNE if c not in intest]
    if mancanti:
        raise CatalogoNonValido("Nel foglio «%s» mancano le colonne: %s." % (FOGLIO, ", ".join(mancanti)))
    return intest


# le colonne aggiunte stanno dopo la colonna Q (quella di appoggio per la ricerca)
PRIMA_EXTRA = 18


def colonne_extra(ws):
    """[(nome, indice da 0)] delle colonne aggiunte, dalla colonna R in poi."""
    extra, visti = [], set(COLONNE)
    for k, cella in enumerate(ws[1][PRIMA_EXTRA - 1:], start=PRIMA_EXTRA - 1):
        nome = _testo(cella.value)
        if nome and nome not in visti:
            extra.append((nome, k))
            visti.add(nome)
    return extra


def leggi(percorso):
    """(libri, nomi delle colonne aggiunte nel file)."""
    wb = openpyxl.load_workbook(percorso)
    intest = verifica_struttura(wb)
    pos = {c: intest.index(c) for c in COLONNE}
    extra = colonne_extra(wb[FOGLIO])
    pos.update(extra)
    usate = sorted(pos.values())
    libri = []
    for riga in wb[FOGLIO].iter_rows(min_row=2, values_only=True):
        if not any(_testo(riga[k]) for k in usate if k < len(riga)):
            continue
        l = {c: _testo(riga[k]) if k < len(riga) else None for c, k in pos.items()}
        try:
            l["N. voci con stesso titolo"] = int(l["N. voci con stesso titolo"] or 1)
        except ValueError:
            l["N. voci con stesso titolo"] = 1
        libri.append(l)
    return libri, [nome for nome, _ in extra]


def leggi_libri(percorso):
    return leggi(percorso)[0]


MODELLO_VUOTO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "modello", "catalogo_vuoto.xlsx")


def crea_vuoto(destinazione, nome=None):
    """Un catalogo nuovo, senza libri, con gli stessi fogli, colonne e formule di quello di partenza."""
    wb = openpyxl.load_workbook(MODELLO_VUOTO)
    if nome:
        wb[FOGLIO_LEGENDA]["A1"] = f"Catalogo {nome} – guida alla consultazione"
    os.makedirs(os.path.dirname(os.path.abspath(destinazione)), exist_ok=True)
    wb.save(destinazione)


def _indirizzo_excel(valore):
    """Il collegamento cliccabile in Excel: l'indirizzo internet o il file nella cartella del catalogo."""
    from . import colonne as K
    tipo, v = K.collegamento(valore)
    if tipo == "url" and re.match(r"(?i)^https?://", v):
        return v
    if tipo == "documento":
        return K.CARTELLA_DOCUMENTI + "/" + v
    return None


def scrivi_libri(percorso, libri, destinazione=None, extra=None, configurazione=None):
    """Riscrive i fogli del file a partire dall'elenco dei libri (già nell'ordine voluto).

    extra: le colonne aggiunte da scrivere dopo la colonna Q (se non si dice, quelle già nel file).
    """
    gruppi = ricalcola(libri)
    wb = openpyxl.load_workbook(percorso)
    verifica_struttura(wb)
    n = len(libri)
    ultima = n + 1

    # --- Catalogo completo
    ws = wb[FOGLIO]
    if extra is None:
        extra = [nome for nome, _ in colonne_extra(ws)]
    stili = _stili_riga(ws, 2, 17)
    stile_extra = copy.copy(ws.cell(2, 16)._style)
    stile_intest = copy.copy(ws.cell(1, 16)._style)
    larghezze = {ws.cell(1, k).value: ws.column_dimensions[get_column_letter(k)].width
                 for k in range(PRIMA_EXTRA, ws.max_column + 1)}
    altezza = ws.row_dimensions[2].height
    _svuota_da(ws, 2)
    for k in range(PRIMA_EXTRA, max(ws.max_column, PRIMA_EXTRA) + 1):
        ws.cell(1, k).value = None
    for k, nome in enumerate(extra, start=PRIMA_EXTRA):
        cella = ws.cell(1, k, nome)
        cella._style = copy.copy(stile_intest)
        ws.column_dimensions[get_column_letter(k)].width = larghezze.get(nome) or max(12, min(40, len(nome) + 4))
    collegamenti = {c for c in extra if configurazione and configurazione.tipo(c) == "collegamento"}
    for i, l in enumerate(libri, start=2):
        for c, nome in enumerate(COLONNE, start=1):
            cella = ws.cell(i, c, l.get(nome))
            cella._style = copy.copy(stili[c - 1])
        cella = ws.cell(i, 17, _formula_q(i))
        cella._style = copy.copy(stili[16])
        for k, nome in enumerate(extra, start=PRIMA_EXTRA):
            v = l.get(nome)
            cella = ws.cell(i, k, configurazione.valore_per_excel(nome, v) if configurazione else v)
            cella._style = copy.copy(stile_extra)
            if nome in collegamenti and v:
                indirizzo = _indirizzo_excel(v)
                if indirizzo:
                    cella.hyperlink = indirizzo
        if altezza:
            ws.row_dimensions[i].height = altezza
    for t in ws.tables.values():
        t.ref = f"A1:P{max(ultima, 2)}"

    # --- RICERCA LIBRI: stesse righe di risultati, riferimenti allungati fino all'ultima riga
    if FOGLIO_RICERCA in wb.sheetnames:
        rif = re.compile(r"('Catalogo completo'!\$[A-Z]+\$2:\$[A-Z]+\$)(\d+)")
        for riga in wb[FOGLIO_RICERCA].iter_rows(min_row=9):
            for cella in riga:
                if isinstance(cella.value, str) and cella.value.startswith("="):
                    cella.value = rif.sub(lambda m: m.group(1) + str(max(ultima, 2)), cella.value)

    # --- Titoli con più voci
    multi = sorted((l for g in gruppi.values() if len(g) > 1 for l in g),
                   key=lambda l: (titolo_normalizzato(l.get("Titolo")), chiave_ordinamento(l.get("Autore"))))
    if FOGLIO_MULTI in wb.sheetnames:
        wm = wb[FOGLIO_MULTI]
        stili_m = _stili_riga(wm, 2, len(COLONNE_MULTI))
        _svuota_da(wm, 2)
        for r, l in enumerate(multi, start=2):
            for c, nome in enumerate(COLONNE_MULTI, start=1):
                cella = wm.cell(r, c, l.get(nome))
                cella._style = copy.copy(stili_m[c - 1])

    # --- Legenda: i tre conteggi
    if FOGLIO_LEGENDA in wb.sheetnames:
        wl = wb[FOGLIO_LEGENDA]
        conteggi = {
            "Voci definitive": n,
            "Titoli normalizzati che compaiono più volte": sum(1 for g in gruppi.values() if len(g) > 1),
            "Voci appartenenti a titoli multipli": len(multi),
        }
        for riga in wl.iter_rows(min_row=1, max_row=10):
            etichetta = _testo(riga[0].value)
            if etichetta in conteggi and len(riga) > 1:
                riga[1].value = conteggi[etichetta]

    # Excel e Numbers ricalcolano le formule all'apertura
    if wb.calculation is None:
        wb.calculation = CalcProperties(fullCalcOnLoad=True)
    else:
        wb.calculation.fullCalcOnLoad = True
    destinazione = destinazione or percorso
    fd, tmp = tempfile.mkstemp(suffix=".xlsx", dir=os.path.dirname(os.path.abspath(destinazione)))
    os.close(fd)
    try:
        wb.save(tmp)
        os.replace(tmp, destinazione)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


class Catalogo:
    """Accesso al file del catalogo, con copia di sicurezza prima di ogni modifica."""

    def __init__(self, percorso, cartella_copie):
        self.percorso = percorso
        self.copie = cartella_copie
        self._lock = threading.RLock()
        self._cache = None          # (mtime, libri, colonne aggiunte nel file)

    @property
    def cartella(self):
        return os.path.dirname(os.path.abspath(self.percorso))

    def esiste(self):
        return os.path.exists(self.percorso)

    def _leggi(self):
        with self._lock:
            mtime = os.path.getmtime(self.percorso)
            if not self._cache or self._cache[0] != mtime:
                self._cache = (mtime,) + leggi(self.percorso)
            return self._cache

    def libri(self):
        return [dict(l) for l in self._leggi()[1]]

    def configurazione(self):
        """Le colonne di questa biblioteca (vedi colonne.py)."""
        from . import colonne as K
        extra = self._leggi()[2] if self.esiste() else []
        return K.Configurazione(K.leggi(self.cartella), extra)

    # ------------------------------------------------------------ colonne
    def _cambia_colonne(self, cambia, motivo="colonne"):
        """cambia(configurazione, libri) modifica la configurazione (e i libri); poi si salva tutto."""
        from . import colonne as K
        with self._lock:
            dati = K.leggi(self.cartella)
            # le colonne aggiunte a mano nel file entrano nella configurazione
            dati["aggiunte"] = [dict(a) for a in self.configurazione().aggiunte]
            libri = self.libri() if self.esiste() else None
            cambia(dati, libri)
            K.scrivi(self.cartella, dati)
            if libri is not None:
                self._salva(libri, motivo, K.Configurazione(dati))

    def imposta_colonne(self, nomi, nascoste, vista=None):
        """Nomi sullo schermo e colonne nascoste (il file Excel non cambia)."""
        from . import colonne as K
        with self._lock:
            dati = K.leggi(self.cartella)
            dati["nomi"] = {c: n for c, n in nomi.items() if n}
            dati["nascoste"] = [c for c in nascoste if c not in K.OBBLIGATORIE]
            if vista is not None:
                dati["vista"] = vista
            K.scrivi(self.cartella, dati)

    def aggiungi_colonna(self, nome, tipo, valori=None):
        from . import colonne as K
        conf = self.configurazione()
        nome = K.nome_valido(nome, conf.extra)
        if tipo not in K.TIPI:
            raise K.ErroreColonne("Scegli il tipo della colonna.")
        voce = {"nome": nome, "tipo": tipo}
        if tipo == "elenco":
            voce["valori"] = K.valori_elenco(valori)
            if not voce["valori"]:
                raise K.ErroreColonne("Scrivi le voci dell'elenco, separate da virgole.")

        def cambia(dati, libri):
            dati["aggiunte"].append(voce)
            # una colonna nuova si vede subito nella tabella del catalogo
            dati["vista"] = (dati.get("vista") or conf.vista_predefinita()) + [nome]
        self._cambia_colonne(cambia, "colonna-aggiunta")
        return nome

    def aggiungi_colonne_pubblicazione(self):
        """Aggiunge le colonne dei dati di pubblicazione (Tipo, Rivista, Volume e numero, DOI) che mancano.

        Restituisce i nomi delle colonne aggiunte. I nomi sono quelli che legge anche Cartella Clinica.
        """
        from . import colonne as K
        conf = self.configurazione()
        presenti = {c.lower() for c in conf.tutte}
        nuove = [dict(a) for a in K.modello("articoli")["aggiunte"] if a["nome"].lower() not in presenti]
        if not nuove:
            return []

        def cambia(dati, libri):
            dati["aggiunte"] = dati["aggiunte"] + nuove
        self._cambia_colonne(cambia, "colonne")
        return [a["nome"] for a in nuove]

    def modifica_colonna(self, nome, nuovo_nome=None, valori=None, tipo=None):
        """Cambia il nome di una colonna aggiunta (anche nel file Excel), il tipo e le voci di un elenco.

        Il tipo sta solo in colonne.json: cambiarlo non tocca i dati già scritti.
        """
        from . import colonne as K
        conf = self.configurazione()
        if nome not in conf.extra:
            raise K.ErroreColonne("Colonna non trovata.")
        if tipo is not None and tipo not in K.TIPI:
            raise K.ErroreColonne("Tipo di colonna sconosciuto.")
        nuovo_nome = K.nome_valido(nuovo_nome or nome, conf.extra, vecchio=nome)
        aggiunte = [dict(a) for a in conf.aggiunte]
        for a in aggiunte:
            if a["nome"] == nome:
                a["nome"] = nuovo_nome
                a["tipo"] = tipo or a["tipo"]
                if a["tipo"] == "elenco":
                    voci = K.valori_elenco(valori) if valori is not None else []
                    if not voci and not a.get("valori"):          # diventa un elenco: le voci già scritte
                        voci = K.valori_elenco(sorted({l.get(nome) for l in self.libri() if l.get(nome)})
                                               if self.esiste() else [])
                    a["valori"] = voci or a.get("valori") or []
                    if not a["valori"]:
                        raise K.ErroreColonne(f"Scrivi le voci dell'elenco di «{nome}», separate da virgole.")
                else:
                    a.pop("valori", None)

        def cambia(dati, libri):
            dati["aggiunte"] = aggiunte
            if nuovo_nome != nome:
                dati["nascoste"] = [nuovo_nome if c == nome else c for c in dati.get("nascoste") or []]
                dati["vista"] = [nuovo_nome if c == nome else c for c in dati.get("vista") or []]
                (dati.get("nomi") or {}).pop(nome, None)
                for l in libri or []:
                    l[nuovo_nome] = l.pop(nome, None)
        self._cambia_colonne(cambia, "colonna-rinominata")
        return nuovo_nome

    def togli_colonna(self, nome):
        """Toglie una colonna aggiunta, solo se è vuota in tutti i libri (altrimenti la si nasconde)."""
        from . import colonne as K
        conf = self.configurazione()
        if nome not in conf.extra:
            raise K.ErroreColonne("Si possono togliere solo le colonne aggiunte.")
        piene = sum(1 for l in self.libri() if l.get(nome)) if self.esiste() else 0
        if piene:
            raise K.ErroreColonne(f"La colonna «{nome}» è compilata in {piene} "
                                  f"{'libro' if piene == 1 else 'libri'}: non si toglie, ma la si può nascondere.")

        def cambia(dati, libri):
            dati["aggiunte"] = [a for a in dati["aggiunte"] if a["nome"] != nome]
            dati["nascoste"] = [c for c in dati.get("nascoste") or [] if c != nome]
            dati["vista"] = [c for c in dati.get("vista") or [] if c != nome]
            for l in libri or []:
                l.pop(nome, None)
        self._cambia_colonne(cambia, "colonna-tolta")

    def applica_modello(self, nome):
        from . import colonne as K

        def cambia(dati, libri):
            nuovo = K.unisci_modello(dati, nome)
            dati.clear()
            dati.update(nuovo)
        self._cambia_colonne(cambia, "colonne")

    def _copia_di_sicurezza(self, motivo):
        os.makedirs(self.copie, exist_ok=True)
        ora = dt.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        nome = f"catalogo_{ora}_{motivo}.xlsx"
        shutil.copy2(self.percorso, os.path.join(self.copie, nome))
        vecchie = sorted(f for f in os.listdir(self.copie) if f.endswith(".xlsx"))
        for f in vecchie[:-MAX_COPIE]:
            os.remove(os.path.join(self.copie, f))

    def elenco_copie(self):
        if not os.path.isdir(self.copie):
            return []
        return sorted((f for f in os.listdir(self.copie) if f.endswith(".xlsx")), reverse=True)

    def _salva(self, libri, motivo, conf=None):
        conf = conf or self.configurazione()
        self._copia_di_sicurezza(motivo)
        scrivi_libri(self.percorso, libri, extra=conf.extra, configurazione=conf)
        self._cache = None

    def _controlla(self, libri, indice, firma):
        if not (0 <= indice < len(libri)) or firma_libro(libri[indice]) != firma:
            raise CatalogoCambiato("Il catalogo è stato modificato nel frattempo: riapri il libro e riprova.")

    def aggiungi(self, libro):
        with self._lock:
            libri = self.libri()
            pos = posizione_inserimento(libri, libro)
            libri.insert(pos, libro)
            self._salva(libri, "aggiunta")
            return pos

    def aggiungi_molti(self, nuovi, motivo="app"):
        """Aggiunge più libri con un solo salvataggio (e una sola copia di sicurezza)."""
        with self._lock:
            if not nuovi:
                return
            libri = self.libri()
            for libro in nuovi:
                libri.insert(posizione_inserimento(libri, libro), libro)
            self._salva(libri, motivo)

    def completa_campi(self, scelte):
        """scelte: [(firma della voce, {campo: valore})]. Riempie solo i campi vuoti (mai Autore e Titolo).

        Le voci si ritrovano dalla firma: se nel frattempo una voce è cambiata, non si tocca.
        Restituisce (voci completate, voci non trovate).
        """
        if not scelte:
            return 0, 0
        with self._lock:
            conf = self.configurazione()
            libri = self.libri()
            per_firma = {}
            for libro in libri:
                per_firma.setdefault(firma_libro(libro), []).append(libro)
            cambiati, saltati = 0, 0
            for firma, campi in scelte:
                trovati = per_firma.get(firma)
                if not trovati:
                    saltati += 1
                    continue
                for libro in trovati:
                    prima = dict(libro)
                    for campo, valore in campi.items():
                        if campo in ("Autore", "Titolo") or campo not in libro or not conf.usa(campo):
                            continue
                        if not str(libro.get(campo) or "").strip() and valore:
                            libro[campo] = conf.normalizza(campo, valore)
                    cambiati += libro != prima
            if cambiati:
                self._salva(libri, "completamento")
            return cambiati, saltati

    def _scelti(self, libri, voci):
        """Gli indici dei libri scelti, dopo aver controllato che nessuno sia cambiato nel frattempo."""
        indici = []
        for indice, firma in voci:
            self._controlla(libri, indice, firma)
            if indice not in indici:
                indici.append(indice)
        if not indici:
            raise CatalogoCambiato("Nessun libro scelto.")
        return sorted(indici)

    def cambia_tipo(self, voci, tipo):
        """Cambia il «Tipo» (Libro, Articolo, Capitolo di libro…) di più voci con un solo salvataggio.

        Restituisce i libri cambiati. Gli altri campi restano come sono: nella scheda si vedono secondo il tipo nuovo.
        """
        from . import colonne as K
        conf = self.configurazione()
        if not K.per_tipo(conf):
            raise K.ErroreColonne("Questa biblioteca non ha la colonna «Tipo».")
        if tipo not in (conf.valori("Tipo") or []):
            raise K.ErroreColonne("Scegli il tipo.")
        with self._lock:
            libri = self.libri()
            indici = self._scelti(libri, voci)
            cambiati = [libri[i] for i in indici if (libri[i].get("Tipo") or "") != tipo]
            for libro in cambiati:
                libro["Tipo"] = tipo
            if cambiati:
                self._salva(libri, "tipo")
            return cambiati

    def elimina_molti(self, voci):
        """Elimina più libri ([(indice, firma)]) con un solo salvataggio. Restituisce i libri eliminati."""
        with self._lock:
            libri = self.libri()
            indici = self._scelti(libri, voci)
            tolti = [libri[i] for i in indici]
            for i in reversed(indici):
                del libri[i]
            self._salva(libri, "eliminazione")
            return tolti

    def sposta_in(self, altro, voci, nuovi_numeri=False):
        """Sposta più libri in un'altra biblioteca.

        - le colonne aggiunte compilate che l'altra biblioteca non ha vengono aggiunte anche lì (nessun dato perso);
        - i file collegati (cartella documenti) vengono copiati nella cartella dell'altra biblioteca;
        - numero di inventario: con nuovi_numeri si dà il primo numero libero dell'altra biblioteca; altrimenti si
          tiene, ma se lì è già usato il libro resta senza numero (da assegnare, vedi Controlli).
        Restituisce un riassunto per il messaggio.
        """
        from . import colonne as K
        primo, secondo = sorted([self, altro], key=lambda c: c.percorso)
        with primo._lock, secondo._lock:
            libri = self.libri()
            indici = self._scelti(libri, voci)
            scelti = [dict(libri[i]) for i in indici]
            conf_mia, conf_altra = self.configurazione(), altro.configurazione()
            # colonne aggiunte da portare con sé
            nuove = [a for a in conf_mia.aggiunte
                     if a["nome"] not in conf_altra.tutte and any(l.get(a["nome"]) for l in scelti)]
            if nuove:
                vista_prima = conf_altra.vista_predefinita()

                def cambia(dati, _libri):
                    dati["aggiunte"].extend(dict(a) for a in nuove)
                    # come le colonne aggiunte a mano: si vedono subito nella tabella del catalogo
                    dati["vista"] = (dati.get("vista") or vista_prima) + [a["nome"] for a in nuove]
                altro._cambia_colonne(cambia, "colonne")
                conf_altra = altro.configurazione()
            # file collegati
            for l in scelti:
                for c in conf_mia.extra:
                    tipo, nome = K.collegamento(l.get(c))
                    if conf_mia.tipo(c) == "collegamento" and tipo == "documento":
                        l[c] = _copia_documento(self.cartella, altro.cartella, nome) or l[c]
                l["Tipo relazione"] = None          # le relazioni tra titoli dipendono dal catalogo
            # numeri di inventario
            presenti = altro.libri()
            senza_numero = 0
            if conf_altra.usa("Inventario"):
                riferimento = list(presenti)
                usati = {(x.get("Inventario") or "").strip() for x in presenti}
                for l in scelti:
                    if nuovi_numeri:
                        l["Inventario"] = prossimo_inventario(riferimento)
                    elif (l.get("Inventario") or "").strip() in usati and l.get("Inventario"):
                        l["Inventario"] = None
                        senza_numero += 1
                    riferimento.append(l)
                    usati.add((l.get("Inventario") or "").strip())
            # prima si scrive nella biblioteca di arrivo, poi si toglie da questa
            altro.aggiungi_molti(scelti, "arrivati")
            for i in reversed(indici):
                del libri[i]
            self._salva(libri, "spostati")
            return {"n": len(scelti), "colonne": [a["nome"] for a in nuove], "senza_numero": senza_numero,
                    "titoli": [l.get("Titolo") for l in scelti]}

    def modifica(self, indice, firma, libro):
        with self._lock:
            libri = self.libri()
            self._controlla(libri, indice, firma)
            vecchio = libri[indice]
            if titolo_normalizzato(vecchio.get("Titolo")) != titolo_normalizzato(libro.get("Titolo")):
                libro["Tipo relazione"] = libro.get("Tipo relazione") if libro.get("Tipo relazione") != vecchio.get("Tipo relazione") else None
            if chiave_libro(vecchio) == chiave_libro(libro):
                libri[indice] = libro
                pos = indice
            else:
                del libri[indice]
                pos = posizione_inserimento(libri, libro)
                libri.insert(pos, libro)
            self._salva(libri, "modifica")
            return pos

    def elimina(self, indice, firma):
        with self._lock:
            libri = self.libri()
            self._controlla(libri, indice, firma)
            del libri[indice]
            self._salva(libri, "eliminazione")

    def sostituisci_file(self, percorso_nuovo):
        """Usa un altro file Excel come catalogo (dopo averne controllato la struttura)."""
        with self._lock:
            leggi_libri(percorso_nuovo)       # solleva CatalogoNonValido se non va bene
            if self.esiste():
                self._copia_di_sicurezza("sostituito")
            os.makedirs(os.path.dirname(os.path.abspath(self.percorso)), exist_ok=True)
            shutil.copy2(percorso_nuovo, self.percorso)
            self._cache = None


def _copia_documento(da, a, nome):
    """Copia documenti/nome da una cartella di biblioteca all'altra; restituisce il nuovo valore del campo."""
    from . import colonne as K
    origine = os.path.join(da, K.CARTELLA_DOCUMENTI, nome)
    if not os.path.isfile(origine) or ".." in nome.replace("\\", "/").split("/"):
        return None
    cartella = os.path.join(a, K.CARTELLA_DOCUMENTI)
    os.makedirs(cartella, exist_ok=True)
    base, est = os.path.splitext(os.path.basename(nome))
    nuovo, n = base + est, 1
    while os.path.exists(os.path.join(cartella, nuovo)):
        destinazione = os.path.join(cartella, nuovo)
        if os.path.getsize(destinazione) == os.path.getsize(origine):
            with open(destinazione, "rb") as x, open(origine, "rb") as y:
                if x.read() == y.read():
                    return f"{K.CARTELLA_DOCUMENTI}/{nuovo}"      # lo stesso file c'è già
        n += 1
        nuovo = f"{base}_{n}{est}"
    shutil.copy2(origine, os.path.join(cartella, nuovo))
    return f"{K.CARTELLA_DOCUMENTI}/{nuovo}"


def firma_libro(l):
    """Impronta breve di un libro, per accorgersi se è cambiato tra apertura e salvataggio."""
    import hashlib
    testo = "\x1f".join(f"{c}={l.get(c) or ''}" for c in sorted(l) if c not in CALCOLATI and c != "Tipo relazione")
    return hashlib.sha1(testo.encode("utf-8")).hexdigest()[:12]


def valori_frequenti(libri, colonna, limite=None):
    conta = Counter(l.get(colonna) for l in libri if l.get(colonna))
    return [v for v, _ in conta.most_common(limite)]
