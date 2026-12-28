"""사용 설명서를 웹 브라우저로 볼 수 있는 파일로 만든다. 사용법: python scripts/make_manual.py 만들파일.html"""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtGui import QGuiApplication, QTextDocument  # noqa: E402

from mlw.ui import manual  # noqa: E402

app = QGuiApplication([])
document = QTextDocument()
manual.fill(document)
page = document.toHtml()
style = ('<meta charset="utf-8"><title>My Language Wiki 사용 설명서</title><style>body{max-width:46em;margin:2em auto;padding:0 1em;'
         'font-family:"Malgun Gothic","Segoe UI",sans-serif !important;font-size:16px !important;line-height:1.7}</style></head>')
assert page.count("</head>") == 1
Path(sys.argv[1]).write_text(page.replace("</head>", style), encoding="utf-8")
