"""Più biblioteche nello stesso programma (al massimo tre), ognuna con il suo catalogo Excel, le sue copie
di sicurezza e la sua numerazione d'inventario.

La prima biblioteca usa la cartella dei dati come prima (dati/catalogo.xlsx, dati/copie): chi aveva già
il programma non deve spostare niente. Le altre stanno in dati/biblioteche/<numero>/. L'elenco con i nomi
è in dati/biblioteche.json. Una biblioteca tolta dall'elenco non viene cancellata: la sua cartella va in
dati/biblioteche_archiviate/.
"""
import datetime as dt
import json
import os
import shutil
import threading

from . import catalogo as C

MASSIMO = 3
NOME_PREDEFINITO = "Biblioteca"


class ErroreBiblioteche(ValueError):
    pass


class Biblioteche:
    def __init__(self, cartella_dati):
        self.dati = cartella_dati
        self._cataloghi = {}
        self._lock = threading.RLock()

    # ------------------------------------------------------------ elenco
    @property
    def _file(self):
        return os.path.join(self.dati, "biblioteche.json")

    def elenco(self):
        try:
            with open(self._file, encoding="utf-8") as f:
                voci = [v for v in json.load(f) if isinstance(v, dict) and v.get("id")]
        except (OSError, ValueError):
            voci = []
        if not any(v["id"] == "1" for v in voci):
            voci.insert(0, {"id": "1", "nome": NOME_PREDEFINITO})
        return voci

    def _scrivi(self, voci):
        tmp = self._file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(voci, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self._file)

    def trova(self, ident):
        return next((v for v in self.elenco() if v["id"] == str(ident)), None)

    def cartella(self, ident):
        ident = str(ident)
        return self.dati if ident == "1" else os.path.join(self.dati, "biblioteche", ident)

    def catalogo(self, ident):
        ident = str(ident)
        with self._lock:
            if ident not in self._cataloghi:
                cartella = self.cartella(ident)
                self._cataloghi[ident] = C.Catalogo(os.path.join(cartella, "catalogo.xlsx"),
                                                    os.path.join(cartella, "copie"))
            return self._cataloghi[ident]

    # ------------------------------------------------------------ modifiche
    @staticmethod
    def _nome_valido(nome):
        nome = " ".join((nome or "").split())[:60]
        if not nome:
            raise ErroreBiblioteche("Scrivi il nome della biblioteca.")
        return nome

    def aggiungi(self, nome):
        with self._lock:
            voci = self.elenco()
            if len(voci) >= MASSIMO:
                raise ErroreBiblioteche(f"Si possono avere al massimo {MASSIMO} biblioteche.")
            nome = self._nome_valido(nome)
            if any(v["nome"].lower() == nome.lower() for v in voci):
                raise ErroreBiblioteche(f"C'è già una biblioteca che si chiama «{nome}».")
            usati = {v["id"] for v in voci}
            ident = next(str(n) for n in range(2, MASSIMO + 2) if str(n) not in usati)
            os.makedirs(self.cartella(ident), exist_ok=True)
            voci.append({"id": ident, "nome": nome})
            self._scrivi(voci)
            self._cataloghi.pop(ident, None)
            return ident

    def rinomina(self, ident, nome):
        with self._lock:
            voci = self.elenco()
            nome = self._nome_valido(nome)
            if any(v["nome"].lower() == nome.lower() and v["id"] != str(ident) for v in voci):
                raise ErroreBiblioteche(f"C'è già una biblioteca che si chiama «{nome}».")
            for v in voci:
                if v["id"] == str(ident):
                    v["nome"] = nome
            self._scrivi(voci)

    def archivia(self, ident):
        """Toglie la biblioteca dall'elenco; i suoi file restano in dati/biblioteche_archiviate/."""
        ident = str(ident)
        with self._lock:
            if ident == "1":
                raise ErroreBiblioteche("La prima biblioteca non si può togliere.")
            voci = self.elenco()
            voce = next((v for v in voci if v["id"] == ident), None)
            if not voce:
                raise ErroreBiblioteche("Biblioteca non trovata.")
            cartella = self.cartella(ident)
            if os.path.isdir(cartella):
                archivio = os.path.join(self.dati, "biblioteche_archiviate")
                os.makedirs(archivio, exist_ok=True)
                ora = dt.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
                pulito = "".join(ch if ch.isalnum() else "_" for ch in voce["nome"])[:40]
                shutil.move(cartella, os.path.join(archivio, f"{ora}_{pulito}"))
            self._scrivi([v for v in voci if v["id"] != ident])
            self._cataloghi.pop(ident, None)
            return voce["nome"]
