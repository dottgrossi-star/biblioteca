"""Completa dal web i campi vuoti delle voci già in catalogo.

Per ogni voce a cui manca qualcosa (editore, ISBN, anno, pagine per i libri; rivista, volume e numero, DOI per
gli articoli) la Biblioteca cerca nei cataloghi in rete:

- i libri nel Servizio Bibliotecario Nazionale (OPAC SBN) e, se lì non ci sono, in Google Books, per titolo e
  autore; con l'ISBN già scritto, dall'ISBN;
- gli articoli e i capitoli in Crossref: dal DOI se c'è, dal DOI scritto nel file collegato, altrimenti per titolo,
  autore e anno.

Ai cataloghi si mandano solo titolo, autore e anno (o l'ISBN e il DOI). Niente si scrive da solo: le proposte si
rivedono in una pagina e si confermano. Si riempiono solo i campi vuoti; autore e titolo non cambiano mai.
Un libro ha spesso molte edizioni: se editore e anno già scritti non bastano a capire quale, si sceglie dall'elenco.

Lo stato (le proposte da rivedere e le voci già cercate) è in completamento.json, nella cartella della biblioteca.
"""
import difflib
import json
import os
import re
import threading
import time
import urllib.parse

from . import catalogo as C
from . import colonne as CO
from . import importa as I
from . import ricerca_isbn as R

FILE = "completamento.json"
PAUSA = 1.0                     # fra una voce e l'altra: i cataloghi in rete sono un servizio pubblico
MAX_EDIZIONI = 15
CAMPI = {"libri": ["Editore", "ISBN", "Data", "Npag", "Lingua"],
         "articoli": ["Rivista", "Volume e numero", "DOI", "Data"]}
CAMPI["capitoli"] = ["Editore", "Rivista", "Volume e numero", "DOI", "Data"]

_lock = threading.Lock()
_lavori = {}                    # cartella della biblioteca -> {"thread": ..., "ferma": Event}


# ---------------------------------------------------------------- stato

def leggi_stato(cartella):
    try:
        with open(os.path.join(cartella, FILE), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def scrivi_stato(cartella, stato):
    percorso = os.path.join(cartella, FILE)
    tmp = percorso + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(stato, f, ensure_ascii=False)
    os.replace(tmp, percorso)


def in_corso(cartella):
    lavoro = _lavori.get(cartella)
    return bool(lavoro and lavoro["thread"].is_alive())


def ferma(cartella):
    lavoro = _lavori.get(cartella)
    if lavoro:
        lavoro["ferma"].set()


# ---------------------------------------------------------------- quali voci

def genere(libro, conf):
    return CO.genere(libro.get("Tipo")) if CO.per_tipo(conf) else "libri"


def campi_vuoti(libro, conf):
    """I campi che mancano a una voce, fra quelli che si possono cercare per il suo tipo."""
    if not str(libro.get("Titolo") or "").strip():
        return []
    return [c for c in CAMPI[genere(libro, conf)]
            if c in libro and conf.usa(c) and not str(libro.get(c) or "").strip()]


def da_cercare(libri, conf, ambito="tutti", gia_cercate=()):
    """[(indice, libro, campi vuoti)] delle voci da cercare; ambito: tutti, libri o articoli (anche i capitoli)."""
    risultato = []
    for i, libro in enumerate(libri):
        g = genere(libro, conf)
        if ambito == "libri" and g != "libri" or ambito == "articoli" and g == "libri":
            continue
        vuoti = campi_vuoti(libro, conf)
        if vuoti and C.firma_libro(libro) not in gia_cercate:
            risultato.append((i, libro, vuoti))
    return risultato


# ---------------------------------------------------------------- somiglianze

def _norma(s):
    s = C.chiave_ordinamento(s or "")
    return re.sub(r"\s+", " ", re.sub(r"[^\w ]", " ", s)).strip()


def _principale(titolo):
    """Il titolo senza responsabilità («/ D. W. Winnicott») e senza sottotitolo."""
    t = re.split(r"\s+/\s*", titolo or "", maxsplit=1)[0]
    return re.split(r"\s*[:.;]\s+|\s+-\s+", t, maxsplit=1)[0]


def somiglianza(a, b):
    """Da 0 a 1: quanto si somigliano due titoli (interi, o almeno nella parte principale)."""
    intero = difflib.SequenceMatcher(None, _norma(re.split(r"\s+/\s*", a or "")[0]),
                                     _norma(re.split(r"\s+/\s*", b or "")[0])).ratio()
    pa, pb = _norma(_principale(a)), _norma(_principale(b))
    principale = difflib.SequenceMatcher(None, pa, pb).ratio() if len(pa) > 3 and len(pb) > 3 else 0
    return max(intero, principale)


def cognomi(autore):
    return [_norma(c) for c in I.cognomi(re.sub(r"\s*-\s*a cura di.*$", "", autore or "")) if c != "…"]


def stesso_autore(autore_catalogo, testo):
    """True se un cognome dell'autore è nel testo, False se no, None se l'autore non c'è da una delle due parti."""
    nostri = [c for c in cognomi(autore_catalogo) if len(c) > 1]
    testo = _norma(testo)
    if not nostri or not testo:
        return None
    parole = set(testo.split())
    return any(c in parole or (" " in c and c in testo) for c in nostri)


def _anno(s):
    m = re.search(r"(?<!\d)(1[5-9]\d\d|20\d\d)(?!\d)", str(s or ""))
    return m.group(1) if m else None


# ---------------------------------------------------------------- libri

def _editore_citta(pubblicazione):
    m = re.match(r"\s*([^:]*?)\s*:\s*([^;,]+)", pubblicazione or "")
    if not m:
        return None, None
    citta = m.group(1).split(";")[0].strip(" []\\!") or None
    editore = re.sub(r"\s*\[?(stampa\s*|c\s*)?\d{4}.*$", "", m.group(2)).strip(" ,.[]\\") or None
    return editore, citta


def _isbn_catalogo(isbn):
    return re.sub(r"[^\dXx-]", "", isbn or "") or None


ORDINALI = {"primo": 1, "secondo": 2, "terzo": 3, "quarto": 4, "quinto": 5, "sesto": 6, "settimo": 7, "ottavo": 8,
            "nono": 9, "decimo": 10, "undicesimo": 11, "dodicesimo": 12}
ROMANI = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10, "xi": 11, "xii": 12}
VOLUME = re.compile(r"[\s,.:;-]*\b(?:vol(?:ume)?|tomo)\.?\s*(" + "|".join(ORDINALI) + r"|[ivx]+|\d+)\b\.?", re.I)


