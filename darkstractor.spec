# SPDX-FileCopyrightText: 2026 BOTProT800
# SPDX-License-Identifier: MIT

"""Receta de PyInstaller para el ejecutable de Windows.

Un solo archivo y sin consola: el destinatario es quien no tiene Python. La
licencia y los créditos viajan dentro del binario porque la MIT obliga a
acompañar el aviso de copyright allá donde se redistribuya el software.

El ejecutable lleva dentro software ajeno: el intérprete de CPython, con las
bibliotecas que trae su build de Windows (Tcl/Tk, libffi...), y el bootloader
de PyInstaller. Redistribuirlo obliga a acompañarlo de sus licencias y a decir
de qué versión sale, así que la receta escribe THIRD-PARTY-NOTICES.txt con los
binarios que de verdad entraron, las versiones exactas y los textos de
licencia de la instalación usada. El aviso va dentro del ejecutable y junto a
él, en dist/. Si falta un texto de licencia, la compilación se detiene: es
mejor no tener ejecutable que publicar uno sin sus avisos.

No se excluyen módulos de la biblioteca estándar: recortar el bundle a mano
ahorra unos megas y arriesga un fallo de importación que solo aparece en la
máquina del usuario, ya congelado y sin consola donde leer el error.
"""

import platform
import shutil
import sys
import tkinter
from importlib.metadata import distribution
from pathlib import Path

import PyInstaller

NOTICES = "THIRD-PARTY-NOTICES.txt"


def provided_by_windows(name: str) -> bool:
    """DLL que Windows 10 y 11 ya traen: el Universal CRT y los API sets.

    PyInstaller las recoge si encuentra copias sueltas en el PATH, como las
    del Windows Performance Toolkit del SDK. Entonces el ejecutable dependería
    de lo que hay instalado en la máquina que compila y redistribuiría DLL de
    Microsoft sin necesidad. La build oficial de CPython tampoco las incluye.
    """
    name = Path(name).name.casefold()
    return name == "ucrtbase.dll" or name.startswith("api-ms-win-")


def license_files() -> tuple[Path, Path]:
    """Licencia de CPython y de PyInstaller, tal como vienen instaladas."""
    python_license = Path(sys.base_prefix, "LICENSE.txt")
    copying = next(
        (Path(file.locate()) for file in distribution("pyinstaller").files or () if file.name == "COPYING.txt"),
        None,
    )
    if not python_license.is_file():
        raise SystemExit(f"No se puede escribir {NOTICES}: falta {python_license}")
    if copying is None or not copying.is_file():
        raise SystemExit(f"No se puede escribir {NOTICES}: falta el COPYING.txt de PyInstaller")
    return python_license, copying


def third_party_notices(binaries) -> str:
    """Texto del aviso: versiones exactas, binarios incluidos y licencias."""
    python_license, copying = license_files()
    python_version = platform.python_version()
    pyinstaller_version = PyInstaller.__version__
    tcl_version = tkinter.Tcl().eval("info patchlevel")
    bundled = sorted({Path(name).name for name, _source, _kind in binaries}, key=str.casefold)
    rule = "=" * 78
    return "\n".join(
        [
            "Darkstractor.exe - third-party notices",
            rule,
            "",
            "Darkstractor itself is released under the MIT License (see LICENSE). This",
            "executable also contains third-party software, redistributed unmodified",
            "under the licenses reproduced below.",
            "",
            "Built with:",
            "",
            f"- CPython {python_version} for Windows ({platform.machine()}), the official binary build,",
            f"  which bundles Tcl/Tk {tcl_version} and the other libraries listed in its license.",
            f"  Source: https://github.com/python/cpython/tree/v{python_version}",
            "  The exact versions of the bundled libraries are pinned in",
            f"  https://github.com/python/cpython/blob/v{python_version}/PCbuild/get_externals.bat",
            "  and the acknowledgements for software incorporated in CPython are at",
            f"  https://docs.python.org/{sys.version_info.major}.{sys.version_info.minor}/license.html",
            f"- PyInstaller {pyinstaller_version}, whose bootloader starts the program.",
            f"  Source: https://github.com/pyinstaller/pyinstaller/tree/v{pyinstaller_version}",
            "",
            "Binaries bundled in the executable:",
            "",
            *(f"  {name}" for name in bundled),
            "",
            rule,
            f"CPython {python_version}: LICENSE.txt of the installation used for the build",
            rule,
            "",
            python_license.read_text(encoding="utf-8").strip(),
            "",
            rule,
            f"PyInstaller {pyinstaller_version}: COPYING.txt",
            rule,
            "",
            copying.read_text(encoding="utf-8").strip(),
            "",
        ]
    )


analysis = Analysis(
    ["run_darkstractor.py"],
    pathex=[],
    binaries=[],
    datas=[("LICENSE", "."), ("CREDITS.md", "."), ("CHANGELOG.md", ".")],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
analysis.binaries = [entry for entry in analysis.binaries if not provided_by_windows(entry[0])]

# En la carpeta de trabajo, para meterlo en el ejecutable; al final se copia
# a dist/, que es lo que se publica. El texto se escribe con los finales de
# línea de Windows, que es donde se va a leer.
notices = Path(workpath, NOTICES)
notices.write_text(third_party_notices(analysis.binaries), encoding="utf-8")

pyz = PYZ(analysis.pure)

exe = EXE(
    pyz,
    analysis.scripts,
    analysis.binaries,
    analysis.datas,
    [(NOTICES, str(notices), "DATA")],
    name="Darkstractor",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

shutil.copyfile(notices, Path(DISTPATH, NOTICES))
