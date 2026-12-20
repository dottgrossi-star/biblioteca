"""Dal codice a barre (ISBN) ai dati del libro, scritti come nel catalogo.

Fonti, in ordine: il catalogo delle biblioteche italiane (SBN), che conosce quasi tutti i libri
pubblicati in Italia, poi Google Books e Open Library per completare i campi mancanti.
Serve la connessione a internet; senza, si compila il modulo a mano.
"""
import json
import os
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter

from . import catalogo as C

TIMEOUT = 8
LINGUE = {"it": "Italiano", "ita": "Italiano", "en": "English", "eng": "English",
          "fr": "Français", "fre": "Français", "fra": "Français", "es": "Espanol", "spa": "Espanol",
          "de": "Deutsch", "ger": "Deutsch", "deu": "Deutsch",
          "italiano": "Italiano", "inglese": "English", "francese": "Français", "spagnolo": "Espanol",
          "tedesco": "Deutsch"}
PARTICELLE = {"de", "di", "da", "del", "della", "dei", "van", "von", "der", "le", "la", "du", "des", "lo"}


class IsbnNonValido(ValueError):
    pass


def _contesto_ssl():
    if os.environ.get("SSL_CERT_FILE"):               # certificati indicati a mano (reti con proxy)
        return ssl.create_default_context(cafile=os.environ["SSL_CERT_FILE"])
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


# nelle ricerche lunghe in sottofondo (completa.py), se un catalogo risponde «troppe richieste» si aspetta e si riprova
pazienza = threading.local()
ATTESE = (5, 20, 60)


def _get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Biblioteca/1.0"})
    attese = list(ATTESE) if getattr(pazienza, "attiva", False) else []
    while True:
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT, context=_contesto_ssl()) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code not in (429, 503) or not attese:
                raise
            dopo = e.headers.get("Retry-After") if e.headers else None
            time.sleep(min(int(dopo), 120) if dopo and dopo.isdigit() else attese[0])
            attese.pop(0)


# ---------------------------------------------------------------- ISBN

def isbn_valido(codice):
    """ISBN-13 (anche da un ISBN-10 o da un codice a barre EAN 978/979) con cifra di controllo giusta."""
    c = C.solo_cifre_isbn(codice)
    if len(c) == 10:
        if not (c[:9].isdigit() and (c[9].isdigit() or c[9] == "X")):
            raise IsbnNonValido("ISBN di 10 cifre non valido.")
        somma = sum((10 - i) * (10 if x == "X" else int(x)) for i, x in enumerate(c))
        if somma % 11:
            raise IsbnNonValido("La cifra di controllo dell'ISBN non torna: ricontrolla il numero.")
        return C.isbn13(c)
    if len(c) == 13 and c.isdigit():
        if not c.startswith(("978", "979")):
            raise IsbnNonValido("Questo codice a barre non è un ISBN (i libri cominciano con 978 o 979).")
        somma = sum(int(x) * (1 if i % 2 == 0 else 3) for i, x in enumerate(c[:12]))
        if (10 - somma % 10) % 10 != int(c[12]):
            raise IsbnNonValido("La cifra di controllo dell'ISBN non torna: ricontrolla il numero.")
        return c
    raise IsbnNonValido("Un ISBN ha 10 o 13 cifre.")


# ---------------------------------------------------------------- stile del catalogo

def autore_catalogo(nomi):
    """«Donald W. Winnicott» → «Winnicott D. W.»; più autori separati da spazio, oltre tre «e altri»."""
    risultato = []
    for nome in nomi[:3]:
        nome = (nome or "").strip()
        if not nome:
            continue
        if "," in nome:                                   # «Winnicott, Donald W.»
            cognome, nomi_propri = [x.strip() for x in nome.split(",", 1)]
            parole = nomi_propri.split()
        else:
            parole = nome.split()
            if len(parole) == 1:
                risultato.append(parole[0])
                continue
            i = len(parole) - 1
            while i > 1 and parole[i - 1].lower() in PARTICELLE:
                i -= 1
            cognome = " ".join(parole[i:])
            parole = parole[:i]
        iniziali = " ".join(p[0].upper() + "." for p in re.split(r"[\s\-]+", " ".join(parole)) if p and p[0].isalpha())
        cognome = cognome[0].upper() + cognome[1:] if cognome else cognome
        risultato.append((cognome + " " + iniziali).strip())
    testo = " ".join(risultato)
    if len(nomi) > 3:
        testo += " e altri"
    return testo or None


