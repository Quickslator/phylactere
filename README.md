# Phylactère

**Numérotation des bulles de BD dans les PDF**, pour les traductrices et traducteurs, et pour celles et ceux qui lettrent.

![Phylactère, avec une planche numérotée](docs/apercu.png)

## Télécharger

La dernière version est sur la page **[Versions](https://github.com/Quickslator/phylactere/releases/latest)** :

| Fichier | Pour |
|---|---|
| `…-Windows-installateur.exe` | Windows 10 et 11, le plus simple |
| `…-Windows-portable.zip` | Windows, sans installation : extraire, puis lancer `Phylactere.exe` |
| `…-Linux-amd64.deb` | Ubuntu 22.04, Debian 12 et leurs dérivées, versions suivantes comprises |

Le logiciel n'est pas signé : Windows peut afficher un avertissement au premier lancement. Choisis « Informations complémentaires », puis « Exécuter quand même ».

## Ce qu'il fait

- **Numéroter** : un clic pose le numéro suivant. Une bulle oubliée s'insère au bon endroit, et la suite se décale.
- **Onomatopées** : Ctrl + clic pose une lettre, dans une autre couleur.
- **Répétitions** : un même texte peut reprendre un numéro déjà posé.
- **Doubles pages, planches muettes, couvertures et pubs** : chacune a son statut.
- **Mode manga** : lecture de droite à gauche, même si le PDF commence par la fin. Le PDF exporté garde l'ordre d'origine.
- **Word** : création d'un document prêt à remplir, puis contrôle de la concordance avec le PDF.
- **PDF corrigé par l'éditeur** : les numéros sont reportés sur la nouvelle version.

L'original n'est jamais modifié, et le travail s'enregistre tout seul. Le mode d'emploi complet est dans [LISEZ-MOI.txt](LISEZ-MOI.txt).

## Confidentialité

Les PDF et les textes restent sur l'ordinateur. Phylactère se connecte seulement à GitHub, une fois par jour au plus, pour savoir s'il existe une nouvelle version. Cette vérification se désactive dans « À propos ».

## Origine

Phylactère est né de **Balloon Placing 1.0** (décembre 2026), conçu à l'initiative de **Virgile Turier**, traducteur de BD, et offert aux traductrices et traducteurs de BD. Merci à lui ! Cette version modifiée est de Laurent Laget.

## Licence

[GNU AGPL v3](LICENSE), sans garantie. Phylactère utilise PyMuPDF et MuPDF (AGPL), Qt et PySide6 (LGPL), python-docx (MIT) et les icônes Tabler (MIT) : voir le dossier [licences](licences).

## Pour développer

Python 3.12 :

```
pip install -r requirements.txt
python lancer.py
python tests/test_moteur.py
python tests/test_interface.py captures
```

Les versions Windows et Linux se compilent à la demande dans l'onglet Actions (`Compiler`).
