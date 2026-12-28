"""실행 파일과 설치 파일에 쓸 아이콘(scripts/app.ico)을 만든다. 그림을 바꾼 때만 실행한다."""
import io
import sys
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QGuiApplication

root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root))
from mlw.ui import icons  # noqa: E402

app = QGuiApplication([])
images = []
for size in (256, 128, 64, 48, 32, 24, 16):
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    icons.app_icon().pixmap(size, size).save(buffer, "PNG")
    images.append(Image.open(io.BytesIO(bytes(buffer.data()))).convert("RGBA"))
images[0].save(root / "scripts" / "app.ico", sizes=[i.size for i in images], append_images=images[1:])