def volume(titolo):
    """«OPERE VOLUME PRIMO» → ("OPERE", 1); «OPERE VOL. 3: 1898-1906» → ("OPERE", 3); senza volume (titolo, None)."""
    m = VOLUME.search(titolo or "")
    if not m:
        return titolo, None
    n = m.group(1).lower()
    numero = ORDINALI.get(n) or ROMANI.get(n) or (int(n) if n.isdigit() else None)
    return (titolo[:m.start()] + " " + titolo[m.end():]).strip(" ,.:;-"), numero


def _e_volume(titolo_sbn, numero):
    """«1 / Karl Abraham», «3: 1898-1906 / Sigmund Freud»: la scheda SBN di un volume di un'opera."""
    t = re.split(r"\s+/\s*", titolo_sbn or "", maxsplit=1)[0].strip()
    m = re.match(r"(\d+)(?:$|[\s:.])", t)
    return bool(m) and (numero is None or int(m.group(1)) == numero)


def edizioni_sbn(libro):
    """Le edizioni in SBN con titolo e autore della voce (per le opere in più volumi, quelle del volume)."""
    base, numero = volume(libro.get("Titolo"))
    titolo = _principale(base)
    cogn = cognomi(libro.get("Autore"))
    domanda = " ".join([titolo] + cogn[:1])
    ricerca = R._get_json(R.SBN + "search.json?" + urllib.parse.urlencode({"any": domanda, "rows": 40}))
    edizioni = []
    for r in ricerca.get("briefRecords") or []:
        if r.get("livello") != "Monografia" or not r.get("codiceIdentificativo"):
            continue
        if numero:
            if not _e_volume(r.get("titolo"), numero):              # il volume giusto, non l'opera intera
                continue
        elif _e_volume(r.get("titolo"), None) or somiglianza(base, r.get("titolo")) < 0.85:
            continue
        responsabili = " ".join([r.get("autorePrincipale") or "", (r.get("titolo") or "").partition(" / ")[2]]
                                + list(r.get("nomi") or []))
        if stesso_autore(libro.get("Autore"), responsabili) is False:
            continue
        editore, citta = _editore_citta(r.get("pubblicazione"))
        if not (editore or _anno(r.get("pubblicazione")) or r.get("isbn")):
            continue                                     # scheda senza dati di pubblicazione: non aiuta
        edizioni.append({"fonte": "SBN", "bid": r["codiceIdentificativo"], "editore": editore, "citta": citta,
                         "anno": _anno(r.get("pubblicazione")), "isbn": _isbn_catalogo(r.get("isbn")),
                         "descrizione": r.get("pubblicazione") or ""})
    return edizioni


