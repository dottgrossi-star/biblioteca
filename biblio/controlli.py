"""Controlli sul catalogo: numeri di inventario e dati da verificare sugli scaffali.

Il numero di inventario è «progressivo-anno»: il progressivo non ricomincia mai, l'anno è quello
della registrazione in biblioteca. I controlli cercano quello che non torna con questa regola.
"""
import datetime as dt
import re
from collections import Counter, defaultdict

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

from . import catalogo as C
from . import ricerca_isbn as R

RE_VOCE = re.compile(r"(\d+)([A-Za-z]?)\s*-\s*(\d{2,4})")
SALTO_GRANDE = 20       # oltre questo numero di posizioni mancanti si segnala l'intervallo, non i singoli numeri

# (chiave, titolo, spiegazione), nell'ordine in cui compaiono
CATEGORIE = [
    ("ripetuto", "Numero di inventario usato due volte",
     "Due libri diversi hanno lo stesso progressivo: a uno dei due va dato un numero nuovo (e corretta l'etichetta)."),
    ("anno", "Anno di inventario che non torna",
     "L'anno non è quello dei numeri vicini (per esempio «2002» invece di «2022»): probabile errore di battitura."),
    ("pubblicazione", "Pubblicato dopo l'anno di inventario",
     "Il libro risulta registrato prima di essere pubblicato: è sbagliato l'anno di inventario o l'anno di pubblicazione."),
    ("senza_numero", "Senza numero di inventario",
     "Manca il progressivo (per esempio solo «-2012»): va assegnato guardando l'etichetta sul volume."),
    ("formato", "Numero scritto in modo insolito",
     "Per esempio l'anno con due cifre («-15») o una lettera dopo il numero («1788A»): da controllare e uniformare."),
    ("isbn", "ISBN incompleto o sbagliato",
     "Mancano cifre o la cifra di controllo non torna: va ricopiato dal libro."),
    ("due_copie", "Più copie nella stessa riga",
     "Una riga con due numeri di inventario e due posizioni: probabilmente due copie dello stesso libro. Non è un errore, "
     "ma conviene verificare che le copie ci siano davvero."),
    ("mancanti", "Numeri non presenti nel catalogo",
     "Progressivi mai usati o di libri che non compaiono nel catalogo (persi, prestati, non catalogati?). "
     "I salti molto lunghi possono essere errori di battitura (per esempio 1972 invece di 1792)."),
]
TITOLI = {k: t for k, t, _ in CATEGORIE}


def voci_inventario(inv):
    """[(numero, lettera, anno a 4 cifre o None, testo originale)] di un campo Inventario."""
    voci = []
    for m in RE_VOCE.finditer(inv or ""):
        anno = m.group(3)
        anno4 = int(anno) if len(anno) == 4 else None
        voci.append((int(m.group(1)), m.group(2), anno4, m.group(0)))
    return voci


def _sequenza_crescente(valori):
    """Indici della sottosequenza non decrescente più lunga."""
    import bisect
    code, indici_code, precedente = [], [], [None] * len(valori)
    for k, v in enumerate(valori):
        pos = bisect.bisect_right(code, v)
        if pos == len(code):
            code.append(v)
            indici_code.append(k)
        else:
            code[pos] = v
            indici_code[pos] = k
        precedente[k] = indici_code[pos - 1] if pos else None
    risultato, k = [], indici_code[-1] if indici_code else None
    while k is not None:
        risultato.append(k)
        k = precedente[k]
    return risultato


def _spiega_isbn(parte, errore):
    cifre = C.solo_cifre_isbn(parte)
    if len(cifre) == 12 and cifre.startswith(("978", "979")):
        somma = sum(int(x) * (1 if i % 2 == 0 else 3) for i, x in enumerate(cifre))
        return f"manca l'ultima cifra: probabilmente {cifre}{(10 - somma % 10) % 10}"
    if len(cifre) == 9:
        return "manca l'ultima cifra (ISBN di 10 cifre)"
    if len(cifre) == 14:
        return "c'è una cifra in più"
    return str(errore)


def _controlla_isbn(trovate, i, l):
    for parte in (l.get("ISBN") or "").split("/"):
        if parte.strip():
            try:
                R.isbn_valido(parte)
            except R.IsbnNonValido as e:
                trovate["isbn"].append(_voce(i, l, f"«{parte.strip()}»: {_spiega_isbn(parte, e)}"))


