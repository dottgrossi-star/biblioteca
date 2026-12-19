"""Importa una cartella di PDF: riconoscimento, revisione, nomi dei file, catalogo (dati inventati)."""
import os
import shutil

import pytest

from biblio import catalogo as C
from biblio import create_app
from biblio import importa as I
from biblio import ricerca_isbn as R

QUI = os.path.dirname(__file__)


def pdf(percorso, testo="", titolo=None, autore=None):
    """Un PDF minimo con una riga di testo (e, se servono, titolo e autore interni)."""
    from pypdf import PdfReader, PdfWriter
    flusso = f"BT /F1 10 Tf 40 700 Td ({testo}) Tj ET".encode("latin-1")
    oggetti = [b"<< /Type /Catalog /Pages 2 0 R >>",
               b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
               b"/Resources << /Font << /F1 5 0 R >> >> >>",
               b"<< /Length %d >>\nstream\n" % len(flusso) + flusso + b"\nendstream",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    dati, posizioni = b"%PDF-1.4\n", []
    for n, o in enumerate(oggetti, 1):
        posizioni.append(len(dati))
        dati += b"%d 0 obj\n" % n + o + b"\nendobj\n"
    xref = len(dati)
    dati += b"xref\n0 %d\n0000000000 65535 f \n" % (len(oggetti) + 1)
    dati += b"".join(b"%010d 00000 n \n" % p for p in posizioni)
    dati += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(oggetti) + 1, xref)
    os.makedirs(os.path.dirname(percorso), exist_ok=True)
    with open(percorso, "wb") as f:
        f.write(dati)
    if titolo or autore:
        w = PdfWriter(clone_from=PdfReader(percorso))
        w.add_metadata({"/Title": titolo or "", "/Author": autore or ""})
        with open(percorso, "wb") as f:
            w.write(f)


CROSSREF = {"message": {"type": "journal-article", "title": ["The lived time: a study"], "container-title": ["Rivista Inventata"],
                        "author": [{"family": "Prima", "given": "Anna Maria"}, {"family": "Seconda", "given": "Bea"}],
                        "issued": {"date-parts": [[2001, 5]]}, "volume": "12", "issue": "3", "page": "45-67"}}


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    dati = tmp_path / "dati"
    dati.mkdir()
    shutil.copy(os.path.join(QUI, "catalogo_prova.xlsx"), dati / "catalogo.xlsx")
    app = create_app(str(dati))
    app.testing = True
    app.extensions["biblioteche"].catalogo("1").applica_modello("personale")
    chiamate = []

    def rete(url):
        chiamate.append(url)
        if "crossref" in url and "10.1234/inventato.5" in url:
            return CROSSREF
        raise OSError("rete assente")
    monkeypatch.setattr(R, "_get_json", rete)
    sorgente = tmp_path / "APPROFONDIMENTI"
    pdf(str(sorgente / "Psichiatria" / "scansione 003.pdf"), "Journal of Tests. doi: 10.1234/INVENTATO.5. Abstract")
    pdf(str(sorgente / "Filosofia" / "x.pdf"), "testo senza codici", titolo="Fenomenologia del corpo", autore="Mario Rossi")
    pdf(str(sorgente / "Filosofia" / "Bianchi 1999 - Il sogno e la veglia.pdf"), "niente")
    (sorgente / "Filosofia" / "appunti.xyz").write_text("non è un documento")
    return app, app.test_client(), dati, sorgente, chiamate


def _analizza(client, dati, sorgente):
    client.post("/importa", data={"azione": "analizza", "cartella": str(sorgente)})
    I._lavori[str(dati)].join(10)
    return I.leggi_stato(str(dati))


