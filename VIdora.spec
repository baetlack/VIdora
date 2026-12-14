# -*- mode: python ; coding: utf-8 -*-

from pathlib import PureWindowsPath

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

analysis = Analysis(
    ["vidora_entry.py"],
    hiddenimports=collect_submodules("yt_dlp", filter=lambda name: not name.startswith("yt_dlp.__pyinstaller")),
    datas=collect_data_files("yt_dlp_ejs") + copy_metadata("yt-dlp") + copy_metadata("yt-dlp-ejs"),
    excludes=["tkinter", "_tkinter"],
)
pyz = PYZ(analysis.pure)
app = EXE(
    pyz, analysis.scripts, [], exclude_binaries=True, name="VIdora",
    console=True, hide_console="hide-early", upx=False,
)
# The Qt Widgets interface does not use the optional software OpenGL renderer.
binaries = [entry for entry in analysis.binaries
            if PureWindowsPath(entry[0]).name.casefold() != "opengl32sw.dll"]
distribution = COLLECT(app, binaries, analysis.datas, name="VIdora", upx=False)
