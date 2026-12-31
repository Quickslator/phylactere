"""Point d'entrée de Phylactère (GNU AGPL v3)."""
import multiprocessing
import sys
from pathlib import Path


def demarrer():
    if len(sys.argv) == 3 and sys.argv[1] == "--autotest":
        from autotest import lancer
        return lancer(sys.argv[2])
    try:
        from phylactere import main
    except Exception:
        import traceback
        texte = traceback.format_exc()
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, "Phylactère n'a pas pu démarrer.\n\n" + texte[-1500:], "Phylactère", 0x30)
        else:
            print(texte)
        return 1
    return main()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    # Phylactere.exe contient Python ; les processus de rendu passent par l'interpréteur ordinaire.
    pythonw = Path(__file__).resolve().parents[1] / "python" / "pythonw.exe"
    if sys.platform == "win32" and pythonw.exists():
        multiprocessing.set_executable(str(pythonw))
    sys.exit(demarrer())