def test_riconosce_rivede_e_importa(ambiente):
    app, client, dati, sorgente, chiamate = ambiente
    stato = _analizza(client, dati, sorgente)
    voci = {v["file"]: v for v in stato["voci"]}
    assert set(voci) == {"Filosofia/Bianchi 1999 - Il sogno e la veglia.pdf", "Filosofia/x.pdf", "Psichiatria/scansione 003.pdf"}
    art = voci["Psichiatria/scansione 003.pdf"]
    assert art["fonte"] == "DOI" and art["proposta"]["Autore"] == "Prima A. M. Seconda B."
    assert art["proposta"]["Titolo"] == "THE LIVED TIME: A study" and art["proposta"]["Data"] == "2001"
    assert art["proposta"]["Rivista"] == "Rivista Inventata" and art["proposta"]["Volume e numero"] == "12(3), pp. 45-67"
    assert art["proposta"]["Argomento"] == "Psichiatria" and art["proposta"]["Tipo"] == "Articolo"
    interno = voci["Filosofia/x.pdf"]["proposta"]
    assert (interno["Titolo"], interno["Autore"], voci["Filosofia/x.pdf"]["fonte"]) == ("FENOMENOLOGIA DEL CORPO", "Rossi M.", "PDF")
    dal_nome = voci["Filosofia/Bianchi 1999 - Il sogno e la veglia.pdf"]
    assert dal_nome["proposta"]["Autore"] == "Bianchi" and dal_nome["proposta"]["Data"] == "1999"
    assert any("nome del file" in a for a in dal_nome["avvisi"])

    pagina = client.get("/importa").get_data(as_text=True)
    assert "Prima e Seconda 2001 - The lived time.pdf" in pagina and "riconosciuto da: DOI" in pagina

    # correzione e importazione (copia): il file senza spunta resta fuori
    modulo = {"azione": "importa", "modo": "copia",
              f"scelto-{art['id']}": "1", f"scelto-{voci['Filosofia/x.pdf']['id']}": "1",
              f"Data-{voci['Filosofia/x.pdf']['id']}": "1985", f"Tipo-{voci['Filosofia/x.pdf']['id']}": "Libro"}
    client.post("/importa", data=modulo)
    documenti = sorted(os.listdir(dati / "documenti"))
    assert documenti == ["Prima e Seconda 2001 - The lived time.pdf", "Rossi 1985 - Fenomenologia del corpo.pdf"]
    assert (sorgente / "Psichiatria" / "scansione 003.pdf").exists()          # copiato, non spostato
    libri = {l["Titolo"]: l for l in C.leggi_libri(dati / "catalogo.xlsx")}
    l = libri["THE LIVED TIME: A study"]
    assert l["Versione elettronica"] == "documenti/Prima e Seconda 2001 - The lived time.pdf"
    assert (l["Posizione"], l["Tipo"], l["Argomento"], l["DOI"]) == ("Mac", "Articolo", "Psichiatria", "10.1234/inventato.5")
    assert libri["FENOMENOLOGIA DEL CORPO"]["Data"] == "1985"
    # resta da rivedere solo il file non scelto
    assert [v["file"] for v in I.leggi_stato(str(dati))["voci"]] == ["Filosofia/Bianchi 1999 - Il sogno e la veglia.pdf"]

    # una seconda analisi riconosce i file già entrati e non li sceglie; spostando, l'originale sparisce
    client.post("/importa", data={"azione": "annulla"})
    stato = _analizza(client, dati, sorgente)
    voci = {v["file"]: v for v in stato["voci"]}
    assert not voci["Psichiatria/scansione 003.pdf"]["scelto"]
    assert "già nella biblioteca" in voci["Psichiatria/scansione 003.pdf"]["avvisi"][0]
    sogno = voci["Filosofia/Bianchi 1999 - Il sogno e la veglia.pdf"]["id"]
    client.post("/importa", data={"azione": "importa", "modo": "sposta", f"scelto-{sogno}": "1"})
    assert not (sorgente / "Filosofia" / "Bianchi 1999 - Il sogno e la veglia.pdf").exists()
    assert (dati / "documenti" / "Bianchi 1999 - Il sogno e la veglia.pdf").exists()


