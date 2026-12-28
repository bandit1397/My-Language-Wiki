import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from mlw.core import explain, hardware
from mlw.core.explain import ExplainError, Job

SENTENCE = "He put off the meeting."
GOOD = {"translation": "그는 회의를 미뤘다.", "literal": "그는 미뤘다 그 회의를.",
        "points": [{"part": "put off", "explanation": "미루다."}, {"part": "give up", "explanation": "포기하다."}],
        "examples": [{"text": "She put off the trip.", "korean": "그녀는 여행을 미뤘다."}]}


@pytest.fixture
def server(monkeypatch):
    """127.0.0.1 에서 도는 가짜 Ollama."""
    state = {"content": json.dumps(GOOD), "size": 10**9, "loaded": [], "requests": [], "status": 200, "hang": False, "extra": {}}
    monkeypatch.setattr(hardware, "available_ram_gb", lambda: 8.0)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def reply(self, data, status=200):
            self.send_response(status)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            models = [{"name": "m:1b", "size": state["size"], **state["extra"]}] if self.path == "/api/tags" else state["loaded"]
            self.reply(json.dumps({"models": models}).encode())

        def do_POST(self):
            state["requests"].append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            if self.path == "/api/generate":
                state["loaded"] = []
            if state["hang"]:
                time.sleep(1.5)
            lines = [{"message": {"content": c}, "done": False} for c in (state["content"][:9], state["content"][9:])]
            try:
                self.reply(b"".join(json.dumps(x).encode() + b"\n" for x in [*lines, {"done": True}]), state["status"])
            except OSError:
                pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    state["port"] = httpd.server_address[1]
    yield state
    httpd.shutdown()
    httpd.server_close()


def job(state, model="m:1b"):
    return Job(state["port"], model, SENTENCE, "en", [("put off", "미루다")])


def test_explains_and_drops_points_not_in_sentence(server):
    result = job(server).run()
    assert result.translation == GOOD["translation"] and result.model == "m:1b"
    assert result.points == [("put off", "미루다.")]
    sent = server["requests"][0]
    assert sent["options"]["num_ctx"] == 3072 and sent["options"]["num_gpu"] == 0
    assert SENTENCE in sent["messages"][1]["content"] and "미루다" in sent["messages"][1]["content"]


def test_refuses_when_memory_is_short(server, monkeypatch):
    """개발 중 메모리가 부족한 상태에서 모델을 올렸다가 컴퓨터가 다운된 일이 있었다."""
    monkeypatch.setattr(hardware, "available_ram_gb", lambda: 1.1)
    server["size"] = 2_497_293_931
    with pytest.raises(ExplainError, match="메모리가 부족"):
        job(server).run()
    assert server["requests"] == []
    server["loaded"] = [{"name": "m:1b"}]
    assert job(server).run().translation  # 이미 올라가 있으면 모델 크기만큼 더 필요하지 않다


def test_unloads_the_model_when_memory_runs_low(server, monkeypatch):
    """실제 시험에서 질문 9개에 678MB 가 쌓여 여유가 1.1GB 에서 0.4GB 로 줄었다."""
    server["loaded"] = [{"name": "m:1b"}]
    monkeypatch.setattr(hardware, "available_ram_gb", lambda: 0.5 if server["loaded"] else 4.0)
    assert job(server).run().translation
    assert server["requests"][0] == {"model": "m:1b", "keep_alive": 0} and "messages" in server["requests"][1]
    server["loaded"], server["requests"][:] = [{"name": "m:1b"}], []
    monkeypatch.setattr(hardware, "available_ram_gb", lambda: 0.5)
    with pytest.raises(ExplainError, match="메모리가 부족"):  # 내려도 모자라면 다시 올리지 않는다
        job(server).run()
    assert len(server["requests"]) == 1


@pytest.mark.parametrize("change,message", [
    ({"content": "not json"}, "읽을 수 없습니다"), ({"content": "[]"}, "읽을 수 없습니다"),
    ({"content": '{"translation": "He delayed it."}'}, "한국어 해석"), ({"status": 500}, "500"),
    ({"extra": {"remote_host": "https://example.com"}}, "찾을 수 없습니다"),
])
def test_bad_answers_are_reported_without_original_text(server, change, message):
    server.update(change)
    with pytest.raises(ExplainError, match=message) as error:
        job(server).run()
    assert SENTENCE not in str(error.value)


def test_not_running():
    with pytest.raises(ExplainError, match="연결"):
        Job(9, "m:1b", SENTENCE, "en", []).run()


def test_cancel_stops_quickly(server):
    server["hang"] = True
    j = job(server)
    threading.Timer(0.3, j.cancel).start()
    start = time.monotonic()
    with pytest.raises(explain.Cancelled):
        j.run()
    assert time.monotonic() - start < 1.2


def test_choose_model():
    assert explain.choose_model(["a", "qwen3:4b"]) == "qwen3:4b"
    assert explain.choose_model(["a", "qwen3:4b"], "a") == "a"
    assert explain.choose_model(["a"], "gone") == "a" and explain.choose_model([]) == ""


def test_available_memory_is_measured():
    assert 0 < hardware.available_ram_gb() < 4096
