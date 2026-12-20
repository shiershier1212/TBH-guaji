"""Build a standalone Windows executable with python build_exe.py."""
import os
from pathlib import Path

from PIL import Image, ImageOps
from PyInstaller.__main__ import run


if __name__ == "__main__":
    os.chdir(Path(__file__).resolve().parent)
    Path("build").mkdir(exist_ok=True)
    logo = Image.open("images/魔方入口.png").convert("RGBA")
    ImageOps.pad(logo, (256, 256), method=Image.Resampling.NEAREST).save("build/tbh.ico")
    run([
        "--onefile", "--windowed", "--noconfirm", "--name", "TBH挂机助手",
        "--specpath", "build", "--distpath", "dist", "--icon", str(Path("build/tbh.ico").resolve()),
        "--collect-data", "customtkinter", "--add-data", f"{Path('images').resolve()}:images",
        "app.py",
    ])