def test_cartella_della_biblioteca_rifiutata(ambiente):
    app, client, dati, sorgente, _ = ambiente
    r = client.post("/importa", data={"azione": "analizza", "cartella": str(dati)}, follow_redirects=True)
    assert "cartella della Biblioteca" in r.get_data(as_text=True)


def test_nomi_dei_file():
    assert I.cognomi("Winnicott D. W.") == ["Winnicott"]
    assert I.cognomi("De Martino E. Rossi M.") == ["De Martino", "Rossi"]
    assert I.nome_file({"Autore": "Ammaniti M. e altri", "Data": "2010", "Titolo": "LA MENTE: Un'introduzione"}, ".PDF") \
        == "Ammaniti et al. 2010 - La mente.pdf"
    assert I.nome_file({"Autore": "Alfa B. Gamma D. Delta F.", "Titolo": "Tre/quattro?"}, ".pdf") == "Alfa et al. - Tre quattro.pdf"
    assert I.nome_file({"Titolo": "Solo titolo"}, ".epub") == "Solo titolo.epub"
    lungo = I.nome_file({"Autore": "Rossi M.", "Titolo": "parola " * 30}, ".pdf")
    assert len(lungo) < 100
    assert I.trova_doi("see https://doi.org/10.1000/ABC.12).") == "10.1000/abc.12"
    assert I.da_nome_file("Rossi (2003) La cura.pdf") == {"Data": "2003", "Autore": "Rossi", "Titolo": "LA CURA"}


def test_importato_e_poi_spostato_in_altra_biblioteca(tmp_path):
    """Un PDF importato e poi spostato nella biblioteca dello studio resta leggibile dalla Cartella Clinica:
    stesso formato del file Excel, «Formato» e «Posizione» con questi nomi, file con il suo nome."""
    import json
    import openpyxl
    shutil.copy(os.path.join(QUI, "catalogo_prova.xlsx"), tmp_path / "catalogo.xlsx")
    app = create_app(str(tmp_path))
    app.testing = True
    client = app.test_client()
    client.post("/biblioteche/aggiungi", data={"nome": "Casa", "modello": "personale"})
    client.post("/nuovo-catalogo", data={})
    bibl = app.extensions["biblioteche"]
    casa, studio = bibl.catalogo("2"), bibl.catalogo("1")
    casa.aggiungi_colonna("Formato", "elenco", "PDF, ePub, cartaceo")
    origine = tmp_path.parent / "miei_pdf" / "articolo.pdf"
    pdf(str(origine), "prova")
    voce = {"id": 1, "file": "articolo.pdf", "percorso": str(origine),
            "proposta": {"Autore": "Bion W.R.", "Titolo": "Attacchi al legame", "Data": "1959", "Tipo": "Articolo"}}
    fatte, errori = I.importa(casa, str(tmp_path / "biblioteche" / "2" / "documenti"), [voce])
    assert not errori
    nome = fatte[0][1]
    libro = casa.libri()[0]
    assert libro["Versione elettronica"] == f"documenti/{nome}" and libro["Posizione"] == "Mac" and libro["Formato"]

    # spostato nello studio, che non ha né «Formato» né il collegamento
    r = client.post("/libri/sposta", data={"scelti": json.dumps([[0, C.firma_libro(libro)]]),
                                           "destinazione": "1", "inventario": "tieni"})
    assert r.status_code == 302 and casa.libri() == []
    spostato = next(l for l in studio.libri() if l["Titolo"] == "Attacchi al legame")
    assert spostato["Formato"] == libro["Formato"] and spostato["Posizione"] == "Mac"
    assert spostato["Versione elettronica"] == f"documenti/{nome}"
    assert (tmp_path / "documenti" / nome).is_file()                       # stesso nome nello studio
    assert (tmp_path / "biblioteche" / "2" / "documenti" / nome).is_file()  # l'originale non si tocca
    ws = openpyxl.load_workbook(tmp_path / "catalogo.xlsx")["Catalogo completo"]
    intest = [c.value for c in ws[1]]
    assert intest[:16] == C.COLONNE and intest[16] is None                 # A:P di sempre, Q di appoggio
    assert {"Formato", "Versione elettronica"} <= set(intest[17:])          # aggiunte dalla R
    assert {"Formato", "Versione elettronica"} <= set(studio.configurazione().vista_predefinita())


