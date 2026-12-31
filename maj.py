"""Recherche d'une nouvelle version sur GitHub. Fait partie de Phylactère (GNU AGPL v3).

Une seule requête anonyme, au plus une fois par jour. Rien n'est téléchargé ni installé."""
import json
import re
import threading
import urllib.error
import urllib.request

from PySide6.QtCore import QObject, Signal

DEPOT = "https://github.com/Quickslator/phylactere"
ADRESSE = "https://api.github.com/repos/Quickslator/phylactere/releases/latest"


def numero(texte):
    """« v1.10 » → (1, 10) ; les zéros finaux ne comptent pas."""
    m = re.match(r"v?(\d+(?:\.\d+)*)", str(texte).strip())
    if not m:
        return None
    n = [int(x) for x in m.group(1).split(".")]
    while len(n) > 1 and not n[-1]:
        n.pop()
    return tuple(n)


def nouvelle(reponse, version, beta=False):
    """(numéro, lien) si la réponse de GitHub annonce mieux que la version installée."""
    if not isinstance(reponse, dict) or reponse.get("draft") or reponse.get("prerelease"):
        return None
    n, lien = numero(reponse.get("tag_name", "")), str(reponse.get("html_url", ""))
    if not n or not lien.startswith(DEPOT + "/releases/"):
        return None
    # La numérotation publique repart à 1.0 : pour une bêta, toute version publiée est plus récente.
    if beta or n > numero(version):
        return ".".join(map(str, n if len(n) > 1 else (*n, 0))), lien
    return None


class Recherche(QObject):
    finie = Signal(object, str)      # (nouvelle version ou None, erreur éventuelle)

    def lancer(self, version, beta):
        def f():
            res, erreur = None, ""
            try:
                q = urllib.request.Request(ADRESSE, headers={"User-Agent": "Phylactere", "Accept": "application/vnd.github+json"})
                with urllib.request.urlopen(q, timeout=8) as r:
                    res = nouvelle(json.loads(r.read(2_000_000)), version, beta)
            except urllib.error.HTTPError as e:
                if e.code != 404:       # 404 : aucune version publiée pour l'instant
                    erreur = f"GitHub a répondu {e.code}."
            except Exception:
                erreur = "Impossible de joindre GitHub. Vérifie ta connexion à Internet."
            try:
                self.finie.emit(res, erreur)
            except RuntimeError:
                pass                    # fenêtre déjà fermée
        threading.Thread(target=f, daemon=True).start()
