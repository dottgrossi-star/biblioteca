import io
import os
import re
import shutil

import openpyxl
import pytest

from biblio import catalogo as C
from biblio import create_app
from biblio import foto as F
from biblio import ricerca_isbn as R

QUI = os.path.dirname(__file__)
PROVA = os.path.join(QUI, "catalogo_prova.xlsx")


@pytest.fixture
def dati(tmp_path):
    shutil.copy(PROVA, tmp_path / "catalogo.xlsx")
    return tmp_path


@pytest.fixture
def client(dati, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    app = create_app(str(dati))
    app.testing = True
    return app.test_client()


@pytest.fixture
def senza_internet(monkeypatch):
    def finto(url):
        raise OSError("rete assente")
    monkeypatch.setattr(R, "_get_json", finto)


# ---------------------------------------------------------------- regole del catalogo

def test_lettura_e_riscrittura_identiche(dati):
    libri = C.leggi_libri(dati / "catalogo.xlsx")
    C.scrivi_libri(dati / "catalogo.xlsx", [dict(l) for l in libri])
    assert C.leggi_libri(dati / "catalogo.xlsx") == libri


def test_prossimo_inventario_usa_il_numero_piu_alto_e_l_anno():
    libri = [{"Inventario": "12-2012"}, {"Inventario": "1997-2022 / 996-2012"}, {"Inventario": "1788A-2019"},
             {"Inventario": "-2012"}]
    assert C.prossimo_inventario(libri, 2026) == "1998-2026"


def test_ordine_come_nel_foglio():
    assert C.chiave_ordinamento("L'AMORE NON BASTA") < C.chiave_ordinamento("LA FORTEZZA VUOTA")
    assert C.chiave_ordinamento("Ammaniti M.-a cura di") < C.chiave_ordinamento("Ammaniti M. e altri")
    assert C.chiave_ordinamento("Piéron H.") < C.chiave_ordinamento("Pierquin L.")


def test_ricalcolo_titoli_uguali():
    a = dict(C.libro_vuoto(), Autore="Fromm E.", Titolo="AVERE O ESSERE", Data="1976", Inventario="1-2012")
    b = dict(C.libro_vuoto(), Autore="Fromm E.", Titolo="Avere o essere?", Data="2018", Npag="266", Inventario="2-2022")
    c = dict(C.libro_vuoto(), Autore="Rossi M.", Titolo="Altro", Inventario="3-2022")
    C.ricalcola([a, b, c])
    assert a["N. voci con stesso titolo"] == 2 and c["N. voci con stesso titolo"] == 1
    assert a["Tipo relazione"] == C.TIPO_STESSA
    assert b["Altre voci collegate"] == "Fromm E. | 1976 | inv. 1-2012"
    assert a["Altre voci collegate"] == "Fromm E. | 2018 | 266 pp. | inv. 2-2022"
    d = dict(C.libro_vuoto(), Autore="Bianchi G.", Titolo="ALTRO", Inventario="4-2026")
    C.ricalcola([a, b, c, d])
    assert d["Tipo relazione"] == C.TIPO_OMONIMO


def test_aggiunta_mantiene_ordine_e_struttura(dati):
    cat = C.Catalogo(str(dati / "catalogo.xlsx"), str(dati / "copie"))
    prima = cat.libri()
    nuovo = C.pulisci({"Autore": "Fromm E.", "Titolo": "Avere o essere", "Data": "2024",
                       "Inventario": "2038-2026", "Posizione": "C1"})
    pos = cat.aggiungi(nuovo)
    dopo = cat.libri()
    assert len(dopo) == len(prima) + 1
    assert dopo[pos]["Inventario"] == "2038-2026"
    assert [l for i, l in enumerate(dopo) if i != pos][0]["Titolo"] == prima[0]["Titolo"]
    assert dopo[pos - 1]["Autore"] <= "Fromm E." or C.chiave_libro(dopo[pos - 1]) <= C.chiave_libro(nuovo)
    # il titolo ora ha 3 voci, e i fogli di servizio sono aggiornati
    assert dopo[pos]["N. voci con stesso titolo"] == 3
    wb = openpyxl.load_workbook(dati / "catalogo.xlsx")
    n = len(dopo)
    assert wb[C.FOGLIO].tables["CatalogoLibri"].ref == f"A1:P{n + 1}"
    assert wb[C.FOGLIO].cell(n + 1, 17).value.startswith("=IF(AND(")
    assert f"$Q$2:$Q${n + 1}" in wb[C.FOGLIO_RICERCA]["A9"].value
    assert wb[C.FOGLIO_LEGENDA]["B2"].value == n
    assert any(r[1] == "Avere o essere" or r[0] == "AVERE O ESSERE"
               for r in wb[C.FOGLIO_MULTI].iter_rows(min_row=2, values_only=True))
    assert len(os.listdir(dati / "copie")) == 1


def test_modifica_rifiutata_se_il_file_e_cambiato(dati):
    cat = C.Catalogo(str(dati / "catalogo.xlsx"), str(dati / "copie"))
    with pytest.raises(C.CatalogoCambiato):
        cat.modifica(0, "firma-sbagliata", C.pulisci({"Titolo": "X", "Inventario": "1-2026"}))


def test_file_non_valido(tmp_path):
    wb = openpyxl.Workbook()
    wb.active.title = "Foglio1"
    wb.save(tmp_path / "a.xlsx")
    with pytest.raises(C.CatalogoNonValido):
        C.leggi_libri(tmp_path / "a.xlsx")


# ---------------------------------------------------------------- ISBN e stile

def test_isbn():
    assert R.isbn_valido("978-88-04-68989-8") == "9788804689898"
    assert R.isbn_valido("88-7078-338-3") == "9788870783384"
    with pytest.raises(R.IsbnNonValido):
        R.isbn_valido("9788804689899")
    with pytest.raises(R.IsbnNonValido):
        R.isbn_valido("8001234567890")


def test_autore_nello_stile_del_catalogo():
    assert R.autore_catalogo(["Donald W. Winnicott"]) == "Winnicott D. W."
    assert R.autore_catalogo(["Erich Fromm", "Rainer Funk"]) == "Fromm E. Funk R."
    assert R.autore_catalogo(["Franco De Masi"]) == "De Masi F."
    assert R.autore_catalogo(["Freud, Sigmund"]) == "Freud S."
    assert R.autore_catalogo(["A B", "C D", "E F", "G H"]) == "B A. D C. F E. e altri"


def test_titolo_ed_editore():
    assert R.titolo_catalogo("La fortezza vuota", "l'autismo infantile") == "LA FORTEZZA VUOTA: L'autismo infantile"
    esistenti = ["Raffaello Cortina ed. Milano"] * 3 + ["Mondadori ed. Milano", "Arnoldo Mondadori"]
    assert R.editore_catalogo("Raffaello Cortina Editore", None, esistenti) == "Raffaello Cortina ed. Milano"
    assert R.editore_catalogo("Mondadori", None, esistenti) == "Mondadori ed. Milano"
    assert R.editore_catalogo("Nuovo Editore", "Roma", esistenti) == "Nuovo ed. Roma"


def test_cerca_unisce_le_fonti(monkeypatch):
    def finto(url):
        if "googleapis" in url:
            return {"items": [{"volumeInfo": {"title": "Avere o essere?", "authors": ["Erich Fromm"],
                                               "publisher": "Mondadori", "publishedDate": "2018-03-06",
                                               "language": "it"}}]}
        return {"ISBN:9788804689898": {"title": "Avere o essere?", "number_of_pages": 266,
                                       "publish_places": [{"name": "Milano"}]}}
    monkeypatch.setattr(R, "_get_json", finto)
    campi, info = R.cerca("9788804689898", ["Mondadori ed. Milano"])
    assert campi == {"Autore": "Fromm E.", "Titolo": "AVERE O ESSERE?", "Editore": "Mondadori ed. Milano",
                     "ISBN": "9788804689898", "Data": "2018", "Npag": "266", "Lingua": "Italiano"}
    assert info["fonte"] == "Google Books + Open Library"


def test_editori_scritti_in_altro_modo():
    esistenti = (["Raffaello Cortina ed. Milano"] * 5 + ["Renzo Cortina Ed. Pavia", "Cortina Editore",
                 "Boringhieri Ed. Torino", "FrancoAngeli ed. Milano", "Giulio Einaudi ed. Torino"])
    assert R.editore_catalogo("Cortina", "Milano", esistenti) == "Raffaello Cortina ed. Milano"
    assert R.editore_catalogo("R. Cortina", "Milano", esistenti) == "Raffaello Cortina ed. Milano"
    assert R.editore_catalogo("Bollati Boringhieri", "Torino", esistenti) == "Boringhieri Ed. Torino"
    assert R.editore_catalogo("Angeli", "Milano", esistenti) == "FrancoAngeli ed. Milano"
    assert R.editore_catalogo("G. Einaudi", "Torino", esistenti) == "Giulio Einaudi ed. Torino"


# schede vere dell'OPAC SBN (accorciate)
SCHEDE_SBN = {
    "9788832859430": {"codiceIdentificativo": "IT\\ICCU\\VIA\\0672406", "autorePrincipale": "Dehaene, Stanislas",
                      "titolo": "Il rettangolo di Lascaux : e Homo sapiens inventò la geometria / Stanislas Dehaene ; "
                                "[traduzione: Silvio Ferraresi]",
                      "descrizioneFisica": "326 p. : ill. ; 23 cm", "pubblicazione": "Milano : Cortina, 2026",
                      "nomi": ["[Autore]  Dehaene, Stanislas", "[Traduttore]  Ferraresi, Silvio"],
                      "note": [], "linguaPubblicazione": "ITALIANO"},
    "8806113895": {"codiceIdentificativo": "X2", "autorePrincipale": "Caruso, Igor Alexander",
                   "titolo": "\x88La \x89separazione degli amanti : una fenomenologia della morte / Igor A. Caruso",
                   "descrizioneFisica": "XVI, 355 p. ; 22 cm", "pubblicazione": "Torino : G. Einaudi, \\1988!",
                   "nomi": ["[Autore]  Caruso, Igor Alexander"], "note": ["Trad. di Ada Cinato."]},
    "9788870788136": {"codiceIdentificativo": "X3", "autorePrincipale": None,
                      "titolo": "Stati caotici della mente : psicosi, disturbi borderline / a cura di Luigi Rinaldi",
                      "descrizioneFisica": "349 p. ; 22 cm", "pubblicazione": "Milano : R. Cortina, 2003",
                      "nomi": ["Rinaldi, Luigi <1946- >"], "note": []},
    "9788857551999": {"codiceIdentificativo": "X4", "autorePrincipale": "Laplanche, Jean",
                      "titolo": "Sexuale : la sessualità allargata nel senso freudiano / Jean Laplanche ; "
                                "a cura di Alberto Luchetti",
                      "descrizioneFisica": "308 p. ; 21 cm", "pubblicazione": "Milano ; Udine : Mimesis, 2019",
                      "nomi": ["Laplanche, Jean", "Luchetti, Alberto <1954- >"],
                      "note": ["Traduzione di A. Luchetti"]},
    "9788832853469": {"codiceIdentificativo": "X5", "autorePrincipale": "Carone, Nicola",
                      "titolo": "Le famiglie omogenitoriali / Nicola Carone ; prefazione di Roberto Baiocco",
                      "descrizioneFisica": "275 p.", "pubblicazione": "Milano : Raffaello Cortina, 2021",
                      "nomi": ["[Autore]  Carone, Nicola",
                               "[Autore dell'introduzione]  Baiocco, Roberto <1973- >, Autore della prefazione"],
                      "note": []},
}


def finto_sbn(url):
    import urllib.parse as up
    q = dict(up.parse_qsl(up.urlsplit(url).query))
    if "search.json" in url:
        v = SCHEDE_SBN.get(q["isbn"])
        return {"numFound": 1 if v else 0, "briefRecords": [v] if v else []}
    return next(v for v in SCHEDE_SBN.values() if v["codiceIdentificativo"] == q["bid"])


def test_sbn(monkeypatch):
    monkeypatch.setattr(R, "_get_json", finto_sbn)
    esistenti = ["Raffaello Cortina ed. Milano", "Giulio Einaudi ed. Torino", "Mimesis"]
    c = R.converti(R.da_sbn("9788832859430"), "9788832859430", esistenti)
    assert c == {"Autore": "Dehaene S.", "Titolo": "IL RETTANGOLO DI LASCAUX: E Homo sapiens inventò la geometria",
                 "Editore": "Raffaello Cortina ed. Milano", "ISBN": "9788832859430", "Data": "2026",
                 "Npag": "326", "Lingua": "Italiano", "Note 2": "Traduzione a cura di Ferraresi S."}
    # libro vecchio, registrato in SBN solo con l'ISBN di 10 cifre
    c = R.converti(R.da_sbn("9788806113896"), "9788806113896", esistenti)
    assert (c["Autore"], c["Titolo"], c["Editore"], c["Data"], c["Npag"], c["Note 2"]) == (
        "Caruso I. A.", "LA SEPARAZIONE DEGLI AMANTI: Una fenomenologia della morte", "Giulio Einaudi ed. Torino",
        "1988", "355", "Traduzione a cura di Cinato A.")
    c = R.converti(R.da_sbn("9788870788136"), "9788870788136", esistenti)
    assert c["Autore"] == "Rinaldi L. - a cura di" and c["Editore"] == "Raffaello Cortina ed. Milano"
    c = R.converti(R.da_sbn("9788857551999"), "9788857551999", esistenti)
    assert (c["Autore"], c["Editore"], c["Note 2"]) == ("Laplanche J.", "Mimesis", "Traduzione a cura di Luchetti A.")
    c = R.converti(R.da_sbn("9788832853469"), "9788832853469", esistenti)
    assert c["Autore"] == "Carone N." and "Note 2" not in c
    assert R.da_sbn("9780000000002") is None


def test_cerca_parte_da_sbn(monkeypatch):
    def finto(url):
        if "opac.sbn.it" in url:
            return finto_sbn(url)
        raise OSError("Google e Open Library non raggiungibili")
    monkeypatch.setattr(R, "_get_json", finto)
    campi, info = R.cerca("9788832859430", ["Raffaello Cortina ed. Milano"])
    assert campi["Autore"] == "Dehaene S." and info["fonte"] == "SBN"


def test_foto_in_campi():
    d = {"autori": ["Thomas H. Ogden"], "curatela": False, "titolo": "Riscoprire la psicoanalisi",
         "sottotitolo": "", "editore": "CIS", "citta": "Milano", "anno": "2009", "isbn": "",
         "pagine": "", "lingua": "Italiano", "serie": "", "titolo_originale": "Rediscovering Psychoanalysis",
         "dati_originale": "Routledge, London 2009", "traduttore": "Bertolini A."}
    campi = F.in_campi(d, [])
    assert campi["Autore"] == "Ogden T. H."
    assert campi["Titolo"] == "RISCOPRIRE LA PSICOANALISI"
    assert campi["Editore"] == "CIS ed. Milano"
    assert campi["Note 1"] == "Op. orig. Rediscovering Psychoanalysis, Routledge, London 2009"
    assert campi["Note 2"] == "Traduzione a cura di Bertolini A."


# ---------------------------------------------------------------- pagine

def test_elenco_e_modulo(client):
    r = client.get("/")
    assert r.status_code == 200 and "AVERE O ESSERE" in r.get_data(as_text=True)
    r = client.get("/nuovo")
    assert 'value="2038-' in r.get_data(as_text=True)


def test_senza_catalogo_si_va_alle_impostazioni(tmp_path):
    client = create_app(str(tmp_path)).test_client()
    r = client.get("/")
    assert r.status_code == 302 and "/impostazioni" in r.location


def test_carica_il_catalogo(tmp_path):
    client = create_app(str(tmp_path)).test_client()
    with open(PROVA, "rb") as f:
        r = client.post("/carica", data={"file": (f, "catalogo.xlsx")}, follow_redirects=True)
    assert "Catalogo caricato: 41 libri" in r.get_data(as_text=True)


def test_inserimento_completo(client, dati):
    r = client.post("/nuovo", data={"Autore": "Ogden T. H.", "Titolo": "RISCOPRIRE LA PSICOANALISI",
                                    "Inventario": "2038-2026", "Posizione": "D4", "Lingua": "Italiano",
                                    "poi": "altro"})
    assert r.status_code == 302 and "Posizione=D4" in r.location
    libri = C.leggi_libri(dati / "catalogo.xlsx")
    assert any(l["Inventario"] == "2038-2026" and l["Posizione"] == "D4" for l in libri)
    # il modulo successivo propone il numero seguente e la stessa posizione
    testo = client.get(r.location).get_data(as_text=True)
    assert 'value="2039-' in testo and 'value="D4"' in testo


def test_doppione_chiede_conferma(client, dati):
    n = len(C.leggi_libri(dati / "catalogo.xlsx"))
    dati_libro = {"Autore": "Fromm E.", "Titolo": "Avere o essere", "Inventario": "2038-2026", "Posizione": "C1"}
    r = client.post("/nuovo", data=dati_libro)
    assert r.status_code == 200 and "Già in catalogo" in r.get_data(as_text=True)
    assert len(C.leggi_libri(dati / "catalogo.xlsx")) == n
    r = client.post("/nuovo", data=dict(dati_libro, conferma="1"))
    assert r.status_code == 302
    assert len(C.leggi_libri(dati / "catalogo.xlsx")) == n + 1


def test_inventario_facoltativo(client, dati):
    r = client.post("/nuovo", data={"Titolo": "SENZA NUMERO", "Inventario": "", "Posizione": "A1"})
    assert r.status_code == 200 and "Nessun numero di inventario" in r.get_data(as_text=True)
    r = client.post("/nuovo", data={"Titolo": "SENZA NUMERO", "Inventario": "", "Posizione": "A1", "conferma": "1"})
    assert r.status_code == 302
    assert any(l["Titolo"] == "SENZA NUMERO" and not l["Inventario"] for l in C.leggi_libri(dati / "catalogo.xlsx"))
    assert "SENZA NUMERO" in client.get("/controlli").get_data(as_text=True)


def test_inventario_gia_usato_e_un_errore(client):
    r = client.post("/nuovo", data={"Titolo": "X", "Inventario": "2003-2022", "Posizione": "A1", "conferma": "1"})
    assert "è già usato" in r.get_data(as_text=True)


def test_modifica_ed_eliminazione(client, dati):
    libri = C.leggi_libri(dati / "catalogo.xlsx")
    i = next(i for i, l in enumerate(libri) if l["Inventario"] == "2003-2022")
    l = libri[i]
    modulo = {k: v or "" for k, v in l.items() if k not in C.CALCOLATI}
    modulo.update(Posizione="Z9", firma=C.firma_libro(l), azione="salva")
    assert client.post(f"/libro/{i}", data=modulo).status_code == 302
    libri = C.leggi_libri(dati / "catalogo.xlsx")
    assert libri[i]["Posizione"] == "Z9"
    r = client.post(f"/libro/{i}", data={"azione": "elimina", "firma": C.firma_libro(libri[i])})
    assert r.status_code == 302
    assert all(l["Inventario"] != "2003-2022" for l in C.leggi_libri(dati / "catalogo.xlsx"))


def test_api_isbn_senza_internet(client, senza_internet):
    r = client.get("/api/isbn?isbn=9788804689898").get_json()
    assert not r["ok"] and "non rispondono" in r["errore"]
    assert r["doppioni"] and r["doppioni"][0]["motivo"] == "stesso ISBN"


def test_api_isbn_non_valido(client):
    assert "cifre" in client.get("/api/isbn?isbn=123").get_json()["errore"]


def test_api_foto_senza_chiave(client):
    r = client.post("/api/foto", data={"foto": (io.BytesIO(b"x"), "a.jpg", "image/jpeg")}).get_json()
    assert not r["ok"] and "chiave API" in r["errore"]


def test_api_foto_con_risposta(client, monkeypatch, senza_internet):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "prova")
    monkeypatch.setattr(F, "leggi", lambda immagini, chiave: {
        "autori": ["Erich Fromm"], "curatela": False, "titolo": "Avere o essere?", "sottotitolo": "",
        "editore": "Mondadori", "citta": "Milano", "anno": "2018", "isbn": "9788804689898", "pagine": "",
        "lingua": "Italiano", "serie": "", "titolo_originale": "", "dati_originale": "", "traduttore": ""})
    r = client.post("/api/foto", data={"foto": (io.BytesIO(b"x"), "a.jpg", "image/jpeg")}).get_json()
    assert r["ok"] and r["campi"]["Autore"] == "Fromm E." and r["campi"]["Editore"] == "Mondadori ed. Milano"
    assert r["doppioni"]