def edizioni_google(libro):
    cogn = cognomi(libro.get("Autore"))
    domanda = f'intitle:"{_principale(libro.get("Titolo"))}"' + (f" inauthor:{cogn[0]}" if cogn else "")
    pazienza, R.pazienza.attiva = getattr(R.pazienza, "attiva", False), False   # Google: senza attese lunghe
    try:
        dati = R._get_json("https://www.googleapis.com/books/v1/volumes?" +
                           urllib.parse.urlencode({"q": domanda, "maxResults": 20}))
    finally:
        R.pazienza.attiva = pazienza
    edizioni = []
    for item in dati.get("items") or []:
        v = item.get("volumeInfo") or {}
        titolo = v.get("title", "") + (": " + v["subtitle"] if v.get("subtitle") else "")
        if somiglianza(libro.get("Titolo"), titolo) < 0.85:
            continue
        if stesso_autore(libro.get("Autore"), " ".join(v.get("authors") or [])) is False:
            continue
        codici = {i.get("type"): i.get("identifier") for i in v.get("industryIdentifiers") or []}
        edizioni.append({"fonte": "Google Books", "editore": v.get("publisher"), "citta": None,
                         "anno": _anno(v.get("publishedDate")), "isbn": codici.get("ISBN_13") or codici.get("ISBN_10"),
                         "pagine": v.get("pageCount"), "lingua": v.get("language"),
                         "descrizione": ", ".join(x for x in (v.get("publisher"), v.get("publishedDate")) if x)})
    return edizioni


def scegli_edizioni(libro, edizioni):
    """Le edizioni compatibili con editore e anno già scritti (se nessuna lo è, tutte)."""
    adatte = edizioni
    anno = _anno(libro.get("Data"))
    if anno:
        adatte = [e for e in adatte if e["anno"] == anno]
    if libro.get("Editore"):
        nostro = R._nucleo_editore(libro["Editore"])

        def stesso(e):
            if not e["editore"]:
                return False
            loro = R._nucleo_editore(e["editore"])
            return bool(R._stesso_editore(loro, nostro, set()) or R._stesso_editore(nostro, loro, set()))
        adatte = [e for e in adatte if stesso(e)]
    return adatte or edizioni


def una_edizione(edizioni):
    """L'edizione, se le schede trovate sono tutte della stessa (stesso anno e un solo ISBN, o nessun ISBN e lo
    stesso editore: le altre schede sono copie della stessa edizione in altre biblioteche). Altrimenti None."""
    if len({e["anno"] for e in edizioni}) != 1:
        return None
    isbn = {(e["isbn"] or "").replace("-", "").upper() for e in edizioni} - {""}
    if len(isbn) == 1:
        return next(e for e in edizioni if e["isbn"])
    if not isbn:
        primo = R._nucleo_editore(edizioni[0]["editore"] or "")
        stesso = all(R._stesso_editore(R._nucleo_editore(e["editore"] or ""), primo, set()) or
                     R._stesso_editore(primo, R._nucleo_editore(e["editore"] or ""), set()) for e in edizioni)
        if primo and stesso:                       # «Riza : Endas», «Riza Endas», «Riza-En das»: la stessa edizione
            return edizioni[0]
    return None


def campi_edizione(ed, editori=()):
    """I campi del catalogo di un'edizione (per SBN si legge la scheda intera: pagine e lingua)."""
    if ed["fonte"] == "SBN" and ed.get("bid"):
        try:
            dati = R.scheda_sbn({"codiceIdentificativo": ed["bid"]})
        except Exception:     # noqa: BLE001 - senza la scheda intera restano i dati brevi
            dati = None
        if dati:
            campi = R.converti(dati, ed.get("isbn") or "", editori)
            campi["ISBN"] = ed.get("isbn")
            return {k: v for k, v in campi.items() if v}
    lingua = (ed.get("lingua") or "").lower()
    campi = {"Editore": R.editore_catalogo(ed.get("editore"), ed.get("citta"), editori),
             "ISBN": ed.get("isbn"), "Data": ed.get("anno"),
             "Npag": str(ed["pagine"]) if ed.get("pagine") else None,
             "Lingua": R.LINGUE.get(lingua, ed.get("lingua") or None)}
    return {k: v for k, v in campi.items() if v}


