"""以 worktree-exec 的 Python 在同一程序驗證本次候選。"""
from __future__ import annotations

import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import runpy
import sys
import sysconfig
import tempfile
import tomllib

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
MIN_COLLECTED = 1350


def load_dependencies() -> None:
    base = Path(os.environ.get("PSC_GATE_DEPS", ""))
    if not base.is_absolute() or sys.version_info[:2] != (3, 12):
        raise SystemExit("請以 Python 3.12 執行並指定 PSC_GATE_DEPS 絕對路徑")
    version = base / "v1"
    packages = version / "lib/python3.12/site-packages"
    manifest = json.loads((version / "manifest.json").read_text(encoding="utf-8"))
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    if (
        manifest["python"] != "3.12"
        or manifest["platform"] != sysconfig.get_platform()
        or manifest["dependencies"] != project["dependencies"]
        or not manifest["versions"]
        or manifest["versions"] != {
            dist.metadata["Name"]: dist.version
            for dist in importlib.metadata.distributions(path=[str(packages)])
        }
    ):
        raise SystemExit("唯讀相依環境與候選或清單不符，請重建並核對版本")
    # 直接指定模組目錄，不執行 .pth，也不在相依環境安裝候選。
    sys.path[:0] = [str(ROOT), str(packages)]


def check_imports() -> None:
    import paulshaclaw
    import paulsha_hippo.lib.lifecycle
    import paulshaclaw.cost.config
    import paulshaclaw.cockpit
    import textual
    import paulshaclaw.thala.monitor

    if not Path(paulshaclaw.__file__).resolve().is_relative_to(ROOT):
        raise SystemExit("未載入本次候選")
    if importlib.util.find_spec("paulsha" + "_cortex") is not None:
        raise SystemExit("執行環境含已退役的編排套件")
    check = runpy.run_path(str(ROOT / "scripts/check_import_surface.py"))
    if check["main"]([str(ROOT)]):
        raise SystemExit("匯入邊界檢查失敗")


class Selection:
    def __init__(self) -> None:
        self.excluded = set()
        for line in (HERE / "exclude.txt").read_text(encoding="utf-8").splitlines():
            node, _, reason = line.partition("\t")
            if not node or not reason.strip() or node in self.excluded:
                raise SystemExit(f"排除清單有重複項目或缺少原因，請核對 {node!r}")
            self.excluded.add(node)

    def pytest_collection_modifyitems(self, config, items) -> None:
        import pytest

        missing = self.excluded - {item.nodeid for item in items}
        if missing:
            raise pytest.UsageError(f"排除清單含不存在的測試 {sorted(missing)}")
        selected = [item for item in items if item.nodeid not in self.excluded]
        if len(items) < MIN_COLLECTED or 10 * len(selected) < 9 * len(items):
            raise pytest.UsageError(
                f"收集 {len(items)} 項，納入 {len(selected)} 項。"
                f"至少須收集 {MIN_COLLECTED} 項並納入九成"
            )
        config.hook.pytest_deselected(items=[item for item in items if item.nodeid in self.excluded])
        items[:] = selected


def main() -> int:
    original = os.environ.copy()
    with tempfile.TemporaryDirectory(prefix="psc-gate-") as home:
        try:
            os.environ.clear()
            os.environ.update(
                HOME=home,
                PATH=original["PATH"],
                PSC_GATE_DEPS=original.get("PSC_GATE_DEPS", ""),
                TMPDIR=home,
                TMUX_TMPDIR=home,
                LANG="C.UTF-8",
                LC_ALL="C.UTF-8",
                GIT_CONFIG_NOSYSTEM="1",
                GIT_TERMINAL_PROMPT="0",
                PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
                PYTHONDONTWRITEBYTECODE="1",
            )
            os.chdir(ROOT)
            sys.dont_write_bytecode = True
            load_dependencies()
            check_imports()
            import pytest

            return pytest.main(
                ["-p", "no:cacheprovider", "-q", "-rfs", "tests/", "custom-skills/bro/tests/"],
                plugins=[Selection()],
            )
        finally:
            # runner 收取 evidence 時仍需要原始環境。
            os.environ.clear()
            os.environ.update(original)


if __name__ == "__main__":
    raise SystemExit(main())