# ---------------------------------------------------------------- app per iPad e telefoni

def test_pagine_dell_app(client):
    assert "regole.js" in client.get("/app/").get_data(as_text=True)
    sw = client.get("/app/sw.js").get_data(as_text=True)
    assert "/static/app.js?v=" in sw and "/app/" in sw
    assert client.get("/app/manifest.webmanifest").get_json()["start_url"] == "/app/"
    assert client.get("/dispositivi").status_code == 200


def test_sincronizzazione_registra_una_volta_sola(client, dati):
    n = len(C.leggi_libri(dati / "catalogo.xlsx"))
    libro = {"uuid": "abc-1", "Autore": "Ogden T. H.", "Titolo": "RISCOPRIRE LA PSICOANALISI",
             "Inventario": "2038-2026", "Posizione": "D4"}
    r = client.post("/app/sincronizza", json={"libri": [libro]}).get_json()
    assert r["esiti"][0]["stato"] == "registrato" and r["esiti"][0]["inventario"] == "2038-2026"
    assert len(r["copia"]["libri"]) == n + 1 and r["copia"]["prossimo_inventario"].startswith("2039-")
    # la stessa voce inviata di nuovo (risposta persa) non crea un doppione
    r = client.post("/app/sincronizza", json={"libri": [libro]}).get_json()
    assert r["esiti"][0]["stato"] == "registrato"
    assert len(C.leggi_libri(dati / "catalogo.xlsx")) == n + 1


