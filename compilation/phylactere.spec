# PyInstaller : pyinstaller compilation/phylactere.spec
import re
import sys
from pathlib import Path

RACINE = Path(SPECPATH).parent
VERSION = re.search(r'VERSION, BETA = "([\d.]+)"', (RACINE / "phylactere.py").read_text(encoding="utf-8")).group(1)
version = None
if sys.platform == "win32":
    from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo,
                                                     VarStruct, VSVersionInfo)
    n = tuple((list(map(int, VERSION.split("."))) + [0] * 4)[:4])
    infos = dict(FileDescription="Phylactère", ProductName="Phylactère", CompanyName="Laurent Laget",
                 LegalCopyright="GNU AGPL v3", FileVersion=VERSION, ProductVersion=VERSION, OriginalFilename="Phylactere.exe")
    version = VSVersionInfo(ffi=FixedFileInfo(filevers=n, prodvers=n),
                            kids=[StringFileInfo([StringTable("040C04B0", [StringStruct(k, v) for k, v in infos.items()])]),
                                  VarFileInfo([VarStruct("Translation", [0x040C, 1200])])])

a = Analysis([str(RACINE / "lancer.py")], pathex=[str(RACINE)], datas=[(str(RACINE / "icones"), "icones")],
             hiddenimports=["autotest"], excludes=["tkinter", "numpy", "PIL", "PySide6.QtNetwork", "PySide6.QtQml", "PySide6.QtQuick"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, console=False, upx=False, version=version,
          name="Phylactere" if sys.platform == "win32" else "phylactere", icon=str(RACINE / "compilation" / "phylactere.ico"))
COLLECT(exe, a.binaries, a.datas, name="Phylactere", upx=False)
