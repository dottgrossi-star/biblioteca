"""Colonne di ciascuna biblioteca: quali si vedono, con che nome, e quali colonne in più ha.

Le 16 colonne del catalogo di partenza restano sempre nel file Excel (il programma ne ha bisogno), ma
in ogni biblioteca si possono nascondere quelle che non servono e cambiarne il nome sullo schermo.
Autore, Titolo, Editore, ISBN, Anno, Lingua e Pagine non si possono nascondere.

Le colonne aggiunte stanno nel file Excel dopo quelle di sempre (dalla colonna R in poi), con il loro
nome nella prima riga. Ogni colonna aggiunta ha un tipo, che decide come si compila:
testo, testo lungo, sì/no, valutazione da 1 a 5, scelta da un elenco, data, numero, collegamento
(un indirizzo internet o un file PDF/ePub salvato nella cartella della biblioteca).

La configurazione è in colonne.json, nella cartella della biblioteca. Una colonna che c'è nel file
Excel ma non nella configurazione (per esempio aggiunta a mano in Excel) si mostra come testo.
"""
import json
import os
import re

from . import catalogo as C

FILE = "colonne.json"
OBBLIGATORIE = ["Autore", "Titolo", "Editore", "ISBN", "Data", "Lingua", "Npag"]
NOMI_PREDEFINITI = {"Data": "Anno", "Npag": "Pagine", "Dispnbl": "Disponibilità",
                    "N. voci con stesso titolo": "Voci con lo stesso titolo"}
TIPI = {
    "testo": "Testo breve",
    "testo_lungo": "Testo lungo (sinossi, appunti…)",
    "si_no": "Sì / no",
    "valutazione": "Valutazione da 1 a 5",
    "elenco": "Scelta da un elenco",
    "data": "Data",
    "numero": "Numero",
    "collegamento": "Collegamento (indirizzo internet o file PDF/ePub)",
}
VISTA_PREDEFINITA = ["Autore", "Titolo", "Editore", "Data", "Posizione", "Inventario"]
CARTELLA_DOCUMENTI = "documenti"
ESTENSIONI_DOCUMENTI = {".pdf", ".epub", ".mobi", ".azw", ".azw3", ".djvu", ".doc", ".docx", ".pages", ".rtf", ".txt",
                        ".odt", ".html", ".htm", ".md"}

MODELLI = {
    "studio": {
        "titolo": "Come la biblioteca dello studio",
        "spiegazione": "le colonne di sempre, con numero di inventario e posizione sullo scaffale",
        "configurazione": {},
    },
    "articoli": {
        "titolo": "Libri e articoli",
        "spiegazione": "le colonne di sempre, in più tipo (libro, articolo, capitolo), rivista, volume e numero e DOI, "
                       "per i dati di pubblicazione degli articoli",
        "configurazione": {"aggiunte": [
            {"nome": "Tipo", "tipo": "elenco", "valori": ["Libro", "Articolo", "Capitolo di libro"]},
            {"nome": "Rivista", "tipo": "testo"},
            {"nome": "Volume e numero", "tipo": "testo"},
            {"nome": "DOI", "tipo": "testo"},
        ]},
    },
    "personale": {
        "titolo": "Biblioteca personale (libri e articoli)",
        "spiegazione": "senza numero di inventario; in più tipo (libro, articolo, capitolo), rivista, volume e "
                       "numero, DOI, argomento, letto sì/no, valutazione, sinossi/tema e il collegamento alla "
                       "versione elettronica (PDF, ePub o indirizzo internet)",
        "configurazione": {
            "nascoste": ["Inventario", "Dispnbl", "Tipo relazione"],
            "nomi": {"Posizione": "Dove si trova"},
            "aggiunte": [
                {"nome": "Tipo", "tipo": "elenco", "valori": ["Libro", "Articolo", "Capitolo di libro"]},
                {"nome": "Rivista", "tipo": "testo"},
                {"nome": "Volume e numero", "tipo": "testo"},
                {"nome": "DOI", "tipo": "testo"},
                {"nome": "Argomento", "tipo": "testo"},
                {"nome": "Letto", "tipo": "si_no"},
                {"nome": "Valutazione", "tipo": "valutazione"},
                {"nome": "Sinossi / tema", "tipo": "testo_lungo"},
                {"nome": "Versione elettronica", "tipo": "collegamento"},
            ],
            "vista": ["Autore", "Titolo", "Data", "Tipo", "Argomento", "Letto", "Valutazione"],
        },
    },
}


