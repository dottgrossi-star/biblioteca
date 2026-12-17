"""Avvia la Biblioteca e apre il browser.

    python avvia.py           solo su questo computer
    python avvia.py --rete    anche da iPad e telefoni collegati allo stesso Wi-Fi (con https,
                              necessario all'app che funziona anche lontano dal Mac)

Per chiudere il programma chiudi questa finestra o premi Ctrl+C.
"""
import os
import socket
import sys
import threading
import webbrowser

from cheroot import wsgi

from biblio import CARTELLA_DATI, controlla_aggiornamenti_in_sottofondo, create_app, rete

PORTA = int(os.environ.get("BIBLIOTECA_PORTA", "8100"))              # la Cartella Clinica usa 8000 e 8443
PORTA_HTTPS = int(os.environ.get("BIBLIOTECA_PORTA_HTTPS", "8143"))


def _in_uso(porta):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", porta)) == 0


def main():
    locale = f"http://127.0.0.1:{PORTA}/"
    in_rete = "--rete" in sys.argv
    if _in_uso(PORTA):
        print("=" * 66)
        print("  La Biblioteca è già aperta in un'altra finestra del Terminale.")
        if in_rete and not _in_uso(PORTA_HTTPS):
            print("  Ma è aperta SOLO PER QUESTO COMPUTER: iPad e telefoni non la raggiungono.")
            print("  Chiudi l'altra finestra (Ctrl+C), poi fai di nuovo doppio clic su «Avvia Biblioteca».")
        else:
            print("  Apro il browser sul programma già in esecuzione: questa finestra si può chiudere.")
            webbrowser.open(locale)
        print("=" * 66)
        return

    app = create_app()
    # dopo un aggiornamento il programma si riavvia da solo (su Windows si chiude e si riapre a mano)
    app.config["RIAVVIABILE"] = os.name != "nt"
    controlla_aggiornamenti_in_sottofondo(app)
    server = []
    if in_rete:
        from cheroot.ssl.builtin import BuiltinSSLAdapter
        nomi = [rete.nomi_host()[0]] + rete.indirizzi_locali()
        app.config["RETE"] = {"https": [], "http": [f"http://{h}:{PORTA}/" for h in nomi]}
        try:
            cert, chiave = rete.prepara_certificati(CARTELLA_DATI)
            app.config["RETE"]["https"] = [f"https://{h}:{PORTA_HTTPS}/" for h in nomi]
            s_https = wsgi.Server(("0.0.0.0", PORTA_HTTPS), app, numthreads=8)
            s_https.ssl_adapter = BuiltinSSLAdapter(cert, chiave)
            server.append(s_https)
        except rete.ErroreCertificati as e:
            print(f"\nATTENZIONE: {e}\nL'app per iPad e telefoni funzionerà solo collegata al Mac.\n")
    server.insert(0, wsgi.Server(("0.0.0.0" if in_rete else "127.0.0.1", PORTA), app, numthreads=8))

    print("=" * 66)
    print(f"  Biblioteca aperta: {locale}")
    if in_rete:
        r = app.config["RETE"]
        if r["https"]:
            print("  App per iPad e telefoni (stesso Wi-Fi):")
            for i in r["https"]:
                print(f"      {i}app/")
        if r["http"]:
            print(f"  Prima volta su un iPad o telefono: {r['http'][-1]}dispositivi")
    print("  Per chiudere il programma chiudi questa finestra (o premi Ctrl+C).")
    print("=" * 66)
    if "--no-browser" not in sys.argv:
        apri = threading.Timer(1.0, lambda: webbrowser.open(locale))
        apri.daemon = True
        apri.start()
    for s in server[1:]:
        threading.Thread(target=s.safe_start, daemon=True).start()
    try:
        server[0].safe_start()
    except KeyboardInterrupt:
        pass
    finally:
        for s in server:
            s.stop()


if __name__ == "__main__":
    main()
