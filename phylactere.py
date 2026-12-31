#!/usr/bin/env python3
"""Phylactère : numérotation des bulles de BD dans les PDF.

Version modifiée (décembre 2026) de Balloon Placing 1.0, conçu à l'initiative
de Virgile Turier. Licence : GNU AGPL v3. Aucun document transmis ; voir maj.py pour les mises à jour.
"""
import bisect
import multiprocessing
import math
import os
import re
import shutil
import sys
import traceback
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QByteArray, QEvent, QItemSelectionModel, QLibraryInfo, QPointF, QRectF, QSettings, QSize, Qt, QTimer, Signal, QObject, QTranslator, QUrl
from PySide6.QtGui import (QAction, QActionGroup, QBrush, QColor, QDesktopServices, QFont, QFontMetricsF, QIcon, QImage,
                           QKeySequence, QPainter, QPainterPath, QPalette, QPen, QPixmap, QTransform)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QColorDialog, QDialog,
                               QDialogButtonBox, QFileDialog, QFormLayout, QGraphicsItem, QGraphicsPathItem,
                               QGraphicsRectItem, QGraphicsScene, QGraphicsView, QHBoxLayout, QHeaderView,
                               QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMenu,
                               QMessageBox, QPushButton, QSizePolicy, QSpinBox, QSplitter, QStackedWidget,
                               QTableWidget, QTableWidgetItem, QToolBar, QToolButton, QVBoxLayout, QWidget)

import maj
import word
from moteur import (EXT, PROPRES, REGLAGES, PdfModifie, Projet, ProjetModifie, chemin_secours, etat_projet, lettre,
                    nom_libre, rendre)

NOM = "Phylactère"
VERSION, BETA = "1.0", False
ICI = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
ECART = 26       # espace entre deux pages, en points
ROUGE = "#a32d2d"


# ---------------------------------------------------------------- rendu ----
class Rendu(QObject):
    pret = Signal(object, object)    # (jeton, résultat)
    rate = Signal(object, str)

    def __init__(self):
        super().__init__()
        self.pool = ProcessPoolExecutor(max_workers=2, mp_context=multiprocessing.get_context("spawn"))

    def demander(self, jeton, *args):
        try:
            f = self.pool.submit(rendre, *args)
        except Exception:
            self.pool = ProcessPoolExecutor(max_workers=2, mp_context=multiprocessing.get_context("spawn"))
            f = self.pool.submit(rendre, *args)
        f.add_done_callback(lambda f, j=jeton: self._fini(j, f))
        return f

    def _fini(self, jeton, f):
        if f.cancelled():
            return
        try:
            if f.exception():
                self.rate.emit(jeton, str(f.exception()))
            else:
                self.pret.emit(jeton, f.result())
        except RuntimeError:
            pass  # fenêtre déjà fermée

    def fermer(self):
        self.pool.shutdown(wait=False, cancel_futures=True)


def en_pixmap(res):
    _, _, w, h, stride, data, _ = res
    return QPixmap.fromImage(QImage(data, w, h, stride, QImage.Format_RGB888))


# --------------------------------------------------------------- planche ----
def police(taille):
    f = QFont()
    f.setFamilies(["Arial", "Helvetica", "Liberation Sans"])
    f.setBold(True)
    f.setPixelSize(100)
    return f, taille / 100


def trace(texte, taille):
    f, k = police(taille)
    p = QPainterPath()
    m = QFontMetricsF(f)
    p.addText(-m.horizontalAdvance(texte) / 2, 36, f, texte)
    return QTransform.fromScale(k, k).map(p)


