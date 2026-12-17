"""Avvia la Biblioteca e apre il browser.

    python avvia.py           solo su questo computer
    python avvia.py --rete    anche da iPad e telefono collegati allo stesso Wi-Fi

Per chiudere il programma chiudi questa finestra o premi Ctrl+C.
"""
import os
import socket
import sys
import threading
import webbrowser

from cheroot import wsgi

from biblio import create_app

PORTA = int(os.environ.get("BIBLIOTECA_PORTA", "8100"))   # la Cartella Clinica usa la 8000


def _in_uso(porta):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", porta)) == 0


def _indirizzo_locale():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.168.1.1", 80))      # nessun dato inviato: serve solo a sapere l'indirizzo nella rete
            return s.getsockname()[0]
    except OSError:
        return None


def main():
    locale = f"http://127.0.0.1:{PORTA}/"
    if _in_uso(PORTA):
        print("La Biblioteca è già aperta in un'altra finestra: apro il browser.")
        webbrowser.open(locale)
        return
    in_rete = "--rete" in sys.argv
    server = wsgi.Server(("0.0.0.0" if in_rete else "127.0.0.1", PORTA), create_app())
    print("=" * 66)
    print(f"  Biblioteca aperta: {locale}")
    if in_rete:
        ip = _indirizzo_locale()
        if ip:
            print(f"  Da iPad o telefono (stesso Wi-Fi): http://{ip}:{PORTA}/")
    print("  Per chiudere il programma chiudi questa finestra (o premi Ctrl+C).")
    print("=" * 66)
    if "--no-browser" not in sys.argv:
        threading.Timer(1.0, lambda: webbrowser.open(locale)).start()
    try:
        server.start()
    except KeyboardInterrupt:
        server.stop()


if __name__ == "__main__":
    main()