# le colonne dei dati di pubblicazione (con questi nomi le legge anche Cartella Clinica)
PUBBLICAZIONE = ["Tipo", "Rivista", "Volume e numero", "DOI"]

# campi che riguardano solo i libri o solo gli articoli: nella scheda si mostrano secondo il «Tipo»
# (i capitoli di libro li hanno tutti; un campo già compilato si vede sempre)
PER_TIPO = {"Editore": "libri", "ISBN": "libri", "Npag": "libri", "Serie": "libri", "Inventario": "libri",
            "Rivista": "articoli", "Volume e numero": "articoli", "DOI": "articoli"}


def genere(tipo):
    """«libri», «articoli» o «capitoli» dal valore della colonna Tipo (vuoto vale libro)."""
    t = (tipo or "").strip().lower()
    if not t or t.startswith("libr"):
        return "libri"
    if "capitol" in t:
        return "capitoli"
    return "articoli"


class ErroreColonne(ValueError):
    pass


def leggi(cartella):
    try:
        with open(os.path.join(cartella, FILE), encoding="utf-8") as f:
            dati = json.load(f)
        return dati if isinstance(dati, dict) else {}
    except (OSError, ValueError):
        return {}


def scrivi(cartella, dati):
    os.makedirs(cartella, exist_ok=True)
    percorso = os.path.join(cartella, FILE)
    tmp = percorso + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dati, f, ensure_ascii=False, indent=1)
    os.replace(tmp, percorso)


def nome_valido(nome, esistenti, vecchio=None):
    """Il nome di una colonna aggiunta: diverso dalle colonne di sempre e dalle altre aggiunte."""
    nome = " ".join((nome or "").split())[:40]
    if not nome:
        raise ErroreColonne("Scrivi il nome della colonna.")
    if nome.startswith("="):
        raise ErroreColonne("Il nome non può cominciare con «=».")
    occupati = {c.casefold() for c in C.COLONNE} | {n.casefold() for n in NOMI_PREDEFINITI.values()}
    occupati |= {c.casefold() for c in esistenti if c != vecchio}
    if nome.casefold() in occupati:
        raise ErroreColonne(f"C'è già una colonna che si chiama «{nome}».")
    return nome


def valori_elenco(testo):
    if isinstance(testo, list):
        voci = testo
    else:
        voci = re.split(r"[,;\n]", testo or "")
    visti, ris = set(), []
    for v in voci:
        v = " ".join(str(v).split())[:60]
        if v and v.casefold() not in visti:
            visti.add(v.casefold())
            ris.append(v)
    return ris


