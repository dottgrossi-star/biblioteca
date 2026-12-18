"""Libri inseriti nell'app di iPad e telefoni (anche senza il Mac) e registrati qui alla sincronizzazione.

Ogni libro inserito nell'app ha un codice unico (uuid): se arriva due volte (per esempio perché la
risposta del Mac si è persa) viene registrato una volta sola. Il registro sta in dati/app_registrati.json.

Il numero di inventario scelto nell'app si conserva. Se nel frattempo è stato usato da un altro libro
(per esempio inserito sul Mac o da un altro telefono):
- se era il numero proposto dall'app, il libro riceve il primo numero libero e l'app lo segnala, perché
  va corretto anche sull'etichetta del volume;
- se era stato scritto a mano, il numero non si cambia da solo: il libro viene registrato senza numero
  e l'app avvisa di assegnarlo dal Mac.
Un libro arrivato senza numero resta senza numero (lo si completa dal Mac, vedi «Controlli»).
"""
import datetime as dt
import json
import os
import threading

from . import catalogo as C
from . import colonne as CO

_lock = threading.Lock()


def _percorso(cartella_dati):
    return os.path.join(cartella_dati, "app_registrati.json")


def _leggi_registro(cartella_dati):
    try:
        with open(_percorso(cartella_dati), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _scrivi_registro(cartella_dati, registro):
    tmp = _percorso(cartella_dati) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(registro, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _percorso(cartella_dati))


def copia_per_app(cat):
    libri = cat.libri()
    conf = cat.configurazione()
    return {
        "colonne": conf.tutte,
        "libri": [[l.get(c) for c in conf.tutte] for l in libri],
        # come si chiamano e come si compilano le colonne di questa biblioteca
        "campi": conf.descrizione(),
        "modulo": [d for d in CO.campi_del_modulo(conf) if d["c"] != "Tipo relazione"],
        "prossimo_inventario": C.prossimo_inventario(libri) if conf.usa("Inventario") else None,
        "aggiornata": dt.datetime.now().isoformat(timespec="seconds"),
    }


def registra(cat, cartella_dati, voci):
    """Registra nel catalogo i libri arrivati dall'app. Restituisce un esito per ciascuno."""
    with _lock:
        registro = _leggi_registro(cartella_dati)
        libri = cat.libri()
        conf = cat.configurazione()
        usati = {(l.get("Inventario") or "").strip() for l in libri}
        da_registrare, esiti = [], {}
        for v in voci or []:
            if not isinstance(v, dict) or not v.get("uuid"):
                continue
            uuid = str(v["uuid"])[:64]
            if uuid in registro:
                esiti[uuid] = dict(registro[uuid], uuid=uuid, stato="registrato")
                continue
            libro = C.pulisci(v, conf)
            if not libro.get("Titolo"):
                esiti[uuid] = {"uuid": uuid, "stato": "rifiutato", "motivo": "manca il titolo"}
                continue
            da_registrare.append((uuid, libro, libro.get("Inventario"), bool(v.get("proposto"))))
        # prima si riservano i numeri richiesti ancora liberi, poi si rinumerano solo i conflitti
        conflitti, note = [], {}
        for uuid, libro, richiesto, proposto in da_registrare:
            if not richiesto:
                continue
            if richiesto not in usati:
                usati.add(richiesto)
            elif proposto:
                conflitti.append(libro)
            else:
                libro["Inventario"] = None
                note[uuid] = (f"il numero {richiesto}, scritto a mano, era già usato da un altro libro: il libro è "
                              "stato registrato senza numero, assegnalo dal Mac (Controlli → Senza numero di inventario).")
        riferimento = libri + [l for _, l, _, _ in da_registrare]
        for libro in conflitti:
            libro["Inventario"] = C.prossimo_inventario(riferimento)
            riferimento.append(dict(libro))
        ora = dt.datetime.now().isoformat(timespec="seconds")
        for uuid, libro, richiesto, _ in da_registrare:
            registro[uuid] = {"titolo": libro["Titolo"], "inventario": libro["Inventario"],
                              "inventario_richiesto": richiesto, "registrato_il": ora}
            if uuid in note:
                registro[uuid]["nota"] = note[uuid]
            esiti[uuid] = dict(registro[uuid], uuid=uuid, stato="registrato")
        if da_registrare:
            cat.aggiungi_molti([l for _, l, _, _ in da_registrare], "app")
            _scrivi_registro(cartella_dati, registro)
        return list(esiti.values())
