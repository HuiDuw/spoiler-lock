"""Inspect the installable SpoilerLock archive without extracting or executing it.

This checks our static packaging conventions. Browser tests are still required
for generated DOM, runtime requests, and extension behaviour.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import stat
import zipfile
import zlib
from html.parser import HTMLParser
from pathlib import Path

MAX_ZIP_BYTES = 1024 * 1024
MAX_RAW_BYTES = 8 * MAX_ZIP_BYTES
PAGES = {"popup.html", "start.html", "shelf.html", "tour.html", "hub.html",
         "dossier.html", "corrections.html", "support.html"}
# Some assets are loaded by computed paths. New data files require review.
DATA = {"assets/" + name for name in (
    "anime_index.json", "anime_genres.json", "hub_seed.json", "pack_coverage.json",
    "packs_bundle.json", "registry.json", "textcnn_int8.bin", "textcnn_meta.json",
)}
PLAYERS = {"https://www.bilibili.com/video/*", "https://www.bilibili.com/bangumi/play/*"}
OPTIONAL_HOSTS = {"https://api.bgm.tv/*"} | {
    f"{scheme}://{host}/*" for scheme in ("http", "https") for host in ("127.0.0.1", "localhost", "[::1]")
}
PATH = re.compile(r"(?:(?:assets|icons)/)?[a-z0-9_-]+\.[a-z0-9]+")
CSS_URL = re.compile(r"""url\s*\(\s*['"]?([^'")\s]+)['"]?\s*\)""", re.I)


def require(ok: object, message: str) -> None:
    if not ok:
        raise ValueError(message)


def exact(values: list, expected: set[str], label: str) -> None:
    require(isinstance(values, list) and len(values) == len(expected) and set(values) == expected,
            f"权限或入口变化，请核对 {label}")


def manifest_files(m: dict) -> set[str]:
    require(m["manifest_version"] == 3 and re.fullmatch(r"\d+(?:\.\d+){0,3}", m["version"]),
            "扩展清单格式或版本错误")
    exact(m["permissions"], {"storage", "alarms"}, "permissions")
    exact(m["optional_permissions"], {"notifications"}, "optional_permissions")
    exact(m.get("host_permissions", []), set(), "host_permissions")
    exact(m["optional_host_permissions"], OPTIONAL_HOSTS, "optional_host_permissions")
    fields = {"manifest_version", "version", "description", "name", "icons", "permissions",
              "optional_permissions", "host_permissions", "optional_host_permissions", "background",
              "content_scripts", "web_accessible_resources", "action", "options_ui"}
    require(m.keys() <= fields, "清单新增入口或策略，需要核对")
    require(m["background"] == {"service_worker": "background.js"} and
            m["action"]["default_popup"] == "popup.html" and m["options_ui"]["page"] == "hub.html",
            "后台或页面入口变化")
    icons = {str(n): f"icons/icon{n}.png" for n in (16, 48, 128)}
    require(m["icons"] == m["action"]["default_icon"] == icons, "扩展图标不完整")
    files = {"manifest.json", "background.js", "mark.png", *icons.values(), *PAGES, *DATA}
    scripts = m["content_scripts"]
    exact([s["world"] for s in scripts], {"MAIN", "ISOLATED"}, "content_scripts")
    for script in scripts:
        exact(script["matches"], PLAYERS, "content_scripts.matches")
        require(script["run_at"] == "document_start" and not any(
            script.get(flag) for flag in ("all_frames", "match_about_blank", "match_origin_as_fallback")
        ), "播放页注入时机或范围变化")
        if script["world"] == "MAIN":
            require(script["js"] == ["protobuf_codec.js", "inject_main.js"], "页面主环境脚本变化")
        else:
            require(script["js"][-1] == "content.js" and script["css"] == ["player.css"],
                    "播放页脚本或样式入口缺失")
        for field, suffix in (("js", ".js"), ("css", ".css")):
            for name in script.get(field, []):
                require(name.endswith(suffix), f"扩展脚本或样式路径错误 {name}")
                files.add(name)
    resources, = m["web_accessible_resources"]
    exact(resources["matches"], {"https://www.bilibili.com/*"}, "web_accessible_resources.matches")
    exact(resources["resources"], {"assets/registry.json", "assets/packs_bundle.json"}, "web_accessible_resources")
    require(not resources.get("extension_ids"), "网页可读资源范围变化")
    return files


def style_files(css: str) -> set[str]:
    require(not re.search(r"@import\b", css, re.I), "请在页面直接引用包内 CSS")
    return {url for url in CSS_URL.findall(css) if not url.startswith("#")}


class PageFiles(HTMLParser):
    def __init__(self, name: str):
        super().__init__()
        self.name = name
        self.refs: set[str] = set()
        self.block = ""

    def handle_starttag(self, tag, attrs):
        require(tag not in {"base", "object", "embed", "iframe", "foreignobject"}, f"{self.name} 有未核对的嵌入内容")
        if tag in {"script", "style"}:
            self.block = tag
        if tag == "script":
            require(self.name.endswith(".html") and dict(attrs).get("src"), f"{self.name} 含内联脚本")
        for key, value in attrs:
            require(not key.startswith("on") and key not in {"srcset", "srcdoc", "action", "formaction"},
                    f"{self.name} 存在未核对的属性 {key}")
            if key == "style":
                self.refs.update(style_files(value))
            if key not in {"src", "href", "xlink:href", "poster"}:
                continue
            if tag == "a" and key == "href" and value.startswith("https://"):
                continue  # User-clicked navigation, never a subresource.
            if tag in {"a", "use"} and value.startswith("#"):
                continue
            path = value.partition("#")[0]
            suffixes = {"script": (".js",), "link": (".css",), "a": (".html",),
                        "img": (".svg", ".png")}.get(tag, ())
            require(PATH.fullmatch(path) and path.endswith(suffixes), f"{self.name} 引用了非包内资源 {path}")
            self.refs.add(path)

    def handle_data(self, data):
        if self.block == "style":
            self.refs.update(style_files(data))
        if self.block == "script":
            require(not data.strip(), f"{self.name} 含内联脚本")

    def handle_endtag(self, tag):
        if tag == self.block:
            self.block = ""


def check_files(files: dict[str, bytes]) -> str:
    metadata = {k: json.loads(v) for k, v in files.items()
                if (k == "manifest.json" or k in DATA) and k.endswith(".json")}
    m = metadata["manifest.json"]
    required = manifest_files(m)
    for name, raw in files.items():
        if name in PAGES or name.endswith(".svg"):
            doc = PageFiles(name)
            doc.feed(raw.decode("utf-8"))
            doc.close()
            required.update(doc.refs)
        if name.endswith(".css"):
            required.update(style_files(raw.decode("utf-8")))
        if name.endswith(".png"):
            require(raw.startswith(b"\x89PNG\r\n\x1a\n"), f"无效图标 {name}")
    worker = files["background.js"].decode("utf-8")
    imports = re.findall(r"\bimportScripts\s*\((.*?)\)", worker, re.S)
    require(imports, "后台脚本缺少 importScripts")
    for group in imports:
        for path in json.loads("[" + group + "]"):
            require(PATH.fullmatch(path) and path.endswith(".js"), f"后台脚本路径错误 {path}")
            required.add(path)
    missing, extra = required - files.keys(), files.keys() - required
    require(not missing, f"缺少包内资源 {sorted(missing)}")
    require(not extra, f"存在未引用文件 {sorted(extra)}")
    tensors = metadata["assets/textcnn_meta.json"]["tensors"]
    cursor = 0
    for tensor in sorted(tensors.values(), key=lambda t: t["offset"]):
        require(tensor["offset"] == cursor and tensor["length"] == math.prod(tensor["shape"]) > 0,
                "INT8 张量尺寸与偏移不符")
        cursor += tensor["length"]
    require(cursor == len(files["assets/textcnn_int8.bin"]), "INT8 权重长度与元数据不符")
    return m["version"]


def audit_zip(path: Path) -> str:
    """Return the checked manifest version. Never extract archive entries."""
    require(path.stat().st_size <= MAX_ZIP_BYTES, "扩展 ZIP 超过 1 MiB")
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            require(sum(i.file_size for i in entries) <= MAX_RAW_BYTES, "扩展解压体积超限")
            require(not archive.comment, "归档包含额外注释")
            files = {}
            for i in entries:
                name = i.filename
                require(PATH.fullmatch(name) and name == i.orig_filename
                        and not name.rsplit("/", 1)[-1].startswith("spoilerlock-"),
                        f"非法归档路径 {name!r}")
                require(name not in files and not i.comment and not i.extra and i.file_size > 0
                        and stat.S_ISREG(i.external_attr >> 16) and not i.flag_bits & 1
                        and i.compress_type == zipfile.ZIP_DEFLATED, f"归档条目重复、为空或格式异常 {name}")
                files[name] = archive.read(i)  # Reads the entire member and verifies CRC.
        return check_files(files)
    except (KeyError, IndexError, TypeError, AttributeError, zipfile.BadZipFile, zlib.error,
            EOFError, UnicodeError, json.JSONDecodeError) as error:
        raise ValueError(f"扩展包结构、资源或清单无效 ({error})") from error


def main() -> int:
    parser = argparse.ArgumentParser(description="只读检查已构建的 SpoilerLock 扩展 ZIP")
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    try:
        version = audit_zip(args.archive)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    print(f"扩展包检查通过 v{version} · {args.archive}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
