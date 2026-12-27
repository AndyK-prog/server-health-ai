from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
DIST_ROOT = ROOT / "dist"
DIST = DIST_ROOT / VERSION
WORK = ROOT / "build" / VERSION
APP_DIR = DIST / "ServerHealthAI"
ARCHIVE = DIST_ROOT / f"ServerHealthAI-{VERSION}-windows-x64.zip"


def main() -> None:
    existing = [path for path in (APP_DIR, ARCHIVE) if path.exists()]
    if existing:
        names = ", ".join(str(path) for path in existing)
        raise SystemExit(f"Каталог или архив уже существует; перезапись не выполняется: {names}")

    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--distpath",
            str(DIST),
            "--workpath",
            str(WORK),
            str(ROOT / "ServerHealthAI.spec"),
        ],
        cwd=ROOT,
        env=env,
        check=True,
    )

    shutil.copy2(ROOT / "README.md", APP_DIR / "README.md")
    shutil.copy2(ROOT / "LICENSE", APP_DIR / "LICENSE")
    docs_dir = APP_DIR / "docs"
    docs_dir.mkdir()
    shutil.copy2(ROOT / "docs" / "troubleshooting.md", docs_dir / "troubleshooting.md")
    archive = shutil.make_archive(str(ARCHIVE.with_suffix("")), "zip", root_dir=DIST, base_dir=APP_DIR.name)
    print(f"Комплект: {APP_DIR}")
    print(f"ZIP-архив: {archive}")


if __name__ == "__main__":
    main()