class Repere(QGraphicsPathItem):
    def __init__(self, vue, page, genre, zone, rang, texte, pos):
        super().__init__(page)
        self.vue, self.page, self.genre, self.zone, self.rang, self.texte = vue, page, genre, zone, rang, texte
        r = vue.projet.reglages
        self.taille = r["taille"]
        self.badge = genre == "planche" and r["badge"]
        self.chemin = trace(texte, self.taille * (.8 if self.badge else 1))
        self.setPath(self.chemin)
        self.demi = vue.projet._demi(genre, texte)
        self.couleur, self.liseret = QColor(vue.projet.couleur(genre)), r["liseret"]
        self.setPos(*pos)
        self.setFlag(QGraphicsItem.ItemIsSelectable, genre != "planche")
        self.setCursor(Qt.SizeAllCursor)
        self.setZValue(5)
        self.survol = False
        self.setAcceptHoverEvents(True)
        aide = {"echo": f"Répétition du {texte}. ", "lettre": "Onomatopée. "}.get(genre, "")
        self.setToolTip(aide + "Glisser pour déplacer" + ("" if genre == "planche" else ", clic droit pour les options"))

    def cadre(self):
        if self.badge:
            dx, dy = self.demi
            return QRectF(-dx, -dy, 2 * dx, 2 * dy)
        m = self.taille * .28
        return self.chemin.boundingRect().adjusted(-m, -m, m, m)

    def boundingRect(self):
        return self.cadre().adjusted(-2, -2, 2, 2)

    def shape(self):
        p = QPainterPath()
        p.addRect(self.cadre())
        return p

    def paint(self, p, o, w=None):
        p.setRenderHint(QPainter.Antialiasing)
        if self.badge:
            p.setPen(QPen(Qt.white, self.taille * .07))
            p.setBrush(self.couleur)
            r = self.demi[1] * .44
            p.drawRoundedRect(self.cadre(), r, r)
            p.fillPath(self.chemin, Qt.white)
        if self.isSelected() or self.survol:
            pen = QPen(QColor("#378add"), 1.6 if self.isSelected() else 1)
            pen.setCosmetic(True)
            p.setPen(pen)
            p.setBrush(QColor(55, 138, 221, 40))
            p.drawRoundedRect(self.cadre(), 3, 3)
        if self.badge:
            return
        if self.liseret:
            p.strokePath(self.chemin, QPen(Qt.white, self.taille * .2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.fillPath(self.chemin, self.couleur)

    def hoverEnterEvent(self, e):
        self.survol = True
        self.vue.fantome.hide()
        self.update()

    def hoverLeaveEvent(self, e):
        self.survol = False
        self.update()


class PageItem(QGraphicsRectItem):
    def __init__(self, i, w, h):
        super().__init__(0, 0, w, h)
        self.i, self.pix, self.echelle = i, None, 0
        self.setBrush(Qt.white)
        self.setPen(QPen(Qt.NoPen))
        self.double = self.hors = False
        self.muette = ()          # rectangles des planches muettes, avec leur texte

    def paint(self, p, o, w=None):
        r = self.rect()
        p.fillRect(r, Qt.white)
        if self.pix:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(r, self.pix, QRectF(self.pix.rect()))
        else:
            p.setPen(QColor("#999999"))
            f = p.font()
            f.setPixelSize(max(8, int(r.height() / 40)))
            p.setFont(f)
            p.drawText(r, Qt.AlignCenter, "Chargement…")
        if self.double:
            pen = QPen(QColor(55, 138, 221, 170), 1.5, Qt.DashLine)
            pen.setCosmetic(True)
            p.setPen(pen)
            p.drawLine(QPointF(r.center().x(), 0), QPointF(r.center().x(), r.height()))
        if self.hors:
            p.fillRect(r, QColor(70, 74, 80, 120))
        for x, texte in self.muette:
            f = p.font()
            f.setPixelSize(max(9, int(r.height() / 45)))
            p.setFont(f)
            b = QRectF(p.fontMetrics().boundingRect(texte)).adjusted(-8, -4, 8, 4)
            b.moveCenter(QPointF(x, r.height() - b.height()))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(4, 44, 83, 200))
            p.drawRoundedRect(b, 5, 5)
            p.setPen(Qt.white)
            p.drawText(b, Qt.AlignCenter, texte)


class Vue(QGraphicsView):
    page_changee = Signal(int)
    zoom_change = Signal()
    modifie = Signal(object)
    message = Signal(str)
    menu_page = Signal(int, object, object)
    insertion_finie = Signal()

    def __init__(self, rendu):
        super().__init__()
        self.rendu, self.projet, self.pages = rendu, None, []
        self.setScene(QGraphicsScene(self))
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setTransformationAnchor(QGraphicsView.NoAnchor)
        self.setFrameShape(QGraphicsView.NoFrame)
        self.setMouseTracking(True)
        self.setAcceptDrops(False)
        self.setFocusPolicy(Qt.StrongFocus)
        self.mode = "page"
        self.continu = False             # défilement continu, sinon planche par planche
        self.rangees, self.rang_de, self.cadres = [], {}, []
        self.cle = None
        self.dernier_pos = None
        self.courante = 0
        self.insertion = None            # rang (1, 2, 3…) du prochain numéro à insérer
        self.jeton, self.attente = 0, {}
        self.molette = 0
        self.appui = None
        self.fantome = QGraphicsPathItem()
        self.verrou = False
        self.minuterie = QTimer(self, singleShot=True, interval=60, timeout=self.rendre_visibles)
        self.verticalScrollBar().valueChanged.connect(self.defile)
        self.horizontalScrollBar().valueChanged.connect(lambda: self.minuterie.start())
        rendu.pret.connect(self.recevoir)
        rendu.rate.connect(self.echec)

    # -- chargement
    def vider(self):
        self.jeton += 1
        for f in self.attente.values():
            f[1].cancel()
        self.attente.clear()
        self.minuterie.stop()
        self.projet, self.pages, self.insertion, self.appui = None, [], None, None
        self.fantome = QGraphicsPathItem()   # avant clear(), qui détruit l'ancien
        self.scene().clear()

    def charger(self, projet):
        self.vider()
        self.projet = projet
        self.fantome.setOpacity(.45)
        self.fantome.setZValue(9)
        self.fantome.setAcceptedMouseButtons(Qt.NoButton)
        self.scene().addItem(self.fantome)
        self.fantome.hide()
        for i, (w, h) in enumerate(projet.tailles):
            it = PageItem(i, w, h)
            self.scene().addItem(it)
            self.pages.append(it)
        self.courante = projet.courante
        self.disposer()
        self.tout_redessiner()
        self.aller(self.courante)

    # -- disposition
    def cle_disposition(self):
        pr = self.projet
        return (pr.reglages["manga"], pr.reglages["inverse"], tuple(pr.affichage.values()),
                tuple(map(tuple, pr.numeros())) if pr.affichage["deux_pages"] else None)

    def _rangees(self):
        """Pages regroupées par rangée ; None = emplacement vide en vis-à-vis."""
        pr, ordre = self.projet, self.projet.ordre()
        if not pr.affichage["deux_pages"]:
            return [[i] for i in ordre]
        nums, d = pr.numeros(), int(pr.affichage["decale"])
        seule = [pr.pages[i]["type"] == "double" or pr.tailles[i][0] > pr.tailles[i][1] * 1.15 for i in ordre]
        # Place 0 (paire) : première page lue du vis-à-vis ; place 1 (impaire) : la seconde.
        places = [(nums[i][0] + d) % 2 if nums[i] and not s else None for i, s in zip(ordre, seule)]
        for k, p in enumerate(places):
            if p is None and not seule[k]:
                if k and not seule[k - 1]:
                    places[k] = 1 - places[k - 1]
                elif k:
                    places[k] = 0
                else:
                    m = next((m for m in range(len(ordre)) if places[m] is not None), None)
                    places[k] = 0 if m is None else (places[m] - m) % 2
        out = []
        for i, s, p in zip(ordre, seule, places):
            if s:
                out.append([i])
            elif p == 0:
                out.append([i, None])
            elif out and len(out[-1]) == 2 and out[-1][1] is None and out[-1][0] is not None:
                out[-1][1] = i
            else:
                out.append([None, i])
        return out

    def disposer(self):
        """Place les pages dans la scène, selon le sens de lecture et le vis-à-vis."""
        pr = self.projet
        self.cle = self.cle_disposition()
        self.rangees, self.rang_de, self.cadres = [], {}, []
        y, vers_gauche = 0, pr.reglages["manga"]
        for r, rangee in enumerate(self._rangees()):
            cadre = QRectF()
            for k, i in enumerate(rangee):
                if i is None:
                    continue
                w = pr.tailles[i][0]
                gauche = (k == 0) != vers_gauche
                x = -w / 2 if len(rangee) == 1 else (-w - 2 if gauche else 2)
                self.pages[i].setPos(x, y)
                self.rang_de[i] = r
                cadre = cadre.united(self.pages[i].sceneBoundingRect())
            if None in rangee:      # garde la page à sa vraie place, à côté d'un vide
                cadre = QRectF(-cadre.width() - 2, y, 2 * cadre.width() + 4, cadre.height())
            self.rangees.append([i for i in rangee if i is not None])
            self.cadres.append(cadre)
            y = cadre.bottom() + ECART
        self._cadrer_scene()

    def _cadrer_scene(self):
        if not self.pages:
            return
        r = self.rang_de[self.courante]
        if self.continu:
            large = max(c.width() for c in self.cadres) / 2 + ECART
            self.scene().setSceneRect(-large, -ECART / 2, 2 * large, self.cadres[-1].bottom() + ECART)
        else:
            m = 8 / self.echelle()        # marge constante à l'écran
            self.scene().setSceneRect(self.cadres[r].adjusted(-m, -m, m, m))
        for p in self.pages:
            p.setVisible(self.continu or self.rang_de[p.i] == r)

    def regler_continu(self, oui):
        self.continu = oui
        if self.pages:
            self.aller(self.courante)

    def redessiner(self, i, numeros=None):
        page = self.pages[i]
        for it in page.childItems():
            self.scene().removeItem(it)
        pr, p = self.projet, self.projet.pages[i]
        page.double, page.hors = p["type"] == "double", p["type"] == "hors"
        n, w = pr.nb_zones(i), pr.tailles[i][0]
        page.muette = [((w * (.75 if (z == 1) != pr.reglages["manga"] else .25)) if n == 2 else w / 2, pr.reglages["muette"])
                       for z in range(n) if p["muettes"][z]]
        for genre, z, rang, texte, pos in self.projet.marques(i, numeros):
            Repere(self, page, genre, z, rang, texte, pos)
        page.update()

    def tout_redessiner(self):
        if self.cle != self.cle_disposition():
            self.disposer()
            self.aller(self.courante)
        nums = self.projet.numeros()
        for i in range(len(self.pages)):
            self.redessiner(i, nums)

    # -- cadrage
    def echelle(self):
        return self.transform().m11()

    def _regler_echelle(self, k):
        self.resetTransform()
        self.scale(k, k)

    def echelle_ajustee(self, i):
        c = self.cadres[self.rang_de[i]]
        w, h = c.width(), c.height()
        vw, vh = self.viewport().width(), self.viewport().height()
        k = (vw - 24) / w
        if self.mode == "page":
            k = min(k, (vh - 20) / h)
        return max(.05, min(8, k))

    def aller(self, i, bas=False):
        """Affiche la page i du PDF. bas : arrive en bas de la planche (retour en arrière)."""
        if not self.pages:
            return
        i = max(0, min(len(self.pages) - 1, i))
        self.verrou = True
        self._courante(i)
        if self.mode != "libre":
            self._regler_echelle(self.echelle_ajustee(i))
        self._cadrer_scene()
        c, k = self.cadres[self.rang_de[i]], self.echelle()
        vw, vh = self.viewport().width() / k, self.viewport().height() / k
        x = c.center().x() if c.width() <= vw else self.pages[i].sceneBoundingRect().center().x()
        if c.height() <= vh:
            y = c.center().y()
        else:
            y = c.bottom() + 8 - vh / 2 if bas else c.top() - 8 + vh / 2
        self.centerOn(x, y)
        self.verrou = False
        self.zoom_change.emit()
        self.minuterie.start()

    def aller_rangee(self, pas, bas=False):
        r = self.rang_de[self.courante] + pas
        if 0 <= r < len(self.rangees):
            self.aller(self.rangees[r][0], bas)

    def _courante(self, i):
        self.fantome.hide()
        if i != self.courante:
            self.courante = i
            if self.insertion:
                self.fin_insertion()
        self.projet.courante = i
        self.page_changee.emit(i)

    def defile(self):
        if self.verrou or not self.pages:
            return
        if self.continu:
            y = self.mapToScene(0, self.viewport().height() // 2).y()
            r = bisect.bisect_right([c.top() - ECART / 2 for c in self.cadres], y) - 1
            r = max(0, min(len(self.rangees) - 1, r))
            if r != self.rang_de[self.courante]:
                self._courante(self.rangees[r][0])
        self.minuterie.start()

    def zoomer(self, facteur, sous=None):
        if not self.pages:
            return
        k = max(.1, min(8, self.echelle() * facteur))
        sous = sous or QPointF(self.viewport().rect().center())
        avant = self.mapToScene(sous.toPoint())
        self.mode = "libre"
        self.verrou = True
        self._regler_echelle(k)
        self._cadrer_scene()
        d = self.mapFromScene(avant) - sous.toPoint()
        self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() + d.x())
        self.verticalScrollBar().setValue(self.verticalScrollBar().value() + d.y())
        self.verrou = False
        self.defile()
        self.zoom_change.emit()

    def cadrer(self, mode):
        self.mode = mode
        self.aller(self.courante)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.pages and self.mode != "libre":
            self.aller(self.courante)
        self.minuterie.start()

    def wheelEvent(self, e):
        if not self.pages:
            return
        dy, px = e.angleDelta().y(), e.pixelDelta()
        b, h = self.verticalScrollBar(), self.horizontalScrollBar()
        e.accept()
        if e.modifiers() & Qt.ControlModifier:
            self.zoomer(1.0015 ** dy, e.position())
            return
        if e.modifiers() & Qt.ShiftModifier:
            h.setValue(h.value() - (dy or e.angleDelta().x()))
            return
        if not px.isNull():
            h.setValue(h.value() - px.x())
        elif e.angleDelta().x():
            h.setValue(h.value() - e.angleDelta().x())
        au_bout = b.value() >= b.maximum() if dy < 0 else b.value() <= b.minimum()
        if self.continu or not au_bout:
            self.molette = 0
            b.setValue(b.value() - (px.y() if not px.isNull() else dy))
        elif dy:
            # Planche par planche : au bout de la planche, un cran de plus passe à la suivante.
            # Les petits gestes du pavé tactile s'additionnent.
            if dy * self.molette < 0:
                self.molette = 0
            self.molette += dy
            if abs(self.molette) >= 120:
                avant = self.molette < 0
                self.molette = 0
                self.aller_rangee(1 if avant else -1, bas=not avant)

    # -- rendu des pages visibles
    def rendre_visibles(self):
        if not self.pages:
            return
        dpr = self.devicePixelRatioF()
        rect = self.mapToScene(self.viewport().rect()).boundingRect()
        ici = self.rang_de[self.courante]
        vis = [r for r, c in enumerate(self.cadres) if c.intersects(rect)] if self.continu else [ici]
        vis = vis or [ici]
        visibles = [i for r in vis for i in self.rangees[r]]
        proches = [i for r in (vis[-1] + 1, vis[0] - 1) if 0 <= r < len(self.rangees) for i in self.rangees[r]]
        voulues = {}
        for i in visibles + proches:
            w, h = self.projet.tailles[i]
            k = min(self.echelle() * dpr, (32e6 / (w * h)) ** .5)
            voulues[i] = round(max(k, .05), 3)
        for i, (k, f) in list(self.attente.items()):
            if voulues.get(i) != k and f.cancel():
                del self.attente[i]
        for i, k in voulues.items():
            if self.pages[i].echelle != k and self.attente.get(i, (None,))[0] != k:
                self.attente[i] = (k, self.rendu.demander(("vue", self.jeton), str(self.projet.source), i, k))
        for p in self.pages:
            if p.pix and not vis[0] - 3 <= self.rang_de[p.i] <= vis[-1] + 3:
                p.pix, p.echelle = None, 0

    def recevoir(self, jeton, res):
        if jeton != ("vue", self.jeton):
            return
        i, k = res[0], res[1]
        if self.attente.get(i, (None,))[0] == k:
            del self.attente[i]
            self.pages[i].pix, self.pages[i].echelle = en_pixmap(res), k
            self.pages[i].update()

    def echec(self, jeton, texte):
        if jeton == ("vue", self.jeton):
            self.attente.clear()
            self.message.emit(f"Affichage impossible : {texte}")

    # -- souris
    def page_sous(self, pos):
        pt = self.mapToScene(pos)
        for p in self.pages:
            if p.isVisible() and p.sceneBoundingRect().contains(pt):
                return p, p.mapFromScene(pt)
        return None, None

    def repere_sous(self, pos):
        return next((it for it in self.items(pos) if isinstance(it, Repere)), None)

    def prochain(self, page, x):
        z = self.projet.zone(page, x)
        n = len(self.projet.pages[page]["reperes"][z])
        return min(self.insertion, n + 1) if self.insertion else n + 1

    def mousePressEvent(self, e):
        self.setFocus()
        if not self.pages:
            return
        pos = e.position().toPoint()
        if e.button() == Qt.MiddleButton:
            self.appui = dict(genre="main", pos=pos, bouge=True)
            self.viewport().setCursor(Qt.ClosedHandCursor)
        elif e.button() == Qt.LeftButton:
            it = None if e.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier) else self.repere_sous(pos)
            self.scene().clearSelection()
            if it:
                it.setSelected(True)
                self.appui = dict(genre="repere", it=it, pos=pos, dep=it.pos(), bouge=False,
                                  d=it.pos() - it.parentItem().mapFromScene(self.mapToScene(pos)))
            else:
                self.appui = dict(genre="page", pos=pos, dern=pos, bouge=False, lettre=bool(e.modifiers() & Qt.ControlModifier))

    def mouseMoveEvent(self, e):
        pos = e.position().toPoint()
        a = self.appui
        if a is None:
            super().mouseMoveEvent(e)      # survol des repères
            self.dernier_pos = pos
            page, _ = self.page_sous(pos)      # deux pages côte à côte : on travaille sur celle qu'on survole
            if page and page.i != self.courante and not self.insertion and self.rang_de[page.i] == self.rang_de[self.courante]:
                self._courante(page.i)
            self.montrer_fantome(pos, e.modifiers())
            return
        if not a["bouge"] and (pos - a["pos"]).manhattanLength() > 5:
            a["bouge"] = True
            self.fantome.hide()
        if not a["bouge"]:
            return
        if a["genre"] == "repere":
            it = a["it"]
            pt = it.parentItem().mapFromScene(self.mapToScene(pos)) + a["d"]
            it.setPos(*self.projet.borner(it.page.i, pt.x(), pt.y(), it.genre, it.texte))
        else:
            self.viewport().setCursor(Qt.ClosedHandCursor)
            d = pos - a.get("dern", a["pos"])
            a["dern"] = pos
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - d.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - d.y())

    def mouseReleaseEvent(self, e):
        a, self.appui = self.appui, None
        self.viewport().unsetCursor()
        if not a:
            return
        if a["genre"] == "repere" and a["bouge"]:
            it, i = a["it"], a["it"].page.i
            if it.genre == "planche":
                self.projet.deplacer_etiquette(i, it.zone, it.x(), it.y())
            else:
                self.projet.deplacer(i, it.zone, it.rang, it.x(), it.y(), it.genre)
            self.apres(i)
        elif a["genre"] == "page" and not a["bouge"]:
            page, pt = self.page_sous(a["pos"])
            if page and a["lettre"]:
                self.poser_lettre(page.i, pt.x(), pt.y())
            elif page:
                self.poser(page.i, pt.x(), pt.y())

    def mouseDoubleClickEvent(self, e):
        self.mousePressEvent(e)            # deux clics rapides = deux numéros

    def poser(self, i, x, y):
        if i != self.courante:
            insertion = self.insertion
            self._courante(i)
            self.insertion = insertion
        fini = self.insertion is not None
        if self.projet.pages[i]["muettes"][self.projet.zone(i, x)]:
            self.message.emit("Cette planche n'est plus muette : elle a maintenant une bulle.")
        z, rang = self.projet.ajouter(i, x, y, self.insertion - 1 if fini else None)
        reste = len(self.projet.pages[i]["reperes"][z]) - rang - 1
        if fini:
            self.fin_insertion()
            self.message.emit(f"Numéro {rang + 1} inséré" + (f", {reste} numéro{'s' * (reste > 1)} décalé{'s' * (reste > 1)}" if reste else ""))
        self.apres(i)

    def poser_lettre(self, i, x, y, rang=None):
        self._courante(i)
        self.projet.ajouter_lettre(i, x, y, rang)
        self.apres(i)

    def fin_insertion(self):
        self.insertion = None
        self.insertion_finie.emit()

    def montrer_fantome(self, pos, mods=Qt.NoModifier):
        page, pt = self.page_sous(pos)
        if not page or (self.repere_sous(pos) and not mods & (Qt.ShiftModifier | Qt.ControlModifier)):
            self.fantome.hide()
            self.viewport().setCursor(Qt.ArrowCursor if not page else Qt.SizeAllCursor)
            return
        self.viewport().setCursor(Qt.CrossCursor)
        t = self.projet.reglages["taille"]
        if mods & Qt.ControlModifier:
            texte = lettre(len(self.projet.pages[page.i]["lettres"][self.projet.zone(page.i, pt.x())]))
            couleur = self.projet.couleur("lettre")
        else:
            texte = str(self.prochain(page.i, pt.x()))
            couleur = "#378add" if self.insertion else self.projet.couleur("bulle")
        self.fantome.setPath(trace(texte, t))
        self.fantome.setBrush(QColor(couleur))
        self.fantome.setPen(QPen(Qt.NoPen))
        self.fantome.setPos(self.mapToScene(pos) + QPointF(t * .9, -t * .6))
        self.fantome.show()

    def leaveEvent(self, e):
        self.fantome.hide()
        self.dernier_pos = None
        super().leaveEvent(e)

    def apres(self, i):
        self.redessiner(i)
        self.fantome.hide()
        self.modifie.emit(i)

    def contextMenuEvent(self, e):
        if not self.pages:
            return
        it = self.repere_sous(e.pos())
        if not it or it.genre == "planche":
            page, pt = self.page_sous(e.pos())
            if page:
                self._courante(page.i)
                self.menu_page.emit(page.i, e.globalPos(), pt)
            return
        self.scene().clearSelection()
        it.setSelected(True)
        i, z, r, pr = it.page.i, it.zone, it.rang, self.projet
        self._courante(i)

        def faire(action, *a, message=""):
            def f():
                action(*a)
                self.message.emit(message)
                self.apres(i)
            return f
        m = QMenu(self)
        if it.genre == "lettre":
            m.addAction(f"Supprimer le {it.texte}\tSuppr", lambda: self.supprimer(it))
        elif it.genre == "echo":
            m.addAction(f"Supprimer cette répétition du {it.texte}\tSuppr", lambda: self.supprimer(it))
            m.addAction("Lui donner son propre numéro", faire(pr.detacher, i, z, r, message="Numéro ajouté à la suite."))
        else:
            n = len(pr.pages[i]["reperes"][z])
            m.addAction(f"Supprimer le {r + 1}\tSuppr", lambda: self.supprimer(it))
            m.addAction(f"Insérer une bulle avant le {r + 1}", lambda: self.preparer_insertion(r + 1))
            m.addAction("Changer son numéro…", lambda: self.changer_rang(i, z, r))
            if n > 1:
                s = m.addMenu("C'est une répétition du")
                for j in range(n):
                    if j != r:
                        s.addAction(str(j + 1), faire(pr.devenir_repetition, i, z, r, j, message="Répétition notée, la suite se resserre."))
        m.exec(e.globalPos())

    def preparer_insertion(self, n):
        self.insertion = n
        self.insertion_finie.emit()
        self.message.emit(f"Clique à l'endroit de la bulle oubliée : elle portera le numéro {n}, la suite sera décalée. Échap pour annuler.")

    def supprimer(self, it):
        i, z, r, pr = it.page.i, it.zone, it.rang, self.projet
        if it.genre == "lettre":
            pr.supprimer_lettre(i, z, r)
            texte = f"Lettre {it.texte} supprimée."
        elif it.genre == "echo":
            pr.supprimer_echo(i, z, r)
            texte = f"Répétition du {it.texte} supprimée."
        elif pr.supprimer(i, z, r):
            texte = f"Numéro {r + 1} supprimé, la suite est renumérotée."
        else:
            texte = f"Ce {r + 1} est supprimé, sa répétition garde le numéro."
        self.message.emit(texte + " Ctrl+Z pour annuler.")
        self.apres(i)

    def changer_rang(self, i, z, r):
        n = len(self.projet.pages[i]["reperes"][z])
        v, ok = QInputDialog.getInt(self, NOM, f"Nouveau numéro pour la bulle {r + 1} (les autres se décalent) :", r + 1, 1, n)
        if ok and v != r + 1:
            self.projet.changer_rang(i, z, r, v - 1)
            self.apres(i)

    def keyPressEvent(self, e):
        k = e.key()
        if not self.pages:
            return super().keyPressEvent(e)
        manga, ordre = self.projet.reglages["manga"], self.projet.ordre()
        if k in (Qt.Key_PageDown, Qt.Key_Left if manga else Qt.Key_Right):
            self.aller_rangee(1)
        elif k in (Qt.Key_PageUp, Qt.Key_Right if manga else Qt.Key_Left):
            self.aller_rangee(-1)
        elif k in (Qt.Key_Down, Qt.Key_Up):
            s = 1 if k == Qt.Key_Down else -1
            b = self.verticalScrollBar()
            if not self.continu and (b.value() >= b.maximum() if s > 0 else b.value() <= b.minimum()):
                self.aller_rangee(s, bas=s < 0)
            else:
                b.setValue(b.value() + s * 90)
        elif k == Qt.Key_Home:
            self.aller(ordre[0])
        elif k == Qt.Key_End:
            self.aller(ordre[-1])
        elif k == Qt.Key_Escape:
            self.scene().clearSelection()
            self.fin_insertion()
        elif k in (Qt.Key_Delete, Qt.Key_Backspace):
            it = next((x for x in self.scene().selectedItems() if isinstance(x, Repere)), None)
            if it:
                self.supprimer(it)
        elif k in (Qt.Key_Control, Qt.Key_Shift) and self.dernier_pos and not self.appui:
            self.montrer_fantome(self.dernier_pos, Qt.ControlModifier if k == Qt.Key_Control else Qt.ShiftModifier)
        else:
            super().keyPressEvent(e)

    def keyReleaseEvent(self, e):
        if e.key() in (Qt.Key_Control, Qt.Key_Shift) and self.pages and self.dernier_pos and not self.appui:
            self.montrer_fantome(self.dernier_pos)
        super().keyReleaseEvent(e)


