"""배포본의 DLL 이 이 프로젝트의 파이썬과 가상환경에서만 왔는지 확인한다."""
import ast
import sys
from pathlib import Path

toc = ast.literal_eval(Path("build/MyLanguageWiki/COLLECT-00.toc").read_text(encoding="utf-8"))
allowed = [Path(p).resolve() for p in (sys.prefix, sys.base_prefix, "build")]
entries = [e for part in toc if isinstance(part, list) for e in part]
if not entries:
    sys.exit("check_bundle: no entries found")
# onnxruntime 에 필요한 Microsoft Visual C++ 재배포 파일. 사무실 컴퓨터에 없을 수 있어 함께 넣는다
runtime = {"msvcp140.dll", "vcruntime140.dll", "vcruntime140_1.dll"}
bad = [src for _, src, kind in entries if kind in ("BINARY", "EXTENSION")
       and Path(src).name.lower() not in runtime
       and not any(Path(src).resolve().is_relative_to(a) for a in allowed)]
for src in bad:
    print("outside:", src)
print(f"check_bundle: {len(entries)} files, {len(bad)} unexpected")
sys.exit(bool(bad))
