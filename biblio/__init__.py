"""Biblioteca: catalogo dei libri tenuto nel file Excel di sempre, con inserimento dei nuovi acquisti
da codice a barre, da ISBN o da foto."""
import io
import json
import os
import re
import tempfile
import threading
import time
from pathlib import Path

from flask import (Flask, abort, flash, jsonify, redirect, render_template, request,
                   send_file, session, url_for)

from . import aggiornamento as A
from . import biblioteche as B
from . import catalogo as C
from . import controlli as K
from . import foto as F
from . import ricerca_isbn as R
from . import rete
from . import sincronizzazione as S

QUI = os.path.dirname(os.path.abspath(__file__))
CARTELLA_DATI = os.environ.get("BIBLIOTECA_DATI", os.path.join(os.path.dirname(QUI), "dati"))

CAMPI_MODULO = [c for c in C.COLONNE if c not in C.CALCOLATI]
VERSIONE_APP = "5"     # da aumentare quando cambiano i file dell'app per iPad e telefoni
FILE_APP = ["stile.css", "app.css", "zxing.min.js", "codici.js", "regole.js", "app.js", "icona-180.png", "icona-192.png"]


def create_app(cartella_dati=None):
    app = Flask(__name__)
    dati = cartella_dati or CARTELLA_DATI
    os.makedirs(dati, exist_ok=True)
    app.config["DATI"] = dati
    app.config["MAX_CONTENT_LENGTH"] = 40 * 1024 * 1024
    app.secret_key = _segreto(dati)
    bibl = B.Biblioteche(dati)
    app.extensions["biblioteche"] = bibl

    def corrente_id():
        """La biblioteca su cui si lavora in questo browser (la prima, se non se n'è scelta un'altra)."""
        # l'app per iPad e telefoni dice ogni volta su quale biblioteca lavora; il browser del Mac la ricorda
        ident = str(request.values.get("biblioteca") or session.get("biblioteca", "1"))
        return ident if bibl.trova(ident) else "1"

    class CatalogoCorrente:
        """Il catalogo della biblioteca scelta: le pagine lo usano come se ce ne fosse uno solo."""
        def __getattr__(self, nome):
            return getattr(bibl.catalogo(corrente_id()), nome)

    cat = CatalogoCorrente()

    def leggi_impostazioni():
        try:
            with open(os.path.join(dati, "impostazioni.json"), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def salva_impostazioni(valori):
        percorso = os.path.join(dati, "impostazioni.json")
        with open(percorso, "w", encoding="utf-8") as f:
            json.dump(valori, f, ensure_ascii=False, indent=2)
        try:
            os.chmod(percorso, 0o600)
        except OSError:
            pass

    def chiave_api():
        return leggi_impostazioni().get("chiave_anthropic") or os.environ.get("ANTHROPIC_API_KEY")

    @app.context_processor
    def comuni():
        return {"foto_attiva": bool(chiave_api()), "rete": app.config.get("RETE"),
                "aggiornamento_disponibile": app.config.get("AGGIORNAMENTO_DISPONIBILE"),
                "biblioteche": bibl.elenco(), "biblioteca_corrente": bibl.trova(corrente_id()),
                "massimo_biblioteche": B.MASSIMO}

    @app.before_request
    def serve_il_catalogo():
        libere = {"impostazioni", "carica", "nuovo_catalogo", "static", "app_pagina", "app_manifest", "app_sw",
                  "dispositivi", "certificato", "aggiornamenti", "aggiornamenti_avvia", "aggiornamenti_stato",
                  "scegli_biblioteca", "aggiungi_biblioteca", "rinomina_biblioteca", "archivia_biblioteca",
                  "app_sincronizza"}
        if request.endpoint not in libere and not cat.esiste():
            return redirect(url_for("impostazioni"))

    # ------------------------------------------------------------ catalogo

    @app.route("/")
    def elenco():
        libri = cat.libri()
        return render_template("elenco.html", n=len(libri), colonne=C.COLONNE,
                               righe=[[i] + [l.get(c) for c in C.COLONNE] for i, l in enumerate(libri)],
                               evidenzia=request.args.get("evidenzia", type=int))

    @app.route("/vista.xlsx", methods=["POST"])
    def vista_excel():
        """La vista del catalogo così com'è sullo schermo (colonne, ordine, filtri) in un file Excel."""
        libri = cat.libri()
        try:
            colonne = [c for c in json.loads(request.form.get("colonne") or "[]") if c in C.COLONNE]
            righe = [i for i in json.loads(request.form.get("righe") or "[]")
                     if isinstance(i, int) and 0 <= i < len(libri)]
        except ValueError:
            abort(400)
        contenuto = io.BytesIO()
        K.esporta_vista(libri, colonne or C.COLONNE, righe, request.form.get("descrizione", "")[:500], contenuto)
        contenuto.seek(0)
        return send_file(contenuto, as_attachment=True, download_name="vista_catalogo.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    @app.route("/nuovo", methods=["GET", "POST"])
    def nuovo():
        libri = cat.libri()
        if request.method == "POST":
            libro = C.pulisci(request.form)
            errori, avvisi = _controlli(libri, libro, None)
            if not errori and (not avvisi or request.form.get("conferma")):
                pos = cat.aggiungi(libro)
                flash(f"Salvato «{libro['Titolo']}»: inventario {libro['Inventario'] or 'da assegnare'}, posizione {libro['Posizione'] or '—'}.")
                if request.form.get("poi") == "altro":
                    # per inserire un gruppo di acquisti: stessa posizione e lingua
                    return redirect(url_for("nuovo", Posizione=libro["Posizione"] or "",
                                            Lingua=libro["Lingua"] or "", ultimo=pos))
                return redirect(url_for("elenco", evidenzia=pos) + f"#libro-{pos}")
            return render_template("modulo.html", libro=libro, errori=errori, avvisi=avvisi,
                                   nuovo=True, **_elenchi(libri))
        libro = C.libro_vuoto()
        libro["Inventario"] = C.prossimo_inventario(libri)
        libro["Posizione"] = request.args.get("Posizione") or None
        libro["Lingua"] = request.args.get("Lingua") or "Italiano"
        ultimo = request.args.get("ultimo", type=int)
        return render_template("modulo.html", libro=libro, errori=[], avvisi=[], nuovo=True,
                               ultimo=libri[ultimo] if ultimo is not None and 0 <= ultimo < len(libri) else None,
                               **_elenchi(libri))

    @app.route("/libro/<int:indice>", methods=["GET", "POST"])
    def libro(indice):
        libri = cat.libri()
        if not 0 <= indice < len(libri):
            abort(404)
        if request.method == "POST":
            firma = request.form.get("firma", "")
            if request.form.get("azione") == "elimina":
                try:
                    cat.elimina(indice, firma)
                except C.CatalogoCambiato as e:
                    flash(str(e), "errore")
                    return redirect(url_for("elenco"))
                flash(f"Eliminato «{libri[indice]['Titolo']}» (inv. {libri[indice]['Inventario']}). "
                      "Una copia del catalogo precedente è in Impostazioni → copie di sicurezza.")
                return redirect(url_for("elenco"))
            nuovo_libro = C.pulisci(request.form)
            errori, avvisi = _controlli(libri, nuovo_libro, indice)
            avvisi = [a for a in avvisi if not a.startswith("Già in catalogo")]
            if not errori and (not avvisi or request.form.get("conferma")):
                try:
                    pos = cat.modifica(indice, firma, nuovo_libro)
                except C.CatalogoCambiato as e:
                    flash(str(e), "errore")
                    return redirect(url_for("elenco"))
                flash(f"Modifiche salvate per «{nuovo_libro['Titolo']}».")
                return redirect(url_for("elenco", evidenzia=pos) + f"#libro-{pos}")
            return render_template("modulo.html", libro=nuovo_libro, errori=errori, avvisi=avvisi,
                                   nuovo=False, indice=indice, firma=firma, originale=libri[indice],
                                   **_elenchi(libri))
        l = libri[indice]
        return render_template("modulo.html", libro=l, errori=[], avvisi=[], nuovo=False, indice=indice,
                               firma=C.firma_libro(l), originale=l, **_elenchi(libri))

    # ------------------------------------------------------------ inserimento automatico

    @app.route("/api/isbn")
    def api_isbn():
        libri = cat.libri()
        try:
            campi, info = R.cerca(request.args.get("isbn", ""), [l.get("Editore") for l in libri])
        except R.IsbnNonValido as e:
            return jsonify(ok=False, errore=str(e))
        doppioni = _descrivi_doppioni(libri, {"ISBN": info["isbn"], "Titolo": (campi or {}).get("Titolo")})
        if not campi:
            msg = "Nessuna fonte conosce questo ISBN: compila il modulo a mano."
            if info["errori"] and len(info["errori"]) == len(R.FONTI):
                msg = ("Le fonti in internet non rispondono in questo momento (manca il collegamento?): "
                       "riprova più tardi o compila il modulo a mano.")
            return jsonify(ok=False, errore=msg, isbn=info["isbn"], doppioni=doppioni)
        return jsonify(ok=True, campi=campi, fonte=info.get("fonte"), copertina=info.get("copertina"),
                       doppioni=doppioni)

    @app.route("/api/foto", methods=["POST"])
    def api_foto():
        libri = cat.libri()
        immagini = [(f.read(), f.mimetype or "image/jpeg") for f in request.files.getlist("foto") if f.filename]
        if not immagini:
            return jsonify(ok=False, errore="Nessuna foto ricevuta.")
        editori = [l.get("Editore") for l in libri]
        try:
            campi = F.in_campi(F.leggi(immagini, chiave_api()), editori)
        except F.FotoNonDisponibile as e:
            return jsonify(ok=False, errore=str(e))
        fonte = "foto"
        # con l'ISBN letto nella foto si completano i dati mancanti (per esempio le pagine)
        if campi.get("ISBN"):
            try:
                da_isbn, info = R.cerca(campi["ISBN"], editori)
                if da_isbn:
                    for k, v in da_isbn.items():
                        campi.setdefault(k, v)
                    fonte += " + " + info["fonte"]
            except R.IsbnNonValido:
                pass
        return jsonify(ok=True, campi=campi, fonte=fonte, doppioni=_descrivi_doppioni(libri, campi))

    # ------------------------------------------------------------ controlli

    @app.route("/controlli")
    def controlli():
        libri = cat.libri()
        return render_template("controlli.html", trovate=K.anomalie(libri), categorie=K.CATEGORIE, n=len(libri))

    @app.route("/controlli.xlsx")
    def controlli_excel():
        fd, tmp = tempfile.mkstemp(suffix=".xlsx")
        os.close(fd)
        K.esporta_excel(cat.libri(), tmp)
        with open(tmp, "rb") as f:
            contenuto = io.BytesIO(f.read())
        os.remove(tmp)
        return send_file(contenuto, as_attachment=True, download_name="controlli_catalogo.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    # ------------------------------------------------------------ app per iPad e telefoni

    @app.route("/app/")
    def app_pagina():
        return render_template("app.html", versione=VERSIONE_APP)

    @app.route("/app/manifest.webmanifest")
    def app_manifest():
        dati = {
            "name": "Biblioteca", "short_name": "Biblioteca",
            "start_url": url_for("app_pagina"), "scope": url_for("app_pagina"),
            "display": "standalone", "background_color": "#faf8f4", "theme_color": "#7a3b2e",
            "icons": [{"src": url_for("static", filename="icona-180.png"), "sizes": "180x180", "type": "image/png"},
                      {"src": url_for("static", filename="icona-192.png"), "sizes": "192x192", "type": "image/png",
                       "purpose": "any maskable"},
                      {"src": url_for("static", filename="icona-512.png"), "sizes": "512x512", "type": "image/png",
                       "purpose": "any maskable"}],
        }
        risposta = jsonify(dati)
        risposta.mimetype = "application/manifest+json"
        return risposta

    @app.route("/app/sw.js")
    def app_sw():
        file = [url_for("app_pagina"), url_for("app_manifest")] + [
            url_for("static", filename=f, v=VERSIONE_APP) for f in FILE_APP]
        risposta = app.response_class(render_template("app_sw.js", versione=VERSIONE_APP, file=file),
                                      mimetype="application/javascript")
        risposta.headers["Cache-Control"] = "no-cache"
        return risposta

    @app.route("/app/sincronizza", methods=["POST"])
    def app_sincronizza():
        """Registra i libri inseriti nell'app (per ciascuna biblioteca) e restituisce le copie aggiornate."""
        richiesta = request.get_json(silent=True) or {}
        per_biblioteca = richiesta.get("biblioteche")
        if not isinstance(per_biblioteca, dict):            # app della versione precedente: solo la prima
            per_biblioteca = {"1": richiesta.get("libri") or []}
        elenco = bibl.elenco()
        if not any(bibl.catalogo(b["id"]).esiste() for b in elenco):
            return jsonify(errore="Sul Mac non c'è ancora il catalogo: crealo o caricalo da Impostazioni."), 409
        risposta = []
        for b in elenco:
            c = bibl.catalogo(b["id"])
            voci = per_biblioteca.get(b["id"]) or []
            if c.esiste():
                esiti = S.registra(c, bibl.cartella(b["id"]), voci)
            else:
                esiti = [{"uuid": str(v.get("uuid")), "stato": "rifiutato",
                          "motivo": "questa biblioteca sul Mac non ha ancora un catalogo"}
                         for v in voci if isinstance(v, dict) and v.get("uuid")]
            risposta.append({"id": b["id"], "nome": b["nome"], "esiti": esiti,
                             "copia": S.copia_per_app(c) if c.esiste() else None})
        esistenti = {b["id"] for b in elenco}
        for ident, voci in per_biblioteca.items():          # biblioteca tolta dal Mac nel frattempo
            if ident not in esistenti:
                risposta.append({"id": ident, "nome": None, "copia": None, "esiti": [
                    {"uuid": str(v.get("uuid")), "stato": "rifiutato",
                     "motivo": "questa biblioteca è stata tolta dal Mac: sposta il libro in un'altra biblioteca"}
                    for v in voci or [] if isinstance(v, dict) and v.get("uuid")]})
        prima = risposta[0]
        return jsonify(biblioteche=risposta, esiti=prima["esiti"], copia=prima["copia"])

    @app.route("/dispositivi")
    def dispositivi():
        return render_template("dispositivi.html", impronta=rete.impronta_ca(dati))

    @app.route("/dispositivi/certificato-biblioteca.crt")
    def certificato():
        percorso = os.path.join(dati, "certificati", "ca.pem")
        if not os.path.exists(percorso):
            abort(404)
        return send_file(percorso, mimetype="application/x-x509-ca-cert", as_attachment=True,
                         download_name="certificato-biblioteca.crt")

    # ------------------------------------------------------------ file e impostazioni

    @app.route("/impostazioni", methods=["GET", "POST"])
    def impostazioni():
        valori = impostazioni_correnti = leggi_impostazioni()
        if request.method == "POST":
            if request.form.get("azione") == "chiave":
                valori = dict(impostazioni_correnti)
                chiave = request.form.get("chiave", "").strip()
                if request.form.get("cancella"):
                    valori.pop("chiave_anthropic", None)
                    flash("Chiave API cancellata: la lettura dalle foto è spenta.")
                elif chiave:
                    valori["chiave_anthropic"] = chiave
                    flash("Chiave API salvata: ora puoi leggere i dati dalle foto.")
                salva_impostazioni(valori)
            return redirect(url_for("impostazioni"))
        info = None
        if cat.esiste():
            libri = cat.libri()
            info = {"n": len(libri), "prossimo": C.prossimo_inventario(libri)}
        chiave = valori.get("chiave_anthropic")
        return render_template("impostazioni.html", info=info, copie=cat.elenco_copie()[:20],
                               chiave_mascherata=("…" + chiave[-4:]) if chiave else None,
                               chiave_da_ambiente=not chiave and bool(os.environ.get("ANTHROPIC_API_KEY")),
                               percorso=cat.percorso)

    @app.route("/carica", methods=["POST"])
    def carica():
        f = request.files.get("file")
        if not f or not f.filename.lower().endswith(".xlsx"):
            flash("Scegli un file Excel (.xlsx).", "errore")
            return redirect(url_for("impostazioni"))
        fd, tmp = tempfile.mkstemp(suffix=".xlsx")
        os.close(fd)
        try:
            f.save(tmp)
            cat.sostituisci_file(tmp)
        except C.CatalogoNonValido as e:
            flash(f"Questo file non ha la struttura del catalogo. {e}", "errore")
            return redirect(url_for("impostazioni"))
        except Exception as e:
            flash(f"Non riesco a leggere il file: {e}", "errore")
            return redirect(url_for("impostazioni"))
        finally:
            os.remove(tmp)
        flash(f"Catalogo caricato: {len(cat.libri())} libri.")
        return redirect(url_for("elenco"))

    @app.route("/nuovo-catalogo", methods=["POST"])
    def nuovo_catalogo():
        if cat.esiste():
            flash("C'è già un catalogo: per ricominciare da zero usa prima «Sostituisci con un altro file».", "errore")
            return redirect(url_for("impostazioni"))
        nome = (request.form.get("nome") or "").strip()[:80]
        C.crea_vuoto(cat.percorso, nome or None)
        flash("Catalogo nuovo creato. Il primo libro avrà il numero di inventario "
              f"{C.prossimo_inventario([])}; puoi sempre scriverne un altro a mano.")
        return redirect(url_for("nuovo"))

    # ------------------------------------------------------------ più biblioteche

    @app.route("/biblioteca/<ident>")
    def scegli_biblioteca(ident):
        voce = bibl.trova(ident)
        if not voce:
            abort(404)
        session["biblioteca"] = voce["id"]
        torna = request.args.get("torna") or ""
        if not torna.startswith("/") or torna.startswith("//") or torna.startswith("/libro/"):
            torna = url_for("elenco")                         # i numeri dei libri cambiano da un catalogo all'altro
        return redirect(torna)

    @app.route("/biblioteche/aggiungi", methods=["POST"])
    def aggiungi_biblioteca():
        try:
            ident = bibl.aggiungi(request.form.get("nome"))
        except B.ErroreBiblioteche as e:
            flash(str(e), "errore")
            return redirect(url_for("impostazioni"))
        session["biblioteca"] = ident
        flash(f"Biblioteca «{bibl.trova(ident)['nome']}» aggiunta: scegli qui sotto come iniziare il suo catalogo.")
        return redirect(url_for("impostazioni"))

    @app.route("/biblioteche/<ident>/rinomina", methods=["POST"])
    def rinomina_biblioteca(ident):
        try:
            bibl.rinomina(ident, request.form.get("nome"))
            flash("Nome cambiato.")
        except B.ErroreBiblioteche as e:
            flash(str(e), "errore")
        return redirect(url_for("impostazioni"))

    @app.route("/biblioteche/<ident>/archivia", methods=["POST"])
    def archivia_biblioteca(ident):
        try:
            nome = bibl.archivia(ident)
        except B.ErroreBiblioteche as e:
            flash(str(e), "errore")
            return redirect(url_for("impostazioni"))
        if session.get("biblioteca") == ident:
            session["biblioteca"] = "1"
        flash(f"Biblioteca «{nome}» tolta dall'elenco. I suoi file non sono stati cancellati: sono nella cartella "
              "dati/biblioteche_archiviate del programma.")
        return redirect(url_for("impostazioni"))

    @app.route("/scarica")
    def scarica():
        nome = bibl.trova(corrente_id())["nome"]
        pulito = "_".join("".join(ch if ch.isalnum() else " " for ch in nome).split()) or "biblioteca"
        return send_file(cat.percorso, as_attachment=True, download_name=f"catalogo_{pulito}.xlsx")

    @app.route("/copie/<nome>")
    def scarica_copia(nome):
        if nome not in cat.elenco_copie():
            abort(404)
        return send_file(os.path.join(cat.copie, nome), as_attachment=True, download_name=nome)

    # ------------------------------------------------------------ aggiornamenti del programma

    stato = {"fase": "inattivo", "messaggio": "", "errore": None, "obiettivo": None}
    lucchetto = threading.Lock()
    def programma():
        return Path(app.config.get("CARTELLA_PROGRAMMA") or A.CARTELLA_PROGRAMMA)

    def imposta(**valori):
        with lucchetto:
            stato.update(valori)

    @app.route("/impostazioni/aggiornamenti")
    def aggiornamenti():
        installata = A.versione_installata(dati, programma())
        disponibile, errore = None, None
        if request.args.get("controlla"):
            try:
                disponibile = A.ultima_versione(installata.get("sha"))
                app.config["AGGIORNAMENTO_DISPONIBILE"] = not disponibile["aggiornato"]
            except A.ErroreAggiornamento as e:
                errore = str(e)
        return render_template("aggiornamenti.html", installata=installata, disponibile=disponibile, errore=errore,
                               precedente=(programma() / A.PRECEDENTE).is_dir(),
                               in_corso=stato["fase"] not in ("inattivo", "errore", "completato"))

    def esegui(sha, data):
        """Aggiornamento completo, in sottofondo; alla fine il programma si riavvia."""
        try:
            imposta(fase="copia", messaggio="Copia di sicurezza dei cataloghi…")
            for b in bibl.elenco():
                if bibl.catalogo(b["id"]).esiste():
                    bibl.catalogo(b["id"])._copia_di_sicurezza("prima-aggiornamento")
            installa = app.config.get("INSTALLA_COMPONENTI") or A.installa_componenti
            if A.con_git(programma()):
                imposta(fase="scaricamento", messaggio="Scaricamento e installazione della nuova versione…")
                A.aggiorna_con_git(programma(), installa=installa)
            else:
                imposta(fase="scaricamento", messaggio="Scaricamento della nuova versione…")
                contenuto = A.scarica(sha)
                imposta(fase="installazione", messaggio="Installazione…")
                A.applica(contenuto, dati, sha, data, cartella_programma=programma(), installa=installa)
        except Exception as e:  # noqa: BLE001 - qualsiasi errore va mostrato
            messaggio = str(e) if isinstance(e, A.ErroreAggiornamento) else f"Errore imprevisto: {e}"
            imposta(fase="errore", messaggio="", errore=messaggio)
            return
        app.config["AGGIORNAMENTO_DISPONIBILE"] = False
        if app.config.get("RIAVVIABILE"):
            imposta(fase="riavvio", messaggio="Riavvio del programma…")
            time.sleep(1.5)
            A.riavvia()
        else:
            imposta(fase="completato", messaggio="Aggiornamento installato: chiudi e riapri il programma.")

    @app.route("/impostazioni/aggiornamenti/avvia", methods=["POST"])
    def aggiornamenti_avvia():
        sha, data = request.form.get("sha", ""), request.form.get("data", "")
        if len(sha) != 40:
            flash("Controlla prima gli aggiornamenti disponibili.", "errore")
            return redirect(url_for("aggiornamenti"))
        with lucchetto:
            if stato["fase"] not in ("inattivo", "errore", "completato"):
                flash("Un aggiornamento è già in corso.", "errore")
                return redirect(url_for("aggiornamenti"))
            stato.update(fase="avvio", messaggio="Avvio…", errore=None, obiettivo=sha)
        if app.config.get("AGGIORNA_SUBITO"):  # nei test
            esegui(sha, data)
        else:
            threading.Thread(target=esegui, args=(sha, data), daemon=True).start()
        return render_template("aggiornamenti_in_corso.html", obiettivo=sha)

    @app.route("/impostazioni/aggiornamenti/stato")
    def aggiornamenti_stato():
        with lucchetto:
            risposta = dict(stato)
        risposta["installata"] = A.versione_installata(dati, programma()).get("sha")
        return jsonify(risposta)

    return app


def controlla_aggiornamenti_in_sottofondo(app):
    """All'avvio: se c'è una versione nuova compare l'avviso nel menu (Impostazioni)."""
    def controlla():
        try:
            installata = A.versione_installata(app.config["DATI"], A.CARTELLA_PROGRAMMA).get("sha")
            if installata:
                app.config["AGGIORNAMENTO_DISPONIBILE"] = not A.ultima_versione(installata)["aggiornato"]
        except Exception:  # noqa: BLE001 - senza internet semplicemente non c'è l'avviso
            pass
    threading.Thread(target=controlla, daemon=True).start()


# ---------------------------------------------------------------- aiuti

def _segreto(dati):
    p = os.path.join(dati, ".segreto")
    if not os.path.exists(p):
        with open(p, "w") as f:
            f.write(os.urandom(24).hex())
    with open(p) as f:
        return f.read().strip()


def _elenchi(libri):
    return {
        "campi": CAMPI_MODULO,
        "tipi_relazione": C.TIPI_RELAZIONE,
        "suggerimenti": {
            "Editore": C.valori_frequenti(libri, "Editore"),
            "Posizione": sorted(C.valori_frequenti(libri, "Posizione")),
            "Lingua": C.valori_frequenti(libri, "Lingua"),
            "Serie": C.valori_frequenti(libri, "Serie"),
            "Dispnbl": C.valori_frequenti(libri, "Dispnbl"),
        },
    }


def _descrivi_doppioni(libri, libro, escludi=None):
    return [{"indice": i, "motivo": motivo, "titolo": l.get("Titolo"), "autore": l.get("Autore"),
             "inventario": l.get("Inventario"), "posizione": l.get("Posizione"), "data": l.get("Data")}
            for i, l, motivo in C.possibili_doppioni(libri, libro, escludi)]


def _controlli(libri, libro, indice):
    errori, avvisi = [], []
    if not libro.get("Titolo"):
        errori.append("Il titolo è obbligatorio.")
    if not libro.get("Inventario"):
        avvisi.append("Nessun numero di inventario: il libro si salva lo stesso e lo ritrovi in «Controlli → "
                      "Senza numero di inventario» per completarlo dopo.")
    elif not re.fullmatch(r"\d+[A-Za-z]?-\d{4}( / \d+[A-Za-z]?-\d{4})*", libro["Inventario"]):
        avvisi.append(f"Il numero di inventario «{libro['Inventario']}» non ha la forma abituale "
                      "«progressivo-anno» (per esempio 2038-2026).")
    if not libro.get("Posizione"):
        avvisi.append("Manca la posizione sullo scaffale.")
    usato = C.inventario_gia_usato(libri, libro.get("Inventario"), indice)
    if usato:
        errori.append(f"L'inventario {libro['Inventario']} è già usato da «{usato['Titolo']}».")
    if libro.get("ISBN"):
        try:
            for parte in libro["ISBN"].split("/"):
                R.isbn_valido(parte)
        except R.IsbnNonValido as e:
            avvisi.append(f"ISBN: {e}")
    for d in _descrivi_doppioni(libri, libro, indice):
        avvisi.append(f"Già in catalogo ({d['motivo']}): «{d['titolo']}» di {d['autore'] or '—'}, "
                      f"{d['data'] or 's.d.'}, inv. {d['inventario']}, posizione {d['posizione']}.")
    return errori, avvisi