# --------------------------------------------------------------- dialogues ----
class Reglages(QDialog):
    COULEURS = (("couleur", "Couleur des numéros"), ("couleur_lettres", "Couleur des lettres (onomatopées)"),
                ("couleur_planche", "Couleur de l'étiquette de planche"))

    def __init__(self, parent, r):
        super().__init__(parent)
        self.setWindowTitle("Réglages")
        f = QFormLayout(self)
        f.setSpacing(9)
        f.setContentsMargins(20, 18, 20, 16)
        self.debut = QSpinBox(maximum=99999, value=r["debut"])
        self.muette = QLineEdit(r["muette"], maxLength=60)
        self.manga = QCheckBox("Mode manga : lecture de droite à gauche", checked=r["manga"])
        self.inverse = QCheckBox("Le PDF commence par la fin (pages à l'envers)", checked=r["inverse"] or not r["manga"])
        self.inverse.setEnabled(r["manga"])
        self.manga.toggled.connect(self.inverse.setEnabled)
        self.taille = QSpinBox(minimum=6, maximum=72, value=r["taille"], suffix=" pt")
        self.liseret = QCheckBox("Liseré blanc autour des chiffres et des lettres", checked=r["liseret"])
        self.afficher = QCheckBox("Écrire le numéro de chaque planche sur le PDF", checked=r["afficher"])
        self.badge = QCheckBox("Numéro de planche en étiquette (sinon comme les bulles)", checked=r["badge"])
        self.prefixe = QLineEdit(r["prefixe"], maxLength=20)
        self.prefixe_word = QLineEdit(r["prefixe_word"], maxLength=20)

        def titre(t):
            f.addRow(QLabel(t, objectName="titre"))
        titre("Ce document")
        f.addRow("Numéro de la première planche", self.debut)
        f.addRow("Texte d'une planche muette, dans le Word", self.muette)
        f.addRow(self.manga)
        f.addRow(self.inverse)
        titre("Apparence, aussi pour les prochains PDF")
        f.addRow("Taille des chiffres", self.taille)
        self.couleurs, self.boutons = {}, {}
        for cle, nom in self.COULEURS:
            self.couleurs[cle] = r[cle]
            self.boutons[cle] = QPushButton("Choisir…", clicked=lambda _=0, c=cle, n=nom: self.choisir(c, n))
            self._pastille(cle)
            f.addRow(nom, self.boutons[cle])
        f.addRow(self.liseret)
        f.addRow(self.afficher)
        f.addRow(self.badge)
        f.addRow("Devant le numéro de planche, dans le PDF", self.prefixe)
        f.addRow("Devant le numéro de planche, dans le Word", self.prefixe_word)
        b = QDialogButtonBox()
        b.addButton("Appliquer", QDialogButtonBox.AcceptRole)
        b.addButton("Annuler", QDialogButtonBox.RejectRole)
        b.accepted.connect(self.accept)
        b.rejected.connect(self.reject)
        f.addRow(b)

    def _pastille(self, cle):
        p = QPixmap(16, 16)
        p.fill(QColor(self.couleurs[cle]))
        self.boutons[cle].setIcon(QIcon(p))

    def choisir(self, cle, nom):
        c = QColorDialog.getColor(QColor(self.couleurs[cle]), self, nom)
        if c.isValid():
            self.couleurs[cle] = c.name()
            self._pastille(cle)

    def valeurs(self):
        return dict(self.couleurs, debut=self.debut.value(), taille=self.taille.value(), liseret=self.liseret.isChecked(),
                    afficher=self.afficher.isChecked(), badge=self.badge.isChecked(), prefixe=self.prefixe.text(),
                    prefixe_word=self.prefixe_word.text(), muette=self.muette.text().strip() or REGLAGES["muette"],
                    manga=self.manga.isChecked(), inverse=self.manga.isChecked() and self.inverse.isChecked())


class Concordance(QDialog):
    def __init__(self, fen):
        super().__init__(fen)
        self.fen = fen
        self.setWindowTitle("Concordance avec le Word")
        self.resize(720, 520)
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        self.bilan = QLabel()
        self.bilan.setWordWrap(True)
        self.bilan.setObjectName("titre")
        self.fichier = QLabel(objectName="discret")
        v.addWidget(self.bilan)
        v.addWidget(self.fichier)
        self.reste = QLabel(wordWrap=True)
        v.addWidget(self.reste)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Planche", "PDF", "Word", "À vérifier"])
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.setShowGrid(False)
        self.table.setWordWrap(True)
        self.table.cellClicked.connect(self.aller)
        v.addWidget(self.table)
        h = QHBoxLayout()
        self.ecarts = QCheckBox("Seulement les écarts", checked=True, toggled=self.remplir)
        h.addWidget(self.ecarts)
        h.addStretch()
        h.addWidget(QPushButton("Autre Word…", clicked=lambda: self.choisir()))
        h.addWidget(QPushButton("Vérifier à nouveau", clicked=lambda: self.verifier()))
        h.addWidget(QPushButton("Fermer", clicked=self.close))
        v.addLayout(h)
        self.lignes = []

    def choisir(self):
        pr = self.fen.projet
        dep = pr.word or str(pr.source.parent)
        path, _ = QFileDialog.getOpenFileName(self.fen, "Choisir le Word de la traduction", dep, "Word (*.docx)")
        if not path:
            return False
        pr.word = path
        self.fen.a_enregistrer()
        return self.verifier()

    def verifier(self):
        pr = self.fen.projet
        try:
            self.lignes = word.comparer(pr, pr.word)
        except PermissionError:
            self.fen.erreur("Le Word est verrouillé. Enregistre-le et ferme-le, puis réessaie.")
            return False
        except Exception as e:
            self.fen.erreur(e)
            return False
        n = sum(self.ecart(l) for l in self.lignes)
        reste = [i for i, l in enumerate(self.lignes) if word.A_NUMEROTER in l[4]]
        if n:
            texte = f"{n} planche{'s' * (n > 1)} à vérifier sur {len(self.lignes)}"
        else:
            texte = "Aucun écart sur les planches déjà numérotées." if reste else "Tout concorde : même nombre de bulles sur chaque planche."
        self.bilan.setText(texte)
        # « p10 à p193, p195 » plutôt qu'une ligne par planche
        plages = []
        for i in reste:
            if plages and plages[-1][1] == i - 1:
                plages[-1][1] = i
            else:
                plages.append([i, i])
        titre = lambda i: self.lignes[i][0]
        noms = [titre(a) if a == b else f"{titre(a)} à {titre(b)}" for a, b in plages]
        self.reste.setText(f"Pas encore numérotée{'s' * (len(reste) > 1)} dans le PDF : {', '.join(noms[:15])}{'…' if len(noms) > 15 else ''}")
        self.reste.setVisible(bool(reste))
        self.fichier.setText(f"{Path(pr.word).name}, lu à {datetime.now():%H:%M}. Clique sur une ligne pour voir la planche.")
        self.remplir()
        return True

    @staticmethod
    def ecart(l):
        return any(r != word.A_NUMEROTER for r in l[4])

    def remplir(self):
        voir = [l for l in self.lignes if self.ecart(l) or not self.ecarts.isChecked()]
        self.table.setRowCount(len(voir))
        for r, (titre, page, a, b, rem) in enumerate(voir):
            for c, t in enumerate((titre, "–" if a is None else str(a), "–" if b is None else str(b), " ; ".join(rem) or "OK")):
                it = QTableWidgetItem(t)
                it.setData(Qt.UserRole, page)
                if c in (1, 2):
                    it.setTextAlignment(Qt.AlignCenter)
                self.table.setItem(r, c, it)
        self.table.resizeRowsToContents()

    def aller(self, r, _):
        page = self.table.item(r, 0).data(Qt.UserRole)
        if page is not None and page < len(self.fen.projet.pages):
            self.fen.vue.aller(page)


