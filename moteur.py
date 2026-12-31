"""Moteur de Phylactère : planches, repères, sauvegarde, export PDF.

Dérivé de bp_core.py (Balloon Placing 1.0, conçu à l'initiative de Virgile
Turier), modifié en décembre 2026 pour Laurent Laget. Licence : GNU AGPL v3.
Coordonnées en points PDF, dans le repère de la page affichée.
"""
from pathlib import Path
import copy
import hashlib
import json
import math
import os
import re
import shutil
import sys
import tempfile
import time
import uuid

if sys.stdout is None:            # pythonw.exe n'a pas de console
    sys.stdout = sys.stderr = open(os.devnull, "w")
import pymupdf as fitz  # noqa: E402

fitz.TOOLS.mupdf_display_errors(False)
fitz.TOOLS.mupdf_display_warnings(False)

POLICE = "hebo"
EXT = ".phylactere"
TYPES = ("simple", "double", "hors")
REGLAGES = dict(debut=1, taille=14, afficher=True, couleur="#d90000", liseret=True,
                prefixe="P. ", prefixe_word="p", couleur_lettres="#0a8a3a", couleur_planche="#042c53",
                badge=True, muette="Page muette", manga=False, inverse=False)
LISTES = {"lettre": "lettres", "echo": "echos", "bulle": "reperes"}
PROPRES = ("debut", "muette", "manga", "inverse")     # réglages propres à chaque document


class PdfModifie(ValueError):
    """Le PDF a changé depuis la dernière sauvegarde du projet."""


class ProjetModifie(ValueError):
    """Le fichier de projet a été modifié ailleurs (autre PC, synchronisation)."""