def cerca_libro(libro, editori=()):
    """Una proposta per un libro: {"stato": sicura|edizioni|niente, "campi", "edizioni", "fonte", "link"}."""
    if libro.get("ISBN"):
        try:
            isbn = R.isbn_valido(libro["ISBN"])
        except R.IsbnNonValido:
            isbn = None
        if isbn:
            campi, info = R.cerca(isbn, editori)
            if campi:
                return {"stato": "sicura", "campi": campi, "fonte": info.get("fonte") + " (dall'ISBN)"}
    edizioni = edizioni_sbn(libro)
    if not edizioni:
        try:
            edizioni = edizioni_google(libro)
        except Exception:     # noqa: BLE001 - Google Books è solo un aiuto: SBN ha già risposto
            edizioni = []
    if not edizioni:
        return {"stato": "niente"}
    adatte = scegli_edizioni(libro, edizioni)
    ed = una_edizione(adatte)
    if ed:
        return {"stato": "sicura", "campi": campi_edizione(ed, editori), "fonte": ed["fonte"],
                "link": _link(ed)}
    adatte.sort(key=lambda e: (e["anno"] or "9999", e["descrizione"]))
    return {"stato": "edizioni", "fonte": adatte[0]["fonte"],
            "edizioni": [dict(e, etichetta=_etichetta(e), link=_link(e)) for e in adatte[:MAX_EDIZIONI]],
            "altre": max(0, len(adatte) - MAX_EDIZIONI)}


def _etichetta(e):
    parti = [e.get("descrizione") or ", ".join(x for x in (e.get("editore"), e.get("anno")) if x)]
    if e.get("isbn"):
        parti.append("ISBN " + e["isbn"])
    return " · ".join(p for p in parti if p)


def _link(e):
    if e.get("fonte") == "SBN" and e.get("bid"):
        return "https://opac.sbn.it/risultati-ricerca-avanzata/-/opac-adv/detail/" + e["bid"].replace("\\", "")
    if e.get("isbn"):
        return "https://books.google.com/books?vid=ISBN" + e["isbn"].replace("-", "")
    return None


# ---------------------------------------------------------------- articoli

def cerca_articolo(libro, documenti=None):
    """Una proposta per un articolo o un capitolo, da Crossref."""
    if libro.get("DOI"):
        try:
            return {"stato": "sicura", "campi": I.da_crossref(libro["DOI"].strip()), "fonte": "Crossref (dal DOI)",
                    "link": "https://doi.org/" + libro["DOI"].strip()}
        except Exception:     # noqa: BLE001 - DOI sbagliato o rete assente: si prova per titolo
            pass
    for valore in libro.values():                           # il DOI scritto nel file collegato
        genere_link, nome = CO.collegamento(valore if isinstance(valore, str) else "")
        if genere_link == "documento" and documenti and os.path.isfile(os.path.join(documenti, nome)):
            campi = I.dati_sicuri(os.path.join(documenti, nome))
            if campi.get("DOI"):
                return {"stato": "sicura", "campi": campi, "fonte": "Crossref (DOI scritto nel file)",
                        "link": "https://doi.org/" + campi["DOI"]}
    domanda = " ".join(x for x in (libro.get("Titolo"), libro.get("Autore"), _anno(libro.get("Data"))) if x)
    dati = R._get_json("https://api.crossref.org/works?" + urllib.parse.urlencode(
        {"query.bibliographic": domanda, "rows": 5}))
    migliore, punti = None, 0
    for m in (dati.get("message") or {}).get("items") or []:
        if m.get("type") not in ("journal-article", "book-chapter", "proceedings-article"):
            continue
        titolo = " ".join(m.get("title") or []) + (": " + m["subtitle"][0] if m.get("subtitle") else "")
        s = somiglianza(libro.get("Titolo"), titolo)
        autori = " ".join(a.get("family", "") for a in m.get("author") or [])
        if s < 0.85 or stesso_autore(libro.get("Autore"), autori) is False:
            continue
        anno = _anno(((m.get("issued") or {}).get("date-parts") or [[None]])[0][0])
        if _anno(libro.get("Data")) and anno and anno != _anno(libro.get("Data")):
            continue
        if s > punti:
            migliore, punti = m, s
    if not migliore:
        return {"stato": "niente"}
    campi = I.da_crossref_scheda(migliore)
    certo = punti >= 0.93 and stesso_autore(libro.get("Autore"), " ".join(
        a.get("family", "") for a in migliore.get("author") or [])) is not False
    return {"stato": "sicura" if certo else "probabile", "campi": campi, "fonte": "Crossref",
            "link": "https://doi.org/" + campi["DOI"] if campi.get("DOI") else None,
            "trovato": campi.get("Titolo")}