class APropos(QDialog):
    def __init__(self, fen):
        super().__init__(fen)
        self.setWindowTitle("À propos")
        g = QHBoxLayout(self)
        g.setContentsMargins(22, 20, 22, 18)
        g.setSpacing(18)
        logo = QLabel(alignment=Qt.AlignTop)
        logo.setPixmap(fen.logo().pixmap(64, 64))
        g.addWidget(logo)
        v = QVBoxLayout()
        v.setSpacing(10)
        g.addLayout(v)
        v.addWidget(QLabel(f"{NOM} {VERSION}{' bêta' if BETA else ''}", objectName="titre"))
        h = QHBoxLayout()
        h.addWidget(QPushButton("Chercher une mise à jour", clicked=lambda: (self.resultat.setText("Recherche…"), fen.chercher_maj(True))))
        self.resultat = QLabel(openExternalLinks=True)
        h.addWidget(self.resultat, 1)
        v.addLayout(h)
        c = QCheckBox("Chercher les mises à jour chaque jour", checked=fen.a_maj_auto.isChecked())
        c.toggled.connect(fen.a_maj_auto.setChecked)
        v.addWidget(c)
        t = QLabel(f"""<p>Numérotation des bulles de BD dans les PDF.<br>Laurent Laget</p>
<p><b>D'après le travail de Virgile Turier</b><br>{NOM} est né de <i>Balloon Placing 1.0</i> (décembre 2026), conçu à l'initiative
de Virgile Turier, traducteur de BD, et offert aux traductrices et traducteurs de BD. Merci à lui&nbsp;!</p>
<p>Logiciel libre sous licence GNU AGPL v3, fourni sans garantie.<br>Code source&nbsp;: <a href="{maj.DEPOT}">{maj.DEPOT.removeprefix("https://")}</a></p>
<p>Aucun document n'est transmis. {NOM} se connecte seulement à GitHub, une fois par jour au plus, pour savoir s'il existe une nouvelle version.</p>
<p>Avec PyMuPDF et MuPDF (Artifex, AGPL), Qt et PySide6 (LGPL), python-docx (MIT), icônes Tabler (MIT).</p>""", openExternalLinks=True, wordWrap=True)
        t.setMinimumWidth(460)
        v.addWidget(t)
        v.addWidget(QPushButton("Fermer", clicked=self.accept), 0, Qt.AlignRight)


# ---------------------------------------------------------------- fenêtre ----
def style(sombre):
    c = dict(fond="#26282b", barre="#2f3236", texte="#ececec", doux="#a5a9ae", bord="#44484d", survol="#3d4146",
             table="#1d1f21", champ="#24272a", alerte="#efb04a", actif="#4a2c2e", actif_t="#f3a3a3", info="#1f3850", info_t="#b5d4f4") if sombre else \
        dict(fond="#f6f6f4", barre="#ffffff", texte="#262626", doux="#6b6b6b", bord="#d9d9d5", survol="#ececea",
             table="#dcdcd8", champ="#ffffff", alerte="#9a5b00", actif="#f7dede", actif_t="#8a2525", info="#e2edf9", info_t="#0c447c")
    img = (ICI / "icones").as_posix()
    return c, f"""
    * {{ font-size: 13px; }}
    QMainWindow, QDialog, QMessageBox {{ background: {c['fond']}; }}
    QWidget {{ color: {c['texte']}; }}
    QToolBar {{ background: {c['barre']}; border: 0; border-bottom: 1px solid {c['bord']}; padding: 5px 8px; spacing: 3px; }}
    QToolBar::separator {{ background: {c['bord']}; width: 1px; margin: 6px 5px; }}
    QToolButton {{ border: 0; border-radius: 6px; padding: 6px; }}
    QToolButton:hover {{ background: {c['survol']}; }}
    QToolBar QToolButton {{ padding: 5px 5px 3px 5px; font-size: 11px; }}
    QToolButton:checked {{ background: {c['actif']}; color: {c['actif_t']}; }}
    QLabel#court {{ font-size: 11px; }}
    QStatusBar QToolButton {{ padding: 2px; }}
    QStatusBar QLabel#manga {{ color: {c['actif_t']}; }}
    QWidget#bandeau {{ background: {c['info']}; }}
    QWidget#bandeau QLabel, QWidget#bandeau QPushButton {{ color: {c['info_t']}; }}
    QToolButton:disabled {{ color: {c['doux']}; }}
    QToolButton::menu-indicator {{ image: none; }}
    QToolBar QToolButton#exporter {{ background: {ROUGE}; color: white; padding: 5px 12px 4px 12px; font-size: 12px; font-weight: 500; }}
    QToolButton#exporter:hover {{ background: #8a2525; }}
    QToolButton#exporter:disabled {{ background: {c['survol']}; color: {c['doux']}; }}
    QStatusBar {{ background: {c['barre']}; border-top: 1px solid {c['bord']}; color: {c['doux']}; }}
    QStatusBar QLabel {{ color: {c['doux']}; padding: 2px 8px; }}
    QStatusBar::item {{ border: 0; }}
    QListWidget {{ background: {c['fond']}; border: 0; outline: 0; }}
    QListWidget::item {{ padding: 6px 4px; border-radius: 6px; margin: 2px 4px; }}
    QListWidget::item:hover {{ background: {c['survol']}; }}
    QListWidget::item:selected {{ background: {c['survol']}; border: 2px solid {ROUGE}; color: {c['texte']}; }}
    QSplitter::handle {{ background: {c['bord']}; }}
    QPushButton {{ background: {c['barre']}; border: 1px solid {c['bord']}; border-radius: 6px; padding: 7px 14px; }}
    QPushButton:hover {{ background: {c['survol']}; }}
    QPushButton#principal {{ background: {ROUGE}; color: white; border: 0; padding: 11px 24px; font-size: 15px; }}
    QPushButton#lien {{ background: transparent; border: 0; text-align: left; padding: 6px 10px; }}
    QPushButton#lien:hover {{ background: {c['survol']}; }}
    QLineEdit, QSpinBox, QComboBox {{ background: {c['champ']}; border: 1px solid {c['bord']}; border-radius: 6px; padding: 5px 8px; min-height: 18px; }}
    QSpinBox::up-button, QSpinBox::down-button {{ border: 0; width: 18px; background: transparent; subcontrol-origin: border; }}
    QSpinBox::up-button {{ subcontrol-position: top right; margin-top: 3px; }}
    QSpinBox::down-button {{ subcontrol-position: bottom right; margin-bottom: 3px; }}
    QSpinBox::up-arrow {{ image: url({img}/fleche-up.svg); width: 10px; height: 10px; }}
    QSpinBox::down-arrow {{ image: url({img}/fleche-down.svg); width: 10px; height: 10px; }}
    QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {c['doux']}; border-radius: 4px; background: {c['champ']}; }}
    QCheckBox::indicator:checked {{ background: {ROUGE}; border-color: {ROUGE}; image: url({img}/coche.svg); }}
    QCheckBox:disabled {{ color: {c['doux']}; }}
    QCheckBox::indicator:disabled {{ background: {c['survol']}; border-color: {c['bord']}; image: none; }}
    QScrollBar {{ background: transparent; border: 0; }}
    QScrollBar:vertical {{ width: 12px; }}
    QScrollBar:horizontal {{ height: 12px; }}
    QScrollBar::handle {{ background: {c['doux']}; border-radius: 4px; margin: 2px; min-height: 30px; min-width: 30px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
    QStatusBar QLabel#message {{ color: {c['texte']}; }}
    QTableWidget {{ background: {c['barre']}; border: 1px solid {c['bord']}; border-radius: 6px; }}
    QTableWidget::item {{ padding: 5px; border-bottom: 1px solid {c['bord']}; }}
    QTableWidget::item:selected {{ background: {c['survol']}; color: {c['texte']}; }}
    QHeaderView::section {{ background: {c['fond']}; border: 0; border-bottom: 1px solid {c['bord']}; padding: 6px; color: {c['doux']}; }}
    QMenu {{ background: {c['barre']}; border: 1px solid {c['bord']}; padding: 5px; }}
    QMenu::item {{ padding: 7px 28px 7px 12px; border-radius: 5px; }}
    QMenu::item:selected {{ background: {c['survol']}; }}
    QMenu::item:disabled {{ color: {c['doux']}; }}
    QMenu::separator {{ height: 1px; background: {c['bord']}; margin: 5px 8px; }}
    QToolTip {{ background: {c['barre']}; color: {c['texte']}; border: 1px solid {c['bord']}; padding: 4px; }}
    QLabel#discret {{ color: {c['doux']}; }}
    QLabel#titre {{ font-size: 16px; font-weight: 500; }}
    QLabel#grand {{ font-size: 30px; font-weight: 500; }}
    QGraphicsView {{ background: {c['table']}; }}
    """


