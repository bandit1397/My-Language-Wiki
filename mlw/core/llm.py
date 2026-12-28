"""로컬 AI(Ollama)와의 통신. AI 를 쓰는 모든 기능이 이 모듈을 거친다.

- 127.0.0.1 로만 보낸다.
- 모델을 올리기 전에 남은 메모리를 확인한다. 부족하면 실행하지 않는다 (컴퓨터가 멈추는 것을 막기 위해).
- 한 번에 하나의 요청만 보낸다.
"""

from __future__ import annotations

import http.client
import json
import os
import select
import threading
import time

from . import hardware, ollama

GB = 1024**3
SPARE_GB = 1.4  # 모델 크기 말고도 계산 공간과 Windows 가 쓸 여유
LOW_GB = 0.8  # 모델이 올라간 상태에서 여유가 이보다 적으면 내렸다가 다시 올린다
TIMEOUT = 600.0  # 저사양 컴퓨터에서는 첫 응답까지 몇 분이 걸릴 수 있다
PREFERRED = ("qwen3:4b", "qwen3:1.7b", "gemma3:4b")
CONTEXT = 3072  # 모든 기능이 같은 값을 써야 Ollama 가 모델을 다시 올리지 않는다. 늘리면 메모리를 더 쓴다
_turn = threading.Lock()


class ExplainError(Exception):
    """사용자에게 그대로 보여 줄 수 있는 안내. 원문은 넣지 않는다."""


class Cancelled(ExplainError):
    pass


def choose_model(models: list[str], wanted: str = "") -> str:
    if wanted in models:
        return wanted
    return next((m for m in PREFERRED if m in models), models[0] if models else "")


def _request(conn: http.client.HTTPConnection, method: str, path: str, body: dict | None = None):
    conn.request(method, path, json.dumps(body) if body is not None else None, {"Content-Type": "application/json"})
    return conn.getresponse()


def _get(port: int, path: str) -> dict:
    conn = http.client.HTTPConnection(ollama.HOST, port, timeout=5)
    try:
        response = _request(conn, "GET", path)
        data = json.loads(response.read(5_000_000)) if response.status == 200 else {}
        return data if isinstance(data, dict) else {}
    finally:
        conn.close()


def check_memory(port: int, model: str) -> None:
    """이 모델을 안전하게 올릴 수 없으면 ExplainError."""
    if any(m.get("name") == model for m in _get(port, "/api/ps").get("models") or []):
        return  # 이미 올라가 있다
    info = next((m for m in _get(port, "/api/tags").get("models") or [] if m.get("name") == model), None)
    if info is None or ollama.is_cloud_model(info):
        raise ExplainError("선택한 AI 모델을 찾을 수 없습니다. 환경설정에서 모델을 확인해 주세요.")
    need = int(info.get("size") or 0) / GB + SPARE_GB
    free = hardware.available_ram_gb()
    if free < need:
        raise ExplainError(
            f"메모리가 부족해 AI를 실행하지 않았습니다. 필요 약 {need:.1f}GB, 현재 여유 {free:.1f}GB입니다.\n"
            "인터넷 브라우저 등 다른 프로그램을 닫거나 더 작은 모델을 사용해 주세요. 사전과 분석 등 나머지 기능은 AI 없이도 됩니다.")


def unload_when_low(port: int, model: str) -> None:
    """Ollama 는 지난 질문을 메모리에 계속 쌓는다(한도 8GB). 여유가 줄면 모델을 내려 비운다.

    내린 뒤에는 check_memory 가 처음 올릴 때와 같은 기준으로 다시 확인한다.
    """
    def loaded() -> bool:
        return any(m.get("name") == model for m in _get(port, "/api/ps").get("models") or [])

    if hardware.available_ram_gb() >= LOW_GB or not loaded():
        return
    conn = http.client.HTTPConnection(ollama.HOST, port, timeout=30)
    try:
        _request(conn, "POST", "/api/generate", {"model": model, "keep_alive": 0}).read(1_000_000)
    finally:
        conn.close()
    deadline = time.monotonic() + 15
    while loaded():
        if time.monotonic() > deadline:
            raise ExplainError("메모리가 부족해 AI를 멈췄습니다. 다른 프로그램을 닫고 잠시 뒤 다시 시도해 주세요.")
        time.sleep(0.3)
    time.sleep(1)  # 프로그램이 끝나고 메모리가 돌아올 시간