# ---------------------------------------------------------------- ricerca in sottofondo

def proposta(libro, conf, editori=(), documenti=None):
    """La proposta per una voce, con i soli campi vuoti che si possono riempire."""
    vuoti = campi_vuoti(libro, conf)
    g = genere(libro, conf)
    p = cerca_libro(libro, editori) if g == "libri" else cerca_articolo(libro, documenti)
    if p.get("campi"):
        p["campi"] = {c: v for c, v in p["campi"].items() if c in vuoti and v}
        if not p["campi"]:
            p["stato"] = "niente"
    if p["stato"] == "edizioni":
        for e in p["edizioni"]:
            e["anteprima"] = {c: v for c, v in campi_edizione(dict(e, bid=None), editori).items() if c in vuoti}
    return p


def avvia(cat, cartella, ambito="tutti", riprova=False, editori=(), documenti=None):
    """Cerca in sottofondo le voci con campi vuoti. False se c'è già una ricerca in corso."""
    with _lock:
        if in_corso(cartella):
            return False
        stato = leggi_stato(cartella)
        cercate = set() if riprova else set(stato.get("cercate") or [])
        conf = cat.configurazione()
        lista = da_cercare(cat.libri(), conf, ambito, cercate)
        stato.update({"ambito": ambito, "totale": len(lista), "fatti": 0, "voci": stato.get("voci") or [],
                      "cercate": sorted(cercate), "errori": 0, "finito": False})
        gia = {v["firma"] for v in stato["voci"]}
        scrivi_stato(cartella, stato)
        segnale = threading.Event()

        def lavora():
            R.pazienza.attiva = True        # «troppe richieste»: si aspetta e si riprova
            try:
                for n, (indice, libro, vuoti) in enumerate(lista, 1):
                    if segnale.is_set():
                        break
                    firma = C.firma_libro(libro)
                    if firma not in gia:
                        try:
                            p = proposta(libro, conf, editori, documenti)
                        except Exception:     # noqa: BLE001 - rete assente o risposta strana: si va avanti
                            p, stato["errori"] = {"stato": "errore"}, stato["errori"] + 1
                        if p["stato"] in ("sicura", "probabile", "edizioni"):
                            stato["prossimo"] = stato.get("prossimo", 0) + 1
                            stato["voci"].append(dict(p, id=stato["prossimo"],
                                                      indice=indice, firma=firma, vuoti=vuoti,
                                                      autore=libro.get("Autore") or "", titolo=libro.get("Titolo") or "",
                                                      genere=genere(libro, conf), scelto=p["stato"] == "sicura"))
                        elif p["stato"] == "niente":
                            stato["cercate"].append(firma)
                    stato["fatti"] = n
                    if n % 5 == 0 or n == len(lista):
                        scrivi_stato(cartella, stato)
                    time.sleep(PAUSA)
            finally:
                stato["finito"] = True
                scrivi_stato(cartella, stato)

        t = threading.Thread(target=lavora, daemon=True)
        _lavori[cartella] = {"thread": t, "ferma": segnale}
        t.start()
        return True


def scrivi(cat, cartella, scelte, editori=()):
    """Scrive le proposte confermate. scelte: {id della voce: None (la proposta) o indice dell'edizione scelta}.

    Restituisce (voci completate, voci cambiate nel frattempo). Tutte le voci riviste non si ripropongono.
    """
    stato = leggi_stato(cartella)
    da_scrivere = []
    for v in stato.get("voci") or []:
        if v["id"] not in scelte:
            continue
        if v["stato"] == "edizioni":
            k = scelte[v["id"]]
            if k is None or not (0 <= k < len(v["edizioni"])):
                continue
            campi = {c: x for c, x in campi_edizione(v["edizioni"][k], editori).items() if c in v["vuoti"]}
        else:
            campi = v.get("campi") or {}
        if campi:
            da_scrivere.append((v["firma"], campi))
    cambiati, saltati = cat.completa_campi(da_scrivere)
    stato["cercate"] = sorted(set(stato.get("cercate") or []) | {v["firma"] for v in stato.get("voci") or []})
    stato["voci"] = []
    scrivi_stato(cartella, stato)
    return cambiati, saltati


def lascia(cartella):
    """Lascia perdere le proposte (le voci viste non si ripropongono, salvo «cerca di nuovo anche quelle»)."""
    stato = leggi_stato(cartella)
    stato["cercate"] = sorted(set(stato.get("cercate") or []) | {v["firma"] for v in stato.get("voci") or []})
    stato["voci"] = []
    scrivi_stato(cartella, stato)
