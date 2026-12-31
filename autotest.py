"""Vérifie qu'une version compilée fonctionne : Phylactere --autotest dossier

Ouvre un PDF fictif, affiche ses pages, pose des repères, exporte, crée et relit le Word.
Écrit le résultat dans dossier/resultat.txt. Fait partie de Phylactère (GNU AGPL v3)."""
import os
import sys
import time
import traceback
from pathlib import Path


def lancer(dossier):
    d = Path(dossier).resolve()
    d.mkdir(parents=True, exist_ok=True)
    os.environ["PHYLACTERE_SECOURS"] = str(d / "secours")
    notes = []
    try:
        _essai(d, notes)
        notes.append("OK")
        code = 0
    except Exception:
        notes.append(traceback.format_exc())
        code = 1
    (d / "resultat.txt").write_text("\n".join(notes) + "\n", encoding="utf-8")
    return code


def _essai(d, notes):
    import ssl
    import pymupdf as fitz
    from PySide6.QtCore import QLibraryInfo, QSettings, QTranslator
    from PySide6.QtWidgets import QApplication
    import phylactere as ph

    src = d / "Épreuve à numéroter.pdf"
    with fitz.open() as doc:
        for i in range(4):
            p = doc.new_page(width=400, height=560)
            p.draw_oval(fitz.Rect(60, 60, 240, 130), color=(0, 0, 0))
            p.insert_text((90, 100), f"Bulle de la page {i + 1}", fontsize=12)
        doc.save(src)
    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    assert QTranslator().load("qtbase_fr", QLibraryInfo.path(QLibraryInfo.TranslationsPath)), "traduction française de Qt absente"
    f = ph.Fenetre(QSettings(str(d / "essai.ini"), QSettings.IniFormat))
    f.resize(1200, 860)
    f.show()
    debut = time.time()

    def attendre(condition, quoi, delai=60):
        fin = time.time() + delai
        while not condition():
            assert time.time() < fin, f"trop long : {quoi}"
            app.processEvents()
            time.sleep(.01)
    f.ouvrir(src)
    attendre(lambda: f.vue.pages[0].pix, "affichage de la page")
    notes.append(f"première page affichée en {time.time() - debut:.1f} s")
    attendre(lambda: len(f.images) == 4, "vignettes")
    for i in range(4):
        f.vue.poser(i, 50, 60)
    f.vue.poser_lettre(0, 200, 300)
    f.basculer_manga()
    assert f.projet.numeros() == [[4], [3], [2], [1]]
    assert f.enregistrer(True) and f.projet.chemin.exists()
    f.projet.exporter(d / "export.pdf")
    with fitz.open(d / "export.pdf") as doc:
        assert len(doc) == 4 and "P. 4" in doc[0].get_text(), "export incorrect"
    ph.word.creer_word(f.projet, d / "essai.docx")
    assert len(ph.word.comparer(f.projet, d / "essai.docx")) == 4
    assert all(not f.icone(nom).isNull() for _, nom in f.icones)
    attendre(lambda: not f.vue.attente, "fin des rendus")
    f.grab().save(str(d / "capture.png"))
    ssl.create_default_context()
    notes.append(f"version {ph.VERSION}, {sys.platform}, {ssl.OPENSSL_VERSION}")
    f.close()
