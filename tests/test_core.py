import json
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from mlw.core import applog, hardware, netguard, ollama, paths, textutil


@pytest.mark.parametrize("text,lang", [
    ("Hello world", "en"), ("今日は暑いです", "ja"), ("我每天学习汉语", "zh"), ("오늘은 덥다", "ko"),
    ("12345 !!", None), ("", None), ("私はAIを勉強する", "ja"),
])
def test_detect_language(text, lang):
    assert textutil.detect_language(text) == lang


@pytest.mark.parametrize("text,expected", [
    ("Hi there. How are you? Fine!", ["Hi there.", "How are you?", "Fine!"]),
    ("Mr. Kim paid 3.14 dollars. He left.", ["Mr. Kim paid 3.14 dollars.", "He left."]),
    ("你好。你去哪儿？我回家！", ["你好。", "你去哪儿？", "我回家！"]),
    ("「行く！」と言った。そうか。", ["「行く！」と言った。", "そうか。"]),
    ('He said "Stop." Then he ran.', ['He said "Stop."', "Then he ran."]),
    ("첫 줄\n\n둘째 줄", ["첫 줄", "둘째 줄"]),
    ("Really?! Yes...", ["Really?!", "Yes..."]),
    ("", []),
])
def test_split_sentences(text, expected):
    assert textutil.split_sentences(text) == expected


def test_choseong():
    assert textutil.choseong("환경 보호") == "ㅎㄱㅂㅎ"
    assert not textutil.is_choseong_query("환ㄱ")


@pytest.mark.parametrize("host,ok", [
    ("127.0.0.1", True), ("::1", True), ("localhost", False), ("8.8.8.8", False), ("0.0.0.0", False), ("a.com", False),
])
def test_is_loopback(host, ok):
    assert netguard.is_loopback(host) is ok


def test_guard_blocks_external_in_fresh_process():
    # 감사 훅은 제거할 수 없으므로 별도 프로세스에서 시험한다
    code = """
import socket, urllib.request
from mlw.core import netguard
netguard.install()
def blocked(f):
    try: f()
    except netguard.ExternalNetworkBlocked: return True
    except Exception as e: return isinstance(e.__cause__ or getattr(e,'reason',None), netguard.ExternalNetworkBlocked)
    return False
s=socket.socket(); u=socket.socket(type=socket.SOCK_DGRAM)
assert blocked(lambda: s.connect(('192.0.2.1',80)))
assert blocked(lambda: u.sendto(b'x',('192.0.2.1',53)))
assert blocked(lambda: socket.getaddrinfo('example.com',80))
assert blocked(lambda: urllib.request.urlopen('http://example.com',timeout=3))
srv=socket.create_server(('127.0.0.1',0))
socket.create_connection(srv.getsockname(),timeout=3)
print('OK')
"""
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60,
                            cwd=Path(__file__).parent.parent)
    assert result.stdout.strip() == "OK", result.stderr


def _serve(body: bytes):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def test_ollama_lists_local_models_only():
    server = _serve(json.dumps({"models": [
        {"name": "small:4b"}, {"name": "big:120b-cloud"}, {"name": "alias", "remote_host": "https://x"}]}).encode())
    try:
        status = ollama.check_status(server.server_port)
        assert status.running and status.models == ["small:4b"]
    finally:
        server.shutdown()


@pytest.mark.parametrize("body", [b"not json", b"[]", b'{"models": [1]}'])
def test_ollama_bad_response_is_not_fatal(body):
    server = _serve(body)
    try:
        assert not ollama.check_status(server.server_port).running
    finally:
        server.shutdown()


def test_ollama_not_running():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    assert not ollama.check_status(port, timeout=1).running


def test_hardware_detect(tmp_path):
    hw = hardware.detect(tmp_path / "없는" / "폴더")
    assert hw.ram_gb > 0 and hw.disk_free_gb > 0 and hw.mode and hw.model_advice


def test_cloud_folder_warning():
    assert paths.looks_cloud_synced(Path(r"C:\Users\a\OneDrive\문서"))
    assert not paths.looks_cloud_synced(Path(r"C:\Users\a\AppData\Local"))


def test_log_never_contains_message():
    try:
        raise ValueError("비밀 원문")
    except ValueError as e:
        applog.log_exception(e)
    text = paths.log_path().read_text(encoding="utf-8")
    assert "ValueError" in text and "비밀" not in text
