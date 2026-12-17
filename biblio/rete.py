"""Uso in rete locale (iPad e telefoni): certificati HTTPS della biblioteca.

Al primo avvio in modalità rete viene creata un'autorità di certificazione (CA) privata
della biblioteca. iPad e telefoni la installano una volta sola; da quel momento si fidano
del Mac, il collegamento è cifrato e l'app può funzionare anche senza il Mac (serve https).

(Stesso meccanismo della Cartella Clinica, con un certificato proprio.)

I certificati vengono creati con il comando `openssl` già presente in macOS e Linux, così
non serve installare librerie da compilare. Le opzioni usate sono compatibili sia con
OpenSSL sia con LibreSSL (la versione inclusa in macOS).
"""
import base64
import hashlib
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import tempfile
from datetime import date, timedelta
from pathlib import Path

GIORNI_CA = 3650
GIORNI_SERVER = 397  # Apple accetta al massimo ~13 mesi
RINNOVO_GIORNI_PRIMA = 30


class ErroreCertificati(RuntimeError):
    pass


def indirizzi_locali():
    """Indirizzo IP del computer nella rete locale (può essere vuoto se offline)."""
    indirizzi = set()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))  # nessun pacchetto viene inviato
            indirizzi.add(s.getsockname()[0])
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            indirizzi.add(info[4][0])
    except OSError:
        pass
    return sorted(i for i in indirizzi if not i.startswith("127.") and _ip_valido(i))


def _ip_valido(testo):
    try:
        ipaddress.IPv4Address(testo)
        return True
    except ValueError:
        return False


def nomi_host():
    nome = re.sub(r"[^A-Za-z0-9-]", "-", socket.gethostname().split(".")[0]) or "biblioteca"
    return [f"{nome}.local", "localhost"]


def _openssl(*argomenti, cartella):
    eseguibile = shutil.which("openssl")
    if not eseguibile:
        raise ErroreCertificati(
            "Il comando 'openssl' non è disponibile su questo computer: la modalità rete (iPad e telefoni) "
            "funziona su Mac e Linux.")
    esito = subprocess.run([eseguibile, *argomenti], cwd=cartella, capture_output=True, text=True)
    if esito.returncode != 0:
        raise ErroreCertificati(f"Creazione del certificato non riuscita: {esito.stderr.strip()[:500]}")


def _privata(percorso):
    try:
        os.chmod(percorso, 0o600)
    except OSError:
        pass


def _configurazione(cn, nomi=(), ips=()):
    righe = [
        "[req]", "distinguished_name = dn", "prompt = no", "",
        "[dn]", f"CN = {cn}", "O = Biblioteca (certificato privato)", "",
        "[v3_ca]",
        "basicConstraints = critical,CA:TRUE,pathlen:0",
        "keyUsage = critical,keyCertSign,cRLSign,digitalSignature",
        "subjectKeyIdentifier = hash", "",
        "[v3_server]",
        "basicConstraints = critical,CA:FALSE",
        "keyUsage = critical,digitalSignature,keyEncipherment",
        "extendedKeyUsage = serverAuth",
        "subjectKeyIdentifier = hash",
        "authorityKeyIdentifier = keyid,issuer",
        "subjectAltName = @alt", "",
        "[alt]",
    ]
    righe += [f"DNS.{i} = {n}" for i, n in enumerate(nomi, 1)]
    righe += [f"IP.{i} = {ip}" for i, ip in enumerate(ips, 1)]
    return "\n".join(righe) + "\n"


def _crea_ca(cartella):
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Path(tmp) / "ca.cnf"
        cfg.write_text(_configurazione(f"Biblioteca {secrets.token_hex(3)}"))
        _openssl("req", "-x509", "-new", "-newkey", "rsa:2048", "-nodes", "-sha256",
                 "-days", str(GIORNI_CA), "-keyout", "ca-chiave.pem", "-out", "ca.pem",
                 "-config", str(cfg), "-extensions", "v3_ca", cartella=cartella)
    _privata(cartella / "ca-chiave.pem")


def _crea_server(cartella, nomi, ips):
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Path(tmp) / "server.cnf"
        cfg.write_text(_configurazione(nomi[0], nomi, ips))
        richiesta = Path(tmp) / "server.csr"
        _openssl("req", "-new", "-newkey", "rsa:2048", "-nodes", "-sha256",
                 "-keyout", "server-chiave.pem", "-out", str(richiesta), "-config", str(cfg),
                 cartella=cartella)
        _openssl("x509", "-req", "-in", str(richiesta), "-CA", "ca.pem", "-CAkey", "ca-chiave.pem",
                 "-set_serial", str(secrets.randbits(63)), "-days", str(GIORNI_SERVER), "-sha256",
                 "-extfile", str(cfg), "-extensions", "v3_server", "-out", "server.pem",
                 cartella=cartella)
    _privata(cartella / "server-chiave.pem")
    (cartella / "server.json").write_text(json.dumps({
        "nomi": nomi, "ips": ips,
        "scadenza": (date.today() + timedelta(days=GIORNI_SERVER)).isoformat()}))


def _server_valido(cartella, nomi, ips):
    try:
        info = json.loads((cartella / "server.json").read_text())
    except (OSError, ValueError):
        return False
    if not (cartella / "server.pem").exists() or not (cartella / "server-chiave.pem").exists():
        return False
    if date.fromisoformat(info["scadenza"]) - date.today() < timedelta(days=RINNOVO_GIORNI_PRIMA):
        return False
    return set(nomi) <= set(info["nomi"]) and set(ips) <= set(info["ips"])


def prepara_certificati(cartella_dati):
    """Crea (se serve) CA e certificato del server. Restituisce i percorsi di cert e chiave."""
    cartella = Path(cartella_dati) / "certificati"
    cartella.mkdir(exist_ok=True)
    if not (cartella / "ca.pem").exists() or not (cartella / "ca-chiave.pem").exists():
        _crea_ca(cartella)
    nomi, ips = nomi_host(), indirizzi_locali() + ["127.0.0.1"]
    if not _server_valido(cartella, nomi, ips):
        _crea_server(cartella, nomi, ips)
    return str(cartella / "server.pem"), str(cartella / "server-chiave.pem")


def impronta_ca(cartella_dati):
    """Impronta SHA-256 della CA, per verificare sull'iPad di aver installato quella giusta."""
    percorso = Path(cartella_dati) / "certificati" / "ca.pem"
    if not percorso.exists():
        return None
    pem = percorso.read_text()
    corpo = re.search(r"-----BEGIN CERTIFICATE-----(.*?)-----END CERTIFICATE-----", pem, re.S)
    if not corpo:
        return None
    esadecimale = hashlib.sha256(base64.b64decode("".join(corpo.group(1).split()))).hexdigest().upper()
    return " ".join(esadecimale[i:i + 4] for i in range(0, 32, 4)) + " …"