def senza_numero(libro):
    return not voci_inventario(libro.get("Inventario"))


def _voce(i, l, dettaglio):
    return {"indice": i, "inventario": l.get("Inventario") or "", "titolo": l.get("Titolo") or "",
            "autore": l.get("Autore") or "", "posizione": l.get("Posizione") or "",
            "data": l.get("Data") or "", "dettaglio": dettaglio}


def anomalie(libri, inventario=True):
    """Dizionario categoria → elenco di voci da controllare.

    inventario=False: la biblioteca non usa i numeri di inventario, si controllano solo gli ISBN.
    """
    if not inventario:
        trovate = defaultdict(list)
        for i, l in enumerate(libri):
            _controlla_isbn(trovate, i, l)
        return {k: trovate[k] for k, _, _ in CATEGORIE if trovate[k]}
    trovate = defaultdict(list)
    tutte = []          # (numero, anno, indice)
    for i, l in enumerate(libri):
        inv = (l.get("Inventario") or "").strip()
        voci = voci_inventario(inv)
        if not voci:
            trovate["senza_numero"].append(_voce(i, l, "manca il numero" if inv else "campo vuoto"))
            continue
        for numero, lettera, anno, testo in voci:
            tutte.append((numero, anno, i))
            if anno is None:
                trovate["formato"].append(_voce(i, l, f"«{testo}»: anno scritto con due cifre"))
            if lettera:
                trovate["formato"].append(_voce(i, l, f"«{testo}»: lettera dopo il numero"))
        resto = RE_VOCE.sub("", inv).replace("/", "").strip()
        if resto:
            trovate["formato"].append(_voce(i, l, f"testo in più nel campo: «{resto}»"))
        if len(voci) > 1:
            trovate["due_copie"].append(_voce(i, l, f"{len(voci)} numeri, posizione «{l.get('Posizione') or '—'}»"))
        pubblicato = re.fullmatch(r"\d{4}", l.get("Data") or "")
        anni = [a for _, _, a, _ in voci if a]
        if pubblicato and anni and int(l["Data"]) > max(anni):
            trovate["pubblicazione"].append(_voce(i, l, f"pubblicato nel {l['Data']}, inventariato nel {max(anni)}"))
        _controlla_isbn(trovate, i, l)

    # numeri usati da più libri (la stessa riga con due copie non conta)
    per_numero = defaultdict(set)
    for numero, _, i in tutte:
        per_numero[numero].add(i)
    for numero in sorted(per_numero):
        righe = per_numero[numero]
        if len(righe) > 1:
            for i in sorted(righe):
                altri = ", ".join(f"«{libri[j].get('Titolo')}» ({libri[j].get('Inventario')})" for j in sorted(righe) if j != i)
                trovate["ripetuto"].append(_voce(i, libri[i], f"numero {numero} usato anche da {altri}"))

    # anno fuori sequenza: con il progressivo l'anno può solo crescere. Si tiene la sequenza
    # crescente più lunga e si segnalano le voci che ne restano fuori (il minimo indispensabile).
    ordinate = sorted((n, a, i) for n, a, i in tutte if a)
    tenute = set(_sequenza_crescente([a for _, a, _ in ordinate]))
    oggi = dt.date.today().year
    for k, (numero, anno, i) in enumerate(ordinate):
        if anno > oggi or anno < 1990:
            trovate["anno"].append(_voce(i, libri[i], f"anno {anno} improbabile per il numero {numero}"))
        elif k not in tenute:
            prima = next((ordinate[j][1] for j in range(k - 1, -1, -1) if j in tenute), None)
            dopo = next((ordinate[j][1] for j in range(k + 1, len(ordinate)) if j in tenute), None)
            atteso = prima if prima == dopo or dopo is None else (dopo if prima is None else f"{prima}–{dopo}")
            trovate["anno"].append(_voce(i, libri[i], f"numero {numero} con anno {anno}: per la sequenza ci si "
                                                       f"aspetterebbe {atteso}"))

    # numeri mancanti nella sequenza
    usati = sorted(per_numero)
    for prima, dopo in zip(usati, usati[1:]):
        mancano = dopo - prima - 1
        if mancano <= 0:
            continue
        if mancano > SALTO_GRANDE:
            dettaglio = f"dal {prima + 1} al {dopo - 1} ({mancano} numeri): salto lungo dopo il {prima}"
        else:
            dettaglio = ", ".join(str(n) for n in range(prima + 1, dopo))
        trovate["mancanti"].append({"indice": None, "inventario": "", "titolo": "", "autore": "", "posizione": "",
                                    "data": "", "dettaglio": dettaglio})
    return {k: trovate[k] for k, _, _ in CATEGORIE if trovate[k]}