def test_sincronizzazione_numero_gia_usato(client, dati):
    r = client.post("/app/sincronizza", json={"libri": [
        {"uuid": "a", "Titolo": "PRIMO", "Inventario": "2003-2022", "proposto": True},   # proposto dall'app, già usato
        {"uuid": "b", "Titolo": "SECONDO", "Inventario": "2038-2026", "proposto": True},
        {"uuid": "c", "Titolo": "", "Inventario": "2039-2026"},
        {"uuid": "d", "Titolo": "QUARTO", "Inventario": "2037-2024"},                    # scritto a mano, già usato
        {"uuid": "e", "Titolo": "QUINTO", "Inventario": ""},                             # lasciato vuoto
    ]}).get_json()
    e = {x["uuid"]: x for x in r["esiti"]}
    assert e["a"]["inventario"] == "2039-2026" and e["a"]["inventario_richiesto"] == "2003-2022"
    assert e["b"]["inventario"] == "2038-2026"
    assert e["c"]["stato"] == "rifiutato"
    assert e["d"]["stato"] == "registrato" and e["d"]["inventario"] is None and "scritto a mano" in e["d"]["nota"]
    assert e["e"]["stato"] == "registrato" and e["e"]["inventario"] is None
    libri = C.leggi_libri(dati / "catalogo.xlsx")
    inventari = [l["Inventario"] for l in libri if l["Inventario"]]
    assert len(inventari) == len(set(inventari))
    assert {l["Titolo"] for l in libri if not l["Inventario"]} >= {"QUARTO", "QUINTO"}
    assert len(os.listdir(dati / "copie")) == 1     # un solo salvataggio per tutto l'invio


def test_sincronizzazione_vuota_manda_la_copia(client):
    r = client.post("/app/sincronizza", json={}).get_json()
    assert r["esiti"] == [] and r["copia"]["colonne"][0] == "Autore"


