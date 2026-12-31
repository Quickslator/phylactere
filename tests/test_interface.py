"""Essai complet de l'interface, souris et clavier simulés."""
import json, os, sys, tempfile, time
from pathlib import Path
R = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(R), str(R / "tests")]
from PySide6.QtCore import *
from PySide6.QtGui import *
from PySide6.QtWidgets import *
from PySide6.QtTest import QTest
import phylactere as ph
from make_demo import make


def main(sortie):
    Path(sortie).mkdir(parents=True, exist_ok=True)
    app = QApplication([])
    app.setStyle("Fusion"); tr = QTranslator(app); assert tr.load("qtbase_fr", QLibraryInfo.path(QLibraryInfo.TranslationsPath)); app.installTranslator(tr)
    d = Path(tempfile.mkdtemp())
    os.environ["PHYLACTERE_SECOURS"] = str(d / "secours")
    src = d / "Enquête au jardin.pdf"
    make(str(src))
    f = ph.Fenetre(QSettings(str(d / "o.ini"), QSettings.IniFormat))
    f.resize(1180, 860); f.show()
    def att(ms=250):
        """QTest.qWait garde la main sur Python et gèlerait les processus de rendu."""
        fin = time.time() + ms / 1000
        while time.time() < fin:
            app.processEvents()
            time.sleep(.005)
    att(); f.grab().save(sortie + "/1-accueil.png")
    f.ouvrir(src)
    v = f.vue
    t0 = time.time()
    while not v.pages[0].pix and time.time() - t0 < 20: att(50)
    print("première page en %.1f s" % (time.time() - t0))
    pt = lambda i, x, y: v.mapFromScene(v.pages[i].mapToScene(x, y))
    clic = lambda i, x, y, b=Qt.LeftButton: QTest.mouseClick(v.viewport(), b, Qt.NoModifier, pt(i, x, y))
    def molette(dy, mods=Qt.NoModifier, pos=None):
        p = QPointF(pos or v.viewport().rect().center())
        app.sendEvent(v.viewport(), QWheelEvent(p, QPointF(v.viewport().mapToGlobal(p)), QPoint(), QPoint(0, dy), Qt.NoButton, mods, Qt.NoScrollPhase, False)); att(30)
    L = lambda i, z=0: f.projet.pages[i]["reperes"][z]
    for x, y in ((48, 83), (239, 83), (182, 163), (48, 248), (182, 328)): clic(0, x, y)
    assert len(L(0)) == 5 and f.sp.value() == 6
    # bulle oubliée
    f.sp.setValue(5); clic(0, 239, 248)
    assert [round(p[0] / 10) for p in L(0)] == [5, 24, 18, 5, 24, 18], L(0)
    assert f.sp.value() == 7 and v.insertion is None
    # clic sur un repère = sélection, Suppr, Ctrl+Z
    clic(0, *L(0)[0]); assert len(L(0)) == 6
    QTest.keyClick(v, Qt.Key_Delete); assert len(L(0)) == 5
    f.a_annuler.trigger(); assert len(L(0)) == 6
    # glisser
    a = L(0)[2][:]
    QTest.mousePress(v.viewport(), Qt.LeftButton, Qt.NoModifier, pt(0, *a))
    for k in (5, 20, 40): QTest.mouseMove(v.viewport(), pt(0, a[0] + k, a[1])); att(20)
    QTest.mouseRelease(v.viewport(), Qt.LeftButton, Qt.NoModifier, pt(0, a[0] + 40, a[1]))
    assert 37 < L(0)[2][0] - a[0] < 43, (a, L(0)[2])
    f.a_annuler.trigger(); assert abs(L(0)[2][0] - a[0]) < .01
    # molette
    molette(-120); assert v.courante == 1
    for _ in range(4): molette(-30)
    assert v.courante == 2
    molette(120); molette(120); assert v.courante == 0
    molette(1000, Qt.ControlModifier); p = pt(0, 210, 300); molette(240, Qt.ControlModifier, p)
    q = pt(0, 210, 300); assert (p - q).manhattanLength() <= 3, (p, q)
    v.cadrer("largeur"); att(); y = v.verticalScrollBar().value()
    molette(-120); assert v.verticalScrollBar().value() > y
    y = v.verticalScrollBar().value(); f.a_annuler.trigger(); assert v.verticalScrollBar().value() == y; f.a_retablir.trigger()
    for _ in range(12): molette(-120)
    assert v.courante >= 1
    QTest.keyClick(v, Qt.Key_End); assert v.courante == 2
    v.cadrer("page"); QTest.keyClick(v, Qt.Key_Home); assert v.courante == 0
    # double page, hors pagination
    f.projet.changer_type(1, "double"); f.rafraichir(); v.aller(1)
    clic(1, 48, 83); clic(1, 300, 83); clic(1, 310, 163)
    assert (len(L(1, 0)), len(L(1, 1))) == (1, 2)
    v.aller(0)
    QTest.mouseMove(v.viewport(), pt(0, 200, 490)); att(1500)
    f.grab().save(sortie + "/2-principal.png")
    v.aller(1); att(500); f.grab().save(sortie + "/3-double.png")
    assert f.projet.chemin and not f.sale and f.attente
    # enregistrement en continu : copie locale seule, puis report
    cles = lambda: json.loads(f.projet.chemin.read_text(encoding="utf-8"))["pages"][0]["reperes"][0]
    f.reporter(True); av = len(cles()); f.projet.ajouter(0, 300, 500); f.modifie(0); att(1500)
    assert not f.sale and f.attente and f.report.isActive() and len(cles()) == av
    vrai = f.projet.enregistrer
    def refus(*a, **k): raise PermissionError(13, "Accès refusé")
    f.projet.enregistrer = refus; f.reporter(); assert f.attente and app.activeModalWidget() is None
    f.projet.enregistrer = vrai; f.a_enr.trigger(); assert not f.attente and len(cles()) == av + 1
    f.a_annuler.trigger(); f.enregistrer(True)
    # plantage simulé : rien n'est reporté, tout est repris
    f.projet.ajouter(0, 310, 500); f.modifie(0); f.enregistrer(); n0 = f.projet.total()
    f.sale = f.attente = False; f.fermer_doc(); f.ouvrir(src); att(1600)
    assert f.projet.total() == n0 and f.attente, (f.projet.total(), n0); f.projet.supprimer(0, 0, len(f.projet.pages[0]["reperes"][0]) - 1); f.rafraichir(); f.enregistrer(True)
    # deux versions différentes : le choix est posé une seule fois, l'autre est gardée
    ph.Projet.ouvrir(f.projet.chemin).enregistrer(forcer=True); s2 = ph.chemin_secours(f.projet.chemin)
    n0 = f.projet.total(); f.projet.ajouter(0, 320, 500); f.projet.base = "vieux"; f.projet.secourir(); f.sale = f.attente = False; f.fermer_doc()
    dem, q = f.demander, []
    f.demander = lambda *a: (q.append(a), False)[1]
    f.ouvrir(src); att(200); assert len(q) == 1 and "deux versions" in q[0][0] and f.projet.total() == n0
    assert list(s2.parent.glob("*.autre*")); f.fermer_doc(); f.ouvrir(src); att(200); assert len(q) == 1; f.demander = dem
    # machine lente : une vignette est demandée juste avant que la vue ne change de document
    charger = v.charger; v.charger = lambda pr: (f.vignette_suivante(), charger(pr))
    f.fermer_doc(); f.ouvrir(src); v.charger = charger
    for _ in range(100):
        if len(f.images) == 3: break
        att(100)
    assert len(f.images) == 3, ("vignettes bloquées", list(f.images))
    # --- 1.1 : lettres, répétitions, muettes, vis-à-vis, défilement
    from unittest.mock import patch
    v.cadrer("page"); v.aller(2); P = f.projet.pages[2]
    for x, y in ((48, 83), (239, 83), (48, 248), (239, 248)): clic(2, x, y)
    QTest.mouseClick(v.viewport(), Qt.LeftButton, Qt.ControlModifier, pt(2, 150, 163))
    QTest.mouseClick(v.viewport(), Qt.LeftButton, Qt.ControlModifier, pt(2, 150, 328))
    assert (len(P["reperes"][0]), len(P["lettres"][0])) == (4, 2) and [m[3] for m in f.projet.marques(2) if m[0] == "lettre"] == ["A", "B"]
    menus = []
    def menu(choix, sous=None):
        """Ouvre le vrai menu contextuel et déclenche une entrée."""
        class Menu(QMenu):
            def exec(m, *a):
                menus.append([x.text() for x in m.actions()])
                for x in m.actions():
                    if x.text().startswith(choix):
                        if sous is None: return x.trigger()
                        return next(y for y in x.menu().actions() if y.text() == sous).trigger()
                raise AssertionError((choix, menus[-1]))
        return patch.object(ph, "QMenu", Menu)
    droit = lambda i, x, y: (app.sendEvent(v.viewport(), QContextMenuEvent(QContextMenuEvent.Mouse, pt(i, x, y), v.viewport().mapToGlobal(pt(i, x, y)))), att(30))
    with menu("C'est une répétition du", "1"): droit(2, *f.projet.pages[2]["reperes"][0][2])
    with menu("C'est une répétition du", "2"): droit(2, *f.projet.pages[2]["reperes"][0][2])
    textes = lambda i: [m[3] for m in f.projet.marques(i) if m[0] in ("bulle", "echo")]
    assert sorted(textes(2)) == ["1", "1", "2", "2"], textes(2)
    with menu("Répéter ici le numéro", "2"): droit(2, 150, 400)
    with menu("Insérer ici le 2 (après le 1)"): droit(2, 60, 130)
    assert sorted(textes(2)) == ["1", "1", "2", "3", "3", "3"], textes(2)
    with menu("Poser ici la lettre C"): droit(2, 200, 450)
    with menu("Insérer ici la lettre", "A"): droit(2, 200, 420)
    assert len(f.projet.pages[2]["lettres"][0]) == 4
    att(400); f.grab().save(sortie + "/8-lettres.png")
    f.a_vider.trigger(); assert not f.projet.nb_reperes(2)
    f.a_suivante.trigger(); assert v.courante == 2
    with menu("Planche muette"): droit(2, 200, 450)
    assert f.projet.pages[2]["muettes"][0] and not f.projet.vides() and "muette" in f.vignettes.item(2).text()
    att(300); f.grab().save(sortie + "/9-muette.png")
    f.a_deux.trigger(); att(500); assert v.rangees == [[0], [1], [2]], v.rangees
    f.projet.changer_type(1, "simple"); f.rafraichir(); assert v.rangees == [[0], [1, 2]], v.rangees
    v.aller(1); att(600); f.grab().save(sortie + "/10-deux-pages.png")
    QTest.mouseMove(v.viewport(), pt(2, 200, 450)); att(50); assert v.courante == 2
    f.a_decaler.trigger(); assert v.rangees == [[0, 1], [2]], v.rangees
    f.a_decaler.trigger(); f.a_manga.trigger(); assert v.rangees == [[2], [1, 0]] and v.pages[1].x() > v.pages[0].x(), v.rangees
    assert f.projet.numeros() == [[3], [2], [1]] and f.vignettes.item(0).text().startswith("P. 1")
    v.aller(2); QTest.keyClick(v, Qt.Key_Left); assert v.courante == 1
    att(300); f.grab().save(sortie + "/11-manga.png")
    f.a_manga.trigger(); f.a_deux.trigger()
    # planche par planche en dézoom, et butée en zoom ; puis continu
    v.aller(0); v.zoomer(.5); molette(-120); assert v.courante == 1
    v.cadrer("largeur"); v.aller(0); n = 0
    while v.courante == 0 and n < 40: bas = v.verticalScrollBar().value() == v.verticalScrollBar().maximum(); molette(-120); n += 1
    assert v.courante == 1 and bas and v.verticalScrollBar().value() == v.verticalScrollBar().minimum()
    molette(120); assert v.courante == 0 and v.verticalScrollBar().value() == v.verticalScrollBar().maximum()
    f.a_continu.trigger(); v.cadrer("page"); y = v.verticalScrollBar().value(); molette(-120); assert v.verticalScrollBar().value() == y + 120
    f.a_continu.trigger()
    # bord de page : tout reste dedans
    v.aller(0); clic(0, 200, 1); m = [m for m in f.projet.marques(0)][-1]; assert m[4][1] > 5, m
    f.a_annuler.trigger()
    # vignettes : suivent le volet ; plusieurs à la fois
    f.split.setSizes([330, 850])
    for _ in range(100):
        att(100)
        if all(f.images.get(i, (0,))[0] > 250 for i in (0, 1)): break
    assert f.vignettes.iconSize().width() > 250, f.vignettes.iconSize()
    assert f.images[0][0] > 250 and f.images[1][0] > 250, f.images
    f.grab().save(sortie + "/12-vignettes.png"); f.split.setSizes([165, 1000]); att(300)
    for r in (1, 2): f.vignettes.item(r).setSelected(True)
    f.vignettes.item(0).setSelected(False)
    with menu("À ignorer (2 pages)"): f.menu_vignette(f.vignettes.visualItemRect(f.vignettes.item(1)).center())
    assert [p["type"] for p in f.projet.pages] == ["simple", "hors", "hors"]
    # alerte à l'export
    f.projet.ajouter(0, 60, 86); q = []
    with patch.object(f, "demander", lambda *a: (q.append(a[0]), False)[1]): f.exporter()
    f.projet.ajouter(0, 62, 88)
    with patch.object(f, "demander", lambda *a: (q.append(a[0]), False)[1]): f.exporter()
    assert "même endroit" in q[-1], q
    for _ in range(3): f.a_annuler.trigger()
    assert f.projet.pages[1]["type"] == "simple"; f.projet.changer_type(1, "double"); f.projet.ajouter(1, 40, 80); f.rafraichir(); f.enregistrer(True)
    # --- 1.2 : barre avec textes, bouton Manga, bandeau de mise à jour
    B = f.t_barre; b = lambda a: B.widgetForAction(a)
    assert b(f.a_manga).isVisible() and b(f.a_manga).text() == "Manga" and B.toolButtonStyle() == Qt.ToolButtonTextUnderIcon
    assert not f.a_decaler.isVisible(); f.a_deux.trigger(); assert f.a_decaler.isVisible()
    QTest.mouseClick(b(f.a_manga), Qt.LeftButton); assert f.projet.reglages["manga"] and f.l_manga.isVisible()
    f.maj_voulue = False; f.maj_finie(("1.3", "x"), ""); att(300); assert f.w_maj.isVisible()
    f.grab().save(sortie + "/13-barre.png")
    f.w_maj.hide(); f.resize(830, 700); att(200); assert f.b_export.geometry().right() <= f.width() and B.toolButtonStyle() == Qt.ToolButtonIconOnly
    f.grab().save(sortie + "/14-etroit.png"); f.resize(1180, 860); att(200); assert B.toolButtonStyle() == Qt.ToolButtonTextUnderIcon
    f.a_textes.setChecked(False); att(100); f.grab().save(sortie + "/15-sans-textes.png"); f.a_textes.setChecked(True)
    QTest.mouseClick(b(f.a_manga), Qt.LeftButton); f.a_deux.trigger(); assert not f.l_manga.isVisible()
    z = v.echelle(); QTest.mouseClick(f.b_plus, Qt.LeftButton); assert v.echelle() > z; v.cadrer("page")
    # Word
    ph.word.creer_word(f.projet, d / "t.docx"); f.projet.word = str(d / "t.docx")
    f.projet.ajouter(0, 100, 420); f.rafraichir()
    f.verifier(); f.concordance.ecarts.setChecked(False); att(); f.concordance.grab().save(sortie + "/4-concordance.png")
    f.concordance.close()
    f.projet.exporter(d / "x_bp.pdf"); import shutil; shutil.copy(d / "x_bp.pdf", sortie + "/export.pdf")
    r = ph.Reglages(f, f.projet.reglages); r.show(); att(); r.grab().save(sortie + "/5-reglages.png"); r.close()
    m = [x.text() for x in f.bmenu.menu().actions() if not x.isSeparator()]
    assert len(m) == 12 and m[6:8] == ["Planche", "Affichage"], m
    def essai_maj():
        f.maj_voulue = True; f.maj_finie(None, ""); assert "dernière" in f.propos.resultat.text()
    QTimer.singleShot(200, essai_maj)
    QTimer.singleShot(400, lambda: (app.activeModalWidget().grab().save(sortie + "/6-apropos.png"), app.activeModalWidget().close())); f.a_propos_()
    f.basculer_sombre(True); v.aller(0); att(600); f.grab().save(sortie + "/7-sombre.png")
    n = f.projet.total(); f.fermer_doc(); att(); f.ouvrir(src); att(300)
    assert f.projet.total() == n and f.projet.pages[1]["type"] == "double"
    f.close(); print("OK")


if __name__ == "__main__":
    main(sys.argv[1])
    sys.exit(0)