def _pages_file_unico(percorso, anteprima_pdf=None):
    """Un documento Pages a file unico: uno zip con Index/, Metadata/ e l'anteprima (dati inventati)."""
    import zipfile
    os.makedirs(os.path.dirname(percorso), exist_ok=True)
    with zipfile.ZipFile(percorso, "w") as z:
        z.writestr("Index/Document.iwa", b"\x00contenuto inventato")
        z.writestr("Metadata/Properties.plist", b"<plist/>")
        z.writestr("preview.jpg", b"\xff\xd8jpeg")
        if anteprima_pdf:
            with open(anteprima_pdf, "rb") as f:
                z.writestr("QuickLook/Preview.pdf", f.read())


def _pages_pacchetto(cartella, anteprima_pdf=None):
    """Un documento Pages salvato come pacchetto: una cartella che il Finder mostra come un file."""
    os.makedirs(os.path.join(cartella, "Index"))
    os.makedirs(os.path.join(cartella, "Metadata"))
    with open(os.path.join(cartella, "Index", "Document.iwa"), "wb") as f:
        f.write(b"\x00pacchetto inventato")
    with open(os.path.join(cartella, "Metadata", "Properties.plist"), "wb") as f:
        f.write(b"<plist/>")
    with open(os.path.join(cartella, ".DS_Store"), "wb") as f:
        f.write(b"finder")
    if anteprima_pdf:
        os.makedirs(os.path.join(cartella, "QuickLook"))
        shutil.copy(anteprima_pdf, os.path.join(cartella, "QuickLook", "Preview.pdf"))


def test_cartella_con_pdf_e_documenti_pages(ambiente, tmp_path):
    import zipfile
    app, client, dati, sorgente, chiamate = ambiente
    _pages_file_unico(str(sorgente / "Clinica" / "Verdi 2020 - Il setting.pages"))
    anteprima = str(tmp_path / "anteprima.pdf")
    pdf(anteprima, "Journal of Tests. doi: 10.1234/INVENTATO.5. Abstract")
    pacchetto = sorgente / "Clinica" / "appunti vecchi.pages"
    _pages_pacchetto(str(pacchetto), anteprima)

    stato = _analizza(client, dati, sorgente)
    voci = {v["file"]: v for v in stato["voci"]}
    # i PDF di prima e i due Pages; dentro il pacchetto non si entra
    assert {"Clinica/Verdi 2020 - Il setting.pages", "Clinica/appunti vecchi.pages",
            "Psichiatria/scansione 003.pdf"} <= set(voci)
    assert not any("Index" in f or "Document.iwa" in f for f in voci)
    unico = voci["Clinica/Verdi 2020 - Il setting.pages"]
    assert unico["proposta"]["Autore"] == "Verdi" and unico["fonte"] == "nome del file"
    assert unico["proposta"]["Argomento"] == "Clinica"
    vecchio = voci["Clinica/appunti vecchi.pages"]                # riconosciuto dall'anteprima PDF interna
    assert vecchio["fonte"] == "DOI" and vecchio["proposta"]["Data"] == "2001"

    app.extensions["biblioteche"].catalogo("1").aggiungi_colonna("Formato", "elenco", "cartaceo, pdf, ebook, altro")
    scelti = {f"scelto-{unico['id']}": "1", f"scelto-{vecchio['id']}": "1", f"Titolo-{vecchio['id']}": "Appunti vecchi"}
    client.post("/importa", data={"azione": "importa", "modo": "sposta", **scelti})
    cartella = dati / "documenti"
    nomi = sorted(os.listdir(cartella))
    assert nomi == ["Prima e Seconda 2001 - Appunti vecchi.pages", "Verdi 2020 - Il setting.pages"]
    assert all((cartella / n).is_file() for n in nomi)            # in «documenti» solo file, niente cartelle
    with zipfile.ZipFile(cartella / "Prima e Seconda 2001 - Appunti vecchi.pages") as z:
        assert sorted(z.namelist()) == ["Index/Document.iwa", "Metadata/Properties.plist", "QuickLook/Preview.pdf"]
        assert z.read("Index/Document.iwa") == b"\x00pacchetto inventato"
    assert not pacchetto.exists() and not (sorgente / "Clinica" / "Verdi 2020 - Il setting.pages").exists()
    libri = {l["Titolo"]: l for l in C.leggi_libri(dati / "catalogo.xlsx")}
    l = libri["Appunti vecchi"]
    assert l["Versione elettronica"] == "documenti/Prima e Seconda 2001 - Appunti vecchi.pages"
    assert l["Posizione"] == "Mac" and l["Formato"] == "altro"      # nessun valore nuovo per la Cartella
    assert client.get("/documenti/Verdi 2020 - Il setting.pages").status_code == 200


