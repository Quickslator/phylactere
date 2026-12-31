"""Lien avec Word : document prêt à remplir et contrôle de concordance.
Fait partie de Phylactère (GNU AGPL v3)."""
import re
from docx import Document
from docx.oxml.ns import qn
from docx.oxml import OxmlElement
from docx.shared import Mm, Pt
from moteur import ecriture_sure


def planches(projet):
    """Planches dans l'ordre de lecture : titre Word, numéro, nb de bulles, page du PDF, muette."""
    out, nums = [], projet.numeros()
    for i in projet.ordre():
        p = projet.pages[i]
        for z in range(projet.nb_zones(i)):
            n = len(p["reperes"][z])
            if nums[i]:
                out.append(dict(titre=f"{projet.reglages['prefixe_word']}{nums[i][z]}", numero=nums[i][z], nb=n, page=i,
                                muette=p["muettes"][z] and not n))
            elif n:
                out.append(dict(titre=p["nom"] or f"Page {i + 1} du PDF", numero=None, nb=n, page=i, muette=False))
    return out


def creer_word(projet, path):
    doc = Document()
    s = doc.sections[0]
    s.page_width, s.page_height = Mm(210), Mm(297)
    s.left_margin = s.right_margin = s.top_margin = s.bottom_margin = Mm(25)
    st = doc.styles["Normal"]
    st.font.name, st.font.size = "Calibri", Pt(11)
    st.paragraph_format.space_after = st.paragraph_format.space_before = Pt(0)
    st.paragraph_format.line_spacing = 1
    for lang in st.element.rPr.findall(qn("w:lang")):
        st.element.rPr.remove(lang)
    lang = OxmlElement("w:lang")
    lang.set(qn("w:val"), "fr-FR")
    st.element.rPr.append(lang)
    doc.core_properties.author = ""
    doc.core_properties.comments = ""
    doc.core_properties.title = projet.source.stem
    for k, pl in enumerate(planches(projet)):
        if k:
            doc.add_paragraph()
        doc.add_paragraph(pl["titre"])
        if pl["muette"]:
            doc.add_paragraph(projet.reglages["muette"])
        for n in range(1, pl["nb"] + 1):
            doc.add_paragraph(str(n))
            doc.add_paragraph()
    ecriture_sure(path, lambda t: doc.save(str(t)))


def lignes(path):
    """Texte ligne à ligne, tableaux et insertions suivies compris, suppressions exclues."""
    try:
        corps = Document(str(path)).element.body
    except PermissionError:
        raise
    except Exception as e:
        raise ValueError("Ce fichier Word est illisible (il faut un .docx).") from e
    for p in corps.iter(qn("w:p")):
        texte = ""
        for e in p.iter(qn("w:t"), qn("w:br"), qn("w:cr"), qn("w:tab")):
            if e.tag == qn("w:t"):
                texte += e.text or ""
            elif e.tag == qn("w:tab"):
                if e.getparent().tag == qn("w:r"):
                    texte += "\t"
            else:
                texte += "\n"
        yield from texte.split("\n")


TITRE = re.compile(r"(?:planches?|pages?|pl|p)[\s.°:]*(\d+)(?:\s*(?:-|–|—|/|&|et|à)\s*(?:p[\s.]*)?(\d+))?\s*[.:]?(?:\s*[(\[].*[)\]])?", re.I)
SEUL = re.compile(r"(\d{1,3})\s*[.):\-–]?")
AVEC = re.compile(r"(\d{1,3})\s*(?:[.):]\s+|\t\s*|\s+[-–—]\s+)(\S.*)")


