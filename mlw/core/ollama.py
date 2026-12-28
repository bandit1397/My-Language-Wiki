"""로컬 Ollama 상태 확인. 주소는 127.0.0.1 로 고정하며 프록시를 사용하지 않는다."""

from __future__ import annotations

import http.client
import json
from dataclasses import dataclass, field

HOST = "127.0.0.1"
DEFAULT_PORT = 11434


@dataclass
class OllamaStatus:
    running: bool
    models: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        if not self.running:
            return "로컬 AI: 꺼짐"
        if not self.models:
            return "로컬 AI: 켜짐 (모델 없음)"
        return f"로컬 AI: 켜짐 (모델 {len(self.models)}개)"


def is_cloud_model(model: dict) -> bool:
    """외부 서버에서 실행되는 Ollama 클라우드 모델인지 판별한다."""
    name = str(model.get("name", ""))
    return bool(model.get("remote_host") or model.get("remote_model")) or name.endswith(("-cloud", ":cloud"))


def check_status(port: int = DEFAULT_PORT, timeout: float = 2.0) -> OllamaStatus:
    conn = http.client.HTTPConnection(HOST, port, timeout=timeout)
    try:
        conn.request("GET", "/api/tags")
        response = conn.getresponse()
        if response.status != 200:
            return OllamaStatus(False)
        models = json.loads(response.read(5_000_000)).get("models") or []
        return OllamaStatus(True, [str(m["name"]) for m in models if m.get("name") and not is_cloud_model(m)])
    except (OSError, http.client.HTTPException, ValueError, AttributeError, TypeError):
        return OllamaStatus(False)
    finally:
        conn.close()
