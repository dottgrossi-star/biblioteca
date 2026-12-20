"""Completa dal web i campi vuoti: libri da SBN, articoli da Crossref (cataloghi in rete simulati, dati inventati)."""
import os
import re
import shutil
import urllib.parse

import openpyxl
import pytest

from biblio import catalogo as C
from biblio import completa as CP
from biblio import create_app
from biblio import ricerca_isbn as R
from test_importa import CROSSREF, pdf

QUI = os.path.dirname(__file__)


def breve(bid, titolo, pubblicazione, autore="Fantasia, A.", isbn=None, livello="Monografia"):
    r = {"codiceIdentificativo": bid, "titolo": titolo, "pubblicazione": pubblicazione, "livello": livello,
         "autorePrincipale": autore}
    if isbn:
        r["isbn"] = isbn
    return r


SBN_RICERCA = [
    breve("IT\\ICCU\\X\\1", "Il gioco inventato", None, autore=None, livello="Spoglio"),
    breve("IT\\ICCU\\X\\2", "Il gioco inventato / A. Fantasia ; prefazione di B. Altri", "Roma : Armando, 1974",
          isbn="88-0000-001-5"),
    breve("IT\\ICCU\\X\\3", "Il gioco inventato / A. Fantasia", "Roma : Armando, 1986"),
    breve("IT\\ICCU\\X\\4", "Il gioco inventato / Andrea Fantasia", "Milano : Fabbri, 2010"),
    breve("IT\\ICCU\\X\\5", "Il gioco inventato / Mario Diverso", "Torino : Einaudi, 1990", autore="Diverso, Mario"),
]
SBN_SCHEDE = {"IT\\ICCU\\X\\2": {"codiceIdentificativo": "IT\\ICCU\\X\\2", "autorePrincipale": "Fantasia, A.",
                                 "titolo": "Il gioco inventato / A. Fantasia", "pubblicazione": "Roma : Armando, 1974",
                                 "descrizioneFisica": "XII, 223 p. ; 21 cm", "linguaPubblicazione": "ITALIANO",
                                 "nomi": ["[Autore]  Fantasia, A."]},
              "IT\\ICCU\\X\\4": {"codiceIdentificativo": "IT\\ICCU\\X\\4", "titolo": "Il gioco inventato / Andrea Fantasia",
                                 "pubblicazione": "Milano : Fabbri, 2010", "descrizioneFisica": "263 p. ; 22 cm"}}
CROSSREF_RICERCA = {"message": {"items": [
    dict(CROSSREF["message"], DOI="10.1234/inventato.5"),
    {"type": "journal-article", "title": ["Something else entirely"], "DOI": "10.9/altro",
     "author": [{"family": "Prima"}], "issued": {"date-parts": [[2001]]}},
]}}


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    shutil.copy(os.path.join(QUI, "catalogo_prova.xlsx"), tmp_path / "catalogo.xlsx")
    app = create_app(str(tmp_path))
    app.testing = True
    cat = app.extensions["biblioteche"].catalogo("1")
    cat.applica_modello("articoli")
    cat.aggiungi_colonna("Versione elettronica", "collegamento")
    chiamate = []

    def rete(url):
        chiamate.append(url)
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        if "opacmobilegw/search.json" in url:
            if "gioco inventato" in q.get("any", "").lower():
                return {"briefRecords": SBN_RICERCA}
            return {"briefRecords": []}
        if "opacmobilegw/full.json" in url:
            return SBN_SCHEDE[q["bid"]]
        if "googleapis" in url:
            return {}
        if "api.crossref.org/works?" in url:
            return CROSSREF_RICERCA if "lived time" in q.get("query.bibliographic", "").lower() else {"message": {"items": []}}
        if "api.crossref.org/works/10.1234/inventato.5" in url:
            return CROSSREF
        raise OSError("rete assente")
    monkeypatch.setattr(R, "_get_json", rete)
    monkeypatch.setattr(CP, "PAUSA", 0)
    return app, app.test_client(), cat, tmp_path, chiamate


def voce(cat, **campi):
    libro = C.libro_vuoto(cat.configurazione().extra)
    libro.update(campi)
    return libro


def _cerca(client, cartella, **dati):
    client.post("/completa", data=dict({"azione": "avvia"}, **dati))
    CP._lavori[str(cartella)]["thread"].join(10)
    return CP.leggi_stato(str(cartella))


def _testo(r):
    return " ".join(r.get_data(as_text=True).split())


