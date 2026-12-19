"""Importa una cartella di PDF (ed ePub, Word, Pages…): riconosce i testi, li fa rivedere, li mette in catalogo e nella biblioteca.

1. Si sceglie una cartella del Mac (anche con sottocartelle tematiche: il nome della sottocartella diventa
   l'argomento).
2. Per ogni file la Biblioteca prova a riconoscere il testo, in quest'ordine:
   - il DOI scritto nelle prime pagine (quasi tutti gli articoli): autori, anno, rivista e titolo da Crossref;
   - l'ISBN (i libri): dai cataloghi in rete, come per i nuovi acquisti;
   - le informazioni interne del PDF (titolo e autore, quando ci sono e sono sensate);
   - il nome del file.
3. In una pagina di revisione si correggono le proposte e si conferma.
4. Alla conferma ogni file entra nella cartella «documenti» della biblioteca con un nome leggibile e uniforme
   («Cognome Anno - Titolo.pdf»), copiato o spostato a scelta, e la voce va nel catalogo con il collegamento.

Lo stato dell'importazione (le proposte da rivedere) è in importazione.json, nella cartella della biblioteca:
si può chiudere la pagina e riprendere dopo.
"""
import json
import os
import re
import shutil
import tempfile
import threading
import zipfile
import unicodedata
import urllib.parse

from . import catalogo as C
from . import colonne as CO
from . import ricerca_isbn as R

FILE = "importazione.json"
CAMPI = ["Autore", "Titolo", "Data", "Tipo", "Rivista", "Volume e numero", "Editore", "ISBN", "DOI", "Argomento"]
FORMATI = {".pdf": "pdf", ".epub": "ebook", ".mobi": "ebook", ".azw": "ebook", ".azw3": "ebook"}   # gli altri: «altro»
LUNGHEZZA_TITOLO = 70
_lock = threading.Lock()
_lavori = {}          # cartella della biblioteca -> thread di analisi in corso


# ---------------------------------------------------------------- stato

def leggi_stato(cartella_bibl):
    try:
        with open(os.path.join(cartella_bibl, FILE), encoding="utf-8") as f:
            stato = json.load(f)
            return stato if isinstance(stato, dict) else {}
    except (OSError, ValueError):
        return {}


def scrivi_stato(cartella_bibl, stato):
    os.makedirs(cartella_bibl, exist_ok=True)
    percorso = os.path.join(cartella_bibl, FILE)
    provvisorio = percorso + ".tmp"
    with open(provvisorio, "w", encoding="utf-8") as f:
        json.dump(stato, f, ensure_ascii=False, indent=1)
    os.replace(provvisorio, percorso)


def in_corso(cartella_bibl):
    t = _lavori.get(cartella_bibl)
    return bool(t and t.is_alive())


