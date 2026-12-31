"""Tests du moteur : python tests/test_moteur.py"""
import sys, json, shutil, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
import pymupdf as fitz
from docx import Document
from make_demo import make
import moteur, word
from moteur import Projet, PdfModifie, empreinte

ROUGE = 0xd90000


def spans(page, couleur=ROUGE):
    # Le lecteur fusionne le liseré blanc et le chiffre : on accepte les deux couleurs.
    return [s["text"].strip() for b in page.get_text("dict")["blocks"] for l in b.get("lines", []) for s in l["spans"] if s["color"] in (couleur, 0xffffff)]


class T(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.d = Path(self.t.name)
        self.sec = tempfile.TemporaryDirectory()
        moteur.os.environ["PHYLACTERE_SECOURS"] = self.sec.name
        self.src = self.d / "Épisode 1 à traduire.pdf"
        make(str(self.src))
        self.p = Projet(self.src)

    def tearDown(self):
        self.t.cleanup(); self.sec.cleanup()

    def textes(self, i):
        return [m[3] for m in self.p.marques(i)]

    def test_insertion_decale(self):
        for x in (10, 20, 30):
            self.p.ajouter(0, x, 50)
        self.assertEqual(self.p.ajouter(0, 99, 50, 1), (0, 1))
        self.assertEqual([m[0] for m in self.p.pages[0]["reperes"][0]], [10, 99, 20, 30])
        self.assertEqual(self.textes(0), ["P. 1", "1", "2", "3", "4"])
        self.assertEqual(self.p.annuler(), (0,))
        self.assertEqual(self.p.nb_bulles(0), 3)
        self.p.retablir()
        self.assertEqual(self.p.nb_bulles(0), 4)
        self.p.changer_rang(0, 0, 3, 0)
        self.assertEqual(self.p.pages[0]["reperes"][0][0][0], 30)

    def test_doubles_hors_et_numerotation(self):
        self.p.ajouter(1, 300, 50); self.p.ajouter(1, 50, 50)
        self.p.changer_type(1, "double")
        self.assertEqual(self.textes(1), ["P. 2", "1", "P. 3", "1"])
        self.assertEqual(self.p.numeros(), [[1], [2, 3], [4]])
        self.p.changer_type(0, "hors", "Couverture")
        self.assertEqual(self.p.numeros(), [[], [1, 2], [3]])
        self.p.numeroter_depuis(1, 8)
        self.assertEqual(self.p.numeros(), [[], [8, 9], [10]])

    def test_detection_double(self):
        f = self.d / "d.pdf"
        with fitz.open() as d:
            for w in (400, 400, 800, 400):
                d.new_page(width=w, height=600)
            d.save(f)
        self.assertEqual([p["type"] for p in Projet(f).pages], ["simple", "simple", "double", "simple"])

    def test_sauvegarde(self):
        self.p.ajouter(0, 40, 50); self.p.changer_type(1, "double"); self.p.courante = 2
        self.p.regler(taille=20, couleur="#0055aa")
        self.p.enregistrer()
        self.assertEqual(self.p.chemin.suffix, ".phylactere")
        q = Projet.ouvrir(self.p.chemin)
        self.assertEqual(json.loads(json.dumps(q.donnees())), json.loads(json.dumps(self.p.donnees())))
        self.src.rename(self.d / "ailleurs.pdf")
        with self.assertRaises(FileNotFoundError):
            Projet.ouvrir(self.p.chemin)
        self.assertEqual(Projet.ouvrir(self.p.chemin, self.d / "ailleurs.pdf").nb_bulles(0), 1)

    def test_fichier_occupe(self):
        self.p.ajouter(0, 10, 10); self.p.enregistrer()
        vrai, n = moteur.shutil.copyfileobj, [0]

        def occupe(fois):
            def f(*a):
                n[0] += 1
                if n[0] <= fois:
                    raise PermissionError(13, "Accès refusé")
                return vrai(*a)
            return f
        self.p.ajouter(0, 10, 10)
        with patch.object(moteur.shutil, "copyfileobj", occupe(3)):
            self.p.enregistrer()
        self.assertEqual(Projet.ouvrir(self.p.chemin).total(), 2)
        self.p.ajouter(0, 10, 10); self.p.secourir()
        with patch.object(moteur.shutil, "copyfileobj", occupe(999)), self.assertRaises(PermissionError):
            n[0] = 0; self.p.enregistrer()
        self.assertEqual(moteur.etat_projet(self.p.chemin), "secours")
        self.assertEqual(Projet.ouvrir(self.p.chemin, secours=True).total(), 3)

    def test_dossier_synchronise(self):
        """Même fichier modifié sur place, jamais remplacé, et rien de temporaire à côté."""
        self.p.ajouter(0, 1, 1); self.p.enregistrer()
        ino, avant = self.p.chemin.stat().st_ino, sorted(self.d.iterdir())
        date = self.p.chemin.stat().st_mtime_ns
        for k in range(200):
            self.p.ajouter(0, k, k); self.p.secourir()
        self.assertEqual(self.p.chemin.stat().st_mtime_ns, date)
        self.p.enregistrer()
        self.assertEqual((self.p.chemin.stat().st_ino, sorted(self.d.iterdir())), (ino, avant))
        self.assertEqual(moteur.etat_projet(self.p.chemin), "projet")
        self.p.vider(0); self.p.enregistrer()          # fichier plus court : bien tronqué
        self.assertEqual(Projet.ouvrir(self.p.chemin).total(), 0)

    def test_reprise_et_conflit(self):
        auto = self.p.chemin_auto()
        self.p.ajouter(0, 1, 1); self.p.secourir()     # plantage avant le premier report
        self.assertFalse(auto.exists())
        self.assertEqual(moteur.etat_projet(auto), "secours")
        a = Projet.ouvrir(auto, self.src, secours=True); a.enregistrer()
        b = Projet.ouvrir(auto)                        # un autre PC
        b.ajouter(1, 5, 5)
        with patch.dict(moteur.os.environ, PHYLACTERE_SECOURS=str(self.d / "autre")):
            b.enregistrer()
        a.ajouter(0, 2, 2); a.secourir()
        self.assertEqual(moteur.etat_projet(auto), "conflit")
        with self.assertRaises(moteur.ProjetModifie):
            a.enregistrer()
        a.enregistrer(forcer=True)
        self.assertEqual(Projet.ouvrir(auto).nb_bulles(0), 2)
        auto.write_text("{abim", encoding="utf-8")
        self.assertEqual(moteur.etat_projet(auto), "secours")

    def test_projet_abime(self):
        f = self.d / "x.phylactere"
        for t in ("", "[]", "{}", '{"version":2,"source":"%s"}' % self.src.name, '{"version":9,"source":"a"}'):
            f.write_text(t, encoding="utf-8")
            with self.assertRaises(ValueError):
                Projet.ouvrir(f)

    def test_import_balloon_placing(self):
        f = self.d / "v1.bp.json"
        f.write_text(json.dumps(dict(version=1, sha256=empreinte(self.src), pages=[[[48, 83], [239, 83]], [], []],
                     labels=[None, [50, 50], None], start=5, fontsize=12, show_labels=True, current=1, source=self.src.name)), encoding="utf-8")
        q = Projet.ouvrir(f)
        self.assertEqual((q.nb_bulles(0), q.reglages["debut"], q.courante, q.chemin), (2, 5, 1, None))
        q.enregistrer()
        self.assertNotEqual(q.chemin, f)

    def test_export(self):
        h = empreinte(self.src)
        self.p.ajouter(0, 40, 60); self.p.ajouter(0, 100, 100)
        out = self.d / "x_bp.pdf"
        self.p.exporter(out)
        self.assertEqual(h, empreinte(self.src))
        with fitz.open(out) as d, fitz.open(self.src) as o:
            self.assertEqual(list(dict.fromkeys(spans(d[0]))), ["P. 1", "1", "2"])
            self.assertEqual(set(spans(d[2])), {"P. 3"})
            self.assertIn("CLAC", d[0].get_text())
            self.assertEqual(d[0].rect, o[0].rect)
        with self.assertRaises(ValueError):
            self.p.exporter(self.src)
        with open(self.src, "ab") as f:
            f.write(b"\n")
        with self.assertRaises(PdfModifie):
            self.p.exporter(out)

    def test_rotation_et_rognage(self):
        f = self.d / "r.pdf"
        with fitz.open() as d:
            for rot in (0, 90, 180, 270):
                p = d.new_page(width=300, height=400)
                p.set_cropbox(fitz.Rect(20, 30, 280, 380))
                p.set_rotation(rot)
            d.save(f)
        q = Projet(f, detecter=False); q.regler(afficher=False)
        for i in range(4):
            q.ajouter(i, 120, 100)
        q.exporter(self.d / "o.pdf")
        with fitz.open(self.d / "o.pdf") as d:
            for page in d:
                # Mesure sur l'image rendue : c'est ce que verra le lettreur.
                pix = page.get_pixmap(alpha=False)
                pts = [(x, y) for y in range(pix.height) for x in range(pix.width) if pix.pixel(x, y)[0] > 150 and pix.pixel(x, y)[1] < 90]
                self.assertAlmostEqual(sum(a for a, _ in pts) / len(pts), 120, delta=2.5)
                self.assertAlmostEqual(sum(b for _, b in pts) / len(pts), 100, delta=2.5)

    def test_remplacement(self):
        def pdf(nom, pages, k=1):
            with fitz.open() as d:
                for g in pages:
                    p = d.new_page(width=400 * k, height=600 * k)
                    p.draw_rect(fitz.Rect(20 * g * k, 30 * g * k, 390 * k, 590 * k), fill=(0, .1 * g, 0))
                    p.draw_circle((60 * k * g, 100 * k), 40 * k, fill=(1, 1, 1))
                d.save(self.d / nom)
            return self.d / nom
        q = Projet(pdf("a.pdf", [1, 2, 3, 4]))
        for i in range(4):
            q.ajouter(i, 100 + i, 200)
        q.enregistrer()
        n, bilan = q.remplacer_pdf(pdf("b.pdf", [1, 5, 2, 4], 2))
        self.assertEqual(bilan, dict(perdus=1, retirees=[3], ajoutees=[2]))
        self.assertEqual([p["reperes"][0] for p in n.pages], [[[200, 400]], [], [[202, 400]], [[206, 400]]])
        # Même nom de fichier, écrasé par l'éditeur
        q.calculer_minis(); q.enregistrer()
        shutil.copy(self.d / "b.pdf", self.d / "a.pdf")
        with self.assertRaises(PdfModifie):
            Projet.ouvrir(q.chemin)
        self.assertEqual(Projet.ouvrir(q.chemin, accepter_modifie=True).bilan["perdus"], 1)

    def test_word_cree(self):
        self.p.ajouter(0, 1, 1); self.p.ajouter(0, 2, 2); self.p.changer_type(1, "double")
        self.p.ajouter(1, 300, 9)
        f = self.d / "t.docx"
        word.creer_word(self.p, f)
        self.assertEqual([p.text for p in Document(f).paragraphs],
                         ["p1", "1", "", "2", "", "", "p2", "", "p3", "1", "", "", "p4"])
        self.assertEqual([r[4] for r in word.comparer(self.p, f)][0], ["bulles sans texte : 1, 2"])

    def test_repetitions(self):
        p = self.p
        for x in (50, 100, 150, 200):
            p.ajouter(0, x, 50)
        # 1 2 3 4 → 1 2 1 2
        p.devenir_repetition(0, 0, 2, 0); p.devenir_repetition(0, 0, 2, 1)
        t = lambda: {m[4][0]: m[3] for m in p.marques(0) if m[0] in ("bulle", "echo")}
        self.assertEqual(t(), {50: "1", 100: "2", 150: "1", 200: "2"})
        p.ajouter(0, 250, 50); self.assertEqual(t()[250], "3")
        p.ajouter(0, 20, 50, 0); self.assertEqual(t(), {20: "1", 50: "2", 100: "3", 150: "2", 200: "3", 250: "4"})
        self.assertFalse(p.supprimer(0, 0, 1)); self.assertEqual(t(), {20: "1", 100: "3", 150: "2", 200: "3", 250: "4"})
        self.assertTrue(p.supprimer(0, 0, 0)); self.assertEqual(t(), {100: "2", 150: "1", 200: "2", 250: "3"})
        p.changer_rang(0, 0, 1, 2); self.assertEqual(t(), {100: "3", 150: "1", 200: "3", 250: "2"})
        self.assertEqual(p.nb_bulles(0), 3)
        p.changer_type(0, "double"); q = p.pages[0]
        self.assertEqual([len(z) for z in q["reperes"]], [2, 1]); self.assertEqual(q["echos"], [[[200.0, 50.0, 1]], []])
        p.changer_type(0, "simple"); self.assertEqual(p.nb_reperes(0), 4)
        p.enregistrer(); self.assertEqual(Projet.ouvrir(p.chemin).pages, p.pages)
        word.creer_word(p, self.d / "r.docx")
        self.assertEqual([x.text for x in Document(self.d / "r.docx").paragraphs][:7], ["p1", "1", "", "2", "", "3", ""])

    def test_lettres_et_muettes(self):
        p = self.p
        self.assertEqual([moteur.lettre(k) for k in (0, 25, 26, 51, 52)], ["A", "Z", "AA", "AZ", "BA"])
        p.ajouter_lettre(0, 10, 50); p.ajouter_lettre(0, 90, 50, 0); p.ajouter(0, 200, 50)
        self.assertEqual([m[3] for m in p.marques(0)], ["P. 1", "A", "B", "1"])
        p.rendre_muettes([(0, 0), (1, 0)]); p.reglages["muette"] = "No text"
        self.assertEqual([q["muettes"][0] for q in p.pages], [False, True, False])
        self.assertEqual(p.vides(), [(2, 0)])
        word.creer_word(p, self.d / "m.docx")
        self.assertEqual([x.text for x in Document(self.d / "m.docx").paragraphs], ["p1", "1", "", "", "p2", "No text", "", "p3"])
        r = word.comparer(p, self.faire("p1\n1\nA\np2\nNo text.\np3\nno text"))
        self.assertEqual([x[4] for x in r], [[], [], [word.A_NUMEROTER]])
        r = word.comparer(p, self.faire("p1\n1\nA\np2\n1\nB\np3"))
        self.assertIn("muette dans le PDF", r[1][4][0])
        self.assertIn("absente du Word", word.comparer(p, self.faire("p1\n1\nA\np2"))[1][4][0])
        p.ajouter(1, 50, 50); self.assertFalse(p.pages[1]["muettes"][0])

    def test_manga(self):
        p = self.p
        p.ajouter(0, 100, 100); p.changer_type(1, "double"); p.ajouter(1, 300, 60); p.ajouter(1, 40, 60); p.ajouter(1, 320, 200)
        p.regler(manga=True, inverse=True)
        self.assertEqual((p.ordre(), p.numeros()), ([2, 1, 0], [[4], [2, 3], [1]]))
        self.assertEqual([len(z) for z in p.pages[1]["reperes"]], [2, 1])     # la moitié droite d'abord
        self.assertEqual([m[4][0] > 210 for m in p.marques(1) if m[0] == "planche"], [True, False])
        self.assertEqual([x["titre"] for x in word.planches(p)], ["p1", "p2", "p3", "p4"])
        p.exporter(self.d / "m.pdf")
        with fitz.open(self.d / "m.pdf") as d, fitz.open(self.src) as o:
            self.assertEqual([[t for t in spans(x) if t.startswith("P.")] for x in d], [["P. 4"], ["P. 2", "P. 3"], ["P. 1"]])
            for a, b in zip(d, o):
                self.assertIn(b.get_text().split("\n")[0], a.get_text())
        p.enregistrer(); q = Projet.ouvrir(p.chemin)
        self.assertEqual((q.ordre(), q.pages), (p.ordre(), p.pages))
        p.annuler(); self.assertEqual(p.ordre(), [0, 1, 2]); self.assertEqual([len(z) for z in p.pages[1]["reperes"]], [1, 2])

    def test_bords_et_etiquette(self):
        """Rien n'est coupé, quelle que soit la rotation ; l'étiquette évite les traits de coupe."""
        f = self.d / "b.pdf"
        with fitz.open() as d:
            for rot in (0, 90, 180, 270):
                p = d.new_page(width=300, height=400)
                p.set_trimbox(fitz.Rect(20, 50, 290, 390))      # marges toutes différentes
                p.set_rotation(rot)
            d.save(f)
        q = Projet(f, detecter=False); q.regler(liseret=False)
        for i in range(4):
            w, h = q.tailles[i]
            for x, y in ((0, 200), (w, 200), (150, 0), (150, h)):
                q.pages[i]["reperes"][0].append([float(x), float(y)])      # comme dans un projet de la 1.0
        q.exporter(self.d / "o.pdf")
        with fitz.open(self.d / "o.pdf") as d:
            for i, page in enumerate(d):
                pix = page.get_pixmap(alpha=False)
                rouge, bleu = [], []
                for y in range(pix.height):
                    for x in range(pix.width):
                        r, g, b = pix.pixel(x, y)
                        if r > 150 and g < 60: rouge.append((x, y))
                        if r < 40 and 50 < b < 120: bleu.append((x, y))
                self.assertGreater(min(x for x, _ in rouge), 0); self.assertLess(max(x for x, _ in rouge), pix.width - 1)
                self.assertGreater(min(y for _, y in rouge), 0); self.assertLess(max(y for _, y in rouge), pix.height - 1)
                x0, y0 = {0: (20, 50), 90: (10, 20), 180: (10, 10), 270: (50, 10)}[page.rotation]
                self.assertAlmostEqual(min(x for x, _ in bleu), x0 + 6, delta=2, msg=page.rotation)
                self.assertAlmostEqual(min(y for _, y in bleu), y0 + 6, delta=2, msg=page.rotation)

    def test_projet_de_la_1_0(self):
        self.p.ajouter(0, 40, 50); self.p.enregistrer()
        d = json.loads(self.p.chemin.read_text(encoding="utf-8"))
        d["version"] = 2; del d["affichage"]
        for q in d["pages"]:
            for k in ("echos", "lettres", "muettes"): del q[k]
        for k in ("couleur_lettres", "couleur_planche", "badge", "muette", "manga", "inverse"): del d["reglages"][k]
        self.p.chemin.write_text(json.dumps(d), encoding="utf-8")
        q = Projet.ouvrir(self.p.chemin)
        self.assertEqual(q.pages, self.p.pages); self.assertEqual(q.reglages, self.p.reglages)

    def test_numeros_colles(self):
        for x in (50, 71, 150):
            self.p.ajouter(0, x, 50)
        self.assertEqual(self.p.proches(), [(0, 0, 1, 2)])
        self.p.devenir_repetition(0, 0, 1, 0); self.assertEqual(self.p.proches(), [])

    def faire(self, texte):
        d = Document()
        for l in texte.split("\n"):
            d.add_paragraph(l)
        d.save(self.d / "w.docx")
        return self.d / "w.docx"

    def test_concordance(self):
        for i, n in enumerate((4, 2, 1)):
            for k in range(n):
                self.p.ajouter(i, 10 * k, 10)
        r = word.comparer(self.p, self.faire("Titre\np1\n1\nBonjour\n2\n3\n3\nSalut\n4\nDeux\nlignes\n\nP. 2\n1\nA\n3\nC\n\nPage 7\n1\nX"))
        self.assertEqual([x[4] for x in r], [[], ["bulle absente : 2", "bulle en trop : 3"], ["planche absente du Word"], ["planche absente du PDF"]])
        r = word.comparer(self.p, self.faire("p1\n1. a\n2. b\n3\tc\n4 - 1998\np2-3\n1\nz"))
        self.assertEqual(r[0][4], [])
        self.assertIn("regroupée", r[2][4][0])
        with self.assertRaises(ValueError):
            word.comparer(self.p, self.faire("rien"))

    def test_concordance_en_cours(self):
        # Édito avant la première planche, commentaire dans le titre, PDF numéroté en partie
        self.p.ajouter(0, 10, 10)
        r = word.comparer(self.p, self.faire("Intro\nTable\t2\n\np1 (pagine fumetto)\n1\nA\n\np2\n1\nB\n2\nC\n\np3\n1\nB\n2\nC\n4\n5\nE"))
        self.assertEqual([x[4] for x in r], [[], [word.A_NUMEROTER], [word.A_NUMEROTER, "bulle absente : 3", "bulle sans texte : 4"]])

    def test_mise_a_jour(self):
        import maj
        r = lambda tag, **k: dict(dict(tag_name=tag, html_url=maj.DEPOT + "/releases/tag/" + tag), **k)
        self.assertEqual(maj.nouvelle(r("v1.10"), "1.9")[0], "1.10")
        self.assertEqual(maj.nouvelle(r("v2.0"), "1.9")[0], "2.0")
        for tag, v in (("v1.0", "1.0"), ("v1.0.0", "1"), ("v1.9", "1.10"), ("bidon", "1.0")):
            self.assertIsNone(maj.nouvelle(r(tag), v))
        self.assertIsNone(maj.nouvelle(r("v3.0", prerelease=True), "1.0"))
        self.assertIsNone(maj.nouvelle(dict(tag_name="v3.0", html_url="https://exemple.com/x"), "1.0"))
        self.assertEqual(maj.nouvelle(r("v1.0"), "1.2", beta=True)[0], "1.0")     # la bêta verra la 1.0 publique


if __name__ == "__main__":
    unittest.main(verbosity=1)