def empreinte(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for bloc in iter(lambda: f.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


def meme_fichier(a, b):
    a, b = Path(a), Path(b)
    return a.resolve() == b.resolve() or (a.exists() and b.exists() and os.path.samefile(a, b))


def _insister(action, essais=8):
    """Sous Windows, un antivirus ou une synchronisation peut tenir un fichier un court instant."""
    for k in range(essais):
        try:
            return action()
        except PermissionError:
            if k == essais - 1:
                raise
            time.sleep(.03 * (k + 1))


def ecriture_sure(path, ecrire):
    """Prépare le fichier dans le dossier temporaire du PC, puis dépose son contenu.

    Rien de temporaire dans le dossier de travail, et le fichier existant est modifié
    sur place : une synchronisation (Synology, OneDrive…) y voit une simple modification,
    pas une suppression suivie d'une création."""
    path = Path(path)
    fd, tmp = tempfile.mkstemp(prefix="phy-", suffix=path.suffix)
    os.close(fd)
    try:
        ecrire(Path(tmp))

        def deposer():
            with open(tmp, "rb") as src, open(path, "r+b" if path.exists() else "xb") as f:
                shutil.copyfileobj(src, f, 1 << 20)
                f.truncate()
        _insister(deposer)
    finally:
        try:
            _insister(lambda: os.unlink(tmp))
        except OSError:
            pass


# ---- copie de secours locale ------------------------------------------------
def dossier_secours():
    d = os.environ.get("PHYLACTERE_SECOURS")
    if not d:
        base = os.environ.get("LOCALAPPDATA")
        d = Path(base) / "Phylactere" / "Travaux" if base else Path.home() / ".local/share/phylactere/travaux"
    return Path(d)


def chemin_secours(projet):
    projet = Path(projet).resolve()
    cle = hashlib.sha256(os.path.normcase(str(projet)).encode()).hexdigest()[:12]
    return dossier_secours() / f"{projet.stem[:60]}-{cle}{EXT}"


def _lire_json(path):
    """Contenu du projet, None si absent, {} si illisible."""
    path = Path(path)
    if not path.exists():
        return None
    try:
        d = json.loads(_insister(lambda: path.read_text(encoding="utf-8")))
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


def etat_projet(path):
    """Quelle version ouvrir : "projet", "secours" (travail pas encore reporté) ou "conflit"."""
    path = Path(path).resolve()
    s, d = _lire_json(chemin_secours(path)), _lire_json(path)
    info = (s or {}).get("secours")
    if not isinstance(info, dict) or "pages" not in s:
        return "projet"
    if d is not None and "pages" not in d:
        return "secours"                    # fichier principal abîmé
    if not info.get("attente"):
        return "projet"
    if d is None or d.get("revision") == info.get("base"):
        return "secours"
    return "conflit"


def nom_libre(path):
    path = Path(path)
    n, p = 2, path
    while p.exists():
        p = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    return p


def lire_tailles(path):
    try:
        doc = fitz.open(path)
    except Exception as e:
        raise ValueError(f"Impossible de lire ce PDF : {e}") from e
    with doc:
        if not doc.is_pdf or doc.needs_pass or not len(doc):
            raise ValueError("Ce PDF est vide, non valide ou protégé par un mot de passe.")
        return [(p.rect.width, p.rect.height) for p in doc], [_coupe(p) for p in doc]


def _coupe(page):
    """Page finie, sans les traits de coupe : (x0, y0, x1, y1) dans la page affichée."""
    try:
        r = fitz.Rect(page.trimbox)
        c = page.cropbox
        r = (r + (-c.x0, -c.y0, -c.x0, -c.y0)) * page.rotation_matrix
        r = r.normalize() & page.rect
        if r.width > page.rect.width * .4 and r.height > page.rect.height * .4:
            return tuple(r)
    except Exception:
        pass
    return tuple(page.rect)


def lettre(n):
    """0 → A, 25 → Z, 26 → AA"""
    s = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def mini(page):
    """Signature visuelle 16 × 16 en gris : sert à reconnaître une planche."""
    r = page.rect
    pix = page.get_pixmap(matrix=fitz.Matrix(64 / r.width, 64 / r.height), colorspace=fitz.csGRAY, alpha=False)
    w, h, s, st = pix.width, pix.height, pix.samples, pix.stride
    out = bytearray()
    for j in range(16):
        for i in range(16):
            xs = range(i * w // 16, max(i * w // 16 + 1, (i + 1) * w // 16))
            ys = range(j * h // 16, max(j * h // 16 + 1, (j + 1) * h // 16))
            out.append(sum(s[y * st + x] for y in ys for x in xs) // (len(xs) * len(ys)))
    return out.hex()


def ecart(a, b):
    a, b = bytes.fromhex(a), bytes.fromhex(b)
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def aligner(anciennes, nouvelles, trou=14):
    """Associe chaque ancienne page à une nouvelle, dans l'ordre. None = disparue."""
    n, m = len(anciennes), len(nouvelles)
    if any(x is None for x in anciennes) or any(x is None for x in nouvelles):
        return [i if i < m else None for i in range(n)]
    c = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        for j in range(m + 1):
            if i == 0 or j == 0:
                c[i][j] = (i + j) * trou
            else:
                c[i][j] = min(c[i-1][j-1] + ecart(anciennes[i-1], nouvelles[j-1]),
                              c[i-1][j] + trou, c[i][j-1] + trou)
    res, i, j = [None] * n, n, m
    while i and j:
        if abs(c[i][j] - c[i-1][j-1] - ecart(anciennes[i-1], nouvelles[j-1])) < 1e-9:
            res[i-1] = j - 1
            i, j = i - 1, j - 1
        elif abs(c[i][j] - c[i-1][j] - trou) < 1e-9:
            i -= 1
        else:
            j -= 1
    return res


def page_vide(type_="simple"):
    # reperes : une position par numéro ; echos : [x, y, rang du numéro répété] ; lettres : onomatopées
    return dict(type=type_, reperes=[[], []], echos=[[], []], lettres=[[], []], muettes=[False, False],
                etiquettes=[None, None], numero=None, nom="")


class Projet:
    def __init__(self, source, reglages=None, detecter=True):
        self.source = Path(source).resolve()
        self.digest = empreinte(self.source)
        self.tailles, self.coupes = lire_tailles(self.source)
        self.pages = [page_vide() for _ in self.tailles]
        self.minis = [None] * len(self.pages)
        self.reglages = dict(REGLAGES, **(reglages or {}))
        self.reglages.update({k: REGLAGES[k] for k in PROPRES})
        self.affichage = dict(deux_pages=False, decale=False)
        self.courante = 0
        self.word = None
        self.chemin = None
        self.base = None            # révision connue du fichier de projet
        self.ecrites = set()        # révisions écrites pendant cette séance
        self.passe, self.futur = [], []
        self.doubles_detectees = 0
        if detecter:
            portrait = sum(h > w for w, h in self.tailles)
            if portrait * 2 > len(self.tailles):
                for p, (w, h) in zip(self.pages, self.tailles):
                    if w > h * 1.15:
                        p["type"] = "double"
                        self.doubles_detectees += 1

    # ---- historique -----------------------------------------------------
    def _etat(self):
        return copy.deepcopy((self.pages, self.reglages))

    def noter(self, page=None):
        self.passe.append((self._etat(), page))
        del self.passe[:-300]
        self.futur.clear()

    def _basculer(self, de, vers):
        if not de:
            return False
        etat, page = de.pop()
        vers.append((self._etat(), page))
        self.pages, self.reglages = etat
        return True if page is None else (page,)

    def annuler(self):
        return self._basculer(self.passe, self.futur)

    def retablir(self):
        return self._basculer(self.futur, self.passe)

    # ---- planches -------------------------------------------------------
    def nb_zones(self, page):
        return 2 if self.pages[page]["type"] == "double" else 1

    def ordre(self):
        """Pages du PDF dans l'ordre de lecture."""
        n = len(self.pages)
        return list(range(n - 1, -1, -1)) if self.reglages["manga"] and self.reglages["inverse"] else list(range(n))

    def zone(self, page, x):
        """Demi-planche, dans l'ordre de lecture : 0 = la première lue."""
        if self.nb_zones(page) == 1:
            return 0
        droite = x >= self.tailles[page][0] / 2
        return int(droite != self.reglages["manga"])

    def numeros(self):
        """Numéros de planche de chaque page : [n], [n, n+1] ou []."""
        n, out = self.reglages["debut"], [None] * len(self.pages)
        for i in self.ordre():
            p = self.pages[i]
            if p["numero"] is not None:
                n = p["numero"]
            k = {"simple": 1, "double": 2, "hors": 0}[p["type"]]
            out[i] = list(range(n, n + k))
            n += k
        return out

    def etiquette(self, page, zone, numeros=None):
        nums = (numeros or self.numeros())[page]
        return f"{self.reglages['prefixe']}{nums[zone]}" if nums else self.pages[page]["nom"]

    def titre(self, page, numeros=None):
        nums = (numeros or self.numeros())[page]
        if not nums:
            return self.pages[page]["nom"] or "À ignorer"
        return self.reglages["prefixe"] + "-".join(map(str, nums))

    def nb_bulles(self, page):
        return sum(len(self.pages[page]["reperes"][z]) for z in range(self.nb_zones(page)))

    def total(self):
        return sum(self.nb_bulles(i) for i in range(len(self.pages)))

    def vides(self):
        """Planches ni numérotées ni muettes : [(page, zone)], dans l'ordre de lecture."""
        return [(i, z) for i in self.ordre() if self.pages[i]["type"] != "hors"
                for z in range(self.nb_zones(i))
                if not self.pages[i]["reperes"][z] and not self.pages[i]["muettes"][z]]

    def proches(self):
        """Numéros posés presque au même endroit, sans doute par erreur : [(page, zone, a, b)]."""
        t, out = self.reglages["taille"], []
        for i in self.ordre():
            for z in range(self.nb_zones(i)):
                r = self.pages[i]["reperes"][z]
                for a in range(len(r)):
                    for b in range(a + 1, len(r)):
                        if math.dist(r[a], r[b]) < t * (1.8 if b == a + 1 else 1):
                            out.append((i, z, a + 1, b + 1))
        return out

    def changer_type(self, pages, type_, nom=""):
        assert type_ in TYPES
        pages = [pages] if isinstance(pages, int) else list(pages)
        self.noter(pages[0])
        for page in pages:
            p = self.pages[page]
            groupes = [(pt, [e[:2] for e in p["echos"][z] if e[2] == k])
                       for z in (0, 1) for k, pt in enumerate(p["reperes"][z])]
            lettres = p["lettres"][0] + p["lettres"][1]
            p.update(page_vide(type_), nom=nom, numero=None if type_ == "hors" else p["numero"])
            for pt, echos in groupes:
                z = self.zone(page, pt[0])
                p["echos"][z] += [e + [len(p["reperes"][z])] for e in echos]
                p["reperes"][z].append(pt)
            for pt in lettres:
                p["lettres"][self.zone(page, pt[0])].append(pt)

    def nommer(self, page, nom):
        self.noter(page)
        self.pages[page]["nom"] = nom

    def rendre_muettes(self, cibles, oui=True):
        """cibles : [(page, zone)]. Sans effet sur une planche qui a des numéros."""
        self.noter(cibles[0][0])
        for page, z in cibles:
            if self.pages[page]["type"] != "hors" and not self.pages[page]["reperes"][z]:
                self.pages[page]["muettes"][z] = oui

    def numeroter_depuis(self, page, numero):
        self.noter(page)
        self.pages[page]["numero"] = numero

    # ---- repères --------------------------------------------------------
    def _demi(self, genre, texte):
        """Demi-largeur et demi-hauteur occupées par un repère, liseré compris."""
        t = self.reglages["taille"]
        if genre == "planche" and self.reglages["badge"]:
            return self.largeur(texte, t * .8) / 2 + t * .36, t * .56
        m = t * .1 if self.reglages["liseret"] else 0
        return self.largeur(texte) / 2 + m, t * .37 + m

    def borner(self, page, x, y, genre="bulle", texte=""):
        """Garde le repère entier dans la page."""
        (w, h), (dx, dy) = self.tailles[page], self._demi(genre, texte)
        dx, dy = min(dx + 1.5, w / 2), min(dy + 1.5, h / 2)
        return [max(dx, min(w - dx, float(x))), max(dy, min(h - dy, float(y)))]

    def ajouter(self, page, x, y, rang=None):
        """Pose un repère ; avec rang (0 = premier), l'insère et décale la suite."""
        z = self.zone(page, x)
        self.noter(page)
        p = self.pages[page]
        liste = p["reperes"][z]
        rang = len(liste) if rang is None else max(0, min(len(liste), rang))
        liste.insert(rang, self.borner(page, x, y, "bulle", str(rang + 1)))
        for e in p["echos"][z]:
            e[2] += e[2] >= rang
        p["muettes"][z] = False
        return z, rang

    def supprimer(self, page, zone, i):
        """Renvoie False si une répétition a pris la place : la suite ne bouge pas."""
        self.noter(page)
        p = self.pages[page]
        echos = p["echos"][zone]
        k = next((k for k, e in enumerate(echos) if e[2] == i), None)
        if k is not None:
            p["reperes"][zone][i] = echos.pop(k)[:2]
            return False
        p["reperes"][zone].pop(i)
        for e in echos:
            e[2] -= e[2] > i
        return True

    def deplacer(self, page, zone, i, x, y, genre="bulle"):
        self.noter(page)
        self.pages[page][LISTES[genre]][zone][i][:2] = self.borner(page, x, y)

    def changer_rang(self, page, zone, i, rang):
        self.noter(page)
        p = self.pages[page]
        ordre = list(range(len(p["reperes"][zone])))
        ordre.insert(max(0, min(len(ordre) - 1, rang)), ordre.pop(i))
        p["reperes"][zone] = [p["reperes"][zone][k] for k in ordre]
        for e in p["echos"][zone]:
            e[2] = ordre.index(e[2])

    # -- répétitions
    def repeter(self, page, zone, x, y, i):
        self.noter(page)
        self.pages[page]["echos"][zone].append(self.borner(page, x, y, "bulle", str(i + 1)) + [i])

    def devenir_repetition(self, page, zone, i, j):
        """Le numéro i devient une répétition du numéro j ; la suite se resserre."""
        assert i != j
        self.noter(page)
        p = self.pages[page]
        echos = p["echos"][zone]
        echos.append(p["reperes"][zone].pop(i) + [j])
        for e in echos:
            e[2] = j if e[2] == i else e[2]
            e[2] -= e[2] > i

    def detacher(self, page, zone, k):
        """Une répétition reçoit son propre numéro, à la suite."""
        self.noter(page)
        p = self.pages[page]
        p["reperes"][zone].append(p["echos"][zone].pop(k)[:2])
        return len(p["reperes"][zone])

    def supprimer_echo(self, page, zone, k):
        self.noter(page)
        self.pages[page]["echos"][zone].pop(k)

    # -- lettres
    def ajouter_lettre(self, page, x, y, rang=None):
        z = self.zone(page, x)
        self.noter(page)
        liste = self.pages[page]["lettres"][z]
        rang = len(liste) if rang is None else max(0, min(len(liste), rang))
        liste.insert(rang, self.borner(page, x, y, "lettre", lettre(rang)))
        return z, rang

    def supprimer_lettre(self, page, zone, i):
        self.noter(page)
        self.pages[page]["lettres"][zone].pop(i)

    def nb_reperes(self, page):
        return sum(len(z) for cle in LISTES.values() for z in self.pages[page][cle])

    def vider(self, page):
        self.noter(page)
        for cle in LISTES.values():
            self.pages[page][cle] = [[], []]

    def deplacer_etiquette(self, page, zone, x, y):
        self.noter(page)
        self.pages[page]["etiquettes"][zone] = self.borner(page, x, y, "planche", self.etiquette(page, zone))

    def pos_etiquette(self, page, zone, texte):
        """Par défaut en haut à gauche de la page finie, à l'intérieur des traits de coupe."""
        pos = self.pages[page]["etiquettes"][zone]
        if pos:
            return pos
        dx, dy = self._demi("planche", texte)
        x0, y0 = self.coupes[page][:2]
        droite = self.nb_zones(page) == 2 and zone != int(self.reglages["manga"])
        return [(self.tailles[page][0] / 2 if droite else x0) + 6 + dx, y0 + 6 + dy]

    def largeur(self, texte, taille=None):
        return fitz.get_text_length(texte, fontname=POLICE, fontsize=taille or self.reglages["taille"])

    def regler(self, **kw):
        self.noter()
        if kw.get("manga", self.reglages["manga"]) != self.reglages["manga"]:
            for p in self.pages:          # la moitié lue en premier change de côté
                if p["type"] == "double":
                    for cle in (*LISTES.values(), "muettes", "etiquettes"):
                        p[cle].reverse()
        self.reglages.update(kw)

    def marques(self, page, numeros=None):
        """(genre, zone, rang, texte, position) pour l'écran comme pour l'export."""
        p = self.pages[page]
        for z in range(self.nb_zones(page)):
            if self.reglages["afficher"]:
                texte = self.etiquette(page, z, numeros)
                if texte:
                    yield "planche", z, 0, texte, self.borner(page, *self.pos_etiquette(page, z, texte), "planche", texte)
            for genre, cle in LISTES.items():
                for i, pos in enumerate(p[cle][z]):
                    texte = lettre(i) if genre == "lettre" else str((pos[2] if genre == "echo" else i) + 1)
                    yield genre, z, i, texte, self.borner(page, *pos[:2], genre, texte)

    def couleur(self, genre):
        r = self.reglages
        if genre == "planche" and r["badge"]:
            return r["couleur_planche"]
        return r["couleur_lettres"] if genre == "lettre" else r["couleur"]

    # ---- sauvegarde -----------------------------------------------------
    def donnees(self):
        return dict(logiciel="Phylactère", version=3, sha256=self.digest, tailles=self.tailles,
                    pages=self.pages, reglages=self.reglages, courante=self.courante,
                    minis=self.minis, word=self.word, affichage=self.affichage)

    def chemin_auto(self):
        return self.source.with_suffix(EXT)

    def _texte(self, path, **plus):
        d = dict(self.donnees(), **plus)
        try:
            d["source"] = os.path.relpath(self.source, path.parent)
        except ValueError:  # deux lecteurs Windows différents
            d["source"] = str(self.source)
        return json.dumps(d, ensure_ascii=False, indent=1)

    def secourir(self, attente=True):
        """Copie locale, hors du dossier synchronisé : elle peut être écrite très souvent."""
        self.chemin = Path(self.chemin or nom_libre(self.chemin_auto())).resolve()
        f = chemin_secours(self.chemin)
        f.parent.mkdir(parents=True, exist_ok=True)
        texte = self._texte(self.chemin, secours=dict(chemin=str(self.chemin), base=self.base,
                                                      attente=attente, date=time.time()))
        tmp = f.with_suffix(".tmp")
        tmp.write_text(texte, encoding="utf-8")
        _insister(lambda: os.replace(tmp, f))

    def enregistrer(self, path=None, forcer=False):
        """Fichier de projet à côté du PDF : écrit rarement, et sur place."""
        path = Path(path or self.chemin or nom_libre(self.chemin_auto())).resolve()
        if meme_fichier(path, self.source):
            raise ValueError("Impossible d'écraser le PDF original.")
        if not forcer:
            d = _lire_json(path)
            if d and d.get("revision") != self.base and d.get("revision") not in self.ecrites:
                raise ProjetModifie("Le projet a été modifié ailleurs.")
        rev = uuid.uuid4().hex
        texte = self._texte(path, revision=rev)
        ecriture_sure(path, lambda p: p.write_text(texte, encoding="utf-8"))
        self.chemin, self.base = path, rev
        self.ecrites.add(rev)
        try:
            self.secourir(attente=False)
        except OSError:
            pass

    @classmethod
    def ouvrir(cls, path, source=None, accepter_modifie=False, secours=False):
        path = Path(path).resolve()
        try:
            d = json.loads((chemin_secours(path) if secours else path).read_text(encoding="utf-8"))
            version = d["version"]
            src = Path(source) if source else path.parent / d["source"]
        except (KeyError, TypeError, UnicodeDecodeError, json.JSONDecodeError) as e:
            raise ValueError("Ce fichier n'est pas un projet lisible.") from e
        if version not in (1, 2, 3):
            raise ValueError("Ce projet vient d'une version plus récente de Phylactère. Mets le logiciel à jour pour l'ouvrir.")
        if not src.exists():
            raise FileNotFoundError(str(src))
        pr = cls(src, detecter=False)
        modifie = pr.digest != d.get("sha256")
        if modifie and not accepter_modifie:
            raise PdfModifie("Le PDF a changé depuis la dernière sauvegarde.")
        try:
            pages, regl, tailles, minis = cls._verifier(d, version, pr)
        except (KeyError, TypeError, IndexError, AttributeError) as e:
            raise ValueError("Ce projet est abîmé.") from e
        pr.reglages = regl
        if version >= 2:
            pr.chemin = path
            pr.base = (_lire_json(path) or {}).get("revision") if secours else d.get("revision")
            pr.word = d.get("word") if isinstance(d.get("word"), str) else None
            aff = d.get("affichage")
            if isinstance(aff, dict):
                pr.affichage = {k: bool(aff.get(k)) for k in pr.affichage}
        if modifie:
            pr.bilan = pr._adapter(pages, tailles, minis)
        else:
            if len(pages) != len(pr.pages):
                raise ValueError("Nombre de pages incohérent dans le projet.")
            pr.pages, pr.minis = pages, minis
            c = d.get("courante", d.get("current", 0))
            pr.courante = c if isinstance(c, int) and 0 <= c < len(pages) else 0
        return pr

    @staticmethod
    def _verifier(d, version, pr):
        def point(p):
            ok = (isinstance(p, list) and len(p) == 2 and
                  all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in p))
            if not ok:
                raise ValueError("Repères invalides dans le projet.")
            return [float(p[0]), float(p[1])]

        def entier(v, a, b):
            if not isinstance(v, int) or isinstance(v, bool) or not a <= v <= b:
                raise ValueError("Réglages invalides dans le projet.")
            return v

        regl, pages = dict(REGLAGES), []
        if version == 1:
            regl.update(debut=entier(d["start"], 1, 99999), taille=entier(d["fontsize"], 6, 72),
                        afficher=bool(d["show_labels"]))
            for reperes, lab in zip(d["pages"], d["labels"]):
                p = page_vide()
                p["reperes"][0] = [point(x) for x in reperes]
                p["etiquettes"][0] = point(lab) if lab is not None else None
                pages.append(p)
            return pages, regl, pr.tailles, [None] * len(pages)
        r = d["reglages"]
        regl.update(debut=entier(r["debut"], 0, 99999), taille=entier(r["taille"], 6, 72),
                    afficher=bool(r["afficher"]), liseret=bool(r["liseret"]),
                    prefixe=str(r["prefixe"])[:20], prefixe_word=str(r["prefixe_word"])[:20])
        for k in ("couleur", "couleur_lettres", "couleur_planche"):
            if re.fullmatch(r"#[0-9a-fA-F]{6}", str(r.get(k))):
                regl[k] = r[k]
        for k in ("badge", "manga", "inverse"):
            regl[k] = bool(r.get(k, regl[k]))
        regl["muette"] = str(r.get("muette") or regl["muette"])[:60]

        def echo(e, n):
            return point(e[:2]) + [entier(e[2], 0, n - 1)]
        for q in d["pages"]:
            if q["type"] not in TYPES or len(q["reperes"]) != 2:
                raise ValueError("Planche invalide dans le projet.")
            echos, lettres, muettes = q.get("echos", [[], []]), q.get("lettres", [[], []]), q.get("muettes", [False] * 2)
            pages.append(dict(type=q["type"], nom=str(q["nom"])[:60], muettes=[bool(muettes[0]), bool(muettes[1])],
                              echos=[[echo(e, len(q["reperes"][z])) for e in echos[z]] for z in (0, 1)],
                              lettres=[[point(x) for x in lettres[z]] for z in (0, 1)],
                              numero=None if q["numero"] is None else entier(q["numero"], 0, 99999),
                              reperes=[[point(x) for x in z] for z in q["reperes"]],
                              etiquettes=[point(x) if x is not None else None for x in q["etiquettes"][:2]]))
        tailles = [tuple(point(list(t))) for t in d["tailles"]]
        minis = [m if isinstance(m, str) and re.fullmatch(r"[0-9a-f]{512}", m) else None for m in d["minis"]]
        if not len(tailles) == len(minis) == len(pages):
            raise ValueError("Projet incohérent.")
        return pages, regl, tailles, minis

    # ---- PDF corrigé ----------------------------------------------------
    def calculer_minis(self):
        with fitz.open(self.source) as doc:
            for i, page in enumerate(doc):
                if self.minis[i] is None:
                    self.minis[i] = mini(page)

    def _adapter(self, pages, tailles, minis):
        self.calculer_minis()
        lien = aligner(minis, self.minis)
        perdus = 0
        for i, j in enumerate(lien):
            p = pages[i]
            if j is None:
                perdus += len(p["reperes"][0]) + len(p["reperes"][1])
                continue
            kx, ky = self.tailles[j][0] / tailles[i][0], self.tailles[j][1] / tailles[i][1]
            conv = lambda pt: self.borner(j, pt[0] * kx, pt[1] * ky) + pt[2:]
            self.pages[j] = dict(p, **{cle: [[conv(x) for x in z] for z in p[cle]] for cle in LISTES.values()},
                                 etiquettes=[conv(x) if x else None for x in p["etiquettes"]])
        gardees = {j for j in lien if j is not None}
        return dict(perdus=perdus, retirees=[i + 1 for i, j in enumerate(lien) if j is None],
                    ajoutees=[j + 1 for j in range(len(self.pages)) if j not in gardees])

    def remplacer_pdf(self, nouveau):
        """Nouveau projet sur le PDF corrigé, repères reportés. Renvoie (projet, bilan)."""
        if empreinte(self.source) == self.digest:
            self.calculer_minis()
        pr = Projet(nouveau, self.reglages, detecter=False)
        pr.reglages = dict(self.reglages)
        bilan = pr._adapter(copy.deepcopy(self.pages), self.tailles, self.minis)
        pr.word, pr.chemin, pr.affichage = self.word, self.chemin, dict(self.affichage)
        pr.courante = min(self.courante, len(pr.pages) - 1)
        return pr, bilan

    # ---- export ---------------------------------------------------------
    def exporter(self, path, avancement=None):
        path = Path(path).resolve()
        if meme_fichier(path, self.source) or (self.chemin and meme_fichier(path, self.chemin)):
            raise ValueError("L'export ne doit pas écraser le PDF original ni le projet.")
        if empreinte(self.source) != self.digest:
            raise PdfModifie("Le PDF original a été modifié depuis l'ouverture. Rouvre-le avant d'exporter.")
        rgb = lambda c: tuple(int(c[i:i + 2], 16) / 255 for i in (1, 3, 5))
        t0, nums, badge = self.reglages["taille"], self.numeros(), self.reglages["badge"]

        def ecrire(tmp):
            with fitz.open(self.source) as doc:
                for i, page in enumerate(doc):
                    marques = list(self.marques(i, nums))
                    if marques and not page.is_wrapped:
                        page.wrap_contents()
                    for genre, _, _, texte, (x, y) in marques:
                        coul, t = rgb(self.couleur(genre)), t0
                        if genre == "planche" and badge:
                            dx, dy = self._demi(genre, texte)
                            r = (fitz.Rect(x - dx, y - dy, x + dx, y + dy) * page.derotation_matrix).normalize()
                            page.draw_rect(r, color=(1, 1, 1), fill=coul, width=t0 * .07, radius=.22, overlay=True)
                            t, coul = t0 * .8, (1, 1, 1)
                        pt = fitz.Point(x - self.largeur(texte, t) / 2, y + t * 0.36) * page.derotation_matrix
                        kw = dict(fontname=POLICE, fontsize=t, rotate=page.rotation, overlay=True)
                        if self.reglages["liseret"] and t == t0:
                            page.insert_text(pt, texte, color=(1, 1, 1), render_mode=1, border_width=0.2, **kw)
                        page.insert_text(pt, texte, color=coul, **kw)
                    if avancement:
                        avancement(i + 1, len(doc))
                doc.save(str(tmp), garbage=1, deflate=True)
        ecriture_sure(path, ecrire)


def rendre(path, i, echelle, avec_mini=False):
    """Exécuté dans un autre processus : l'interface ne se fige jamais.
    Le PDF est refermé aussitôt pour ne pas le verrouiller sous Windows."""
    with fitz.open(path) as doc:
        page = doc[i]
        pix = page.get_pixmap(matrix=fitz.Matrix(echelle, echelle), alpha=False)
        return i, echelle, pix.width, pix.height, pix.stride, bytes(pix.samples), mini(page) if avec_mini else None