def test_pacchetto_pages_gia_importato_si_riconosce(ambiente):
    app, client, dati, sorgente, chiamate = ambiente
    shutil.rmtree(sorgente)
    pacchetto = sorgente / "Rossi 2010 - Note.pages"
    _pages_pacchetto(str(pacchetto))
    voce = _analizza(client, dati, sorgente)["voci"][0]
    client.post("/importa", data={"azione": "importa", "modo": "copia", f"scelto-{voce['id']}": "1"})
    assert os.listdir(dati / "documenti") == ["Rossi 2010 - Note.pages"]
    client.post("/importa", data={"azione": "annulla"})
    voce = _analizza(client, dati, sorgente)["voci"][0]
    assert not voce["scelto"] and "già nella biblioteca" in voce["avvisi"][0]


def test_colonna_collegamento_con_il_tipo_sbagliato(tmp_path):
    """Una «Versione elettronica» aggiunta come testo: la pagina lo dice, e il tipo si cambia dalle Impostazioni."""
    shutil.copy(os.path.join(QUI, "catalogo_prova.xlsx"), tmp_path / "catalogo.xlsx")
    app = create_app(str(tmp_path))
    app.testing = True
    client = app.test_client()
    pagina = " ".join(client.get("/importa").get_data(as_text=True).split())
    assert "non ha una colonna di tipo «Collegamento»" in pagina
    client.post("/impostazioni/colonne", data={"azione": "aggiungi", "nome": "Versione elettronica", "tipo": "testo"})
    pagina = " ".join(client.get("/importa").get_data(as_text=True).split())
    assert "«Versione elettronica»</strong> c'è, ma è di un altro tipo" in pagina
    cat = app.extensions["biblioteche"].catalogo("1")
    conf = cat.configurazione()
    client.post("/impostazioni/colonne", data={"azione": "vista", "visibile": conf.visibili, "vista": conf.vista_predefinita(),
                                               "tipo-Versione elettronica": "collegamento"})
    assert cat.configurazione().tipo("Versione elettronica") == "collegamento"
    pagina = " ".join(client.get("/importa").get_data(as_text=True).split())
    assert "di un altro tipo" not in pagina and "non ha una colonna" not in pagina
    assert len(cat.libri()) == 41

    # un'altra biblioteca: l'avviso dice dove c'è la colonna
    client.post("/biblioteche/aggiungi", data={"nome": "Casa"})
    client.post("/nuovo-catalogo", data={})
    assert "Ce l'ha invece «Biblioteca»" in " ".join(client.get("/importa").get_data(as_text=True).split())