def test_certificati(tmp_path):
    import shutil as sh
    if not sh.which("openssl"):
        pytest.skip("openssl non disponibile")
    from biblio import rete
    cert, chiave = rete.prepara_certificati(str(tmp_path))
    assert os.path.exists(cert) and os.path.exists(chiave)
    assert rete.impronta_ca(str(tmp_path))


# ---------------------------------------------------------------- controlli

def _l(inv, titolo="X", data=None, isbn=None, posizione="A1"):
    return dict(C.libro_vuoto(), Inventario=inv, Titolo=titolo, Data=data, ISBN=isbn, Posizione=posizione)


def test_anomalie():
    from biblio import controlli as K
    libri = [_l(f"{n}-2022") for n in range(1, 8)] + [
        _l("8-2002", "ANNO SBAGLIATO"), _l("9-2022"), _l("9-2022", "DOPPIO"), _l("-2012", "SENZA"),
        _l("10-22", "DUE CIFRE"), _l("11-2022 / 41-2023", "DUE COPIE", posizione="B1 / C2"),
        _l("12-2022", "FUTURO", data="2024"), _l("13-2022", "ISBN", isbn="978-88-06-19205"), _l("40-2023")]
    t = K.anomalie(libri)
    assert [v["titolo"] for v in t["anno"]] == ["ANNO SBAGLIATO"]
    assert {v["titolo"] for v in t["ripetuto"]} >= {"X", "DOPPIO"}
    assert [v["titolo"] for v in t["senza_numero"]] == ["SENZA"]
    assert [v["titolo"] for v in t["formato"]] == ["DUE CIFRE"]
    assert [v["titolo"] for v in t["due_copie"]] == ["DUE COPIE"]
    assert [v["titolo"] for v in t["pubblicazione"]] == ["FUTURO"]
    assert "9788806192051" in t["isbn"][0]["dettaglio"]
    assert t["mancanti"][0]["dettaglio"].startswith("dal 14 al 39")


def test_pagina_ed_excel_dei_controlli(client):
    assert client.get("/controlli").status_code == 200
    r = client.get("/controlli.xlsx")
    wb = openpyxl.load_workbook(io.BytesIO(r.data))
    assert wb.sheetnames == ["Da controllare", "Spiegazioni"]


# ---------------------------------------------------------------- aggiornamenti del programma

from biblio import aggiornamento as A  # noqa: E402


def _programma_finto(cartella, versione):
    (cartella / "biblio").mkdir(parents=True, exist_ok=True)
    (cartella / "avvia.py").write_text(f"# {versione}\n")
    (cartella / "biblio" / "__init__.py").write_text(f"# {versione}\n")
    (cartella / "requirements.txt").write_text("")
    (cartella / "Avvia Biblioteca.command").write_text("#!/bin/sh\n")


def test_novita_dai_messaggi():
    c = [{"commit": {"message": "Titolo breve\n\nPrimo paragrafo\nsu due righe.\n\nSecondo.\n\n"
                                "Co-Authored-By: X <x@y>\nClaude-Session: z",
                     "committer": {"date": "2026-12-17T10:00:00Z"}}}]
    assert A._novita(c) == [{"titolo": "Titolo breve", "dettagli": ["Primo paragrafo su due righe.", "Secondo."],
                             "data": "2026-12-17"}]


def test_aggiornamento_da_archivio(tmp_path, monkeypatch):
    programma = tmp_path / "programma"
    _programma_finto(programma, "vecchia")
    dati = programma / "dati"
    dati.mkdir()
    shutil.copy(PROVA, dati / "catalogo.xlsx")
    prima = (dati / "catalogo.xlsx").read_bytes()

    nuova = tmp_path / "nuova" / "dottgrossi-star-biblioteca-abc1234"
    _programma_finto(nuova, "nuova")
    (nuova / "LEGGIMI.txt").write_text("nuovo file")
    archivio = io.BytesIO()
    import zipfile
    with zipfile.ZipFile(archivio, "w") as z:
        for f in nuova.rglob("*"):
            z.write(f, f.relative_to(nuova.parent))
    sha = "a" * 40
    monkeypatch.setattr(A, "scarica", lambda s, repository=A.REPOSITORY: archivio.getvalue())
    monkeypatch.setattr(A, "ultima_versione", lambda installata=None, repository=None: {
        "sha": sha, "ramo": "main", "data": "2026-12-17", "aggiornato": False,
        "novita": [{"titolo": "Ricerca nel catalogo SBN", "dettagli": [], "data": "2026-12-17"}]})

    app = create_app(str(dati))
    app.config.update(CARTELLA_PROGRAMMA=str(programma), AGGIORNA_SUBITO=True, INSTALLA_COMPONENTI=lambda r: None)
    client = app.test_client()
    pagina = client.get("/impostazioni/aggiornamenti?controlla=1").get_data(as_text=True)
    assert "Nuova versione disponibile" in pagina and "Ricerca nel catalogo SBN" in pagina
    assert "aggiornamento</span>" in client.get("/impostazioni").get_data(as_text=True)   # avviso nel menu

    client.post("/impostazioni/aggiornamenti/avvia", data={"sha": sha, "data": "2026-12-17"})
    stato = client.get("/impostazioni/aggiornamenti/stato").get_json()
    assert stato["fase"] == "completato" and stato["installata"] == sha
    assert (programma / "avvia.py").read_text() == "# nuova\n"
    assert (programma / "LEGGIMI.txt").exists()
    assert (programma / "versione_precedente" / "avvia.py").read_text() == "# vecchia\n"
    assert (dati / "catalogo.xlsx").read_bytes() == prima                   # il catalogo non si tocca
    assert any("prima-aggiornamento" in f for f in os.listdir(dati / "copie"))
    assert os.access(programma / "Avvia Biblioteca.command", os.X_OK)


def test_aggiornamento_non_riuscito_lascia_tutto_come_prima(tmp_path):
    programma = tmp_path / "programma"
    _programma_finto(programma, "vecchia")
    (programma / "dati").mkdir()
    nuova = tmp_path / "nuova" / "radice"
    _programma_finto(nuova, "nuova")
    archivio = io.BytesIO()
    import zipfile
    with zipfile.ZipFile(archivio, "w") as z:
        for f in nuova.rglob("*"):
            z.write(f, f.relative_to(nuova.parent))

    def installazione_fallita(requisiti):
        raise A.ErroreAggiornamento("niente internet")
    with pytest.raises(A.ErroreAggiornamento):
        A.applica(archivio.getvalue(), programma / "dati", "b" * 40, "2026-12-17",
                  cartella_programma=programma, installa=installazione_fallita)
    assert (programma / "avvia.py").read_text() == "# vecchia\n"
    assert not (programma / "dati" / "versione.json").exists()


def test_aggiornamento_con_git(tmp_path, monkeypatch):
    import subprocess

    def git(cartella, *a):
        subprocess.run(["git", "-c", "user.name=prova", "-c", "user.email=prova@example.org", *a],
                       cwd=cartella, check=True, capture_output=True)
    origine = tmp_path / "origine"
    _programma_finto(origine, "vecchia")
    git(tmp_path, "init", "-q", "-b", "main", str(origine))
    git(origine, "add", "-A")
    git(origine, "commit", "-q", "-m", "prima")
    copia = tmp_path / "copia"
    git(tmp_path, "clone", "-q", str(origine), str(copia))
    (origine / "avvia.py").write_text("# nuova\n")
    git(origine, "commit", "-q", "-am", "seconda")
    monkeypatch.setattr(A, "URL_GIT", str(origine))

    assert A.con_git(copia)
    vecchia = A.versione_installata(tmp_path, copia)["sha"]
    A.aggiorna_con_git(copia, installa=lambda r: None)
    assert (copia / "avvia.py").read_text() == "# nuova\n"
    assert A.versione_installata(tmp_path, copia)["sha"] != vecchia

    # se l'installazione dei componenti non riesce si torna indietro
    (origine / "avvia.py").write_text("# terza\n")
    git(origine, "commit", "-q", "-am", "terza")

    def fallita(r):
        raise A.ErroreAggiornamento("niente internet")
    with pytest.raises(A.ErroreAggiornamento):
        A.aggiorna_con_git(copia, installa=fallita)
    assert (copia / "avvia.py").read_text() == "# nuova\n"