def titolo_catalogo(titolo, sottotitolo=None):
    """Titolo in maiuscolo, sottotitolo dopo i due punti come nel catalogo («LA FORTEZZA VUOTA: L'autismo…»)."""
    if not titolo:
        return None
    t = titolo.strip()
    if not sottotitolo and ":" in t:
        t, sottotitolo = [x.strip() for x in t.split(":", 1)]
    t = t.upper()
    if sottotitolo:
        s = sottotitolo.strip()
        t += ": " + s[:1].upper() + s[1:]
    return t


_PAROLE_EDITORE = r"\b(editore|editori|edizioni|editrice|ed|casa|s\.?p\.?a|s\.?r\.?l|libri|publishing|publishers|press|verlag)\b"


def _nucleo_editore(s):
    s = C.chiave_ordinamento(s)
    s = re.sub(_PAROLE_EDITORE, " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _stesso_editore(nucleo, nucleo_esistente, parole_citta):
    """«Cortina» e «Raffaello Cortina ed. Milano», «Bollati Boringhieri» e «Boringhieri Ed. Torino»,
    «Franco Angeli» e «FrancoAngeli ed. Milano» sono lo stesso editore.
    2 = il nome comincia allo stesso modo, 1 = corrisponde in modo meno diretto, 0 = editore diverso."""
    ne = nucleo_esistente
    if ne.startswith(nucleo) or (len(ne) >= 4 and nucleo.startswith(ne)):
        return 2
    if len(nucleo.replace(" ", "")) < 4 or not ne:
        return 0
    parole = {p for p in nucleo.split() if len(p) > 1}
    esistenti = set(ne.split())
    return int(nucleo.replace(" ", "") in ne.replace(" ", "") or parole <= esistenti
               or esistenti <= parole | parole_citta)


def editore_catalogo(editore, citta, editori_esistenti):
    """Se l'editore è già nel catalogo si usa la forma già scritta: prima quella della stessa città,
    poi quella che comincia allo stesso modo, poi la più frequente."""
    if not editore:
        return None
    nucleo = _nucleo_editore(editore)
    if nucleo:
        parole_citta = set(C.chiave_ordinamento(citta or "").split())
        conta = Counter(e for e in editori_esistenti if e)
        somiglianza = {e: _stesso_editore(nucleo, _nucleo_editore(e), parole_citta) for e in conta}
        candidati = [e for e in conta if somiglianza[e]]
        if candidati:
            return max(candidati, key=lambda e: (bool(parole_citta & set(_nucleo_editore(e).split())),
                                                 somiglianza[e], conta[e], -len(e)))
    editore = re.sub(r"\s+(editore|edizioni|editrice)$", "", editore.strip(), flags=re.I)
    return f"{editore} ed. {citta}" if citta else editore


def _anno(data):
    m = re.search(r"(?<!\d)(1[5-9]\d\d|20\d\d)(?!\d)", data or "")
    return m.group(1) if m else None


# ---------------------------------------------------------------- fonti

SBN = "https://opac.sbn.it/opacmobilegw/"


RUOLI_SBN = ("autore", "curatore", "traduttore")


def _ruoli_sbn(nomi):
    """«[Traduttore]  Ferraresi, Silvio» o «Pezzoni, Franca, curatore e traduttore» → {ruolo: [nomi]}."""
    ruoli = {r: [] for r in RUOLI_SBN}
    for n in nomi or []:
        n = re.sub(r"\s*<[^>]*>", "", n or "").strip()
        m = re.match(r"\[([^\]]+)\]\s*(.+)", n)
        if m:
            nome, funzioni = m.group(2).strip(), m.group(1).lower()
        else:
            parti = [x.strip() for x in n.split(",")]
            if len(parti) > 2 and parti[-1][:1].islower():
                nome, funzioni = ", ".join(parti[:-1]), parti[-1].lower()
            else:
                continue                                    # nome senza ruolo: non si sa chi sia
        funzioni = set(re.split(r"\s*(?:,|\be\b)\s*", funzioni))     # «[Autore dell'introduzione]» non è l'autore
        for r in RUOLI_SBN:
            if r in funzioni and nome not in ruoli[r]:
                ruoli[r].append(nome)
    return ruoli


def _persone(testo):
    """«Enzo Morpurgo e Valeria Egidi» → ["Enzo Morpurgo", "Valeria Egidi"]."""
    testo = re.sub(r"\\?et al\.?!?|\.\.\.|[\[\]\\!]|\b(?:dott|dr|prof|prof\.ssa|dott\.ssa)\.?\s", " ", testo or "")
    persone = []
    for p in re.split(r"\s*(?:,|;|\be\b|\band\b|&)\s*", testo):
        p = p.strip(" .")
        if p[:1].isupper() and p not in persone:              # «Trad. di vari» non è un nome
            persone.append(p)
    return persone


TRADUZIONE = re.compile(r"\s*trad(?:uzione|\.)?\s*(?:italiana\s*)?(?:di|del|della|dei|a cura di|:)?\s+(.+)", re.I)


def _responsabilita_sbn(titolo):
    """Dalla parte dopo « / » del titolo: autori, curatori e traduttori scritti per esteso."""
    ruoli = {r: [] for r in RUOLI_SBN}
    if " / " not in titolo:
        return ruoli
    for i, parte in enumerate(re.split(r"\s*;\s*", titolo.split(" / ", 1)[1])):
        parte = parte.strip(" []")
        if m := TRADUZIONE.match(parte):
            ruoli["traduttore"] += [p for p in _persone(m.group(1)) if p not in ruoli["traduttore"]]
        elif i == 0 and (m := re.match(r"a cura di\s+(.+)", parte, re.I)):
            ruoli["curatore"] += _persone(m.group(1))
        elif i == 0 and parte[:1].isupper() and not re.search(r"\b(di|del|della)\b", parte):
            ruoli["autore"] += _persone(parte)
    return ruoli


def _isbn10(isbn13):
    if not isbn13.startswith("978"):
        return None
    corpo = isbn13[3:12]
    resto = (11 - sum((10 - i) * int(x) for i, x in enumerate(corpo)) % 11) % 11
    return corpo + ("X" if resto == 10 else str(resto))


def da_sbn(isbn):
    """Catalogo del Servizio Bibliotecario Nazionale (OPAC SBN)."""
    schede = []
    # i libri catalogati prima del 2007 spesso sono registrati solo con l'ISBN di 10 cifre
    for codice in (isbn, _isbn10(isbn)):
        if not codice:
            continue
        ricerca = _get_json(SBN + "search.json?" + urllib.parse.urlencode({"isbn": codice}))
        schede = [r for r in ricerca.get("briefRecords") or [] if r.get("codiceIdentificativo")]
        if schede:
            break
    if not schede:
        return None
    return scheda_sbn(schede[0])


def scheda_sbn(breve):
    """Dalla scheda breve di una ricerca SBN: i dati completi (se la scheda intera non arriva, quelli brevi)."""
    try:
        v = _get_json(SBN + "full.json?" + urllib.parse.urlencode({"bid": breve["codiceIdentificativo"]}))
    except Exception:
        v = breve
    titolo_intero = re.sub(r"[*\x88\x89]", "", v.get("titolo") or "")
    titolo = re.split(r"\s+/\s*", titolo_intero, maxsplit=1)[0].strip()
    titolo, _, sottotitolo = (x.strip() for x in titolo.partition(" : "))
    # «Milano : Cortina, 2026», «Milano ; Udine : Mimesis, 2019»: la prima città e il primo editore
    m = re.match(r"\s*([^:]*?)\s*:\s*([^;]+)", v.get("pubblicazione") or "")
    citta, editore = (m.group(1).split(";")[0], m.group(2)) if m else ("", "")
    editore = re.sub(r",?\s*[\[\\]?(c\s*)?\d{4}.*$", "", editore).strip(" ,.[]\\") or None
    citta = citta.strip(" []\\!") or None
    pagine = re.findall(r"(\d+)\s*p\b", v.get("descrizioneFisica") or "")
    # chi ha fatto cosa: prima l'elenco dei nomi con il ruolo, poi la riga del titolo, poi le note
    ruoli = _ruoli_sbn(v.get("nomi"))
    dal_titolo = _responsabilita_sbn(titolo_intero)
    autori = ruoli["autore"] or ([v["autorePrincipale"]] if v.get("autorePrincipale") else dal_titolo["autore"])
    curatori = ruoli["curatore"] or dal_titolo["curatore"]
    traduttori = ruoli["traduttore"] or dal_titolo["traduttore"]
    for nota in v.get("note") or []:
        if not traduttori and (m := TRADUZIONE.match(nota)):
            traduttori = _persone(m.group(1))
    return {
        "autori": autori or curatori,
        "curatela": bool(curatori and not autori),
        "traduttori": traduttori,
        "titolo": titolo or None,
        "sottotitolo": sottotitolo or None,
        "editore": editore,
        "citta": citta,
        "anno": _anno(v.get("pubblicazione")),
        "pagine": pagine[-1] if pagine else None,
        "lingua": (v.get("linguaPubblicazione") or "").lower() or None,
        "copertina": None,
        "fonte": "SBN",
    }


def da_google_books(isbn):
    dati = _get_json("https://www.googleapis.com/books/v1/volumes?q=isbn:" + isbn)
    if not dati.get("items"):
        return None
    v = dati["items"][0].get("volumeInfo", {})
    return {
        "autori": v.get("authors") or [],
        "titolo": v.get("title"),
        "sottotitolo": v.get("subtitle"),
        "editore": v.get("publisher"),
        "citta": None,
        "anno": _anno(v.get("publishedDate")),
        "pagine": v.get("pageCount") or None,
        "lingua": v.get("language"),
        "copertina": (v.get("imageLinks") or {}).get("thumbnail"),
        "fonte": "Google Books",
    }


def da_open_library(isbn):
    chiave = "ISBN:" + isbn
    dati = _get_json("https://openlibrary.org/api/books?" + urllib.parse.urlencode(
        {"bibkeys": chiave, "format": "json", "jscmd": "data"}))
    v = dati.get(chiave)
    if not v:
        return None
    return {
        "autori": [a.get("name") for a in v.get("authors", []) if a.get("name")],
        "titolo": v.get("title"),
        "sottotitolo": v.get("subtitle"),
        "editore": (v.get("publishers") or [{}])[0].get("name"),
        "citta": (v.get("publish_places") or [{}])[0].get("name"),
        "anno": _anno(v.get("publish_date")),
        "pagine": v.get("number_of_pages"),
        "lingua": None,
        "copertina": (v.get("cover") or {}).get("medium"),
        "fonte": "Open Library",
    }


FONTI = [da_sbn, da_google_books, da_open_library]


def unisci(risultati):
    """Il primo risultato comanda; gli altri riempiono i campi vuoti."""
    finale = {}
    fonti = []
    for r in risultati:
        if not r:
            continue
        fonti.append(r["fonte"])
        for k, v in r.items():
            if k != "fonte" and v and not finale.get(k):
                finale[k] = v
    if not fonti:
        return None
    finale["fonte"] = " + ".join(fonti)
    return finale


def cerca(isbn, editori_esistenti=()):
    """Restituisce (campi del catalogo, info) oppure (None, info) se nessuna fonte conosce il libro."""
    isbn = isbn_valido(isbn)
    risultati, errori = [], []
    for fonte in FONTI:
        try:
            risultati.append(fonte(isbn))
        except Exception as e:      # una fonte non raggiungibile non deve fermare le altre
            errori.append(f"{fonte.__name__}: {e}")
    dati = unisci(risultati)
    info = {"isbn": isbn, "errori": errori}
    if not dati:
        return None, info
    info["fonte"] = dati["fonte"]
    info["copertina"] = dati.get("copertina")
    return converti(dati, isbn, editori_esistenti), info


def converti(dati, isbn, editori_esistenti=()):
    lingua = (dati.get("lingua") or "").lower()
    campi = {
        "Autore": autore_catalogo(dati.get("autori") or []),
        "Titolo": titolo_catalogo(dati.get("titolo"), dati.get("sottotitolo")),
        "Editore": editore_catalogo(dati.get("editore"), dati.get("citta"), editori_esistenti),
        "ISBN": isbn,
        "Data": dati.get("anno"),
        "Npag": str(dati["pagine"]) if dati.get("pagine") else None,
        "Lingua": LINGUE.get(lingua, dati.get("lingua") or None),
    }
    if campi["Autore"] and dati.get("curatela"):
        campi["Autore"] += " - a cura di"
    if dati.get("traduttori"):
        campi["Note 2"] = "Traduzione a cura di " + autore_catalogo(dati["traduttori"])
    return {k: v for k, v in campi.items() if v}