class Configurazione:
    """Le colonne di una biblioteca, da colonne.json e dalle intestazioni in più del file Excel."""

    def __init__(self, dati=None, extra_nel_file=()):
        dati = dati or {}
        self.dati = dati
        self.aggiunte = []
        visti = set()
        for a in dati.get("aggiunte") or []:
            if isinstance(a, dict) and a.get("nome") and a["nome"] not in visti and a["nome"] not in C.COLONNE:
                tipo = a.get("tipo") if a.get("tipo") in TIPI else "testo"
                voce = {"nome": a["nome"], "tipo": tipo}
                if tipo == "elenco":
                    voce["valori"] = valori_elenco(a.get("valori"))
                self.aggiunte.append(voce)
                visti.add(a["nome"])
        for nome in extra_nel_file:                       # colonne aggiunte a mano nel file Excel
            if nome not in visti and nome not in C.COLONNE:
                self.aggiunte.append({"nome": nome, "tipo": "testo"})
                visti.add(nome)
        self._tipi = {a["nome"]: a for a in self.aggiunte}
        self.extra = [a["nome"] for a in self.aggiunte]
        self.tutte = C.COLONNE + self.extra
        self.nascoste = [c for c in dati.get("nascoste") or [] if c in self.tutte and c not in OBBLIGATORIE]
        self.nomi = {c: " ".join(str(n).split())[:40] for c, n in (dati.get("nomi") or {}).items()
                     if c in self.tutte and str(n).strip()}
        self.visibili = [c for c in self.tutte if c not in self.nascoste]

    # ------------------------------------------------------------ domande
    def usa(self, c):
        return c in self.visibili

    def nome(self, c):
        return self.nomi.get(c) or NOMI_PREDEFINITI.get(c) or c

    def tipo(self, c):
        if c in self._tipi:
            return self._tipi[c]["tipo"]
        return "testo_lungo" if c in ("Note 1", "Note 2") else "testo"

    def valori(self, c):
        return self._tipi.get(c, {}).get("valori") or []

    def campi_modulo(self):
        """Le colonne che si compilano (quelle calcolate dal programma no)."""
        return [c for c in self.visibili if c not in C.CALCOLATI]

    def vista_predefinita(self):
        scelta = [c for c in self.dati.get("vista") or [] if c in self.visibili]
        return scelta or [c for c in VISTA_PREDEFINITA if c in self.visibili]

    def descrizione(self):
        """Tutto quello che serve alle pagine e all'app per mostrare e compilare le colonne."""
        return [{"c": c, "nome": self.nome(c), "tipo": self.tipo(c), "valori": self.valori(c),
                 "visibile": c in self.visibili, "obbligatoria": c in OBBLIGATORIE,
                 "aggiunta": c in self.extra, "calcolata": c in C.CALCOLATI}
                for c in self.tutte]

    # ------------------------------------------------------------ valori
    def normalizza(self, c, valore):
        """Il valore come va scritto nel catalogo, secondo il tipo della colonna."""
        v = C._testo(valore)
        if v is None:
            return None
        tipo = self.tipo(c)
        if tipo == "si_no":
            p = v.casefold()
            if p in ("si", "sì", "s", "yes", "y", "true", "1", "x", "vero"):
                return "sì"
            if p in ("no", "n", "false", "0", "falso"):
                return "no"
        if tipo == "valutazione":
            m = re.fullmatch(r"\s*(\d)(?:[.,]0)?\s*(?:/\s*5)?\s*", v)
            if m and 1 <= int(m.group(1)) <= 5:
                return m.group(1)
            stelle = v.count("★")
            if stelle:
                return str(min(stelle, 5))
        return v

    def valore_per_excel(self, c, valore):
        if valore is not None and self.tipo(c) in ("valutazione", "numero") and re.fullmatch(r"\d{1,9}", str(valore)):
            return int(valore)
        return valore


# l'ordine dei campi nel modulo: prima i dati del libro, poi le colonne aggiunte, in fondo note e testi lunghi
ORDINE_MODULO = ["Autore", "Titolo", "Editore", "ISBN", "Data", "Npag", "Lingua", "Serie", "Posizione",
                 "Inventario", "Dispnbl"]
IN_FONDO = ["Note 1", "Note 2", "Tipo relazione"]
SPIEGAZIONI = {"Note 1": "es. «Op. orig. …»", "Note 2": "es. «Traduzione a cura di …»",
               "Tipo relazione": "titoli uguali"}
CON_SUGGERIMENTI = ["Editore", "Posizione", "Lingua", "Serie", "Dispnbl"]


