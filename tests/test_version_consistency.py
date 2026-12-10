"""全仓版本号一致性门禁测试，防止包、服务端、扩展与文档出现版本分裂。"""

import json
import re
import tomllib

from spoiler_lock import __version__
from spoiler_lock.config import PROJECT_ROOT, Settings
from spoiler_lock.server.app import create_app


def test_all_project_versions_are_consistent(tmp_path) -> None:
    pyproject = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    pkg_version = pyproject["project"]["version"]
    assert pkg_version == __version__

    manifest = json.loads((PROJECT_ROOT / "extension" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == __version__

    popup_html = (PROJECT_ROOT / "extension" / "popup.html").read_text(encoding="utf-8")
    assert f"v{__version__}" in popup_html

    readme = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
    m = re.search(r"Chrome%20Extension-v([0-9]+\.[0-9]+\.[0-9]+)-", readme)
    assert m is not None and m.group(1) == __version__

    app = create_app(Settings(db_path=str(tmp_path / "ver.db"), packs_dir=str(PROJECT_ROOT / "data" / "packs")))
    assert app.version == __version__