def esporta_excel(libri, percorso, inventario=True):
    """Elenco delle anomalie in un file Excel da stampare o da usare davanti agli scaffali."""
    trovate = anomalie(libri, inventario)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Da controllare"
    grassetto = Font(bold=True)
    sfondo = PatternFill("solid", fgColor="F3E6E1")
    ws.append([f"Controlli sul catalogo – {dt.date.today().strftime('%d/%m/%Y')} – {len(libri)} libri"])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([])
    ws.append(["Categoria", "Inventario", "Posizione", "Autore", "Titolo", "Anno pubbl.", "Cosa controllare", "Fatto"])
    for c in ws[3]:
        c.font = grassetto
        c.fill = sfondo
    for chiave, titolo, _ in CATEGORIE:
        for v in trovate.get(chiave, []):
            ws.append([titolo, v["inventario"], v["posizione"], v["autore"], v["titolo"], v["data"], v["dettaglio"], ""])
    for col, largh in zip("ABCDEFGH", (30, 22, 11, 26, 44, 11, 60, 7)):
        ws.column_dimensions[col].width = largh
    for riga in ws.iter_rows(min_row=4):
        for c in riga:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "A4"
    ws.auto_filter.ref = f"A3:H{ws.max_row}"

    sp = wb.create_sheet("Spiegazioni")
    sp.append(["Categoria", "Voci", "Che cosa significa"])
    for c in sp[1]:
        c.font = grassetto
        c.fill = sfondo
    for chiave, titolo, spiegazione in CATEGORIE:
        sp.append([titolo, len(trovate.get(chiave, [])), spiegazione])
    sp.append([])
    sp.append(["Regola del numero di inventario", "", "«progressivo-anno»: il progressivo non ricomincia mai (dopo "
               "2037-2024 viene 2038-…); l'anno è quello in cui il libro è stato registrato in biblioteca, non lo "
               "scaffale (che è la colonna Posizione) né l'anno di pubblicazione."])
    for col, largh in zip("ABC", (38, 8, 100)):
        sp.column_dimensions[col].width = largh
    for riga in sp.iter_rows(min_row=2):
        for c in riga:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    wb.save(percorso)
    return trovate


NOMI_COLONNE = {"Data": "Anno", "Npag": "Pagine", "Dispnbl": "Disponibilità"}
LARGHEZZE = {"Autore": 26, "Titolo": 50, "Editore": 28, "ISBN": 16, "Data": 8, "Posizione": 10, "Lingua": 10,
             "Serie": 20, "Inventario": 14, "Npag": 8, "Note 1": 40, "Note 2": 40, "Dispnbl": 12,
             "Tipo relazione": 30, "Altre voci collegate": 60, "N. voci con stesso titolo": 10}


def esporta_vista(libri, colonne, indici, descrizione, destinazione, nomi=None):
    """I libri scelti, nell'ordine e con le colonne della vista, in un file Excel semplice."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Vista del catalogo"
    ws.append([f"Catalogo – {dt.date.today().strftime('%d/%m/%Y')} – {len(indici)} libri"])
    ws["A1"].font = Font(bold=True, size=14)
    ws.append([descrizione])
    ws["A2"].font = Font(italic=True, color="6D655C")
    ws.append([(nomi or {}).get(c) or NOMI_COLONNE.get(c, c) for c in colonne])
    for c in ws[3]:
        c.font = Font(bold=True)
        c.fill = PatternFill("solid", fgColor="F3E6E1")
    for i in indici:
        ws.append([libri[i].get(c) for c in colonne])
    for k, c in enumerate(colonne, start=1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(k)].width = LARGHEZZE.get(c, 14)
    for riga in ws.iter_rows(min_row=4):
        for c in riga:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "A4"
    ws.auto_filter.ref = f"A3:{openpyxl.utils.get_column_letter(len(colonne))}{ws.max_row}"
    ws.print_title_rows = "3:3"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    wb.save(destinazione)
