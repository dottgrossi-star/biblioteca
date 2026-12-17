#!/usr/bin/env bash
# Avvio su Mac (doppio clic). Il programma è raggiungibile anche da iPad e telefoni nello stesso Wi-Fi.
cd "$(dirname "$0")"

errore() {
    echo
    echo "ERRORE: $1"
    echo
    read -r -p "Premi Invio per chiudere questa finestra."
    exit 1
}

if [ ! -d .venv ]; then
    echo "Prima installazione in corso, attendere..."
    python3 -m venv .venv || errore "Python non trovato. Installalo da https://www.python.org/downloads/ e riprova."
fi
.venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements.txt \
    || errore "Installazione dei componenti non riuscita. Controlla la connessione a internet e riprova."
# caffeinate: il Mac non va in stop finché il programma è aperto (iPad e telefoni devono raggiungerlo)
exec caffeinate -i .venv/bin/python avvia.py --rete
