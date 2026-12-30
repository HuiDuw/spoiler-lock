"""Check the actual extension package, including failure before replacement."""

import json
import shutil
import zipfile

import pytest

from scripts import build_extension_zip as build
from scripts.check_extension import audit_zip, check_files


@pytest.fixture(scope="module")
def archive(tmp_path_factory):
    return build.build_zip(tmp_path_factory.mktemp("distribution") / "release.zip")


@pytest.fixture(scope="module")
def package(archive):
    with zipfile.ZipFile(archive) as bundle:
        return {item.filename: bundle.read(item) for item in bundle.infolist()}


def test_clean_zip_and_all_types_of_local_exports(tmp_path, archive, package):
    assert audit_zip(archive) == json.loads(package["manifest.json"])["version"]
    copy = tmp_path / "extension"
    shutil.copytree(build.EXT_DIR, copy)
    for name in (
        "spoilerlock-calendar (1).ics", "SpoilerLock-Feedback.json",
        "spoilerlock-keywords.json", "spoilerlock-watch-card.png",
        "spoilerlock-notes-2026-01-26.md", "assets/spoilerlock-dossier-test.svg",
        "spoilerlock-watchlist-recovery.private.json", "spoilerlock-trial.json",
    ):
        (copy / name).write_bytes(b"Private user content")
    out = build.build_zip(tmp_path / "local.zip", copy, audit=True)
    assert out.read_bytes() == archive.read_bytes()


def test_failed_production_check_does_not_replace_good_zip(tmp_path, archive, monkeypatch):
    copy = tmp_path / "extension"
    shutil.copytree(build.EXT_DIR, copy)
    monkeypatch.setattr(build, "EXT_DIR", copy)
    output = tmp_path / "current.zip"
    shutil.copyfile(archive, output)
    (copy / "assets" / "personal.json").write_bytes(b'{"notes":"keep private"}')
    with pytest.raises(ValueError, match="未引用文件"):
        build.build_zip(output)
    assert output.read_bytes() == archive.read_bytes()
    assert not list(tmp_path.glob(".spoiler-lock-ext-*.zip"))


@pytest.mark.parametrize("key", [
    "support.js", "support_worker.js", "rail.svg", "tide.svg", "shelf.html",
    "assets/anime_index.json", "assets/textcnn_int8.bin", "icons/icon128.png",
])
def test_every_kind_of_referenced_resource_is_required(package, key):
    with pytest.raises(ValueError, match="缺少包内资源"):
        check_files({k: v for k, v in package.items() if k != key})


@pytest.mark.parametrize("name,addition", [
    ("popup.html", b'<script src="https://example.invalid/scripts.js"></script>'),
    ("popup.html", b'<script>let notBundled = true</script>'),
    ("start.html", b'<a href="javascript:void(0)">invalid</a>'),
    ("shelf.html", b'<button onclick="alert(0)">invalid</button>'),
    ("shelf.css", b'body {background:url("https://example.invalid/img.png")}'),
    ("background.js", b'importScripts("https://example.invalid/import.js")'),
    ("assets/textcnn_meta.json", b"not JSON"),
    ("assets/textcnn_int8.bin", b"extra"),
])
def test_inline_remote_or_inconsistent_resources_are_rejected(package, name, addition):
    with pytest.raises(ValueError):
        check_files({**package, name: package[name] + addition})


@pytest.mark.parametrize("key", [
    "permissions", "optional_permissions", "host_permissions", "optional_host_permissions",
    "content_scripts", "web_accessible_resources", "externally_connectable",
])
def test_recorded_scope_cannot_expand_unnoticed(package, key):
    manifest = json.loads(package["manifest.json"])
    if key in {"content_scripts", "web_accessible_resources"}:
        manifest[key][0]["matches"].append("https://example.invalid/*")
    elif key == "externally_connectable":
        manifest[key] = {"matches": ["https://example.invalid/*"]}
    else:
        manifest[key].append("*://*/*" if "host" in key else "tabs")
    with pytest.raises(ValueError, match="权限|入口"):
        check_files({**package, "manifest.json": json.dumps(manifest).encode()})


def test_rejects_truncated_zip_and_undeclared_files_on_disk(tmp_path, archive):
    broken = tmp_path / "broken.zip"
    broken.write_bytes(archive.read_bytes()[:-30])
    with pytest.raises(ValueError, match="扩展包结构"):
        audit_zip(broken)
    shutil.copyfile(archive, broken)
    with zipfile.ZipFile(broken, "a") as bundle:
        bundle.writestr("spoilerlock-feedback.json", b"personal")
    with pytest.raises(ValueError, match="非法归档路径"):
        audit_zip(broken)
