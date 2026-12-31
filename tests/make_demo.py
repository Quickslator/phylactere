"""Crée un PDF entièrement fictif, sans illustration ni personnage protégé."""
from pathlib import Path
import pymupdf as fitz

def make(path):
    with fitz.open() as doc:
        for i in range(3):
            p=doc.new_page(width=420,height=594)
            p.insert_text((32,47),f"ENQUETE AU JARDIN - {i+1}",fontsize=17,fontname="hebo")
            for j in range(3):
                y=68+165*j
                p.draw_rect(fitz.Rect(25,y,395,y+151),color=(.15,.2,.24),fill=(.93,.96,.93))
                for x in (100,310):
                    p.draw_circle((x,y+105),15,color=(.2,.35,.3),fill=(.7,.85,.7))
                    p.draw_line((x,y+120),(x,y+144),color=(.2,.35,.3),width=2)
                for x, phrase in [(44,"Un indice !"),(235,"Regarde ici.")]:
                    p.draw_oval(fitz.Rect(x,y+12,x+137,y+63),color=(.15,.15,.15),fill=(1,1,1))
                    p.insert_text((x+17,y+40),phrase,fontsize=11)
                p.insert_text((185,y+110),"CLAC !",fontsize=13,fontname="hebo")
            p.insert_text((25,580),"Planche de test originale - contenu fictif",fontsize=9)
        doc.save(path)
if __name__=="__main__":
    make(str(Path(__file__).resolve().parents[1]/"planche_fictive.pdf"))