def test_cambiare_tipo_in_elenco_usa_le_voci_gia_scritte(tmp_path):
    shutil.copy(os.path.join(QUI, "catalogo_prova.xlsx"), tmp_path / "catalogo.xlsx")
    cat = C.Catalogo(str(tmp_path / "catalogo.xlsx"), str(tmp_path / "copie"))
    cat.aggiungi_colonna("Formato", "testo")
    cat.aggiungi(C.pulisci({"Titolo": "Uno", "Formato": "pdf"}, cat.configurazione()))
    cat.aggiungi(C.pulisci({"Titolo": "Due", "Formato": "cartaceo"}, cat.configurazione()))
    cat.modifica_colonna("Formato", tipo="elenco")
    conf = cat.configurazione()
    assert conf.tipo("Formato") == "elenco" and conf.valori("Formato") == ["cartaceo", "pdf"]
    cat.modifica_colonna("Formato", tipo="testo")
    assert cat.configurazione().tipo("Formato") == "testo"
    assert {l["Titolo"]: l["Formato"] for l in cat.libri() if l.get("Formato")} == {"Uno": "pdf", "Due": "cartaceo"}


def _studio_con_collegamento(tmp_path, monkeypatch):
    """La biblioteca dello studio (senza Tipo, Rivista, Volume e numero, DOI) con la colonna del collegamento."""
    shutil.copy(os.path.join(QUI, "catalogo_prova.xlsx"), tmp_path / "catalogo.xlsx")
    app = create_app(str(tmp_path))
    app.testing = True
    studio = app.extensions["biblioteche"].catalogo("1")
    studio.aggiungi_colonna("Versione elettronica", "collegamento")

    def rete(url):
        if "crossref" in url and "10.1234/inventato.5" in url:
            return CROSSREF
        raise OSError("rete assente")
    monkeypatch.setattr(R, "_get_json", rete)
    return app, studio


def test_importare_articoli_aggiunge_le_colonne_della_pubblicazione(tmp_path, monkeypatch):
    import openpyxl
    app, studio = _studio_con_collegamento(tmp_path, monkeypatch)
    assert not {"Tipo", "Rivista", "Volume e numero", "DOI"} & set(studio.configurazione().tutte)
    documenti = str(tmp_path / "documenti")
    libro = tmp_path.parent / "pdf" / "libro.pdf"
    pdf(str(libro), "un libro")
    voce_libro = {"id": 1, "file": "libro.pdf", "percorso": str(libro),
                  "proposta": {"Autore": "Rossi M.", "Titolo": "Un libro", "Data": "1990", "Tipo": "Libro"}}
    aggiunte = []
    I.importa(studio, documenti, [voce_libro], aggiunte=aggiunte)
    assert aggiunte == [] and "Rivista" not in studio.configurazione().tutte     # solo libri: nulla di nuovo

    articolo = tmp_path.parent / "pdf" / "articolo.pdf"
    pdf(str(articolo), "un articolo")
    voce = {"id": 2, "file": "articolo.pdf", "percorso": str(articolo),
            "proposta": {"Autore": "Prima A.M.", "Titolo": "The lived time", "Data": "2001", "Tipo": "Articolo",
                         "Rivista": "Rivista Inventata", "Volume e numero": "12(3)", "DOI": "10.1234/inventato.5"}}
    fatte, errori = I.importa(studio, documenti, [voce], aggiunte=aggiunte)
    assert not errori and aggiunte == ["Tipo", "Rivista", "Volume e numero", "DOI"]
    nuovo = next(l for l in studio.libri() if l["Titolo"] == "The lived time")
    assert (nuovo["Tipo"], nuovo["Rivista"], nuovo["Volume e numero"], nuovo["DOI"]) == \
        ("Articolo", "Rivista Inventata", "12(3)", "10.1234/inventato.5")
    conf = studio.configurazione()
    assert "Inventario" in conf.visibili and conf.tipo("Tipo") == "elenco"    # lo studio resta com'era
    ws = openpyxl.load_workbook(tmp_path / "catalogo.xlsx")["Catalogo completo"]
    intest = [c.value for c in ws[1]]
    assert intest[:16] == C.COLONNE and intest[16] is None
    assert {"Tipo", "Rivista", "Volume e numero", "DOI", "Versione elettronica"} <= set(intest[17:])
    # e la scheda del documento li mostra
    client = app.test_client()
    indice = studio.libri().index(nuovo)
    pagina = client.get(f"/libro/{indice}").get_data(as_text=True)
    assert "Rivista Inventata" in pagina and "12(3)" in pagina


