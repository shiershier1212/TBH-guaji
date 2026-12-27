"""Build a standalone Windows executable with python build_exe.py."""
import os
import re
import time
from tempfile import TemporaryDirectory
from pathlib import Path

from PIL import Image, ImageOps
from PyInstaller.__main__ import run


ROOT = Path(__file__).resolve().parent
NAME = "TBH挂机助手"
OUTPUT = ROOT / "dist" / (NAME + ".exe")


def assistant_packages(root):
    for folder in (root, root / "build", root / "dist"):
        files = folder.glob("*.exe") if folder == root else folder.rglob("*.exe")
        for path in files:
            if not path.is_file() or path.is_symlink() or path.resolve() != path:
                continue
            if (path.stem == NAME or path.stem.startswith(NAME + "-")
                    or (folder == root / "build" and re.fullmatch(
                        r"TBH-(?:[0-9]+-backup|before-[a-z]+-[0-9]{8}-[0-9]{6})", path.stem))):
                yield path


def close_running(packages):
    import win32api
    import win32con
    import win32gui
    import win32process

    def close_window(hwnd, _):
        if win32gui.GetClassName(hwnd) != "TkTopLevel":
            return
        pid = win32process.GetWindowThreadProcessId(hwnd)[1]
        try:
            process = win32api.OpenProcess(0x1000, False, pid)
            try:
                executable = Path(win32process.GetModuleFileNameEx(process, 0))
            finally:
                process.Close()
        except win32api.error:
            return
        if executable in packages:
            win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)

    win32gui.EnumWindows(close_window, None)


def install(candidate):
    if not candidate.stat().st_size:
        raise RuntimeError("打包结果为空")
    packages = set(assistant_packages(ROOT))
    close_running(packages)
    deadline = time.monotonic() + 15
    installed = False
    while True:
        try:
            if not installed:
                candidate.replace(OUTPUT)
                installed = True
            for old in packages - {OUTPUT}:
                old.unlink(missing_ok=True)
            break
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(.25)


def build(destination):
    os.chdir(Path(__file__).resolve().parent)
    Path("build").mkdir(exist_ok=True)
    logo = Image.open("images/魔方入口.png").convert("RGBA")
    ImageOps.pad(logo, (256, 256), method=Image.Resampling.NEAREST).save("build/tbh.ico")
    run([
        "--onefile", "--windowed", "--noconfirm", "--name", "TBH挂机助手",
        "--specpath", "build", "--distpath", str(destination), "--icon", str(Path("build/tbh.ico").resolve()),
        "--collect-data", "customtkinter", "--add-data", f"{Path('images').resolve()}:images",
        "app.py",
    ])


if __name__ == "__main__":
    OUTPUT.parent.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=ROOT, prefix=".tbh-package-") as staging:
        build(Path(staging))
        install(Path(staging) / OUTPUT.name)
    print(OUTPUT)
