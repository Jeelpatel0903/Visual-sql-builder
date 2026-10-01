# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

backend_dir = Path(SPECPATH).resolve()

datas = []
binaries = []
hiddenimports = []
for package in (
    "anyio",
    "anthropic",
    "certifi",
    "cryptography",
    "fastapi",
    "google.auth",
    "google.genai",
    "httpcore",
    "httpx",
    "jiter",
    "openai",
    "openpyxl",
    "pydantic",
    "pyodbc",
    "sqlglot",
    "starlette",
    "uvicorn",
):
    package_datas, package_binaries, package_hidden = collect_all(package)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hidden

hiddenimports += collect_submodules("routers")
hiddenimports += collect_submodules("services")
hiddenimports += collect_submodules("database")
hiddenimports += collect_submodules("models")

analysis = Analysis(
    [str(backend_dir / "desktop_host.py")],
    pathex=[str(backend_dir)],
    binaries=binaries,
    datas=datas,
    hiddenimports=sorted(set(hiddenimports)),
    noarchive=False,
)
pyz = PYZ(analysis.pure)
exe = EXE(
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name="VisualSqlBuilderBackend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
)
collect = COLLECT(
    exe,
    analysis.binaries,
    analysis.datas,
    strip=False,
    upx=True,
    name="VisualSqlBuilderBackend",
)
