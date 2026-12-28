"""배포본에 들어가는 라이브러리의 라이선스 전문을 모은다. 사용법: python scripts/collect_licenses.py 폴더"""
import re
import shutil
import sys
from importlib import metadata
from pathlib import Path

# 개발할 때만 쓰는 것
SKIP = {"pip", "pytest", "pyinstaller", "pyinstaller-hooks-contrib", "altgraph", "pefile", "pywin32-ctypes", "iniconfig", "pluggy", "setuptools", "wheel"}
root, target = Path(__file__).resolve().parent.parent, Path(sys.argv[1])
shutil.rmtree(target, ignore_errors=True)
target.mkdir(parents=True)
missing = []
for d in sorted(metadata.distributions(), key=lambda d: d.metadata["Name"].lower()):
    name = d.metadata["Name"]
    if name.lower() in SKIP:
        continue
    found = [f for f in d.files or () if re.search(r"(licen[sc]e|copying|notice|copyright)", f.name, re.I) and f.suffix.lower() not in (".py", ".pyc", ".pyi", ".json")
             and Path(d.locate_file(f)).is_file()]
    for i, f in enumerate(found):
        folder = target / name
        folder.mkdir(exist_ok=True)
        shutil.copyfile(d.locate_file(f), folder / (f.name if not (folder / f.name).exists() else f"{i}-{f.name}"))
    if not found:
        missing.append(f"{name} {d.version}: {d.metadata.get('License-Expression') or (d.metadata.get('License') or '').splitlines()[:1] or [c for c in d.metadata.get_all('Classifier') or () if 'License' in c]}")
shutil.copytree(root / "scripts" / "licenses", target, dirs_exist_ok=True)
shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", target / "Python-LICENSE.txt")
print(f"collect_licenses: {sum(p.is_file() for p in target.rglob('*'))} files")
for line in missing:
    print("  no text in the package:", line)
