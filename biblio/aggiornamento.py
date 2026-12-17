"""Aggiornamento del programma da GitHub, senza mai toccare la cartella dei dati.

Il codice della biblioteca è pubblico: non serve nessuna chiave di accesso.

Due casi:
- copia scaricata con `git clone`: si fa `git pull`;
- copia installata dall'archivio (installa_mac.sh, o ZIP scaricato): si scarica l'archivio della nuova
  versione e si sostituiscono i file del programma; la versione di prima resta in `versione_precedente/`
  e, se qualcosa va storto, i file tornano come prima.
In entrambi i casi poi si installano i componenti richiesti e il programma si riavvia da solo.
"""
import json
import os
import shutil
import ssl
import stat
import subprocess
import sys
import urllib.error
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

REPOSITORY = "dottgrossi-star/biblioteca"
URL_GIT = f"https://github.com/{REPOSITORY}.git"
CARTELLA_PROGRAMMA = Path(__file__).resolve().parent.parent
PRECEDENTE = "versione_precedente"
STAGING = ".aggiornamento_nuovo"
# voci della cartella del programma che l'aggiornamento non tocca mai
PROTETTE = {"dati", ".venv", "venv", ".git", PRECEDENTE, STAGING, "__pycache__", ".pytest_cache"}
TIMEOUT = 60


class ErroreAggiornamento(RuntimeError):
    pass


def _contesto_ssl():
    if os.environ.get("SSL_CERT_FILE"):               # certificati indicati a mano (reti con proxy)
        return ssl.create_default_context(cafile=os.environ["SSL_CERT_FILE"])
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


# ------------------------------------------------------------------ GitHub

def _richiesta(url, accetta="application/vnd.github+json"):
    intestazioni = {"Accept": accetta, "User-Agent": "Biblioteca", "X-GitHub-Api-Version": "2022-11-28"}
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=intestazioni), timeout=TIMEOUT,
                                    context=_contesto_ssl()) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code == 403:
            raise ErroreAggiornamento("GitHub chiede di aspettare un po' prima di controllare di nuovo: "
                                      "riprova tra qualche minuto.") from e
        if e.code == 404:
            raise ErroreAggiornamento("Il programma non è stato trovato su GitHub.") from e
        raise ErroreAggiornamento(f"GitHub ha risposto con un errore ({e.code}).") from e
    except (urllib.error.URLError, TimeoutError, OSError, ssl.SSLError) as e:
        raise ErroreAggiornamento("GitHub non è raggiungibile: controlla la connessione a internet.") from e


def _api(percorso):
    return json.loads(_richiesta(f"https://api.github.com/{percorso.lstrip('/')}"))


def _novita(commit):
    elenco = []
    for c in commit:
        righe = c["commit"]["message"].strip().splitlines()
        dettagli, paragrafo = [], []
        for r in righe[1:] + [""]:                       # i paragrafi del messaggio, uniti in una riga
            if r.startswith(("Co-Authored-By", "Claude-Session")):
                continue
            if r.strip():
                paragrafo.append(r.strip("- ").strip())
            elif paragrafo:
                dettagli.append(" ".join(paragrafo))
                paragrafo = []
        elenco.append({"titolo": righe[0], "dettagli": dettagli, "data": c["commit"]["committer"]["date"][:10]})
    return elenco


def ultima_versione(installata=None, repository=REPOSITORY):
    """Ultima versione disponibile e novità rispetto a quella installata."""
    ramo = _api(f"repos/{repository}")["default_branch"]
    ultima = _api(f"repos/{repository}/commits/{ramo}")
    sha = ultima["sha"]
    aggiornato = installata == sha
    commit = []
    if not aggiornato:
        if installata:
            try:
                confronto = _api(f"repos/{repository}/compare/{installata}...{sha}")
                commit = list(reversed(confronto.get("commits", [])))
            except ErroreAggiornamento:
                commit = []
        if not commit:
            commit = _api(f"repos/{repository}/commits?sha={ramo}&per_page=10")
    return {"sha": sha, "ramo": ramo, "data": ultima["commit"]["committer"]["date"][:10],
            "aggiornato": aggiornato, "novita": _novita(commit)}


# ------------------------------------------------------------------ versione installata

def con_git(programma=None):
    return (Path(programma or CARTELLA_PROGRAMMA) / ".git").exists()