def test_libri_e_articoli_completati_dal_web(ambiente):
    app, client, cat, cartella, chiamate = ambiente
    cat.aggiungi_molti([
        voce(cat, Autore="Fantasia A.", Titolo="IL GIOCO INVENTATO", Editore="Armando ed. Roma", Data="1974"),
        voce(cat, Autore="Fantasia A.", Titolo="IL GIOCO INVENTATO", Lingua="Italiano", Posizione="Z9"),
        voce(cat, Autore="Nessuno N.", Titolo="UN LIBRO CHE NON ESISTE", Editore="Mio ed.", Data="1950"),
        voce(cat, Autore="Prima A. M. e Seconda B.", Titolo="The lived time: a study", Tipo="Articolo"),
        voce(cat, Autore="Prima A.", Titolo="The lived time", Tipo="Articolo", Data="1980"),
    ], "prova")
    pagina = _testo(client.get("/completa"))
    assert "Cerca in rete" in pagina and "Solo articoli e capitoli" in pagina

    stato = _cerca(client, cartella)
    assert stato["finito"] and stato["fatti"] == stato["totale"]
    per_titolo = {(v["titolo"], v["stato"]): v for v in stato["voci"]}
    sicuro = per_titolo[("IL GIOCO INVENTATO", "sicura")]        # editore e anno: una sola edizione
    assert sicuro["campi"] == {"ISBN": "88-0000-001-5", "Npag": "223", "Lingua": "Italiano"} and sicuro["scelto"]
    edizioni = per_titolo[("IL GIOCO INVENTATO", "edizioni")]    # senza editore né anno: tre edizioni, non quella di Diverso
    assert [e["anno"] for e in edizioni["edizioni"]] == ["1974", "1986", "2010"] and not edizioni["scelto"]
    articolo = per_titolo[("The lived time: a study", "sicura")]
    assert articolo["campi"]["Rivista"] == "Rivista Inventata" and articolo["campi"]["DOI"] == "10.1234/inventato.5"
    assert ("The lived time", "sicura") not in per_titolo                 # anno 1980 diverso: nessuna proposta
    firme = {l["Titolo"] + "|" + (l["Data"] or ""): C.firma_libro(l) for l in cat.libri()}
    assert {firme["UN LIBRO CHE NON ESISTE|1950"], firme["The lived time|1980"]} <= set(stato["cercate"])
    for url in chiamate:                                                   # ai cataloghi solo titolo, autore e anno
        assert "Posizione" not in url and "Z9" not in url

    pagina = _testo(client.get("/completa"))
    assert "3 proposte: 2 sicure" in pagina and "Roma : Armando, 1986" in pagina

    form = {"azione": "scrivi", f"scelto-{sicuro['id']}": "1", f"scelto-{articolo['id']}": "1",
            f"edizione-{edizioni['id']}": "2"}
    r = client.post("/completa", data=form, follow_redirects=True)
    assert "Completate" in _testo(r)
    libri = cat.libri()
    primo = next(l for l in libri if l["Titolo"] == "IL GIOCO INVENTATO" and l["Data"] == "1974")
    assert (primo["ISBN"], primo["Npag"], primo["Editore"]) == ("88-0000-001-5", "223", "Armando ed. Roma")
    secondo = next(l for l in libri if l["Titolo"] == "IL GIOCO INVENTATO" and l["Posizione"] == "Z9")
    assert secondo["Data"] == "2010" and secondo["Editore"].startswith("Fabbri") and secondo["Npag"] == "263"
    assert secondo["Autore"] == "Fantasia A." and secondo["Lingua"] == "Italiano"
    assert CP.leggi_stato(str(cartella))["voci"] == []

    ws = openpyxl.load_workbook(cartella / "catalogo.xlsx")["Catalogo completo"]
    intest = [c.value for c in ws[1]]
    assert intest[:16] == C.COLONNE and intest[16] is None

    # una seconda ricerca non ripropone quello che è già stato cercato o rivisto
    pagina = _testo(client.get("/completa"))
    assert re.search(r"Cerca di nuovo anche le \d+ voci già cercate", pagina)
    stato = _cerca(client, cartella)
    assert not [v for v in stato["voci"] if "GIOCO" in v["titolo"] or "lived" in v["titolo"]]


def test_articolo_dal_doi_scritto_nel_file(ambiente):
    app, client, cat, cartella, chiamate = ambiente
    nome = "Prima e Seconda 2001 - The lived time.pdf"
    pdf(str(cartella / "documenti" / nome), "Journal of Tests. doi: 10.1234/INVENTATO.5. Abstract")
    cat.aggiungi_molti([voce(cat, Autore="Prima A. M.", Titolo="Il tempo vissuto (scritto a mano)", Tipo="Articolo",
                             **{"Versione elettronica": f"documenti/{nome}"})], "prova")
    stato = _cerca(client, cartella, ambito="articoli")
    (v,) = stato["voci"]
    assert v["stato"] == "sicura" and "file" in v["fonte"] and v["campi"]["Rivista"] == "Rivista Inventata"
    client.post("/completa", data={"azione": "scrivi", f"scelto-{v['id']}": "1"})
    fatto = next(l for l in cat.libri() if l["Versione elettronica"] == f"documenti/{nome}")
    assert fatto["Titolo"] == "Il tempo vissuto (scritto a mano)" and fatto["DOI"] == "10.1234/inventato.5"
    assert os.listdir(cartella / "documenti") == [nome]


def test_voce_cambiata_nel_frattempo_non_si_tocca(ambiente):
    app, client, cat, cartella, chiamate = ambiente
    cat.aggiungi_molti([voce(cat, Autore="Fantasia A.", Titolo="IL GIOCO INVENTATO", Editore="Armando ed. Roma",
                             Data="1974")], "prova")
    stato = _cerca(client, cartella, ambito="libri")
    (v,) = stato["voci"]
    libri = cat.libri()
    i = next(i for i, l in enumerate(libri) if l["Titolo"] == "IL GIOCO INVENTATO")
    libri[i]["Npag"] = "999"                                          # corretto a mano intanto
    cat._salva(libri, "prova")
    assert cat.completa_campi([(v["firma"], v["campi"])]) == (0, 1)
    assert next(l for l in cat.libri() if l["Titolo"] == "IL GIOCO INVENTATO")["Npag"] == "999"