def scegli_cartella():
    """Sul Mac apre la finestra del Finder per scegliere una cartella; restituisce il percorso o None."""
    import subprocess
    import sys
    if sys.platform != "darwin":
        return None
    try:
        esito = subprocess.run(["osascript", "-e", 'POSIX path of (choose folder with prompt "Cartella da importare")'],
                               capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return esito.stdout.strip() or None


# ---------------------------------------------------------------- file della cartella

def elenca(cartella):
    """[(percorso, argomento)] dei documenti della cartella e delle sottocartelle (i file nascosti no)."""
    radice = os.path.abspath(os.path.expanduser(cartella))
    trovati = []
    for dove, cartelle, file in os.walk(radice):
        # un documento Pages salvato come «pacchetto» è una cartella: è un documento, non ci si entra
        pacchetti = [c for c in cartelle if c.lower().endswith(".pages") and not c.startswith(".")]
        cartelle[:] = sorted(c for c in cartelle if not c.startswith(".") and c != CO.CARTELLA_DOCUMENTI
                             and c not in pacchetti)
        relativo = os.path.relpath(dove, radice)
        argomento = os.path.basename(radice) if relativo == "." else relativo.split(os.sep)[0]
        for nome in sorted(file + pacchetti):
            if nome.startswith(".") or os.path.splitext(nome)[1].lower() not in CO.ESTENSIONI_DOCUMENTI:
                continue
            trovati.append((os.path.join(dove, nome), argomento))
    return trovati


def testo_pdf(percorso, pagine=2):
    """(testo delle prime pagine, informazioni interne) di un PDF; vuoti se non si legge."""
    try:
        from pypdf import PdfReader
        lettore = PdfReader(percorso)
        testo = "\n".join((p.extract_text() or "") for p in lettore.pages[:pagine])
        info = lettore.metadata or {}
        return testo, {"titolo": str(info.get("/Title") or "").strip(), "autore": str(info.get("/Author") or "").strip()}
    except Exception:        # noqa: BLE001 - PDF protetti, rovinati, pypdf mancante: si va avanti col nome del file
        return "", {}


# ---------------------------------------------------------------- documenti Pages

def e_pacchetto(percorso):
    return os.path.isdir(percorso)


def pacchetto_in_file(pacchetto, destinazione):
    """Un documento Pages «pacchetto» (una cartella) nel formato a file unico di Pages: lo zip del suo contenuto.

    In «documenti» ci sono solo file (la Cartella Clinica li copia su iCloud per l'iPad). Lo zip è sempre uguale
    per lo stesso pacchetto (date fisse, ordine fisso), così un pacchetto già importato si riconosce.
    """
    with zipfile.ZipFile(destinazione, "w", zipfile.ZIP_STORED) as z:
        for dove, cartelle, file in os.walk(pacchetto):
            cartelle.sort()
            for nome in sorted(file):
                if nome == ".DS_Store":
                    continue
                percorso = os.path.join(dove, nome)
                info = zipfile.ZipInfo(os.path.relpath(percorso, pacchetto).replace(os.sep, "/"), (1980, 1, 1, 0, 0, 0))
                info.external_attr = 0o644 << 16
                with open(percorso, "rb") as f:
                    z.writestr(info, f.read(), zipfile.ZIP_STORED)


class come_file:
    """Il percorso di un file da confrontare o copiare: il file stesso, o per un pacchetto Pages uno zip temporaneo."""

    def __init__(self, percorso):
        self.percorso, self.tmp = percorso, None

    def __enter__(self):
        if not e_pacchetto(self.percorso):
            return self.percorso
        fd, self.tmp = tempfile.mkstemp(suffix=".pages")
        os.close(fd)
        pacchetto_in_file(self.percorso, self.tmp)
        return self.tmp

    def __exit__(self, *errore):
        if self.tmp and os.path.exists(self.tmp):
            os.remove(self.tmp)


def testo_pages(percorso):
    """Il testo dell'anteprima PDF che i documenti Pages meno recenti contengono (QuickLook/Preview.pdf).

    I documenti Pages recenti hanno solo un'immagine di anteprima: allora si riconoscono dal nome del file.
    """
    try:
        if e_pacchetto(percorso):
            anteprima = os.path.join(percorso, "QuickLook", "Preview.pdf")
            return testo_pdf(anteprima)[0] if os.path.isfile(anteprima) else ""
        with zipfile.ZipFile(percorso) as z:
            if "QuickLook/Preview.pdf" not in z.namelist():
                return ""
            fd, tmp = tempfile.mkstemp(suffix=".pdf")
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(z.read("QuickLook/Preview.pdf"))
                return testo_pdf(tmp)[0]
            finally:
                os.remove(tmp)
    except (OSError, zipfile.BadZipFile, KeyError):
        return ""


# ---------------------------------------------------------------- riconoscimento

def trova_doi(testo):
    m = re.search(r"\b(10\.\d{4,9}/[^\s\"<>]+)", testo or "")
    return m.group(1).rstrip(".,;)]}").lower() if m else None


def trova_isbn(testo):
    for m in re.finditer(r"ISBN(?:-1[03])?[:\s]*([0-9][0-9\-\s]{8,16}[0-9Xx])", testo or ""):
        try:
            return R.isbn_valido(m.group(1))
        except R.IsbnNonValido:
            continue
    return None


TIPI_CROSSREF = {"journal-article": "Articolo", "book-chapter": "Capitolo di libro", "book": "Libro",
                 "monograph": "Libro", "edited-book": "Libro", "reference-book": "Libro"}


def da_crossref(doi):
    m = R._get_json("https://api.crossref.org/works/" + urllib.parse.quote(doi, safe="/"))["message"]
    autori = [f"{a.get('family', '')}, {a.get('given', '')}".strip(", ") for a in m.get("author") or [] if a.get("family")]
    data = (m.get("issued") or m.get("published-print") or m.get("published-online") or {}).get("date-parts") or [[None]]
    volume = m.get("volume") or ""
    if m.get("issue"):
        volume = f"{volume}({m['issue']})" if volume else m["issue"]
    if m.get("page"):
        volume = f"{volume}, pp. {m['page']}" if volume else f"pp. {m['page']}"
    tipo = TIPI_CROSSREF.get(m.get("type"), "Articolo")
    campi = {"Autore": R.autore_catalogo(autori),
             "Titolo": R.titolo_catalogo(_primo(m.get("title")), _primo(m.get("subtitle"))),
             "Data": str(data[0][0]) if data and data[0] and data[0][0] else None,
             "Tipo": tipo, "DOI": doi}
    if tipo == "Libro":
        campi["Editore"] = m.get("publisher")
    else:
        campi["Rivista"] = _primo(m.get("container-title"))
        campi["Volume e numero"] = volume or None
    return {k: _pulito(v) for k, v in campi.items() if v}


def _primo(v):
    return (v[0] if isinstance(v, list) and v else v) or None


def _pulito(v):
    return re.sub(r"<[^>]+>", "", " ".join(str(v).split()))     # Crossref a volte mette <i> e <sub> nei titoli


def _da_informazioni(info):
    """Titolo e autore scritti dentro il PDF, se non sono quelli lasciati dal programma che l'ha creato."""
    titolo, autore = info.get("titolo") or "", info.get("autore") or ""
    inutili = r"(?i)^(untitled|senza titolo|microsoft word|document|documento|pdf|scan|scansione)|\.(docx?|pdf|tex|indd)$"
    campi = {}
    if len(titolo) > 4 and not re.search(inutili, titolo):
        campi["Titolo"] = R.titolo_catalogo(titolo)
    if 2 < len(autore) < 120 and not re.search(inutili, autore):
        campi["Autore"] = R.autore_catalogo([a for a in re.split(r"\s*(?:;|&|\band\b|\be\b)\s*", autore) if a])
    return campi


def da_nome_file(nome):
    """«Rossi 2001 - Il titolo.pdf», «Rossi (2001) Il titolo», «Rossi - Il titolo», «il_titolo»."""
    base = os.path.splitext(os.path.basename(nome))[0]
    base = " ".join(base.replace("_", " ").split())
    campi = {}
    anno = re.search(r"(?<!\d)(1[5-9]\d\d|20\d\d)(?!\d)", base)
    if anno:
        campi["Data"] = anno.group(1)
    parti = re.split(r"\s+-\s+", base, maxsplit=1)
    if len(parti) == 2:
        chi = re.sub(r"[\s(]*(1[5-9]\d\d|20\d\d)[)\s]*", " ", parti[0]).strip()
        if chi:
            campi["Autore"] = chi
        campi["Titolo"] = R.titolo_catalogo(parti[1])
    else:
        m = re.match(r"^(.+?)\s*\(?(1[5-9]\d\d|20\d\d)\)?\s+(.+)$", base)
        if m:
            campi["Autore"], campi["Titolo"] = m.group(1).strip(), R.titolo_catalogo(m.group(3))
        else:
            campi["Titolo"] = R.titolo_catalogo(base)
    return campi


def riconosci(percorso, argomento, editori=()):
    """La proposta per un file: campi del catalogo, da dove vengono e gli avvisi."""
    est = os.path.splitext(percorso)[1].lower()
    if est == ".pdf":
        testo, info = testo_pdf(percorso)
    elif est == ".pages":
        testo, info = testo_pages(percorso), {}
    else:
        testo, info = "", {}
    proposta, fonte, avvisi = {}, "nome del file", []
    doi, isbn = trova_doi(testo), trova_isbn(testo)
    if doi:
        try:
            proposta, fonte = da_crossref(doi), "DOI"
        except Exception:     # noqa: BLE001 - senza rete, DOI sconosciuto
            proposta = {"DOI": doi}
            avvisi.append("DOI trovato ma non riconosciuto in rete: controlla i dati.")
    if not proposta.get("Titolo") and isbn:
        try:
            campi, _ = R.cerca(isbn, editori)
            if campi:
                proposta, fonte = {**campi, "Tipo": "Libro", **{k: v for k, v in proposta.items() if v}}, "ISBN"
        except Exception:     # noqa: BLE001
            pass
        proposta.setdefault("ISBN", isbn)
    if not proposta.get("Titolo"):
        interne = _da_informazioni(info)
        if interne.get("Titolo"):
            fonte = "PDF"
        for k, v in interne.items():
            proposta.setdefault(k, v)
    for k, v in da_nome_file(percorso).items():
        proposta.setdefault(k, v)
    proposta.setdefault("Tipo", "Libro" if proposta.get("ISBN") else "Articolo")
    proposta["Argomento"] = argomento
    if fonte == "nome del file":
        avvisi.append("Riconosciuto solo dal nome del file.")
    return {"proposta": {c: proposta.get(c) or "" for c in CAMPI}, "fonte": fonte, "avvisi": avvisi}


# ---------------------------------------------------------------- analisi in sottofondo

def avvia_analisi(cartella_bibl, cartella, editori=(), documenti=None):
    """Prepara le proposte per tutti i file della cartella (in sottofondo: la rete può essere lenta)."""
    with _lock:
        if in_corso(cartella_bibl):
            return False
        file = elenca(cartella)
        stato = {"cartella": os.path.abspath(os.path.expanduser(cartella)), "totale": len(file), "voci": []}
        scrivi_stato(cartella_bibl, stato)

        def lavora():
            gia = _impronte(documenti) if documenti else {}
            for n, (percorso, argomento) in enumerate(file):
                with come_file(percorso) as singolo:
                    voce = {"id": n, "percorso": percorso, "file": os.path.relpath(percorso, stato["cartella"]),
                            "dimensione": os.path.getsize(singolo), "scelto": True,
                            **riconosci(percorso, argomento, editori)}
                    uguale = gia.get((voce["dimensione"], _inizio(singolo)))
                    uguale = uguale if uguale and _uguali(singolo, os.path.join(documenti, uguale)) else None
                if uguale:
                    voce["scelto"] = False
                    voce["avvisi"].insert(0, f"Questo file è già nella biblioteca ({uguale}).")
                stato["voci"].append(voce)
                scrivi_stato(cartella_bibl, stato)

        t = threading.Thread(target=lavora, daemon=True)
        _lavori[cartella_bibl] = t
        t.start()
        return True


def _inizio(percorso):
    with open(percorso, "rb") as f:
        return f.read(4096)


def _uguali(a, b):
    if os.path.getsize(a) != os.path.getsize(b):
        return False
    with open(a, "rb") as x, open(b, "rb") as y:
        while True:
            pa, pb = x.read(1 << 20), y.read(1 << 20)
            if pa != pb:
                return False
            if not pa:
                return True


def _impronte(documenti):
    impronte = {}
    if os.path.isdir(documenti):
        for nome in os.listdir(documenti):
            p = os.path.join(documenti, nome)
            if os.path.isfile(p):
                impronte[(os.path.getsize(p), _inizio(p))] = nome
    return impronte


# ---------------------------------------------------------------- nome del file

def cognomi(autore):
    """«Winnicott D. W. Rossi M.» → ['Winnicott', 'Rossi']; con «e altri» almeno tre (gli altri senza nome)."""
    testo = (autore or "").replace("- a cura di", " ").replace("-a cura di", " ")
    altri = bool(re.search(r"\be altri\b|\bet al\b", testo))
    testo = re.sub(r"\be altri\b|\bet al\.?", " ", testo)
    risultato, corrente = [], []
    for parola in testo.split():
        if re.fullmatch(r"[A-ZÀ-Ý]\.(?:-?[A-ZÀ-Ý]\.)*", parola):
            if corrente:
                risultato.append(" ".join(corrente))
                corrente = []
        elif parola.lower() not in ("e", "and", "&", ","):
            corrente.append(parola.strip(","))
        elif corrente:
            risultato.append(" ".join(corrente))
            corrente = []
    if corrente:
        risultato.append(" ".join(corrente))
    while altri and risultato and len(risultato) < 3:      # «e altri» vale come «et al.» nel nome del file
        risultato.append("…")
    return risultato


def _frase(titolo):
    """Il titolo per il nome del file: solo la parte prima dei due punti, maiuscola solo all'inizio."""
    t = re.split(r"\s*[:.]\s+", (titolo or "").strip(), maxsplit=1)[0]
    if t.isupper():
        t = t[:1] + t[1:].lower()
    if len(t) > LUNGHEZZA_TITOLO:
        t = t[:LUNGHEZZA_TITOLO].rsplit(" ", 1)[0]
    return t


def nome_file(campi, estensione):
    """«Cognome Anno - Titolo.pdf»; con due autori «A e B», con più di due «A et al.»."""
    cogn = cognomi(campi.get("Autore"))
    chi = cogn[0] if len(cogn) == 1 else f"{cogn[0]} e {cogn[1]}" if len(cogn) == 2 else f"{cogn[0]} et al." if cogn else ""
    anno = re.search(r"\d{4}", campi.get("Data") or "")
    testa = " ".join(x for x in (chi, anno.group(0) if anno else "") if x)
    titolo = _frase(campi.get("Titolo"))
    nome = f"{testa} - {titolo}" if testa and titolo else testa or titolo or "documento"
    nome = unicodedata.normalize("NFC", nome)
    nome = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", nome)
    nome = " ".join(nome.split()).strip(" .")
    return (nome or "documento") + estensione.lower()


def nome_libero(cartella, nome, origine):
    """Il nome con cui il file entra in «documenti» (con _2, _3… se c'è già un altro file con quel nome)."""
    base, est = os.path.splitext(nome)
    candidato, n = nome, 1
    while os.path.exists(os.path.join(cartella, candidato)):
        if _uguali(origine, os.path.join(cartella, candidato)):
            return candidato, True
        n += 1
        candidato = f"{base}_{n}{est}"
    return candidato, False


# ---------------------------------------------------------------- importazione

def colonna_collegamento(conf):
    return next((c for c in conf.extra if conf.tipo(c) == "collegamento"), None)


def colonna_quasi_collegamento(conf):
    """Una colonna aggiunta che dal nome sembra il collegamento al file, ma ha un altro tipo (es. «Testo breve»)."""
    return next((c for c in conf.extra if conf.tipo(c) != "collegamento" and
                 re.search(r"versione elettronica|collegament|link|pdf|file|e-?book|document", c, re.I)), None)


def voce_catalogo(conf, campi, valore_file, estensione):
    libro = C.libro_vuoto(conf.extra)
    for c in CAMPI:
        if c in libro and campi.get(c):
            libro[c] = conf.normalizza(c, campi[c])
    if conf.usa("Posizione"):
        libro["Posizione"] = "Mac"
    if "Formato" in conf.extra:
        libro["Formato"] = FORMATI.get(estensione.lower(), "altro")
    libro[colonna_collegamento(conf)] = valore_file
    if "Argomento" not in conf.extra and campi.get("Argomento"):
        libro["Note 1"] = "Argomento: " + campi["Argomento"]
    return libro


def ha_dati_di_pubblicazione(campi):
    """Vero se la voce è un articolo o un capitolo, o ha rivista, numero o DOI."""
    if any((campi.get(c) or "").strip() for c in ("Rivista", "Volume e numero", "DOI")):
        return True
    return (campi.get("Tipo") or "Libro").strip().lower() not in ("", "libro")


def importa(cat, documenti, voci, sposta=False, aggiunte=None):
    """Mette in biblioteca le voci confermate. Restituisce (importate, errori).

    I file si copiano prima di scrivere il catalogo; gli originali si tolgono solo a catalogo salvato.
    Se fra le voci ci sono articoli e mancano le colonne della pubblicazione (Tipo, Rivista,
    Volume e numero, DOI), si aggiungono; i loro nomi finiscono nella lista «aggiunte».
    """
    if not colonna_collegamento(cat.configurazione()):
        return [], ["Questa biblioteca non ha una colonna di tipo collegamento (per esempio «Versione elettronica»): "
                    "aggiungila in Impostazioni → Colonne, poi importa."]
    if any(os.path.exists(v["percorso"]) and ha_dati_di_pubblicazione(v["proposta"]) for v in voci):
        nuove = cat.aggiungi_colonne_pubblicazione()
        if aggiunte is not None:
            aggiunte.extend(nuove)
    conf = cat.configurazione()
    os.makedirs(documenti, exist_ok=True)
    nuovi, fatte, errori = [], [], []
    for v in voci:
        origine = v["percorso"]
        if not os.path.exists(origine):
            errori.append(f"{v['file']}: non c'è più nella cartella.")
            continue
        est = os.path.splitext(origine)[1]
        try:
            with come_file(origine) as singolo:            # un pacchetto Pages entra come file unico
                nome, gia = nome_libero(documenti, nome_file(v["proposta"], est), singolo)
                if not gia:
                    shutil.copy2(singolo, os.path.join(documenti, nome))
        except OSError as e:
            errori.append(f"{v['file']}: {e.strerror or e}")
            continue
        nuovi.append(voce_catalogo(conf, v["proposta"], f"{CO.CARTELLA_DOCUMENTI}/{nome}", est))
        fatte.append((v, nome))
    if nuovi:
        cat.aggiungi_molti(nuovi, "importazione")
    if sposta:
        for v, _ in fatte:
            try:
                if e_pacchetto(v["percorso"]):
                    shutil.rmtree(v["percorso"])
                else:
                    os.remove(v["percorso"])
            except OSError as e:
                errori.append(f"{v['file']}: importato, ma l'originale non si è potuto togliere ({e.strerror or e}).")
    return fatte, errori


# ---------------------------------------------------------------- completa i documenti già in catalogo

# i campi che si possono riempire (solo se vuoti): autore e titolo restano sempre come sono
DA_COMPLETARE = ["Tipo", "Rivista", "Volume e numero", "DOI", "Editore", "ISBN", "Data"]
_completamenti = {}   # cartella della biblioteca -> {"totale", "fatti", "trovati", "aggiornati", "finito"}


def dati_sicuri(percorso, editori=()):
    """I dati di pubblicazione di un file, solo se riconosciuto con certezza (DOI o ISBN); altrimenti {}."""
    est = os.path.splitext(percorso)[1].lower()
    if est == ".pdf":
        testo = testo_pdf(percorso)[0]
    elif est == ".pages":
        testo = testo_pages(percorso)
    else:
        return {}
    doi = trova_doi(testo)
    if doi:
        try:
            campi = da_crossref(doi)
        except Exception:     # noqa: BLE001 - senza rete: il DOI almeno si conosce
            campi = {"DOI": doi}
        return {c: campi.get(c) or "" for c in DA_COMPLETARE if campi.get(c)}
    isbn = trova_isbn(testo)
    if isbn:
        try:
            campi, _ = R.cerca(isbn, editori)
        except Exception:     # noqa: BLE001
            campi = None
        campi = dict(campi or {}, ISBN=isbn, Tipo="Libro")
        return {c: campi.get(c) or "" for c in DA_COMPLETARE if campi.get(c)}
    return {}


def da_completare(libri, conf, documenti):
    """[(collegamento, percorso del file)] dei documenti in catalogo a cui mancano dati di pubblicazione."""
    colonne_link = [c for c in conf.extra if conf.tipo(c) == "collegamento"]
    vuoti = [c for c in ("Tipo", "Rivista", "DOI") if c in conf.extra]
    risultato, visti = [], set()
    for libro in libri:
        if vuoti and all((libro.get(c) or "").strip() for c in vuoti):
            continue
        for c in colonne_link:
            genere, nome = CO.collegamento(libro.get(c))
            if genere != "documento" or os.path.splitext(nome)[1].lower() not in (".pdf", ".pages"):
                continue
            percorso = os.path.join(documenti, nome)
            if os.path.isfile(percorso) and libro[c] not in visti:
                visti.add(libro[c])
                risultato.append((libro[c], percorso))
                break
    return risultato


def stato_completamento(cartella_bibl):
    return _completamenti.get(cartella_bibl)


def avvia_completamento(cat, cartella_bibl, documenti, editori=()):
    """Rilegge in sottofondo i file già in «documenti» e riempie i dati di pubblicazione che mancano.

    I file non si toccano (né il nome né il contenuto); nel catalogo si scrivono solo campi vuoti.
    Restituisce le colonne aggiunte, o None se c'è già un completamento in corso.
    """
    with _lock:
        attuale = _completamenti.get(cartella_bibl)
        if attuale and not attuale["finito"]:
            return None
        aggiunte = cat.aggiungi_colonne_pubblicazione()
        lista = da_completare(cat.libri(), cat.configurazione(), documenti)
        stato = {"totale": len(lista), "fatti": 0, "trovati": 0, "aggiornati": 0, "finito": False, "errore": ""}
        _completamenti[cartella_bibl] = stato

        def lavora():
            trovati = {}
            try:
                for collegamento, percorso in lista:
                    try:
                        campi = dati_sicuri(percorso, editori)
                    except Exception:     # noqa: BLE001 - un file rovinato non ferma gli altri
                        campi = {}
                    if campi:
                        trovati[collegamento] = campi
                        stato["trovati"] += 1
                    stato["fatti"] += 1
                stato["aggiornati"] = cat.completa_documenti(trovati)
            except Exception as e:     # noqa: BLE001
                stato["errore"] = str(e)
            finally:
                stato["finito"] = True

        t = threading.Thread(target=lavora, daemon=True)
        t.start()
        stato["_thread"] = t
        return aggiunte