def campi_del_modulo(conf):
    campi = conf.campi_modulo()
    extra = [c for c in campi if c in conf.extra]
    brevi = [c for c in extra if conf.tipo(c) not in ("testo_lungo", "collegamento")]
    lunghi = [c for c in extra if c not in brevi]
    base = ORDINE_MODULO
    if per_tipo(conf):
        # il «Tipo» subito dopo l'editore, con i dati della rivista: decide quali campi si vedono
        pubbl = [c for c in PUBBLICAZIONE if c in extra]
        brevi = [c for c in brevi if c not in pubbl]
        i = base.index("Editore") + 1
        base = base[:i] + pubbl + base[i:]
    ordine = [c for c in base if c in campi] + brevi + lunghi + [c for c in IN_FONDO if c in campi]
    risultato = []
    for c in ordine:
        nome = conf.nome(c)
        if c in SPIEGAZIONI and nome == c:
            nome += f" ({SPIEGAZIONI[c]})"
        elif c in NOMI_PREDEFINITI and nome == NOMI_PREDEFINITI[c]:
            nome += f" ({c})"
        largo = c in ("Autore", "Titolo", "Editore") or conf.tipo(c) in ("testo_lungo", "collegamento") \
            or c in IN_FONDO
        risultato.append({"c": c, "etichetta": nome, "tipo": "relazione" if c == "Tipo relazione" else conf.tipo(c),
                          "per": PER_TIPO.get(c) if per_tipo(conf) else None,
                          "valori": conf.valori(c),
                          "classe": "largo" if largo else ("importante" if c in ("Posizione", "Inventario") else "")})
    return risultato


def per_tipo(conf):
    """Vero se la biblioteca distingue libri e articoli: ha la colonna «Tipo» (in uso)."""
    return "Tipo" in conf.extra and conf.usa("Tipo")


def vista_per_genere(conf, quale):
    """Le colonne di base della linguetta «Libri» o «Articoli» del catalogo, dalla vista della biblioteca."""
    base = conf.vista_predefinita()
    if quale == "libri":
        return [c for c in base if PER_TIPO.get(c) != "articoli" and c != "Tipo"]
    vista = [c for c in base if PER_TIPO.get(c) != "libri" and c != "N. voci con stesso titolo"]
    dopo = "Data" if "Data" in vista else "Titolo"
    for c in reversed(["Rivista", "Volume e numero"]):
        if c in conf.visibili and c not in vista:
            vista.insert(vista.index(dopo) + 1 if dopo in vista else len(vista), c)
    link = next((c for c in conf.extra if conf.tipo(c) == "collegamento" and conf.usa(c)), None)
    if link and link not in vista:
        vista.append(link)
    return vista


def modello(nome):
    return json.loads(json.dumps(MODELLI[nome]["configurazione"]))


def unisci_modello(dati, nome):
    """Aggiunge a una configurazione le colonne e le impostazioni di un modello, senza togliere niente."""
    nuovo = json.loads(json.dumps(dati or {}))
    m = modello(nome)
    nomi_aggiunte = {a.get("nome") for a in nuovo.get("aggiunte") or []}
    nuovo["aggiunte"] = (nuovo.get("aggiunte") or []) + [a for a in m.get("aggiunte", [])
                                                          if a["nome"] not in nomi_aggiunte]
    nuovo["nascoste"] = sorted(set(nuovo.get("nascoste") or []) | set(m.get("nascoste", [])))
    nuovo["nomi"] = dict(m.get("nomi", {}), **(nuovo.get("nomi") or {}))
    if m.get("vista") and not nuovo.get("vista"):
        nuovo["vista"] = m["vista"]
    return nuovo


def collegamento(valore):
    """('url', indirizzo) o ('documento', nome del file) o (None, testo) per un valore di tipo collegamento."""
    v = (valore or "").strip()
    if re.match(r"(?i)^(https?|kindle|ibooks|zotero)://", v):
        return "url", v
    if re.match(r"(?i)^www\.", v):
        return "url", "https://" + v
    if re.match(r"(?i)^10\.\d{4,}/\S+$", v):
        return "url", "https://doi.org/" + v
    if v.startswith(CARTELLA_DOCUMENTI + "/"):
        return "documento", v[len(CARTELLA_DOCUMENTI) + 1:]
    return None, v
