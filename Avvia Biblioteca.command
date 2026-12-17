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

# Il Python più recente installato sul Mac: quello di python.org o di Homebrew prima di quello di Apple
# (che è spesso il vecchio 3.9). Serve almeno il 3.9; la lettura dei dati dalle foto vuole il 3.10.
scegli_python() {
    local p
    for p in python3.14 python3.13 python3.12 python3.11 python3.10 \
             /Library/Frameworks/Python.framework/Versions/3.1[0-9]/bin/python3 \
             /opt/homebrew/bin/python3 /usr/local/bin/python3 python3; do
        if command -v "$p" >/dev/null 2>&1 &&
           "$p" -c 'import sys, venv; sys.exit(sys.version_info < (3, 9))' >/dev/null 2>&1; then
            echo "$p"
            return 0
        fi
    done
    return 1
}
recente() { "$1" -c 'import sys; sys.exit(sys.version_info < (3, 10))' >/dev/null 2>&1; }

PYTHON=$(scegli_python) || errore "Python non trovato (serve la versione 3.10 o più recente).
Installalo da https://www.python.org/downloads/ e poi fai di nuovo doppio clic su «Avvia Biblioteca»."

# componenti preparati con un Python vecchio o non più presente: si rifanno con quello trovato
if [ -d .venv ] && { ! .venv/bin/python -c '' >/dev/null 2>&1 || { ! recente .venv/bin/python && recente "$PYTHON"; }; }; then
    echo "Preparo di nuovo i componenti con $("$PYTHON" --version 2>&1)..."
    rm -rf .venv
fi
if [ ! -d .venv ]; then
    echo "Prima installazione in corso con $("$PYTHON" --version 2>&1), attendere qualche minuto..."
    "$PYTHON" -m venv .venv || errore "Non riesco a preparare i componenti con $PYTHON."
fi
if ! recente .venv/bin/python; then
    echo "Nota: con $(.venv/bin/python --version 2>&1) il programma funziona, ma la lettura dei dati dalla foto del"
    echo "libro no. Per averla installa Python da https://www.python.org/downloads/ e riavvia il programma."
fi
.venv/bin/python -m pip install --quiet --disable-pip-version-check -r requirements.txt \
    || errore "Installazione dei componenti non riuscita. Controlla la connessione a internet e riprova."
# caffeinate: il Mac non va in stop finché il programma è aperto (iPad e telefoni devono raggiungerlo)
exec caffeinate -i .venv/bin/python avvia.py --rete
