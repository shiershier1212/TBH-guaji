"""GitHub Releases. Only fetch assets belonging to the configured project."""
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from urllib.parse import unquote

REPO = "shiershier1212/TBH-guaji"
RELEASES = f"https://github.com/{REPO}/releases"
API = f"https://api.github.com/repos/{REPO}/releases/latest"


@dataclass(frozen=True)
class Release:
    tag: str
    notes: str
    name: str
    url: str
    checksum: str


def fetch(url):
    return urlopen(Request(url, headers={"User-Agent": "TBH-guaji"}), timeout=12)


def latest(current):
    try:
        with fetch(API) as response:
            data = json.loads(response.read(1024*1024))
    except HTTPError as exc:
        if exc.code == 404:
            raise ValueError("暂时没有可访问的正式发布版") from exc
        raise
    tag = data["tag_name"]
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
        raise ValueError("发布版本号无法识别")
    if tuple(map(int, tag[1:].split("."))) <= tuple(map(int, current.split("."))):
        return None
    # GitHub may normalize non-ASCII characters in uploaded asset names.
    suffix = f"-{tag}-Windows-x64.exe"
    assets = {a["name"]: a["browser_download_url"] for a in data["assets"]}
    names = [n for n in assets if n.endswith(suffix) and re.fullmatch(r"[\w.-]+", n)]
    url = checksum = ""
    if len(names) == 1:
        name = names[0]
        base = f"{RELEASES}/download/{tag}/"
        if all(unquote(assets.get(n, "")) == base+n for n in (name, name+".sha256")):
            url, checksum = assets[name], assets[name+".sha256"]
    return Release(tag, (data.get("body") or "发布页暂无说明")[:2000],
                   "TBH挂机助手"+suffix, url, checksum)


def download(release, folder):
    if not release.url or not release.checksum:
        raise ValueError("发布包或校验文件缺失")
    dest = Path(folder) / release.name
    if dest.exists():
        raise FileExistsError("目标文件已存在，请选择其他目录")
    with fetch(release.checksum) as response:
        expected = response.read(512).decode("utf-8-sig").strip().split(" ")[0]
    if not re.fullmatch("[a-fA-F0-9]{64}", expected):
        raise ValueError("校验文件格式无效")
    digest = hashlib.sha256()
    with NamedTemporaryFile(dir=folder, suffix=".part", delete=False) as output:
        tmp = Path(output.name)
    try:
        with fetch(release.url) as response, tmp.open("wb") as output:
            while chunk := response.read(256*1024):
                if output.tell()+len(chunk) > 256*1024*1024:
                    raise ValueError("发布包过大")
                digest.update(chunk)
                output.write(chunk)
        if not tmp.stat().st_size or digest.hexdigest() != expected.lower():
            raise ValueError("SHA256 校验失败，已丢弃下载")
        tmp.rename(dest)  # Windows rejects a concurrent destination file.
        return dest
    finally:
        tmp.unlink(missing_ok=True)
