"""Dalla foto del libro (copertina, frontespizio, pagina del colophon) ai dati del catalogo.

Usa Claude (Anthropic) con una chiave API personale: la si imposta in «Impostazioni» oppure
nella variabile d'ambiente ANTHROPIC_API_KEY. Le foto vengono inviate ad Anthropic solo quando
si preme «Leggi dalla foto». Senza chiave questa funzione è spenta; il codice a barre si legge
comunque dalla foto, direttamente nel browser.
"""
import base64
import json

MODELLO = "claude-opus-5-5"
MAX_FOTO = 3

SCHEMA = {
    "type": "object",
    "properties": {
        "autori": {"type": "array", "items": {"type": "string"},
                   "description": "Autori o curatori come stampati, nome e cognome"},
        "curatela": {"type": "boolean", "description": "true se le persone indicate sono curatori («a cura di»)"},
        "titolo": {"type": "string"},
        "sottotitolo": {"type": "string"},
        "editore": {"type": "string"},
        "citta": {"type": "string", "description": "Città dell'editore"},
        "anno": {"type": "string", "description": "Anno di questa edizione, 4 cifre"},
        "isbn": {"type": "string"},
        "pagine": {"type": "string", "description": "Numero di pagine, se leggibile"},
        "lingua": {"type": "string", "description": "Lingua del testo: Italiano, English, Français, Espanol, Deutsch"},
        "serie": {"type": "string", "description": "Collana"},
        "titolo_originale": {"type": "string", "description": "Titolo dell'opera originale, se è una traduzione"},
        "dati_originale": {"type": "string", "description": "Editore, città e anno dell'edizione originale"},
        "traduttore": {"type": "string"},
    },
    "required": ["autori", "curatela", "titolo", "sottotitolo", "editore", "citta", "anno", "isbn",
                 "pagine", "lingua", "serie", "titolo_originale", "dati_originale", "traduttore"],
    "additionalProperties": False,
}

ISTRUZIONI = (
    "Sei il bibliotecario di una biblioteca di psicoanalisi e psichiatria. Ricevi una o più foto "
    "dello stesso libro (copertina, frontespizio, retro del frontespizio con il colophon, quarta di "
    "copertina). Trascrivi i dati bibliografici esattamente come sono stampati. Se un dato non si "
    "legge nelle foto lascia la stringa vuota: non indovinare e non completarlo a memoria. L'anno "
    "è quello di questa edizione o ristampa italiana, non quello dell'opera originale."
)


class FotoNonDisponibile(RuntimeError):
    pass


def leggi(immagini, chiave_api):
    """immagini: elenco di (byte, tipo MIME). Restituisce il dizionario dello SCHEMA."""
    if not chiave_api:
        raise FotoNonDisponibile("Per leggere i dati dalle foto serve la chiave API di Anthropic (vedi Impostazioni).")
    try:
        import anthropic
    except ImportError:
        import sys
        if sys.version_info < (3, 10):
            raise FotoNonDisponibile("La lettura dalle foto richiede Python 3.10 o più recente (su questo computer c'è "
                                     f"il {sys.version_info[0]}.{sys.version_info[1]}): installalo da python.org e "
                                     "riavvia il programma, che lo userà da solo.")
        raise FotoNonDisponibile("Manca il componente «anthropic»: riavvia il programma con il collegamento a internet.")

    contenuto = []
    for dati, tipo in immagini[:MAX_FOTO]:
        contenuto.append({"type": "image", "source": {
            "type": "base64", "media_type": tipo, "data": base64.standard_b64encode(dati).decode("ascii")}})
    contenuto.append({"type": "text", "text": "Estrai i dati bibliografici di questo libro."})

    client = anthropic.Anthropic(api_key=chiave_api)
    try:
        risposta = client.beta.messages.create(
            model=MODELLO,
            max_tokens=4000,
            system=ISTRUZIONI,
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}},
            # se il modello declina, il server riprova da solo con un modello di riserva
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            messages=[{"role": "user", "content": contenuto}],
        )
    except anthropic.AuthenticationError:
        raise FotoNonDisponibile("La chiave API di Anthropic non è valida: controllala in Impostazioni.")
    except anthropic.PermissionDeniedError:
        raise FotoNonDisponibile("La chiave API non ha i permessi necessari (o il credito è esaurito).")
    except anthropic.RateLimitError:
        raise FotoNonDisponibile("Troppe richieste in poco tempo: riprova tra un minuto.")
    except anthropic.BadRequestError as e:
        raise FotoNonDisponibile(f"Foto non accettata: {e.message}")
    except anthropic.APIConnectionError:
        raise FotoNonDisponibile("Nessun collegamento a internet: compila il modulo a mano o riprova più tardi.")
    except anthropic.APIStatusError as e:
        raise FotoNonDisponibile(f"Il servizio non ha risposto correttamente ({e.status_code}): riprova più tardi.")

    if risposta.stop_reason == "refusal":
        raise FotoNonDisponibile("Il servizio non ha voluto leggere queste foto: compila il modulo a mano.")
    if risposta.stop_reason == "max_tokens":
        raise FotoNonDisponibile("Risposta incompleta: riprova con meno foto.")
    testo = next((b.text for b in risposta.content if b.type == "text"), "")
    try:
        return json.loads(testo)
    except json.JSONDecodeError:
        raise FotoNonDisponibile("Risposta non leggibile: riprova.")


def in_campi(d, editori_esistenti=()):
    """Dal risultato della foto ai campi del catalogo, nello stesso stile della ricerca per ISBN."""
    from . import ricerca_isbn as R
    campi = R.converti({
        "autori": d.get("autori") or [],
        "titolo": d.get("titolo"),
        "sottotitolo": d.get("sottotitolo"),
        "editore": d.get("editore"),
        "citta": d.get("citta"),
        "anno": R._anno(d.get("anno")),
        "pagine": "".join(ch for ch in (d.get("pagine") or "") if ch.isdigit()) or None,
    }, None, editori_esistenti)
    campi.pop("ISBN", None)
    if campi.get("Autore") and d.get("curatela"):
        campi["Autore"] += " - a cura di"
    if d.get("lingua"):
        campi["Lingua"] = d["lingua"]
    if d.get("serie"):
        campi["Serie"] = d["serie"]
    if d.get("titolo_originale"):
        campi["Note 1"] = ("Op. orig. " + d["titolo_originale"] +
                           (", " + d["dati_originale"] if d.get("dati_originale") else ""))
    if d.get("traduttore"):
        campi["Note 2"] = "Traduzione a cura di " + d["traduttore"]
    try:
        if d.get("isbn"):
            campi["ISBN"] = R.isbn_valido(d["isbn"])
    except R.IsbnNonValido:
        campi["ISBN"] = d["isbn"]
    return campi