def lire_word(path, prefixe="", noms=()):
    """Découpe le Word en planches. Chaque bulle : [numéro, a_du_texte]."""
    noms = {n.casefold().strip(): n for n in noms}
    perso = re.compile(re.escape(prefixe.strip()) + r"\s*(\d+)(?:\s*[(\[].*[)\]])?", re.I) if prefixe.strip() else None
    out, cour = [], None
    toutes = [l.replace("\u00a0", " ").replace("\u202f", " ").strip() for l in lignes(path)]
    toutes = [l for l in toutes if l]
    for l, suivante in zip(toutes, toutes[1:] + [""]):
        m = TITRE.fullmatch(l) or (perso and perso.fullmatch(l))
        if m or l.casefold() in noms:
            fin = m.group(2) if m and m.re.groups > 1 else None
            cour = dict(titre=l, numero=int(m.group(1)) if m else None, fin=int(fin) if fin else None,
                        nom=noms.get(l.casefold()) if not m else None, bulles=[], intro=[])
            out.append(cour)
            continue
        if cour is None:
            continue
        b = cour["bulles"]
        dernier = b[-1][0] if b else 0
        # Une bulle peut contenir un nombre seul (« 3 ») : on suit donc la suite logique.
        attente = bool(b) and not b[-1][1]
        m = SEUL.fullmatch(l)
        if m:
            n = int(m.group(1))
            if (n == dernier + 1 and not (attente and suivante == l)) or (not attente and dernier <= n <= dernier + 5 and n):
                b.append([n, False])
                continue
        m = AVEC.fullmatch(l)
        if m and int(m.group(1)) == dernier + 1:
            b.append([dernier + 1, True])
            continue
        if b:
            b[-1][1] = True
        else:
            cour["intro"].append(l)
    return out


def _nu(texte):
    return re.sub(r"\W+", " ", texte.casefold()).strip()


A_NUMEROTER = "pas encore numérotée dans le PDF"


def comparer(projet, path):
    """Une ligne par planche : (planche, page PDF, nb PDF, nb Word, liste de remarques)."""
    pdf = planches(projet)
    lu = lire_word(path, projet.reglages["prefixe_word"], [p["titre"] for p in pdf if p["numero"] is None])
    if not lu:
        raise ValueError("Aucune planche reconnue dans ce Word.\n\nLe logiciel cherche des lignes comme « p4 », « P. 4 », "
                         "« Page 4 » ou « Planche 4 », puis le numéro de chaque bulle en début de ligne.")
    par_cle, doublons = {}, set()
    for w in lu:
        cle = w["numero"] if w["numero"] is not None else w["nom"]
        if cle in par_cle:
            doublons.add(cle)
            par_cle[cle]["bulles"] += w["bulles"]
            par_cle[cle]["intro"] += w["intro"]
        else:
            par_cle[cle] = w
    res, vues = [], set()
    for p in pdf:
        cle = p["numero"] if p["numero"] is not None else p["titre"]
        w = par_cle.get(cle)
        if w is None:
            groupe = next((g for g in lu if g["fin"] and g["numero"] < (p["numero"] or -1) <= g["fin"]), None)
            if groupe:
                res.append((p["titre"], p["page"], p["nb"], None, [f"regroupée sous « {groupe['titre']} » : à vérifier à la main"]))
            elif p["nb"] or p["muette"]:
                res.append((p["titre"], p["page"], p["nb"], 0, ["planche absente du Word"]))
            else:
                res.append((p["titre"], p["page"], 0, 0, []))
            continue
        vues.add(cle)
        nums = [n for n, _ in w["bulles"]]
        rem = []
        if cle in doublons:
            rem.append("planche présente deux fois dans le Word")
        dit_muette = any(_nu(l) == _nu(projet.reglages["muette"]) for l in w["intro"])
        if p["muette"]:
            if nums:
                rem.append("muette dans le PDF, mais des bulles dans le Word")
            elif not dit_muette:
                rem.append(f"mention « {projet.reglages['muette']} » absente du Word")
            res.append((p["titre"], p["page"], 0, len(nums), rem))
            continue
        # Sans repère dans le PDF, on ne contrôle que la suite des numéros du Word.
        fin = p["nb"] or max(nums, default=0)
        if (nums or dit_muette) and not p["nb"]:
            rem.append(A_NUMEROTER)
        manque = [n for n in range(1, fin + 1) if n not in nums]
        trop = sorted({n for n in nums if n > fin})
        double = sorted({n for n in nums if nums.count(n) > 1})
        vides = [n for n, t in w["bulles"] if not t and n <= fin]
        for mots, l in (("absente", manque), ("en trop", trop), ("en double", double), ("sans texte", vides)):
            if l:
                pl = "s" if len(l) > 1 else ""
                adj = mots + pl if mots == "absente" else mots
                rem.append(f"bulle{pl} {adj} : {', '.join(map(str, l))}")
        res.append((p["titre"], p["page"], p["nb"], len(nums), rem))
    for w in lu:
        cle = w["numero"] if w["numero"] is not None else w["nom"]
        if cle not in vues:
            vues.add(cle)
            res.append((w["titre"], None, None, len(w["bulles"]), ["planche absente du PDF"]))
    return res