# ---------------------------------------------------------------- biblioteca nuova

def test_catalogo_vuoto(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    client = create_app(str(tmp_path)).test_client()
    assert "Inizia con un catalogo vuoto" in client.get("/impostazioni").get_data(as_text=True)
    r = client.post("/nuovo-catalogo", data={"nome": "dello studio Rossi"})
    assert r.headers["Location"].endswith("/nuovo")
    assert C.leggi_libri(str(tmp_path / "catalogo.xlsx")) == []
    wb = openpyxl.load_workbook(tmp_path / "catalogo.xlsx")
    assert wb["Legenda"]["A1"].value == "Catalogo dello studio Rossi – guida alla consultazione"
    assert "VERIFICA" not in wb.sheetnames
    anno = __import__("datetime").date.today().year
    assert f'value="1-{anno}"' in client.get("/nuovo").get_data(as_text=True)
    assert client.get("/controlli").status_code == 200
    assert client.get("/").status_code == 200

    for titolo in ("Primo libro", "Secondo libro"):
        client.post("/nuovo", data={"Titolo": titolo, "Autore": "Rossi M.", "Inventario": "", "conferma": "1"})
    libri = C.leggi_libri(str(tmp_path / "catalogo.xlsx"))
    assert [l["Titolo"] for l in libri] == ["Primo libro", "Secondo libro"]
    wb = openpyxl.load_workbook(tmp_path / "catalogo.xlsx")
    assert wb["Catalogo completo"].tables["CatalogoLibri"].ref == "A1:P3"
    assert wb["Legenda"]["B2"].value == 2
    # non si crea un secondo catalogo sopra a quello esistente
    client.post("/nuovo-catalogo", data={"nome": "x"})
    assert len(C.leggi_libri(str(tmp_path / "catalogo.xlsx"))) == 2


def test_vista_in_excel(client):
    import json as _json
    pagina = client.get("/").get_data(as_text=True)
    assert 'id="dati-catalogo"' in pagina and "AVERE O ESSERE" in pagina
    r = client.post("/vista.xlsx", data={"colonne": _json.dumps(["Inventario", "Titolo", "Inesistente"]),
                                         "righe": _json.dumps([3, 0, 999]), "descrizione": "Ordinato per prova"})
    ws = openpyxl.load_workbook(io.BytesIO(r.data)).active
    righe = list(ws.iter_rows(values_only=True))
    assert righe[1][0] == "Ordinato per prova"
    assert righe[2] == ("Inventario", "Titolo")
    libri = C.leggi_libri(PROVA)
    assert righe[3] == (libri[3]["Inventario"], libri[3]["Titolo"])
    assert righe[4] == (libri[0]["Inventario"], libri[0]["Titolo"])
    assert len(righe) == 5


# ---------------------------------------------------------------- più biblioteche

def test_piu_biblioteche(client, dati):
    # all'inizio una sola biblioteca: nessuna scelta nel menu
    assert "scelta-biblioteca" not in client.get("/").get_data(as_text=True)
    r = client.post("/biblioteche/aggiungi", data={"nome": "Biblioteca di casa"})
    assert r.headers["Location"].endswith("/impostazioni")
    pagina = client.get("/impostazioni").get_data(as_text=True)
    assert "Inizia con un catalogo vuoto" in pagina and "Biblioteca di casa" in pagina
    assert client.get("/").status_code == 302                         # senza catalogo si va alle impostazioni
    client.post("/nuovo-catalogo", data={"nome": "di casa"})
    anno = __import__("datetime").date.today().year
    assert f'value="1-{anno}"' in client.get("/nuovo").get_data(as_text=True)   # numerazione propria
    client.post("/nuovo", data={"Titolo": "Libro di casa", "Inventario": f"1-{anno}", "conferma": "1"})
    assert (dati / "biblioteche" / "2" / "catalogo.xlsx").exists()
    assert [l["Titolo"] for l in C.leggi_libri(str(dati / "biblioteche" / "2" / "catalogo.xlsx"))] == ["Libro di casa"]

    # la prima biblioteca non è cambiata
    prima = C.leggi_libri(str(dati / "catalogo.xlsx"))
    assert len(prima) == 41 and all(l["Titolo"] != "Libro di casa" for l in prima)
    pagina = client.get("/").get_data(as_text=True)
    assert "scelta-biblioteca" in pagina and "Libro di casa" in pagina and "AVERE O ESSERE" not in pagina
    client.get("/biblioteca/1")
    pagina = client.get("/").get_data(as_text=True)
    assert "AVERE O ESSERE" in pagina and "Libro di casa" not in pagina

    # nomi doppi e limite di tre
    client.post("/biblioteche/aggiungi", data={"nome": "biblioteca di casa"})
    assert len(client.application.extensions["biblioteche"].elenco()) == 2
    client.post("/biblioteche/aggiungi", data={"nome": "Terza"})
    client.post("/biblioteche/aggiungi", data={"nome": "Quarta"})
    assert [b["nome"] for b in client.application.extensions["biblioteche"].elenco()] == [
        "Biblioteca", "Biblioteca di casa", "Terza"]

    client.post("/biblioteche/1/rinomina", data={"nome": "Studio"})
    assert client.application.extensions["biblioteche"].trova("1")["nome"] == "Studio"

    # togliere una biblioteca non cancella i suoi file
    client.get("/biblioteca/2")
    client.post("/biblioteche/2/archivia")
    assert [b["id"] for b in client.application.extensions["biblioteche"].elenco()] == ["1", "3"]
    archiviate = list((dati / "biblioteche_archiviate").iterdir())
    assert len(archiviate) == 1 and (archiviate[0] / "catalogo.xlsx").exists()
    assert "AVERE O ESSERE" in client.get("/").get_data(as_text=True)          # si torna alla prima
    client.post("/biblioteche/1/archivia")
    assert client.application.extensions["biblioteche"].trova("1")


def test_sincronizzazione_con_piu_biblioteche(client, dati):
    client.post("/biblioteche/aggiungi", data={"nome": "Casa"})
    client.post("/biblioteche/aggiungi", data={"nome": "Terza"})          # senza catalogo
    client.post("/nuovo-catalogo", data={})                                 # (la Terza è quella in uso)
    client.get("/biblioteca/2")
    client.post("/nuovo-catalogo", data={})
    # la Terza ora ha un catalogo: la tolgo e ne creo un'altra senza catalogo
    client.post("/biblioteche/3/archivia")
    client.post("/biblioteche/aggiungi", data={"nome": "Vuota"})
    anno = __import__("datetime").date.today().year
    r = client.post("/app/sincronizza", json={"versione": 5, "biblioteche": {
        "1": [{"uuid": "a1", "Titolo": "Nello studio", "Inventario": "2038-2026", "proposto": True}],
        "2": [{"uuid": "b1", "Titolo": "A casa", "Inventario": f"1-{anno}", "proposto": True}],
        "3": [{"uuid": "c1", "Titolo": "Senza catalogo"}],
        "9": [{"uuid": "z1", "Titolo": "Biblioteca sparita"}]}}).get_json()
    per_id = {b["id"]: b for b in r["biblioteche"]}
    assert per_id["1"]["nome"] == "Biblioteca" and per_id["2"]["nome"] == "Casa" and per_id["3"]["nome"] == "Vuota"
    assert per_id["1"]["esiti"][0]["stato"] == "registrato"
    assert per_id["2"]["esiti"][0]["stato"] == "registrato"
    assert per_id["3"]["esiti"][0]["stato"] == "rifiutato" and per_id["3"]["copia"] is None
    assert per_id["9"]["esiti"][0]["stato"] == "rifiutato" and per_id["9"]["nome"] is None
    assert any(riga[1] == "Nello studio" for riga in per_id["1"]["copia"]["libri"])
    assert [riga[1] for riga in per_id["2"]["copia"]["libri"]] == ["A casa"]
    assert per_id["2"]["copia"]["prossimo_inventario"] == f"2-{anno}"
    assert "Nello studio" in [l["Titolo"] for l in C.leggi_libri(str(dati / "catalogo.xlsx"))]
    assert [l["Titolo"] for l in C.leggi_libri(str(dati / "biblioteche" / "2" / "catalogo.xlsx"))] == ["A casa"]

    # l'app della versione precedente manda solo «libri»: vanno nella prima biblioteca
    r = client.post("/app/sincronizza", json={"libri": [{"uuid": "v4", "Titolo": "Dalla vecchia app"}]}).get_json()
    assert r["esiti"][0]["stato"] == "registrato" and r["copia"]["libri"]
    assert "Dalla vecchia app" in [l["Titolo"] for l in C.leggi_libri(str(dati / "catalogo.xlsx"))]

    # l'ISBN cercato dall'app usa la biblioteca indicata (doppioni nella biblioteca giusta)
    client.get("/biblioteca/1")
    assert client.get("/api/isbn?isbn=123&biblioteca=2").get_json()["ok"] is False


# ---------------------------------------------------------------- colonne di ciascuna biblioteca

def test_colonne_aggiunte_nel_file_excel(dati):
    cat = C.Catalogo(str(dati / "catalogo.xlsx"), str(dati / "copie"))
    prima = cat.libri()
    assert cat.aggiungi_colonna("Argomento", "testo") == "Argomento"
    cat.aggiungi_colonna("Valutazione", "valutazione")
    cat.aggiungi_colonna("Tipo", "elenco", "Libro, Articolo,libro")
    with pytest.raises(Exception):
        cat.aggiungi_colonna("autore", "testo")                     # nome già usato
    with pytest.raises(Exception):
        cat.aggiungi_colonna("Vuoto", "elenco", "")
    conf = cat.configurazione()
    assert conf.extra == ["Argomento", "Valutazione", "Tipo"] and conf.valori("Tipo") == ["Libro", "Articolo"]
    ws = openpyxl.load_workbook(dati / "catalogo.xlsx")["Catalogo completo"]
    assert [ws.cell(1, k).value for k in (16, 17, 18, 19, 20)] == [
        "Altre voci collegate", None, "Argomento", "Valutazione", "Tipo"]
    assert ws.tables["CatalogoLibri"].ref.startswith("A1:P")

    libro = C.pulisci({"Titolo": "Lutto e melanconia", "Autore": "Freud S.", "Argomento": "lutto",
                       "Valutazione": "★★★★", "Tipo": "Articolo"}, conf)
    assert libro["Valutazione"] == "4"
    cat.aggiungi(libro)
    ws = openpyxl.load_workbook(dati / "catalogo.xlsx")["Catalogo completo"]
    riga = next(r for r in ws.iter_rows(min_row=2) if r[1].value == "Lutto e melanconia")
    assert riga[17].value == "lutto" and riga[18].value == 4 and riga[19].value == "Articolo"
    assert riga[16].value.startswith("=IF(")                       # la colonna di appoggio resta
    libri = cat.libri()
    assert len(libri) == len(prima) + 1
    # i libri di prima sono come prima
    assert [{k: l[k] for k in C.COLONNE if k not in C.CALCOLATI} for l in libri if l["Titolo"] != "Lutto e melanconia"] \
        == [{k: l[k] for k in C.COLONNE if k not in C.CALCOLATI} for l in prima]

    # rinominare una colonna aggiunta cambia anche l'intestazione nel file, i dati restano
    cat.modifica_colonna("Argomento", "Tema")
    ws = openpyxl.load_workbook(dati / "catalogo.xlsx")["Catalogo completo"]
    assert ws.cell(1, 18).value == "Tema"
    assert next(l for l in cat.libri() if l["Titolo"] == "Lutto e melanconia")["Tema"] == "lutto"
    assert cat.configurazione().extra == ["Tema", "Valutazione", "Tipo"]

    # una colonna compilata non si toglie; una vuota sì
    with pytest.raises(Exception):
        cat.togli_colonna("Tema")
    cat.aggiungi_colonna("Da togliere", "data")
    cat.togli_colonna("Da togliere")
    ws = openpyxl.load_workbook(dati / "catalogo.xlsx")["Catalogo completo"]
    assert [ws.cell(1, k).value for k in (18, 19, 20, 21)] == ["Tema", "Valutazione", "Tipo", None]
    assert cat.configurazione().extra == ["Tema", "Valutazione", "Tipo"]


def test_colonna_aggiunta_a_mano_in_excel(dati):
    wb = openpyxl.load_workbook(dati / "catalogo.xlsx")
    ws = wb["Catalogo completo"]
    ws.cell(1, 18, "Prestato a")
    ws.cell(2, 18, "Dott. Rossi")
    titolo = ws.cell(2, 2).value
    wb.save(dati / "catalogo.xlsx")
    cat = C.Catalogo(str(dati / "catalogo.xlsx"), str(dati / "copie"))
    assert cat.configurazione().extra == ["Prestato a"]
    cat.aggiungi(C.pulisci({"Titolo": "Nuovo"}, cat.configurazione()))
    libro = next(l for l in cat.libri() if l["Titolo"] == titolo)
    assert libro["Prestato a"] == "Dott. Rossi"


def test_colonne_nascoste_e_rinominate(client, dati):
    pagina = client.get("/impostazioni/colonne").get_data(as_text=True)
    assert "Colonne" in pagina and 'name="nome-Posizione"' in pagina
    visibili = [c for c in C.COLONNE if c not in ("Inventario", "Note 1", "Dispnbl")]
    client.post("/impostazioni/colonne", data={"azione": "vista", "nome-Posizione": "Scaffale",
                                               "nome-Data": "Anno", "visibile": visibili + ["Autore"]})
    conf = client.application.extensions["biblioteche"].catalogo("1").configurazione()
    assert conf.nascoste == ["Inventario", "Note 1", "Dispnbl"] and conf.nome("Posizione") == "Scaffale"
    assert "Data" not in conf.nomi                                  # «Anno» è già il nome predefinito
    # le colonne obbligatorie non si nascondono
    client.post("/impostazioni/colonne", data={"azione": "vista", "visibile": ["Titolo"]})
    conf = client.application.extensions["biblioteche"].catalogo("1").configurazione()
    assert "Autore" in conf.visibili and "Npag" in conf.visibili and "Posizione" not in conf.visibili
    client.post("/impostazioni/colonne", data={"azione": "vista", "nome-Posizione": "Scaffale",
                                               "visibile": visibili})

    pagina = client.get("/nuovo").get_data(as_text=True)
    assert 'name="Inventario"' not in pagina and 'name="Note 1"' not in pagina and "Scaffale" in pagina
    elenco = client.get("/").get_data(as_text=True)
    assert '"Scaffale"' in elenco and '"Note 1"' not in elenco

    # modificando un libro le colonne nascoste tengono il loro valore
    libri = C.leggi_libri(str(dati / "catalogo.xlsx"))
    i = next(k for k, l in enumerate(libri) if l["Note 1"] and l["Inventario"])
    vecchio = libri[i]
    dati_modulo = {c: vecchio[c] or "" for c in conf.campi_modulo()}
    dati_modulo.update(firma=C.firma_libro(vecchio), azione="salva", Npag="999", conferma="1")
    r = client.post(f"/libro/{i}", data=dati_modulo)
    assert r.status_code == 302
    nuovo = C.leggi_libri(str(dati / "catalogo.xlsx"))[i]
    assert nuovo["Npag"] == "999" and nuovo["Note 1"] == vecchio["Note 1"] and nuovo["Inventario"] == vecchio["Inventario"]

    # senza inventario: nessun avviso sul numero, controlli solo sugli ISBN
    r = client.post("/nuovo", data={"Titolo": "Senza numero", "Autore": "Prova A.", "Posizione": "A1"})
    assert r.status_code == 302
    assert "inventario" not in client.get(r.headers["Location"]).get_data(as_text=True).split("Salvato", 1)[1][:80]
    pagina = client.get("/controlli").get_data(as_text=True)
    assert "Senza numero di inventario" not in pagina and "non usa i numeri di inventario" in pagina


def test_biblioteca_personale(client, dati):
    client.post("/biblioteche/aggiungi", data={"nome": "Casa", "modello": "personale"})
    client.post("/nuovo-catalogo", data={"nome": "di casa"})
    cartella = dati / "biblioteche" / "2"
    ws = openpyxl.load_workbook(cartella / "catalogo.xlsx")["Catalogo completo"]
    assert ws.cell(1, 18).value == "Tipo" and "Versione elettronica" in [c.value for c in ws[1]]

    pagina = client.get("/nuovo").get_data(as_text=True)
    assert 'name="Inventario"' not in pagina and "Dove si trova" in pagina
    assert 'name="Letto"' in pagina and 'name="Versione elettronica__file"' in pagina and "Capitolo di libro" in pagina
    r = client.post("/nuovo", data={
        "Titolo": "Lutto e melanconia", "Autore": "Freud S.", "Tipo": "Articolo", "Rivista": "Int. Z. Psychoanal.",
        "Letto": "sì", "Valutazione": "5", "Sinossi / tema": "Il lavoro del lutto.", "Posizione": "iPad",
        "Versione elettronica__file": (io.BytesIO(b"%PDF-1.4 prova"), "Freud - Lutto e melanconia.pdf")},
        content_type="multipart/form-data")
    assert r.status_code == 302
    libro = C.leggi_libri(str(cartella / "catalogo.xlsx"))[0]
    assert libro["Tipo"] == "Articolo" and libro["Letto"] == "sì" and libro["Inventario"] is None
    assert libro["Versione elettronica"] == "documenti/Freud_-_Lutto_e_melanconia.pdf"
    assert (cartella / "documenti" / "Freud_-_Lutto_e_melanconia.pdf").read_bytes() == b"%PDF-1.4 prova"
    assert client.get("/documenti/Freud_-_Lutto_e_melanconia.pdf").data == b"%PDF-1.4 prova"
    assert client.get("/documenti/../catalogo.xlsx").status_code == 404
    ws = openpyxl.load_workbook(cartella / "catalogo.xlsx")["Catalogo completo"]
    cella = ws.cell(2, [c.value for c in ws[1]].index("Versione elettronica") + 1)
    assert cella.hyperlink and cella.hyperlink.target == "documenti/Freud_-_Lutto_e_melanconia.pdf"

    # un altro file non è un documento
    client.post("/nuovo", data={"Titolo": "Altro", "Versione elettronica__file": (io.BytesIO(b"x"), "prova.exe")},
                content_type="multipart/form-data")
    assert not (cartella / "documenti" / "prova.exe").exists()

    # l'app riceve le colonne della biblioteca e può mandare i campi in più
    r = client.post("/app/sincronizza", json={"versione": 6, "biblioteche": {
        "2": [{"uuid": "p1", "Titolo": "Dal telefono", "Letto": "no", "Argomento": "sogni"}]}}).get_json()
    casa = next(b for b in r["biblioteche"] if b["id"] == "2")
    assert casa["copia"]["prossimo_inventario"] is None
    modulo = [d["c"] for d in casa["copia"]["modulo"]]
    assert "Inventario" not in modulo and "Letto" in modulo and "Tipo relazione" not in modulo
    assert "Argomento" in casa["copia"]["colonne"]
    libro = next(l for l in C.leggi_libri(str(cartella / "catalogo.xlsx")) if l["Titolo"] == "Dal telefono")
    assert libro["Letto"] == "no" and libro["Argomento"] == "sogni"
    studio = next(b for b in r["biblioteche"] if b["id"] == "1")
    assert "Inventario" in [d["c"] for d in studio["copia"]["modulo"]] and "Letto" not in studio["copia"]["colonne"]

    # la prima biblioteca non ha le colonne della seconda
    ws = openpyxl.load_workbook(dati / "catalogo.xlsx")["Catalogo completo"]
    assert ws.max_column == 17

    # vista scaricata con i nomi scelti
    r = client.post("/vista.xlsx", data={"colonne": '["Titolo", "Posizione", "Letto"]', "righe": "[0]",
                                         "descrizione": ""})
    ws = openpyxl.load_workbook(io.BytesIO(r.data)).active
    assert [c.value for c in ws[3]] == ["Titolo", "Dove si trova", "Letto"]


def test_modello_su_biblioteca_esistente(client, dati):
    client.post("/impostazioni/colonne", data={"azione": "modello", "modello": "personale"})
    cat = client.application.extensions["biblioteche"].catalogo("1")
    conf = cat.configurazione()
    assert "Argomento" in conf.extra and not conf.usa("Inventario")
    assert len(cat.libri()) == 41
    # si rimette l'inventario
    client.post("/impostazioni/colonne", data={"azione": "vista", "visibile": conf.visibili + ["Inventario"],
                                               **{"nome-" + c: c for c in conf.extra}})
    assert cat.configurazione().usa("Inventario")
    assert cat.configurazione().extra == conf.extra


def test_pagina_dispositivi_dal_mac_mostra_il_codice_qr(client, dati):
    client.application.config["RETE"] = {"http": ["http://mac-studio.local:8100/", "http://192.168.1.20:8100/"],
                                         "https": []}
    (dati / "certificati").mkdir()
    pagina = client.get("/dispositivi").get_data(as_text=True)
    assert "http://192.168.1.20:8100/dispositivi" in pagina and "<svg" in pagina and "GitHub" in pagina
    # aperta dal telefono non serve il codice
    pagina = client.get("/dispositivi", base_url="http://192.168.1.20:8100").get_data(as_text=True)
    assert "<svg" not in pagina


# ---------------------------------------------------------------- più libri insieme

def test_eliminare_piu_libri(client, dati):
    libri = C.leggi_libri(str(dati / "catalogo.xlsx"))
    scelti = [[0, C.firma_libro(libri[0])], [5, C.firma_libro(libri[5])]]
    r = client.post("/libri/elimina", data={"scelti": __import__("json").dumps(scelti)})
    assert r.status_code == 302
    dopo = C.leggi_libri(str(dati / "catalogo.xlsx"))
    assert len(dopo) == 39 and libri[0]["Titolo"] not in [l["Titolo"] for l in dopo]
    assert "Eliminati 2 libri" in client.get("/").get_data(as_text=True)
    # firma vecchia: non si elimina niente
    client.post("/libri/elimina", data={"scelti": __import__("json").dumps([[0, "vecchia"]])})
    assert len(C.leggi_libri(str(dati / "catalogo.xlsx"))) == 39


def test_spostare_libri_in_altra_biblioteca(client, dati):
    import json
    cat1 = client.application.extensions["biblioteche"].catalogo("1")
    cat1.aggiungi_colonna("Argomento", "testo")
    cat1.aggiungi_colonna("Versione elettronica", "collegamento")
    (dati / "documenti").mkdir()
    (dati / "documenti" / "libro.pdf").write_bytes(b"%PDF prova")
    libri = cat1.libri()
    libri[1]["Argomento"] = "sogni"
    libri[1]["Versione elettronica"] = "documenti/libro.pdf"
    C.scrivi_libri(str(dati / "catalogo.xlsx"), libri, configurazione=cat1.configurazione())
    libri = cat1.libri()

    client.post("/biblioteche/aggiungi", data={"nome": "Casa"})
    client.post("/nuovo-catalogo", data={})
    anno = __import__("datetime").date.today().year
    client.post("/nuovo", data={"Titolo": "Già a casa", "Inventario": libri[2]["Inventario"], "conferma": "1"})
    client.get("/biblioteca/1")
    pagina = client.get("/").get_data(as_text=True)
    assert "Sposta in" in pagina and ">Casa</option>" in pagina

    scelti = [[i, C.firma_libro(libri[i])] for i in (1, 2, 3)]
    r = client.post("/libri/sposta", data={"scelti": json.dumps(scelti), "destinazione": "2", "inventario": "tieni"})
    assert r.status_code == 302
    messaggio = client.get("/").get_data(as_text=True)
    assert "Spostati 3 libri" in messaggio and "Argomento" in messaggio and "senza numero" in messaggio
    restano = C.leggi_libri(str(dati / "catalogo.xlsx"))
    assert len(restano) == 38
    casa_cat = client.application.extensions["biblioteche"].catalogo("2")
    casa = {l["Titolo"]: l for l in casa_cat.libri()}
    assert len(casa) == 4
    l1 = casa[libri[1]["Titolo"]]
    assert l1["Argomento"] == "sogni" and l1["Inventario"] == libri[1]["Inventario"]
    assert l1["Versione elettronica"] == "documenti/libro.pdf"
    assert (dati / "biblioteche" / "2" / "documenti" / "libro.pdf").read_bytes() == b"%PDF prova"
    assert casa[libri[2]["Titolo"]]["Inventario"] is None                     # numero già usato a casa
    assert casa_cat.configurazione().tipo("Versione elettronica") == "collegamento"
    assert "Argomento" in casa_cat.configurazione().vista_predefinita()          # subito nella tabella
    # il file originale resta con il suo nome (la Cartella Clinica e l'iPad lo cercano così)
    assert (dati / "documenti" / "libro.pdf").read_bytes() == b"%PDF prova"

    # di nuovo indietro, con numeri nuovi della biblioteca di arrivo
    client.get("/biblioteca/2")
    casa_libri = casa_cat.libri()
    k = next(i for i, l in enumerate(casa_libri) if l["Titolo"] == libri[3]["Titolo"])
    client.post("/libri/sposta", data={"scelti": json.dumps([[k, C.firma_libro(casa_libri[k])]]),
                                       "destinazione": "1", "inventario": "nuovi"})
    tornato = next(l for l in C.leggi_libri(str(dati / "catalogo.xlsx")) if l["Titolo"] == libri[3]["Titolo"])
    assert tornato["Inventario"] == C.prossimo_inventario(restano)


def test_colonne_nel_catalogo_seguono_le_impostazioni(client, dati):
    import json
    client.post("/impostazioni/colonne", data={"azione": "modello", "modello": "personale"})
    client.post("/impostazioni/colonne", data={"azione": "aggiungi", "nome": "Formato", "tipo": "elenco",
                                               "valori": "cartaceo, pdf, ebook"})
    vista = json.loads((dati / "colonne.json").read_text())["vista"]
    assert vista[-1] == "Formato"                                   # una colonna nuova compare subito
    pagina = client.get("/").get_data(as_text=True)
    assert '"Formato"' in pagina.split('"predefinite":')[1].split("]")[0]
    # «Nel catalogo» nelle Impostazioni decide le colonne della tabella
    tutte = ["Autore", "Titolo", "Editore", "ISBN", "Data", "Lingua", "Npag", "Posizione", "Tipo", "Formato", "Letto"]
    client.post("/impostazioni/colonne", data={"azione": "vista", "visibile": tutte,
                                               "vista": ["Autore", "Titolo", "Posizione", "Formato", "Letto", "Lingua"]})
    vista = json.loads((dati / "colonne.json").read_text())["vista"]
    assert vista == ["Autore", "Titolo", "Letto", "Formato", "Posizione", "Lingua"]   # quelle di prima, poi le nuove
    assert "Argomento" in json.loads((dati / "colonne.json").read_text())["nascoste"]


def test_libri_e_articoli_scheda_e_linguette(client, dati):
    """Con la colonna «Tipo» la scheda mostra i campi del tipo scelto e il catalogo ha le linguette;
    il file Excel resta com'era (stesse colonne, stessi nomi)."""
    import json
    from biblio import colonne as CO
    pagina = client.get("/nuovo").get_data(as_text=True)
    assert "data-per" not in pagina                                # senza «Tipo» tutto come prima
    assert '"per_tipo": false' in client.get("/").get_data(as_text=True)

    client.post("/impostazioni/colonne", data={"azione": "modello", "modello": "articoli"})
    assert [CO.genere(t) for t in ("", "Libro", "Articolo", "Capitolo di libro")] == \
        ["libri", "libri", "articoli", "capitoli"]
    pagina = client.get("/nuovo").get_data(as_text=True)
    assert re.search(r'<label class="campo[^"]*" data-per="libri">\s*<span>Editore', pagina)
    assert re.search(r'<label class="campo[^"]*" data-per="articoli">\s*<span>Rivista', pagina)
    assert re.search(r'data-per="libri">\s*<span>Inventario', pagina) and "data-proposto=" in pagina
    assert 'data-per' not in re.search(r'<label class="campo[^"]*"[^>]*>\s*<span>Autore', pagina).group(0)
    assert "per_tipo.js" in pagina

    html = client.get("/").get_data(as_text=True)
    d = json.loads(re.search(r'<script id="dati-catalogo" type="application/json">(.*?)</script>', html, re.S).group(1))
    assert d["per_tipo"] is True
    assert "Rivista" in d["predefinite_articoli"] and "Editore" not in d["predefinite_articoli"]
    assert "Inventario" not in d["predefinite_articoli"]
    assert "Editore" in d["predefinite_libri"] and "Rivista" not in d["predefinite_libri"]
    assert "Tipo" not in d["predefinite_libri"]
    ws = openpyxl.load_workbook(dati / "catalogo.xlsx")["Catalogo completo"]
    intest = [c.value for c in ws[1]]
    assert intest[:16] == C.COLONNE and intest[17:21] == ["Tipo", "Rivista", "Volume e numero", "DOI"]

    # l'app per iPad e telefoni riceve gli stessi campi (il modulo della copia del catalogo)
    cat = client.application.extensions["biblioteche"].catalogo("1")
    per = {m["c"]: m.get("per") for m in CO.campi_del_modulo(cat.configurazione())}
    assert per["Rivista"] == "articoli" and per["Editore"] == "libri" and per["Autore"] is None


def test_cambiare_tipo_a_piu_voci(client, dati):
    import json
    client.post("/impostazioni/colonne", data={"azione": "modello", "modello": "articoli"})
    cat = client.application.extensions["biblioteche"].catalogo("1")
    libri = cat.libri()
    scelti = [[i, C.firma_libro(libri[i])] for i in (2, 5)]
    pagina = client.get("/").get_data(as_text=True)
    assert 'id="modulo-tipo"' in pagina and "<option>Capitolo di libro</option>" in pagina

    r = client.post("/libri/tipo", data={"scelti": json.dumps(scelti), "tipo": "Articolo"}, follow_redirects=True)
    assert "Diventati 2: «Articolo»" in r.get_data(as_text=True)
    dopo = cat.libri()
    assert [dopo[i]["Tipo"] for i in (2, 5)] == ["Articolo", "Articolo"]
    assert all(dopo[i][c] == libri[i][c] for i in (2, 5) for c in libri[i] if c != "Tipo")   # il resto non cambia
    assert dopo[3]["Tipo"] in (None, "")

    # una voce cambiata nel frattempo: nessuna si tocca
    vecchie = [[2, C.firma_libro(libri[2])], [5, C.firma_libro(dopo[5])]]
    r = client.post("/libri/tipo", data={"scelti": json.dumps(vecchie), "tipo": "Libro"}, follow_redirects=True)
    assert "Nessuna voce è stata cambiata" in r.get_data(as_text=True)
    assert cat.libri()[5]["Tipo"] == "Articolo"
    # di nuovo libro
    r = client.post("/libri/tipo", data={"scelti": json.dumps([[5, C.firma_libro(dopo[5])]]), "tipo": "Libro"},
                    follow_redirects=True)
    assert cat.libri()[5]["Tipo"] == "Libro" and "Diventato «Libro»" in r.get_data(as_text=True)
    ws = openpyxl.load_workbook(dati / "catalogo.xlsx")["Catalogo completo"]
    assert [c.value for c in ws[1]][:16] == C.COLONNE


def test_senza_colonna_tipo_niente_cambia_tipo(client):
    assert 'id="modulo-tipo"' not in client.get("/").get_data(as_text=True)
