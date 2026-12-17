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


def libro_vuoto():
    return {c: None for c in COLONNE}


def pulisci(dati):
    """Dal modulo web al libro: testo ripulito, solo le colonne note."""
    libro = libro_vuoto()
    for c in COLONNE:
        if c in CALCOLATI:
            continue
        libro[c] = _testo(dati.get(c))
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


def leggi_libri(percorso):
    wb = openpyxl.load_workbook(percorso)
    intest = verifica_struttura(wb)
    pos = {c: intest.index(c) for c in COLONNE}
    libri = []
    for riga in wb[FOGLIO].iter_rows(min_row=2, values_only=True):
        if not any(_testo(v) for v in riga[:len(COLONNE)]):
            continue
        l = {c: _testo(riga[pos[c]]) for c in COLONNE}
        try:
            l["N. voci con stesso titolo"] = int(l["N. voci con stesso titolo"] or 1)
        except ValueError:
            l["N. voci con stesso titolo"] = 1
        libri.append(l)
    return libri


MODELLO_VUOTO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "modello", "catalogo_vuoto.xlsx")


def crea_vuoto(destinazione, nome=None):
    """Un catalogo nuovo, senza libri, con gli stessi fogli, colonne e formule di quello di partenza."""
    wb = openpyxl.load_workbook(MODELLO_VUOTO)
    if nome:
        wb[FOGLIO_LEGENDA]["A1"] = f"Catalogo {nome} – guida alla consultazione"
    os.makedirs(os.path.dirname(os.path.abspath(destinazione)), exist_ok=True)
    wb.save(destinazione)


def scrivi_libri(percorso, libri, destinazione=None):
    """Riscrive i fogli del file a partire dall'elenco dei libri (già nell'ordine voluto)."""
    gruppi = ricalcola(libri)
    wb = openpyxl.load_workbook(percorso)
    verifica_struttura(wb)
    n = len(libri)
    ultima = n + 1

    # --- Catalogo completo
    ws = wb[FOGLIO]
    stili = _stili_riga(ws, 2, 17)
    altezza = ws.row_dimensions[2].height
    _svuota_da(ws, 2)
    for i, l in enumerate(libri, start=2):
        for c, nome in enumerate(COLONNE, start=1):
            cella = ws.cell(i, c, l.get(nome))
            cella._style = copy.copy(stili[c - 1])
        cella = ws.cell(i, 17, _formula_q(i))
        cella._style = copy.copy(stili[16])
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
        self._cache = None          # (mtime, libri)

    def esiste(self):
        return os.path.exists(self.percorso)

    def libri(self):
        with self._lock:
            mtime = os.path.getmtime(self.percorso)
            if not self._cache or self._cache[0] != mtime:
                self._cache = (mtime, leggi_libri(self.percorso))
            return [dict(l) for l in self._cache[1]]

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

    def _salva(self, libri, motivo):
        self._copia_di_sicurezza(motivo)
        scrivi_libri(self.percorso, libri)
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


def firma_libro(l):
    """Impronta breve di un libro, per accorgersi se è cambiato tra apertura e salvataggio."""
    import hashlib
    testo = "\x1f".join(str(l.get(c) or "") for c in COLONNE if c not in CALCOLATI and c != "Tipo relazione")
    return hashlib.sha1(testo.encode("utf-8")).hexdigest()[:12]


def valori_frequenti(libri, colonna, limite=None):
    conta = Counter(l.get(colonna) for l in libri if l.get(colonna))
    return [v for v, _ in conta.most_common(limite)]