class Fenetre(QMainWindow):
    def __init__(self, reglages_app=None):
        super().__init__()
        self.opt = reglages_app or QSettings(NOM, NOM)
        # sale : pas encore dans la copie locale ; attente : pas encore dans le fichier à côté du PDF
        self.projet, self.sale, self.attente, self.concordance = None, False, False, None
        self.recents = [r for r in (self.opt.value("recents") or []) if isinstance(r, str)] if isinstance(self.opt.value("recents"), list) else \
            ([self.opt.value("recents")] if self.opt.value("recents") else [])
        self.sombre = self.opt.value("sombre", "false") in (True, "true")
        self.rendu = Rendu()
        self.setAcceptDrops(True)
        self.setMinimumSize(820, 520)
        self.setWindowIcon(self.logo())
        self.vue = Vue(self.rendu)
        self.vue.page_changee.connect(self.page_changee)
        self.vue.zoom_change.connect(self.etat)
        self.vue.modifie.connect(self.modifie)
        self.vue.message.connect(self.dire)
        self.vue.menu_page.connect(self.menu_page)
        self.vue.insertion_finie.connect(self.etat)
        self.vignettes = QListWidget()
        self.vignettes.setMinimumWidth(110)
        self.vignettes.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.vignettes.setViewMode(QListWidget.IconMode)
        self.vignettes.setFlow(QListWidget.TopToBottom)
        self.vignettes.setWrapping(False)
        self.vignettes.setWordWrap(True)
        self.vignettes.setTextElideMode(Qt.ElideNone)
        self.vignettes.setMovement(QListWidget.Static)
        self.vignettes.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.vignettes.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.vignettes.setFocusPolicy(Qt.NoFocus)
        self.vignettes.itemClicked.connect(self.clic_vignette)
        self.vignettes.setContextMenuPolicy(Qt.CustomContextMenu)
        self.vignettes.customContextMenuRequested.connect(self.menu_vignette)
        self.rendu.pret.connect(self.vignette_prete)
        self.rendu.rate.connect(self.vignette_ratee)
        self.rangs, self.images, self.v_encours = [], {}, None      # pages dans l'ordre des vignettes ; {page: (largeur, image)}
        self.t_vignettes = QTimer(self, singleShot=True, interval=120, timeout=self.ajuster_vignettes)
        self.vignettes.verticalScrollBar().valueChanged.connect(lambda: self.vignette_suivante())
        self.vignettes.installEventFilter(self)
        self.split = QSplitter()
        self.split.addWidget(self.vignettes)
        self.split.addWidget(self.vue)
        self.split.setHandleWidth(1)
        self.split.setStretchFactor(1, 1)
        try:
            large = int(self.opt.value("vignettes", 165))
        except (TypeError, ValueError):
            large = 165
        self.split.setSizes([large, 1100 - large])
        self.split.setCollapsible(0, False)
        self.vue.continu = self.opt.value("continu", "false") in (True, "true")
        self.pile = QStackedWidget()
        self.accueil = QWidget()
        self.pile.addWidget(self.accueil)
        self.pile.addWidget(self.split)
        centre = QWidget()
        v = QVBoxLayout(centre)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(self.bandeau())
        v.addWidget(self.pile, 1)
        self.setCentralWidget(centre)
        self.maj_voulue, self.propos = False, None
        self.recherche = maj.Recherche(self)
        self.recherche.finie.connect(self.maj_finie)
        self.auto = QTimer(self, singleShot=True, interval=1200, timeout=self.enregistrer)
        self.report = QTimer(self, singleShot=True, interval=180000, timeout=self.reporter)
        self.actions_()
        self.barre()
        self.bas()
        self.apparence()
        geo = self.opt.value("geometrie")
        if not (geo and self.restoreGeometry(geo)):
            self.resize(1180, 860)
        self.construire_accueil()
        self.etat()

    # -- habillage
    def logo(self):
        p = QPixmap(64, 64)
        p.fill(Qt.transparent)
        q = QPainter(p)
        q.setRenderHint(QPainter.Antialiasing)
        b = QPainterPath()
        b.addEllipse(3, 5, 58, 44)
        t = QPainterPath()
        t.moveTo(16, 42); t.lineTo(11, 61); t.lineTo(32, 47)
        q.fillPath(b.united(t), QColor(ROUGE))
        q.setPen(Qt.white)
        f = QFont("Arial")
        f.setBold(True)
        f.setPixelSize(32)
        q.setFont(f)
        q.drawText(QRectF(3, 5, 58, 44), Qt.AlignCenter, "1")
        q.end()
        return QIcon(p)

    def icone(self, nom, couleur=None):
        svg = (ICI / "icones" / f"{nom}.svg").read_text(encoding="utf-8")
        ic = QIcon()
        for mode, coul in ((QIcon.Normal, couleur or self.c["texte"]), (QIcon.Disabled, self.c["doux"])):
            r = QSvgRenderer(QByteArray(svg.replace("currentColor", coul).encode()))
            p = QPixmap(60, 60)
            p.fill(Qt.transparent)
            q = QPainter(p)
            if mode == QIcon.Disabled:
                q.setOpacity(.5)
            r.render(q)
            q.end()
            ic.addPixmap(p, mode)
        return ic

    def apparence(self):
        self.c, qss = style(self.sombre)
        pal = QPalette()
        for role, k in ((QPalette.Window, "fond"), (QPalette.Base, "champ"), (QPalette.Button, "barre"), (QPalette.WindowText, "texte"),
                        (QPalette.Text, "texte"), (QPalette.ButtonText, "texte"), (QPalette.AlternateBase, "survol")):
            pal.setColor(role, QColor(self.c[k]))
        pal.setColor(QPalette.PlaceholderText, QColor(self.c["doux"]))
        pal.setColor(QPalette.Highlight, QColor("#378add"))
        pal.setColor(QPalette.Link, QColor("#6fb1f0" if self.sombre else "#185fa5"))
        QApplication.instance().setPalette(pal)
        QApplication.instance().setStyleSheet(qss)
        for a, nom in self.icones:
            a.setIcon(self.icone(nom))
        self.bmenu.setIcon(self.icone("menu-2"))
        self.b_export.setIcon(self.icone("file-type-pdf", "#ffffff"))
        self.b_moins.setIcon(self.icone("minus"))
        self.b_plus.setIcon(self.icone("plus"))
        if self.projet:
            for i in range(self.vignettes.count()):
                self.texte_vignette(i)

    def basculer_sombre(self, oui):
        self.sombre = oui
        self.opt.setValue("sombre", "true" if oui else "false")
        self.apparence()

    def actions_(self):
        self.icones = []

        def a(texte, fn, touche=None, icone=None, projet=True, bulle=None):
            act = QAction(texte, self, triggered=lambda *_: fn())
            if touche:
                act.setShortcuts([QKeySequence(t) for t in (touche if isinstance(touche, list) else [touche])])
            if icone:
                self.icones.append((act, icone))
            t = QKeySequence(touche[0] if isinstance(touche, list) else touche).toString(QKeySequence.NativeText) if touche else ""
            act.setToolTip((bulle or texte.rstrip("…")) + (f" ({t})" if t else ""))
            act.projet = projet
            self.addAction(act)
            return act
        self.a_ouvrir = a("Ouvrir…", self.choisir, "Ctrl+O", "folder-open", False, "Ouvrir un PDF ou un projet")
        self.a_sous = a("Enregistrer le projet sous…", self.enregistrer_sous, "Ctrl+Shift+S")
        self.a_enr = a("Enregistrer maintenant", lambda: self.enregistrer(True), "Ctrl+S")
        self.a_remplacer = a("Remplacer le PDF par une version corrigée…", self.remplacer)
        self.a_fermer = a("Fermer le document", self.fermer_doc, "Ctrl+W")
        self.a_annuler = a("Annuler", lambda: self.historique(False), "Ctrl+Z", "arrow-back-up")
        self.a_retablir = a("Rétablir", lambda: self.historique(True), ["Ctrl+Y", "Ctrl+Shift+Z"], "arrow-forward-up")
        self.a_inserer = a("Insérer une bulle oubliée…", self.inserer, "Ctrl+I", "row-insert-bottom", True, "Insérer une bulle oubliée, en décalant la suite")
        self.a_moins = a("Zoom arrière", lambda: self.vue.zoomer(1 / 1.2), "Ctrl+-", "zoom-out")
        self.a_plus = a("Zoom avant", lambda: self.vue.zoomer(1.2), ["Ctrl++", "Ctrl+="], "zoom-in")
        self.a_page = a("Page entière", lambda: self.vue.cadrer("page"), "Ctrl+0", "arrows-maximize")
        self.a_largeur = a("Pleine largeur", lambda: self.vue.cadrer("largeur"), "Ctrl+1", "arrows-horizontal")
        self.a_vignettes = a("Vignettes", lambda: self.vignettes.setVisible(self.vignettes.isHidden()), "F4", "layout-sidebar", True, "Afficher ou masquer les vignettes")
        self.a_suivante = a("Prochaine planche non numérotée", self.prochaine_vide, "F3", "circle-arrow-right")
        self.a_deux = a("Deux pages côte à côte", self.basculer_deux, "Ctrl+2", "columns-2")
        self.a_decaler = a("Décaler d'une page", self.basculer_decale, None, "arrow-bar-to-right", True, "Décaler d'une page, si les pages paires et impaires sont mal placées")
        self.a_continu = a("Défilement continu", self.basculer_continu, "Ctrl+D", "arrows-vertical", True, "Défilement continu, sinon planche par planche")
        self.a_manga = a("Mode manga (PDF à l'envers)", self.basculer_manga, "Ctrl+J", "book", True, "Mode manga : PDF lu depuis la fin, de droite à gauche")
        for x in (self.a_deux, self.a_decaler, self.a_continu, self.a_manga):
            x.setCheckable(True)
        self.a_continu.setChecked(self.vue.continu)
        self.a_aller = a("Aller à la planche…", self.aller_a, "Ctrl+G")
        self.a_word = a("Créer le Word à remplir…", self.creer_word, "Ctrl+M", "file-type-docx", True, "Créer un Word prêt à remplir, planches et numéros en place")
        self.a_verif = a("Vérifier la concordance avec le Word…", self.verifier, "Ctrl+K", "checklist", True, "Vérifier que le Word et le PDF concordent")
        self.a_regl = a("Réglages…", self.regler, "Ctrl+,")
        self.a_export = a("Exporter le PDF…", self.exporter, "Ctrl+E", "file-type-pdf", True, "Créer le PDF numéroté, sans toucher à l'original")
        self.a_vider = a("Effacer les bulles de cette planche", self.vider)
        self.a_aide = a("Raccourcis et gestes", self.aide, "F1", projet=False)
        self.a_propos = a("À propos", self.a_propos_, projet=False)

    def barre(self):
        t = QToolBar(movable=False)
        t.setContextMenuPolicy(Qt.PreventContextMenu)
        t.setIconSize(QSize(21, 21))
        self.addToolBar(t)
        self.t_barre = t
        for a, court in ((self.a_ouvrir, "Ouvrir"), (self.a_vignettes, "Vignettes"), (self.a_suivante, "Suivante"), (self.a_page, "Page"),
                         (self.a_largeur, "Largeur"), (self.a_deux, "2 pages"), (self.a_decaler, "Décaler"), (self.a_continu, "Continu"),
                         (self.a_manga, "Manga"), (self.a_word, "Word"), (self.a_verif, "Vérifier")):
            a.setIconText(court)
        self.bmenu = QToolButton(toolTip="Menu", popupMode=QToolButton.InstantPopup)
        m = QMenu(self)
        m.addAction(self.a_ouvrir)
        self.m_recents = m.addMenu("Documents récents")
        self.m_recents.aboutToShow.connect(self.remplir_recents)
        self.a_textes = QAction("Textes sous les boutons", self, checkable=True, checked=self.opt.value("textes", "true") in (True, "true"))
        self.a_textes.toggled.connect(lambda oui: (self.opt.setValue("textes", "true" if oui else "false"), self.ajuster_barre()))
        self.a_maj_auto = QAction("Chercher les mises à jour chaque jour", self, checkable=True, checked=self.opt.value("maj", "true") in (True, "true"))
        self.a_maj_auto.toggled.connect(lambda oui: self.opt.setValue("maj", "true" if oui else "false"))
        self.a_sombre = QAction("Mode sombre", self, checkable=True, checked=self.sombre)
        self.a_sombre.toggled.connect(self.basculer_sombre)

        def remplir(menu, entrees):
            for x in entrees:
                menu.addSeparator() if x is None else menu.addAction(x)
        remplir(m, (self.a_enr, self.a_sous, self.a_remplacer, self.a_fermer, None))
        remplir(m.addMenu("Planche"), (self.a_aller, self.a_suivante, None, self.a_inserer, self.a_vider))
        remplir(m.addMenu("Affichage"), (self.a_deux, self.a_decaler, self.a_continu, self.a_manga, None,
                                         self.a_vignettes, self.a_textes, self.a_sombre))
        remplir(m, (None, self.a_regl, self.a_aide, self.a_propos))
        m.addAction("Quitter", self.close)
        self.bmenu.setMenu(m)
        t.addWidget(self.bmenu)
        for x in (self.a_ouvrir, self.a_vignettes, None, self.a_annuler, self.a_retablir, None):
            t.addSeparator() if x is None else t.addAction(x)
        boite = QWidget()
        v = QVBoxLayout(boite)
        v.setContentsMargins(4, 0, 4, 0)
        v.setSpacing(1)
        self.sp = QSpinBox(minimum=1, maximum=999, toolTip="Numéro du prochain clic. Choisis un numéro plus petit pour insérer une bulle oubliée.")
        self.sp.setFixedWidth(62)
        self.sp.valueChanged.connect(self.prochain_choisi)
        self.l_sp = QLabel("Numéro", alignment=Qt.AlignCenter, objectName="court")
        v.addWidget(self.sp, 0, Qt.AlignCenter)
        v.addWidget(self.l_sp)
        t.addWidget(boite)
        for x in (self.a_suivante, None, self.a_page, self.a_largeur, self.a_deux, self.a_decaler, self.a_continu, self.a_manga,
                  None, self.a_word, self.a_verif):
            t.addSeparator() if x is None else t.addAction(x)
        e = QWidget()
        e.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        t.addWidget(e)
        self.b_export = QToolButton(objectName="exporter", text="Exporter", toolTip=self.a_export.toolTip(), clicked=lambda: self.exporter())
        self.b_export.setIconSize(QSize(20, 20))
        t.addWidget(self.b_export)

    def ajuster_barre(self):
        """Textes sous les boutons, sauf si la fenêtre est trop étroite pour tout montrer."""
        t = self.t_barre

        def poser(textes):
            t.setToolButtonStyle(Qt.ToolButtonTextUnderIcon if textes else Qt.ToolButtonIconOnly)
            for a in (self.a_annuler, self.a_retablir):
                t.widgetForAction(a).setToolButtonStyle(Qt.ToolButtonIconOnly)
            self.bmenu.setToolButtonStyle(Qt.ToolButtonIconOnly)
            self.b_export.setToolButtonStyle(Qt.ToolButtonTextUnderIcon if textes else Qt.ToolButtonTextBesideIcon)
            self.l_sp.setVisible(textes)
            t.layout().invalidate()
        oui = self.a_textes.isChecked()
        poser(oui)
        if oui and t.sizeHint().width() > self.width():
            poser(False)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.ajuster_barre()

    # -- mises à jour
    def bandeau(self):
        w = QWidget(objectName="bandeau")
        h = QHBoxLayout(w)
        h.setContentsMargins(14, 6, 10, 6)
        self.l_maj = QLabel()
        h.addWidget(self.l_maj)
        h.addStretch()
        h.addWidget(QPushButton("Voir", objectName="lien", clicked=self.voir_maj))
        h.addWidget(QPushButton("Plus tard", objectName="lien", clicked=w.hide))
        w.hide()
        self.w_maj, self.lien_maj = w, ""
        return w

    def maj_du_jour(self):
        jour = f"{datetime.now():%Y-%m-%d}"
        if self.a_maj_auto.isChecked() and self.opt.value("maj_jour") != jour:
            self.opt.setValue("maj_jour", jour)
            self.chercher_maj(False)

    def chercher_maj(self, voulu):
        self.maj_voulue = voulu
        self.recherche.lancer(VERSION, BETA)

    def maj_finie(self, res, erreur):
        if res:
            numero, self.lien_maj = res
            self.l_maj.setText(f"{NOM} {numero} est disponible.")
            self.w_maj.show()
        if self.maj_voulue and self.propos:
            if res:
                self.propos.resultat.setText(f'<a href="{self.lien_maj}">{NOM} {res[0]} est disponible : voir la page</a>')
            else:
                self.propos.resultat.setText(erreur or "Tu as la dernière version.")

    def voir_maj(self):
        QDesktopServices.openUrl(QUrl(self.lien_maj))
        self.w_maj.hide()

    def bas(self):
        s = self.statusBar()
        s.setSizeGripEnabled(False)
        self.l_msg = QLabel(objectName="message")
        self.t_msg = QTimer(self, singleShot=True, timeout=self.l_msg.clear)
        self.l_page, self.l_total, self.l_enr, self.l_vides, self.l_zoom = (QLabel() for _ in range(5))
        for w in (self.l_page, self.l_total, self.l_vides):
            s.addWidget(w)
        self.l_vides.setCursor(Qt.PointingHandCursor)
        self.l_vides.setToolTip("Clique pour aller à la prochaine planche non numérotée (F3)")
        self.l_vides.mousePressEvent = lambda e: self.prochaine_vide()
        s.addWidget(self.l_msg, 1)
        self.l_manga = QLabel("← Lecture manga", objectName="manga")
        self.l_manga.setToolTip("Le mode manga est actif : lecture de droite à gauche.")
        self.b_moins = QToolButton(clicked=lambda: self.a_moins.trigger(), toolTip=self.a_moins.toolTip())
        self.b_plus = QToolButton(clicked=lambda: self.a_plus.trigger(), toolTip=self.a_plus.toolTip())
        self.l_zoom.setAlignment(Qt.AlignCenter)
        self.l_zoom.setMinimumWidth(58)
        for w in (self.l_manga, self.l_enr, self.b_moins, self.l_zoom, self.b_plus):
            s.addPermanentWidget(w)
        for b in (self.b_moins, self.b_plus):
            b.setIconSize(QSize(15, 15))

    def construire_accueil(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.addStretch(2)
        logo = QLabel(alignment=Qt.AlignCenter)
        logo.setPixmap(self.logo().pixmap(64, 64))
        v.addWidget(logo)
        v.addWidget(QLabel(NOM, objectName="grand", alignment=Qt.AlignCenter))
        v.addWidget(QLabel("Dépose un PDF ici, ou ouvre-le pour numéroter ses bulles.", objectName="discret", alignment=Qt.AlignCenter))
        v.addSpacing(14)
        b = QPushButton("Ouvrir un PDF", objectName="principal", clicked=lambda: self.choisir())
        v.addWidget(b, 0, Qt.AlignCenter)
        v.addSpacing(22)
        rec = [r for r in self.recents if Path(r).exists()][:6]
        if rec:
            v.addWidget(QLabel("Documents récents", objectName="discret", alignment=Qt.AlignCenter))
            for r in rec:
                x = QPushButton(Path(r).stem, objectName="lien", toolTip=r, clicked=lambda _=0, r=r: self.ouvrir(r))
                v.addWidget(x, 0, Qt.AlignCenter)
        v.addStretch(3)
        self.pile.removeWidget(self.accueil)
        self.accueil.deleteLater()
        self.accueil = w
        self.pile.insertWidget(0, w)
        if not self.projet:
            self.pile.setCurrentIndex(0)

    # -- messages
    def dire(self, texte, ms=7000):
        self.l_msg.setText(texte)
        self.t_msg.stop()
        if ms:
            self.t_msg.start(ms)

    def erreur(self, e):
        QMessageBox.warning(self, NOM, str(e))

    def demander(self, texte, oui, non="Annuler"):
        b = QMessageBox(QMessageBox.Question, NOM, texte, parent=self)
        o = b.addButton(oui, QMessageBox.AcceptRole)
        b.addButton(non, QMessageBox.RejectRole)
        b.exec()
        return b.clickedButton() is o

    # -- ouvrir
    def choisir(self):
        dep = str(self.projet.source.parent) if self.projet else self.opt.value("dossier", "")
        path, _ = QFileDialog.getOpenFileName(self, "Ouvrir", dep, f"PDF et projets (*.pdf *{EXT} *.bp.json);;Tous les fichiers (*)")
        if path:
            self.ouvrir(path)

    def dragEnterEvent(self, e):
        if any(u.toLocalFile().lower().endswith((".pdf", EXT, ".bp.json")) for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        u = next(u.toLocalFile() for u in e.mimeData().urls() if u.toLocalFile().lower().endswith((".pdf", EXT, ".bp.json")))
        QTimer.singleShot(0, lambda: self.ouvrir(u))

    def ouvrir(self, path):
        if not self.fermer_doc(accueil=False):
            return
        path, note = Path(path), ""
        try:
            if path.suffix.lower() == ".pdf":
                proj = path.with_suffix(EXT)
                if proj.exists() or etat_projet(proj) == "secours":
                    pr = self._ouvrir_projet(proj, path)
                    note = "Travail repris là où tu l'avais laissé."
                else:
                    r = {k: v for k, v in self.reglages_defaut().items()}
                    pr = Projet(path, r)
                    pr.affichage["deux_pages"] = self.opt.value("deux_pages", "false") in (True, "true")
                    d = pr.doubles_detectees
                    note = f"{d} double{'s' * (d > 1)} page{'s' * (d > 1)} repérée{'s' * (d > 1)} : clic droit sur une vignette pour changer." if d else \
                        "Clique à côté de chaque bulle pour poser les numéros."
            else:
                pr = self._ouvrir_projet(path)
                note = "Projet Balloon Placing importé, l'original n'est pas modifié." if not pr or pr.chemin is None else ""
        except Exception as e:
            self.erreur(e)
            pr = None
        if pr is None:
            self.construire_accueil()
            self.etat()
            return
        self.installer(pr)
        if getattr(pr, "recupere", False):
            note = "Travail récupéré : les derniers changements n'étaient pas encore reportés à côté du PDF."
        if note:
            self.dire(note)

    def _ouvrir_projet(self, path, source=None):
        etat = etat_projet(path)
        if etat == "conflit":
            sec = chemin_secours(path)
            quand = lambda f: f"{datetime.fromtimestamp(f.stat().st_mtime):%d/%m à %H:%M}"
            local = self.demander("Il existe deux versions de ce travail :\n\n"
                                  f"• sur ce PC, du {quand(sec)}\n• à côté du PDF, du {quand(path)}, modifiée ailleurs\n\n"
                                  "Laquelle veux-tu reprendre ? L'autre sera gardée en copie.",
                                  "Celle de ce PC", "Celle à côté du PDF")
            if local:
                shutil.copyfile(path, sec.with_suffix(".autre" + EXT))
                etat = "secours"
            else:
                os.replace(sec, sec.with_suffix(".autre" + EXT))
        pr = self._charger(path, source, etat == "secours")
        if pr and etat == "secours":
            pr.recupere = True
        return pr

    def _charger(self, path, source, secours):
        try:
            return Projet.ouvrir(path, source, secours=secours)
        except FileNotFoundError:
            source, _ = QFileDialog.getOpenFileName(self, "Le PDF a été déplacé : où est-il ?", str(path.parent), "PDF (*.pdf)")
            if not source:
                return None
            try:
                return Projet.ouvrir(path, source, secours=secours)
            except PdfModifie:
                pass
        except PdfModifie:
            pass
        if not self.demander("Ce PDF a changé depuis la dernière fois (version corrigée de l'éditeur ?).\n\n"
                             "Reporter tes numéros sur la nouvelle version ?", "Reporter les numéros"):
            return None
        pr = Projet.ouvrir(path, source, accepter_modifie=True, secours=secours)
        self.bilan(pr.bilan)
        return pr

    def bilan(self, b):
        t = ["Numéros reportés sur la nouvelle version."]
        liste = lambda l: ", ".join(map(str, l))
        if b["ajoutees"]:
            t.append(f"Pages nouvelles, à numéroter : {liste(b['ajoutees'])}")
        if b["retirees"]:
            t.append(f"Pages disparues de l'ancien PDF : {liste(b['retirees'])} ({b['perdus']} numéro{'s' * (b['perdus'] > 1)} retiré{'s' * (b['perdus'] > 1)})")
        t.append("Vérifie tout de même les planches retouchées.")
        QMessageBox.information(self, NOM, "\n\n".join(t))

    def installer(self, pr):
        self.projet = pr
        self.sale = bool(getattr(pr, "bilan", None)) or getattr(pr, "recupere", False)
        self.attente = False
        self.dernier = "Projet enregistré" if pr.chemin else ""
        self.opt.setValue("dossier", str(pr.source.parent))
        s = str(pr.source)
        self.recents = [s] + [r for r in self.recents if r != s][:9]
        self.opt.setValue("recents", self.recents)
        self.pile.setCurrentIndex(1)
        self.images, self.v_encours = {}, None
        self.remplir_vignettes()
        QApplication.processEvents()
        self.vue.mode = "page"
        self.vue.charger(pr)
        self.v_encours = None        # une demande faite avant charger() n'aura pas de réponse
        QTimer.singleShot(250, self.ajuster_vignettes)     # après la planche affichée
        self.vue.setFocus()
        self.etat()
        if self.sale:
            self.a_enregistrer()

    # -- vignettes
    def remplir_vignettes(self):
        """Une vignette par page, dans l'ordre de lecture."""
        pr, v = self.projet, self.vignettes
        v.clear()
        self.rangs = pr.ordre()
        self.rang_vignette = {i: r for r, i in enumerate(self.rangs)}
        self.mesurer_vignettes()
        nums = pr.numeros()
        for i in self.rangs:
            it = QListWidgetItem(self.icone_vignette(i), "")
            it.setTextAlignment(Qt.AlignHCenter)
            it.setSizeHint(self.t_vignette)
            v.addItem(it)
            self.texte_vignette(i, nums)

    def mesurer_vignettes(self):
        """La vignette suit la largeur du volet."""
        t = sorted(h / w for w, h in self.projet.tailles)
        w = max(60, min(480, self.vignettes.width() - 46))
        self.v_large = w
        h = int(w * min(1.7, max(.6, t[len(t) // 2])))
        self.vignettes.setIconSize(QSize(w, h))
        self.t_vignette = QSize(w + 24, h + 62)

    def icone_vignette(self, i):
        if i in self.images:
            return self.images[i][1]
        p = QPixmap(self.vignettes.iconSize())
        p.fill(Qt.transparent)
        return QIcon(p)

    def ajuster_vignettes(self):
        if not self.projet:
            return
        avant = self.v_large
        self.mesurer_vignettes()
        if self.v_large != avant:
            for r in range(self.vignettes.count()):
                self.vignettes.item(r).setSizeHint(self.t_vignette)
            self.vignettes.doItemsLayout()
            self.vignettes.scrollToItem(self.vignettes.currentItem())
        self.vignette_suivante()

    def eventFilter(self, o, e):
        if o is self.vignettes and e.type() == QEvent.Resize:
            self.t_vignettes.start()
        return super().eventFilter(o, e)

    def vignette_suivante(self):
        """Une seule vignette à la fois : d'abord celles qu'on voit, à la bonne taille, puis le reste."""
        if not self.projet or self.v_encours is not None or not self.vignettes.count():
            return
        zone = self.vignettes.viewport().rect()
        flou = lambda i: self.images.get(i, (0,))[0] < self.v_large * .9
        i = next((i for r, i in enumerate(self.rangs) if flou(i) and
                  self.vignettes.visualItemRect(self.vignettes.item(r)).intersects(zone)), None) \
            if self.vignettes.isVisible() else None
        if i is None:
            i = next((i for i in self.rangs if i not in self.images), None)
        if i is None:
            return
        self.v_encours = i
        s, (w, h) = self.vignettes.iconSize(), self.projet.tailles[i]
        k = round(min(s.width() / w, s.height() / h) * self.devicePixelRatioF(), 4)
        self.v_demande = self.v_large
        self.rendu.demander(("vignette", self.vue.jeton), str(self.projet.source), i, k, self.projet.minis[i] is None)

    def vignette_prete(self, jeton, res):
        if jeton != ("vignette", self.vue.jeton) or not self.projet:
            return
        i = res[0]
        p = en_pixmap(res)
        p.setDevicePixelRatio(self.devicePixelRatioF())
        ic = QIcon(p)
        ic.addPixmap(p, QIcon.Selected)      # pas de voile bleu sur la vignette choisie
        self.images[i] = (self.v_demande, ic)
        self.vignettes.item(self.rang_vignette[i]).setIcon(ic)
        if res[6]:
            self.projet.minis[i] = res[6]
        self.v_encours = None
        self.vignette_suivante()

    def vignette_ratee(self, jeton, _):
        if jeton == ("vignette", self.vue.jeton) and self.v_encours is not None:
            self.images[self.v_encours] = (10 ** 6, self.icone_vignette(self.v_encours))
            self.v_encours = None
            self.vignette_suivante()

    def clic_vignette(self, it):
        if not QApplication.keyboardModifiers() & (Qt.ControlModifier | Qt.ShiftModifier):
            self.vue.aller(self.rangs[self.vignettes.row(it)])
            self.vue.setFocus()

    def texte_vignette(self, i, nums=None):
        pr, it = self.projet, self.vignettes.item(self.rang_vignette[i])
        n, p = pr.nb_bulles(i), pr.pages[i]
        hors, zones = p["type"] == "hors", range(pr.nb_zones(i))
        vide = not hors and any(not p["reperes"][z] and not p["muettes"][z] for z in zones)
        muette = not hors and any(p["muettes"][z] for z in zones)
        l = sum(len(p["lettres"][z]) for z in zones)
        texte = f"{n} bulle{'s' * (n > 1)}" if n else "" if hors else "vide" if vide else "muette"
        if n and muette:
            texte += ", 1 muette"
        elif l:
            texte += (" + " if texte else "") + f"{l} lettre{'s' * (l > 1)}"
        it.setText(f"{pr.titre(i, nums)}\n{texte}")
        it.setForeground(QBrush(QColor(self.c["alerte"] if vide else self.c["doux"] if hors or muette else self.c["texte"])))

    # -- état
    def reglages_defaut(self):
        r = {}
        for k, v in REGLAGES.items():
            x = self.opt.value("defaut/" + k)
            if x is not None and k not in PROPRES:
                r[k] = x in (True, "true") if isinstance(v, bool) else type(v)(x)
        return r

    def page_changee(self, i):
        r, v = self.rang_vignette[i], self.vignettes
        if len(v.selectedItems()) > 1 and v.underMouse():
            v.selectionModel().setCurrentIndex(v.model().index(r, 0), QItemSelectionModel.NoUpdate)
        else:
            v.selectionModel().setCurrentIndex(v.model().index(r, 0), QItemSelectionModel.ClearAndSelect)
        self.etat()

    def modifie(self, i):
        self.texte_vignette(i)
        self.a_enregistrer()

    def a_enregistrer(self):
        self.sale = True
        self.auto.start(1200)
        self.etat()

    def etat(self):
        pr = self.projet
        for a in self.actions():
            if hasattr(a, "projet") and a.projet:
                a.setEnabled(pr is not None)
        self.b_export.setEnabled(pr is not None)
        self.sp.setEnabled(pr is not None)
        for l in (self.l_page, self.l_total, self.l_vides, self.l_enr, self.b_moins, self.l_zoom, self.b_plus):
            l.setVisible(pr is not None)
        self.l_manga.setVisible(bool(pr and pr.reglages["manga"]))
        deux = bool(pr and pr.affichage["deux_pages"])
        if self.a_decaler.isVisible() != deux:
            self.a_decaler.setVisible(deux)
            self.ajuster_barre()
        if not pr:
            self.setWindowTitle(NOM)
            return
        self.a_annuler.setEnabled(bool(pr.passe))
        self.a_retablir.setEnabled(bool(pr.futur))
        i = self.vue.courante
        self.setWindowTitle(f"{pr.source.name} – {NOM}")
        inverse = pr.reglages["manga"] and pr.reglages["inverse"]
        self.l_page.setText(f"Page {pr.ordre().index(i) + 1} / {len(pr.pages)}" + (f" (PDF : {i + 1})" if inverse else ""))
        for a, oui in ((self.a_deux, pr.affichage["deux_pages"]), (self.a_decaler, pr.affichage["decale"]), (self.a_manga, pr.reglages["manga"])):
            a.setChecked(oui)
        self.a_decaler.setEnabled(pr.affichage["deux_pages"])
        n = pr.total()
        self.l_total.setText(f"{n} bulle{'s' * (n > 1)}")
        v = len(pr.vides())
        self.l_vides.setText(f"{v} planche{'s' * (v > 1)} non numérotée{'s' * (v > 1)}" if v else "Toutes les planches sont traitées")
        self.l_enr.setText("Enregistrement…" if self.sale else self.dernier)
        self.l_enr.setToolTip("Ton travail est enregistré en continu sur ce PC.\nLe fichier à côté du PDF est mis à jour toutes les 3 minutes,\n"
                              "avec Ctrl+S et à la fermeture." + ("\n\nMise à jour en attente." if self.attente else ""))
        self.l_zoom.setText(f"{self.vue.echelle():.0%}".replace("%", " %"))
        z = pr.pages[i]["reperes"]
        self.sp.blockSignals(True)
        self.sp.setValue(self.vue.insertion or max(len(z[k]) for k in range(pr.nb_zones(i))) + 1)
        self.sp.blockSignals(False)

    def prochain_choisi(self, n):
        i = self.vue.courante
        fin = max(len(z) for z in self.projet.pages[i]["reperes"]) + 1
        if n >= fin:
            self.vue.fin_insertion()
        else:
            self.vue.preparer_insertion(n)

    def inserer(self):
        i = self.vue.courante
        n = max(len(z) for z in self.projet.pages[i]["reperes"])
        if not n:
            return self.dire("Cette planche n'a pas encore de numéro : clique simplement à côté des bulles.")
        v, ok = QInputDialog.getInt(self, "Insérer une bulle oubliée", "Quel numéro doit-elle porter ? Les suivantes seront décalées.", n, 1, n + 1)
        if ok:
            self.vue.preparer_insertion(v)
            self.vue.setFocus()

    def historique(self, avant):
        r = self.projet.retablir() if avant else self.projet.annuler()
        if r:
            self.rafraichir()
            if isinstance(r, tuple) and r[0] != self.vue.courante:
                self.vue.aller(r[0])

    def rafraichir(self):
        if self.rangs != self.projet.ordre():
            self.remplir_vignettes()
        self.vue.tout_redessiner()
        nums = self.projet.numeros()
        for i in range(len(self.projet.pages)):
            self.texte_vignette(i, nums)
        self.vignette_suivante()
        self.a_enregistrer()

    # -- planches
    def menu_vignette(self, pos):
        it = self.vignettes.itemAt(pos)
        if not it:
            return
        ici = self.vignettes.viewport().mapToGlobal(pos)
        choix = sorted(self.vignettes.row(x) for x in self.vignettes.selectedItems())
        if len(choix) < 2:
            return self.menu_page(self.rangs[self.vignettes.row(it)], ici)
        pr, pages, m = self.projet, [self.rangs[r] for r in choix], QMenu(self)
        n = len(pages)

        def types(t):
            pr.changer_type(pages, t)
            self.vignettes.clearSelection()
            self.rafraichir()

        def muettes():
            cibles = [(i, z) for i in pages for z in range(pr.nb_zones(i)) if pr.pages[i]["type"] != "hors" and not pr.pages[i]["reperes"][z]]
            if cibles:
                pr.rendre_muettes(cibles)
                self.vignettes.clearSelection()
                self.rafraichir()
            self.dire(f"{len(cibles)} planche{'s' * (len(cibles) > 1)} muette{'s' * (len(cibles) > 1)}. Celles qui ont des numéros ne changent pas.")
        m.addAction(f"À ignorer ({n} pages)", lambda: types("hors"))
        m.addAction(f"Planches muettes ({n} pages)", muettes)
        m.addAction(f"Planches simples ({n} pages)", lambda: types("simple"))
        m.exec(ici)

    def menu_page(self, i, pos, pt=None):
        """Clic droit sur une vignette, ou sur la page (pt = endroit cliqué)."""
        pr, m = self.projet, QMenu(self)
        p, nums = pr.pages[i], pr.numeros()[i]
        if pt is not None:
            z, x, y = pr.zone(i, pt.x()), pt.x(), pt.y()
            rep, lettres = p["reperes"][z], p["lettres"][z]
            n = len(rep)

            def inserer(rang):
                self.vue.insertion = rang + 1 if rang < n else None
                self.vue.poser(i, x, y)

            def repeter(j):
                pr.repeter(i, z, x, y, j)
                self.vue.apres(i)
            if n:
                proche = min(range(n), key=lambda k: math.dist(rep[k], (x, y)))
                if proche + 1 < n:
                    m.addAction(f"Insérer ici le {proche + 2} (après le {proche + 1})", lambda: inserer(proche + 1))
                else:
                    m.addAction(f"Poser ici le {n + 1}", lambda: inserer(n))
                s = m.addMenu("Insérer ici le numéro")
                for k in range(n + 1):
                    s.addAction(str(k + 1), lambda k=k: inserer(k))
                s = m.addMenu("Répéter ici le numéro")
                for k in range(n):
                    s.addAction(str(k + 1), lambda k=k: repeter(k))
            else:
                m.addAction("Poser ici le 1", lambda: inserer(0))
            m.addAction(f"Poser ici la lettre {lettre(len(lettres))} (onomatopée)\tCtrl+clic", lambda: self.vue.poser_lettre(i, x, y))
            if lettres:
                s = m.addMenu("Insérer ici la lettre")
                for k in range(len(lettres)):
                    s.addAction(lettre(k), lambda k=k: self.vue.poser_lettre(i, x, y, k))
            m.addSeparator()
        g = QActionGroup(m)
        for t, nom in (("simple", "Planche simple"), ("double", "Double page (deux planches)"), ("hors", "À ignorer (couverture, pub…)")):
            a = QAction(nom, m, checkable=True, checked=p["type"] == t)
            a.triggered.connect(lambda _=0, t=t: self.changer_type(i, t))
            g.addAction(a)
            m.addAction(a)
        m.addSeparator()
        if p["type"] == "hors":
            m.addAction("Nommer cette page…", lambda: self.nommer(i))
        else:
            for z in range(pr.nb_zones(i)):
                nom = "Planche muette (sans bulle)" if len(nums) == 1 else f"{pr.reglages['prefixe']}{nums[z]} muette (sans bulle)"
                a = QAction(nom, m, checkable=True, checked=p["muettes"][z])
                a.setEnabled(not p["reperes"][z])
                a.triggered.connect(lambda oui, z=z: (pr.rendre_muettes([(i, z)], oui), self.rafraichir()))
                m.addAction(a)
            m.addAction("Numéroter les planches à partir d'ici…", lambda: self.numeroter(i))
            if p["numero"] is not None:
                m.addAction("Reprendre la numérotation continue", lambda: (pr.numeroter_depuis(i, None), self.rafraichir()))
        v = m.addAction("Effacer les bulles de cette planche", lambda: self.vider(i))
        v.setEnabled(pr.nb_reperes(i) > 0)
        m.exec(pos)

    def changer_type(self, i, t):
        if t != self.projet.pages[i]["type"]:
            self.projet.changer_type(i, t)
            self.rafraichir()

    def nommer(self, i):
        nom, ok = QInputDialog.getText(self, NOM, "Nom de cette page (repris sur le PDF, et dans le Word si elle a des bulles) :",
                                       text=self.projet.pages[i]["nom"] or "Couverture")
        if ok:
            self.projet.nommer(i, nom.strip()[:60])
            self.rafraichir()

    def prochaine_vide(self):
        pr = self.projet
        vides = [i for i, _ in pr.vides()]
        if not vides:
            return self.dire("Toutes les planches sont numérotées ou muettes.")
        rang = {i: r for r, i in enumerate(pr.ordre())}
        ici = rang[self.vue.courante]
        i = next((i for i in vides if rang[i] > ici), vides[0])
        if i == self.vue.courante:
            self.dire("C'est la dernière planche non numérotée.")
        self.vue.aller(i)
        self.vue.setFocus()

    # -- affichage
    def _affichage(self, cle):
        a = self.projet.affichage
        a[cle] = not a[cle]
        self.opt.setValue("deux_pages", "true" if a["deux_pages"] else "false")
        self.vue.tout_redessiner()
        self.a_enregistrer()

    def basculer_deux(self):
        self._affichage("deux_pages")

    def basculer_decale(self):
        self._affichage("decale")

    def basculer_continu(self):
        self.vue.regler_continu(not self.vue.continu)
        self.a_continu.setChecked(self.vue.continu)
        self.opt.setValue("continu", "true" if self.vue.continu else "false")
        self.dire("Défilement continu." if self.vue.continu else "Défilement planche par planche.")

    def basculer_manga(self):
        pr = self.projet
        oui = not pr.reglages["manga"]
        neuf = not pr.total()
        pr.regler(manga=oui, inverse=oui)
        self.rafraichir()
        if neuf:
            self.vue.aller(pr.ordre()[0])
        self.dire("Mode manga : lecture depuis la fin. L'export garde l'ordre d'origine." if oui else "Mode manga désactivé.")

    def numeroter(self, i):
        n = self.projet.numeros()[i][0]
        v, ok = QInputDialog.getInt(self, NOM, "Numéro de cette planche (les suivantes suivront) :", n, 0, 99999)
        if ok:
            self.projet.numeroter_depuis(i, v)
            self.rafraichir()

    def vider(self, i=None):
        i = self.vue.courante if i is None else i
        if self.projet.nb_reperes(i):
            self.projet.vider(i)
            self.rafraichir()
            self.dire("Bulles effacées. Ctrl+Z pour annuler.")

    def aller_a(self):
        t, ok = QInputDialog.getText(self, "Aller à", "Numéro de planche :")
        m = re.search(r"\d+", t) if ok else None
        if m:
            i = next((k for k, l in enumerate(self.projet.numeros()) if int(m.group()) in l), None)
            self.dire(f"Pas de planche {m.group()} dans ce document.") if i is None else self.vue.aller(i)

    def regler(self):
        d = Reglages(self, self.projet.reglages)
        if d.exec():
            v = d.valeurs()
            for k, x in v.items():
                if k not in PROPRES:
                    self.opt.setValue("defaut/" + k, x)
            if v != self.projet.reglages:
                self.projet.regler(**v)
                self.rafraichir()

    # -- enregistrer
    def enregistrer(self, voulu=False):
        """En continu : copie locale. Si voulu (Ctrl+S, fermeture) : aussi le fichier à côté du PDF."""
        self.auto.stop()
        if not self.projet:
            return True
        if self.sale:
            try:
                self.projet.secourir()
            except Exception:
                voulu = True        # pas de copie locale possible : on écrit à côté du PDF
            else:
                self.sale, self.attente = False, True
                self.dernier = f"Enregistré à {datetime.now():%H:%M}"
                if not self.report.isActive():
                    self.report.start(180000)
        if voulu:
            return self.reporter(True)
        self.etat()
        return True

    def _a_jour(self):
        self.auto.stop()
        self.report.stop()
        self.sale = self.attente = False
        self.dernier = f"Enregistré à {datetime.now():%H:%M}"
        self.etat()

    def reporter(self, voulu=False):
        """Met à jour le fichier de projet à côté du PDF."""
        pr = self.projet
        if not pr:
            return True
        if not (self.sale or self.attente) and pr.chemin and pr.chemin.exists():
            return True
        forcer = False
        while True:
            try:
                pr.enregistrer(forcer=forcer)
            except ProjetModifie:
                if self.demander("Le fichier de projet à côté du PDF a été modifié ailleurs (autre PC ou synchronisation) "
                                 "pendant que tu travaillais.\n\nLe remplacer par ta version actuelle ?", "Garder ma version", "Plus tard"):
                    forcer = True
                    continue
                self.report.start(900000)
                return False
            except Exception as e:
                if not voulu and not self.sale:
                    self.report.start(30000)    # fichier occupé : on réessaiera, la copie locale est à jour
                    return False
                sur = "" if self.sale else ("\n\nTon travail n'est pas perdu : il est enregistré sur ce PC et sera repris "
                                            "à la prochaine ouverture du PDF.")
                self.erreur(f"Impossible de mettre à jour le fichier à côté du PDF.\n\n{e}{sur}")
                if not self.sale:
                    self.report.start(30000)
                return False
            self._a_jour()
            return True

    def enregistrer_sous(self):
        dep = self.projet.chemin or self.projet.chemin_auto()
        path, _ = QFileDialog.getSaveFileName(self, "Enregistrer le projet", str(dep), f"Projet {NOM} (*{EXT})")
        if path:
            path = path if path.endswith(EXT) else path + EXT
            try:
                self.projet.enregistrer(path, forcer=True)
            except Exception as e:
                return self.erreur(f"Impossible d'enregistrer ici.\n\n{e}")
            self._a_jour()

    def fermer_doc(self, accueil=True):
        if self.projet and (self.sale or self.attente) and not self.enregistrer(True) and self.sale:
            if not self.demander("Les derniers changements ne sont pas enregistrés. Fermer quand même ?", "Fermer sans enregistrer"):
                return False
        self.auto.stop()
        self.report.stop()
        if self.concordance:
            self.concordance.close()
            self.concordance = None
        if self.projet:
            self.vue.vider()
            if not self.vignettes.isHidden():
                self.opt.setValue("vignettes", self.vignettes.width())
            self.vignettes.clear()
            self.rangs, self.images, self.v_encours = [], {}, None
            self.projet, self.sale, self.attente = None, False, False
        if accueil:
            self.construire_accueil()
            self.etat()
        return True

    def closeEvent(self, e):
        self.opt.setValue("geometrie", self.saveGeometry())
        if self.projet and not self.vignettes.isHidden():
            self.opt.setValue("vignettes", self.vignettes.width())
        if not self.fermer_doc():
            return e.ignore()
        self.rendu.fermer()
        e.accept()

    def remplacer(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choisir le PDF corrigé", str(self.projet.source.parent), "PDF (*.pdf)")
        if not path:
            return
        if (self.sale or self.attente) and not self.enregistrer(True):
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            pr, bilan = self.projet.remplacer_pdf(path)
        except Exception as e:
            QApplication.restoreOverrideCursor()
            return self.erreur(e)
        QApplication.restoreOverrideCursor()
        # Nouveau fichier projet : l'ancien, lié à l'ancien PDF, reste tel quel.
        pr.chemin, pr.bilan = nom_libre(pr.chemin_auto()), bilan
        self.fermer_doc(accueil=False)
        self.installer(pr)
        self.bilan(bilan)

    # -- livrer
    def exporter(self):
        pr = self.projet
        nums, pre = pr.numeros(), pr.reglages["prefixe"]
        nom = lambda i, z: f"{pre}{nums[i][z]}" if nums[i] else pr.titre(i, nums)
        liste = lambda l: ", ".join(l[:12]) + ("…" if len(l) > 12 else "")
        alertes = []
        doubles = [f"{nom(i, z)} (le {a} et le {b})" for i, z, a, b in pr.proches()]
        if doubles:
            alertes.append("Numéros presque au même endroit, peut-être posés en double :\n" + liste(doubles))
        vides = [nom(i, z) for i, z in pr.vides()]
        if vides:
            alertes.append(f"{len(vides)} planche{'s' * (len(vides) > 1)} sans numéro, et pas marquée{'s' * (len(vides) > 1)} muette{'s' * (len(vides) > 1)} :\n{liste(vides)}")
        if alertes and not self.demander("\n\n".join(alertes) + "\n\nExporter quand même ?", "Exporter", "Revenir au PDF"):
            if doubles:
                self.vue.aller(pr.proches()[0][0])
            return
        path, _ = QFileDialog.getSaveFileName(self, "Exporter le PDF numéroté", str(pr.source.with_name(pr.source.stem + "_bp.pdf")), "PDF (*.pdf)")
        if not path:
            return
        path = path if path.lower().endswith(".pdf") else path + ".pdf"

        def avance(i, n):
            self.dire(f"Export : page {i} / {n}…", 0)
            self.statusBar().repaint()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            pr.exporter(path, avance)
        except PermissionError:
            QApplication.restoreOverrideCursor()
            return self.erreur("Impossible de remplacer ce fichier. Ferme-le dans ton lecteur PDF, puis réessaie.")
        except Exception as e:
            QApplication.restoreOverrideCursor()
            return self.erreur(e)
        finally:
            self.l_msg.clear()
        QApplication.restoreOverrideCursor()
        if self.demander(f"PDF numéroté créé :\n{Path(path).name}\n\nL'original est intact.", "Ouvrir le PDF", "Fermer"):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def creer_word(self):
        pr = self.projet
        if not pr.total():
            return self.erreur("Numérote d'abord les bulles : le Word reprend les numéros posés sur le PDF.")
        dep = nom_libre(pr.source.with_name(pr.source.stem + "_trad.docx"))
        path, _ = QFileDialog.getSaveFileName(self, "Créer le Word à remplir", str(dep), "Word (*.docx)")
        if not path:
            return
        path = path if path.lower().endswith(".docx") else path + ".docx"
        try:
            word.creer_word(pr, path)
        except PermissionError:
            return self.erreur("Ce Word est ouvert. Ferme-le, puis réessaie.")
        except Exception as e:
            return self.erreur(e)
        pr.word = path
        self.a_enregistrer()
        if self.demander(f"Word créé :\n{Path(path).name}\n\nÉcris chaque traduction sous son numéro.", "Ouvrir le Word", "Fermer"):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def verifier(self):
        if not self.concordance:
            self.concordance = Concordance(self)
        c = self.concordance
        if (c.verifier() if self.projet.word and Path(self.projet.word).exists() else c.choisir()):
            c.show()
            c.raise_()

    # -- aide
    def aide(self):
        QMessageBox.information(self, "Raccourcis et gestes", """<table cellpadding=4>
<tr><td><b>Clic</b></td><td>Poser le prochain numéro</td></tr>
<tr><td><b>Ctrl + clic</b></td><td>Poser une lettre (onomatopée non traduite)</td></tr>
<tr><td><b>Maj + clic</b></td><td>Poser un numéro tout près d'un autre</td></tr>
<tr><td><b>Glisser un numéro</b></td><td>Le déplacer</td></tr>
<tr><td><b>Clic droit sur un numéro</b></td><td>Supprimer, insérer avant, changer, noter une répétition</td></tr>
<tr><td><b>Clic droit sur la page</b></td><td>Insérer une bulle oubliée, répéter un numéro, planche muette, double page, à ignorer</td></tr>
<tr><td><b>Suppr</b></td><td>Supprimer le numéro sélectionné</td></tr>
<tr><td><b>Ctrl ou Maj + clic sur les vignettes</b></td><td>Choisir plusieurs pages, puis clic droit</td></tr>
<tr><td><b>F3</b></td><td>Prochaine planche non numérotée</td></tr>
<tr><td><b>Molette</b></td><td>Parcourir la planche, puis passer à la suivante</td></tr>
<tr><td><b>Ctrl + molette</b></td><td>Zoomer sous le curseur</td></tr>
<tr><td><b>Glisser la page</b></td><td>Se déplacer dans la planche zoomée</td></tr>
<tr><td><b>← →</b></td><td>Tourner les pages (sens inversé en mode manga)</td></tr>
<tr><td><b>Ctrl + 0 / 1 / 2</b></td><td>Page entière, pleine largeur, deux pages côte à côte</td></tr>
<tr><td><b>Ctrl + D</b></td><td>Défilement continu ou planche par planche</td></tr>
<tr><td><b>Ctrl + J</b></td><td>Mode manga</td></tr>
<tr><td><b>Ctrl + Z / Ctrl + Y</b></td><td>Annuler, rétablir</td></tr>
<tr><td><b>Échap</b></td><td>Annuler l'insertion en cours</td></tr></table>""")

    def a_propos_(self):
        self.propos = APropos(self)
        self.propos.exec()
        self.propos = None

    def remplir_recents(self):
        self.m_recents.clear()
        for r in [r for r in self.recents if Path(r).exists()]:
            self.m_recents.addAction(Path(r).name, lambda r=r: self.ouvrir(r)).setToolTip(r)
        if self.m_recents.isEmpty():
            self.m_recents.addAction("Aucun").setEnabled(False)


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setApplicationName(NOM)
    tr = QTranslator(app)                    # boutons des boîtes de dialogue en français
    if tr.load("qtbase_fr", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        app.installTranslator(tr)
    f = Fenetre()

    def imprevu(genre, e, tb):
        if f.projet and f.sale:
            try:
                f.projet.secourir()
            except Exception:
                pass
        texte = "".join(traceback.format_exception(genre, e, tb))
        b = QMessageBox(QMessageBox.Warning, NOM, "Un problème imprévu est survenu. Ton travail a été enregistré si possible.\n\n"
                        "Copie les détails ci-dessous pour le signaler.", parent=f)
        b.setDetailedText(texte)
        b.exec()
    sys.excepthook = imprevu
    f.show()
    QTimer.singleShot(4000, f.maj_du_jour)
    if len(sys.argv) > 1 and Path(sys.argv[1]).exists():
        QTimer.singleShot(0, lambda: f.ouvrir(sys.argv[1]))
    return app.exec()

