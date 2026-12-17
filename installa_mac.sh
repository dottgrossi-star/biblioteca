#!/bin/bash
# Installazione della Biblioteca su un Mac. Nel Terminale:
#   curl -fsSL https://raw.githubusercontent.com/dottgrossi-star/biblioteca/main/installa_mac.sh | bash
# Il programma va in Documenti/biblioteca. Scaricato così, macOS non blocca il file di avvio.
set -euo pipefail

REPOSITORY="dottgrossi-star/biblioteca"
DESTINAZIONE="$HOME/Documents/biblioteca"

if [ -e "$DESTINAZIONE" ]; then
    echo "La cartella $DESTINAZIONE esiste già: il programma è già installato."
    echo "Per avviarlo fai doppio clic su «Avvia Biblioteca» in quella cartella."
    open "$DESTINAZIONE"
    exit 0
fi

if ! python3 -c "import venv" >/dev/null 2>&1; then
    echo
    echo "Manca Python 3. Se si è aperta una finestra che propone di installare gli «strumenti per gli"
    echo "sviluppatori», scegli Installa e, finita l'installazione, incolla di nuovo lo stesso comando."
    echo "Altrimenti installa Python da https://www.python.org/downloads/ e poi riprova."
    exit 1
fi

echo "Scaricamento del programma…"
SHA=$(curl -fsSL -H "Accept: application/vnd.github.sha" "https://api.github.com/repos/$REPOSITORY/commits/main")
DATA=$(curl -fsSL "https://api.github.com/repos/$REPOSITORY/commits/$SHA" \
       | python3 -c "import json, sys; print(json.load(sys.stdin)['commit']['committer']['date'][:10])")
TEMPORANEA=$(mktemp -d)
trap 'rm -rf "$TEMPORANEA"' EXIT
curl -fsSL "https://codeload.github.com/$REPOSITORY/zip/$SHA" -o "$TEMPORANEA/biblioteca.zip"
unzip -q "$TEMPORANEA/biblioteca.zip" -d "$TEMPORANEA"
mkdir -p "$(dirname "$DESTINAZIONE")"
mv "$TEMPORANEA"/biblioteca-*/ "$DESTINAZIONE"
mkdir -p "$DESTINAZIONE/dati"
printf '{"sha": "%s", "data": "%s", "installata_il": "%s"}\n' "$SHA" "$DATA" "$(date '+%Y-%m-%d %H:%M')" \
    > "$DESTINAZIONE/dati/versione.json"
chmod +x "$DESTINAZIONE"/*.command

echo
echo "Installato in $DESTINAZIONE"
echo "Ora si apre il programma (la prima volta impiega un paio di minuti a prepararsi)."
echo "Le volte successive: doppio clic su «Avvia Biblioteca» nella cartella Documenti → biblioteca."
open "$DESTINAZIONE"
open "$DESTINAZIONE/Avvia Biblioteca.command"