def load_json(content: str) -> dict:
    try:
        data = json.loads(content)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise ExplainError("AI의 답을 읽을 수 없습니다. 다시 시도하거나 다른 모델을 사용해 주세요.")
    return data


def clean(value, limit: int = 2000) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ""


def quote(text: str) -> str:
    """자료를 <자료> 표시 안에 넣을 때, 글이 표시를 닫고 지시처럼 보이지 않게 한다."""
    return text.replace("<", "＜").replace(">", "＞")


class LocalAI:
    """작업 스레드에서 ask, 화면 스레드에서 cancel 을 부른다. 한 작업에서 ask 를 여러 번 부를 수 있다."""

    def __init__(self, port: int, model: str):
        self.port, self.model = port, model
        self._cancelled = threading.Event()

    def cancel(self) -> None:
        self._cancelled.set()

    def ask(self, messages: list[dict], schema: dict, limit: int) -> str:
        while not _turn.acquire(timeout=0.2):
            if self._cancelled.is_set():
                raise Cancelled("취소했습니다.")
        try:
            if self._cancelled.is_set():
                raise Cancelled("취소했습니다.")
            unload_when_low(self.port, self.model)
            check_memory(self.port, self.model)
            return self._generate(messages, schema, limit)
        except ExplainError:
            if self._cancelled.is_set():
                raise Cancelled("취소했습니다.") from None
            raise
        except TimeoutError:
            raise ExplainError("AI의 응답이 너무 늦어 멈췄습니다. 더 작은 모델을 사용해 보세요.") from None
        except (OSError, http.client.HTTPException, ValueError, AttributeError, TypeError):
            if self._cancelled.is_set():
                raise Cancelled("취소했습니다.") from None
            raise ExplainError("로컬 AI와 연결이 끊어졌습니다. Ollama가 켜져 있는지 확인해 주세요.") from None
        finally:
            _turn.release()

    def _generate(self, messages: list[dict], schema: dict, limit: int) -> str:
        body = {
            "model": self.model, "stream": True, "think": False, "format": schema, "keep_alive": "2m",
            "messages": messages,
            # 그래픽 메모리가 작은 컴퓨터에서도 같게 동작하도록 CPU 로 실행하고, 화면이 멈추지 않게 코어를 남긴다
            "options": {"temperature": 0.2, "num_ctx": CONTEXT, "num_predict": limit, "num_gpu": 0,
                        "num_thread": max(1, min(8, (os.cpu_count() or 2) - 1))},
        }
        conn = http.client.HTTPConnection(ollama.HOST, self.port, timeout=TIMEOUT)
        try:
            conn.request("POST", "/api/chat", json.dumps(body), {"Content-Type": "application/json"})
            # 모델을 올리는 동안에도 취소할 수 있게 짧게 나눠 기다린다. 연결을 닫으면 Ollama 도 생성을 멈춘다
            deadline = time.monotonic() + TIMEOUT
            while not select.select([conn.sock], [], [], 0.2)[0]:
                if self._cancelled.is_set():
                    raise Cancelled("취소했습니다.")
                if time.monotonic() > deadline:
                    raise TimeoutError
            response = conn.getresponse()
            if response.status != 200:
                raise ExplainError(f"로컬 AI가 요청을 처리하지 못했습니다. (응답 코드 {response.status})")
            parts: list[str] = []
            while line := response.readline(1_000_000):
                if self._cancelled.is_set():
                    raise Cancelled("취소했습니다.")
                data = json.loads(line)
                if data.get("error"):
                    raise ExplainError("로컬 AI에서 오류가 났습니다. 메모리가 부족하거나 모델이 손상되었을 수 있습니다.")
                parts.append(str((data.get("message") or {}).get("content") or ""))
                if data.get("done"):
                    return "".join(parts)
            raise http.client.IncompleteRead(b"")
        finally:
            conn.close()