def _git(programma, *argomenti):
    ambiente = dict(os.environ, GIT_TERMINAL_PROMPT="0")      # mai fermarsi a chiedere una password
    try:
        return subprocess.run(["git", *argomenti], cwd=programma, capture_output=True, text=True,
                              env=ambiente, timeout=TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ErroreAggiornamento(f"git non funziona su questo computer: {e}") from e


def versione_installata(cartella_dati, programma=None):
    programma = Path(programma or CARTELLA_PROGRAMMA)
    if con_git(programma):
        esito = _git(programma, "log", "-1", "--format=%H %cs")
        if esito.returncode == 0 and esito.stdout.strip():
            sha, data = esito.stdout.split()
            return {"sha": sha, "data": data, "git": True}
        return {"git": True}
    try:
        return json.loads((Path(cartella_dati) / "versione.json").read_text())
    except (OSError, ValueError):
        return {}


def registra_versione(cartella_dati, sha, data):
    (Path(cartella_dati) / "versione.json").write_text(json.dumps({
        "sha": sha, "data": data, "installata_il": datetime.now().strftime("%Y-%m-%d %H:%M")}))


# ------------------------------------------------------------------ applicazione

def installa_componenti(requisiti):
    """Installa i componenti richiesti dalla nuova versione nell'ambiente del programma."""
    esito = subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check",
                            "-r", str(requisiti)], capture_output=True, text=True)
    if esito.returncode != 0:
        raise ErroreAggiornamento("Installazione dei componenti non riuscita:\n" + esito.stderr.strip()[-1500:])


def _rendi_eseguibili(programma):
    for script in [*programma.glob("*.command"), *programma.glob("*.sh")]:
        script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def aggiorna_con_git(programma, installa=installa_componenti):
    prima = _git(programma, "rev-parse", "HEAD").stdout.strip()
    esito = _git(programma, "pull", "--ff-only", URL_GIT, "HEAD")
    if esito.returncode != 0:
        raise ErroreAggiornamento("git pull non è riuscito:\n" + (esito.stderr or esito.stdout).strip()[-1500:])
    try:
        installa(programma / "requirements.txt")
    except ErroreAggiornamento:
        _git(programma, "reset", "--hard", prima)               # si torna alla versione di prima
        raise
    _rendi_eseguibili(programma)


def scarica(sha, repository=REPOSITORY):
    return _richiesta(f"https://api.github.com/repos/{repository}/zipball/{sha}", accetta="*/*")


def _radice_archivio(cartella):
    for candidata in [cartella, *[p for p in cartella.iterdir() if p.is_dir()]]:
        if (candidata / "avvia.py").is_file() and (candidata / "biblio" / "__init__.py").is_file():
            return candidata
    raise ErroreAggiornamento("L'archivio scaricato non contiene il programma.")


def _estrai(archivio, destinazione):
    try:
        with zipfile.ZipFile(archivio) as z:
            for voce in z.infolist():
                percorso = (destinazione / voce.filename).resolve()
                if destinazione.resolve() not in percorso.parents and percorso != destinazione.resolve():
                    raise ErroreAggiornamento("Archivio non valido.")
            z.extractall(destinazione)
    except zipfile.BadZipFile as e:
        raise ErroreAggiornamento("L'archivio scaricato è danneggiato.") from e


def applica(contenuto_zip, cartella_dati, sha, data, cartella_programma=None, installa=installa_componenti):
    """Sostituisce i file del programma con quelli dell'archivio. Restituisce le voci aggiornate."""
    programma = Path(cartella_programma or CARTELLA_PROGRAMMA)
    dati = Path(cartella_dati).resolve()
    if con_git(programma):
        raise ErroreAggiornamento("Questa copia del programma è gestita con git.")
    if programma.resolve() in dati.parents and dati.relative_to(programma.resolve()).parts[0] not in PROTETTE:
        raise ErroreAggiornamento("La cartella dei dati si trova in una posizione non protetta: aggiornamento annullato.")

    staging = programma / STAGING
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir()
    precedente = programma / PRECEDENTE
    spostate_vecchie, inserite = [], []
    try:
        archivio = staging / "archivio.zip"
        archivio.write_bytes(contenuto_zip)
        estratto = staging / "estratto"
        _estrai(archivio, estratto)
        radice = _radice_archivio(estratto)
        voci = sorted(p.name for p in radice.iterdir() if p.name not in PROTETTE)
        if (radice / "requirements.txt").is_file():
            installa(radice / "requirements.txt")

        shutil.rmtree(precedente, ignore_errors=True)
        precedente.mkdir()
        for nome in voci:
            if (programma / nome).exists():
                os.replace(programma / nome, precedente / nome)
                spostate_vecchie.append(nome)
            os.replace(radice / nome, programma / nome)
            inserite.append(nome)
    except Exception:
        for nome in inserite:  # ritorno alla versione di prima
            destinazione = programma / nome
            if destinazione.is_dir():
                shutil.rmtree(destinazione, ignore_errors=True)
            else:
                destinazione.unlink(missing_ok=True)
        for nome in spostate_vecchie:
            os.replace(precedente / nome, programma / nome)
        raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    _rendi_eseguibili(programma)
    registra_versione(dati, sha, data)
    return inserite


def riavvia():
    """Riavvia il programma nello stesso processo (la finestra del Terminale resta la stessa)."""
    argomenti = [a for a in sys.argv[1:] if a != "--no-browser"] + ["--no-browser"]
    os.execv(sys.executable, [sys.executable, str(Path(sys.argv[0]).resolve()), *argomenti])