def test_completare_i_dati_dei_documenti_gia_importati(tmp_path, monkeypatch):
    import openpyxl
    app, studio = _studio_con_collegamento(tmp_path, monkeypatch)
    client = app.test_client()
    nome = "Prima e Seconda 2001 - The lived time.pdf"
    pdf(str(tmp_path / "documenti" / nome), "Journal of Tests. doi: 10.1234/INVENTATO.5. Abstract")
    pdf(str(tmp_path / "documenti" / "senza codici.pdf"), "niente")
    libri = studio.libri()
    nuovo = C.libro_vuoto(studio.configurazione().extra)
    nuovo.update({"Autore": "Prima A. M. e Seconda B.", "Titolo": "Il tempo vissuto (scritto a mano)",
                  "Versione elettronica": f"documenti/{nome}"})
    altro = C.libro_vuoto(studio.configurazione().extra)
    altro.update({"Autore": "Nessuno", "Titolo": "Senza codici", "Data": "1980",
                  "Versione elettronica": "documenti/senza codici.pdf"})
    studio.aggiungi_molti([nuovo, altro], "prova")
    assert len(studio.libri()) == len(libri) + 2

    pagina = client.get("/importa").get_data(as_text=True)
    assert "Completa i dati (2 documenti)" in pagina
    r = client.post("/importa", data={"azione": "completa"}, follow_redirects=True)
    assert "«Tipo», «Rivista», «Volume e numero», «DOI»" in r.get_data(as_text=True)
    stato = I.stato_completamento(str(tmp_path))
    stato["_thread"].join(10)
    assert not stato["errore"], stato["errore"]
    assert (stato["totale"], stato["trovati"], stato["aggiornati"]) == (2, 1, 1)

    fatto = next(l for l in studio.libri() if l["Versione elettronica"] == f"documenti/{nome}")
    assert fatto["Autore"] == "Prima A. M. e Seconda B."                  # autore e titolo non si toccano
    assert fatto["Titolo"] == "Il tempo vissuto (scritto a mano)"
    assert fatto["Rivista"] == "Rivista Inventata" and fatto["DOI"] == "10.1234/inventato.5"
    assert fatto["Tipo"] == "Articolo" and fatto["Data"] == "2001" and fatto["Volume e numero"]
    rimasto = next(l for l in studio.libri() if l["Titolo"] == "Senza codici")
    assert rimasto["Data"] == "1980" and not rimasto["Rivista"]           # senza DOI né ISBN non si inventa
    assert sorted(os.listdir(tmp_path / "documenti")) == sorted([nome, "senza codici.pdf"])   # i file restano così
    ws = openpyxl.load_workbook(tmp_path / "catalogo.xlsx")["Catalogo completo"]
    intest = [c.value for c in ws[1]]
    assert intest[:16] == C.COLONNE and intest[16] is None

    pagina = client.get("/importa").get_data(as_text=True)
    assert "riconosciuti con certezza 1, schede completate" in " ".join(pagina.split())
    assert "Completa i dati (1 documenti)" in pagina                     # quello senza codici si può riprovare
