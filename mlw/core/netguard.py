"""외부 네트워크 차단.

파이썬 감사 훅으로 이 프로세스의 소켓 연결·전송·이름 풀이를 검사해
이 컴퓨터(127.0.0.1, ::1) 이외의 대상이면 예외를 낸다. 훅은 제거할 수 없다.
한계: 파이썬 소켓을 쓰지 않는 네이티브 코드는 막지 못한다. (SECURITY.md 참고)
"""

from __future__ import annotations

import ipaddress
import sys

_installed = False


class ExternalNetworkBlocked(PermissionError):
    pass


def is_loopback(host: object) -> bool:
    if isinstance(host, (bytes, bytearray)):
        host = bytes(host).decode("ascii", "replace")
    if not isinstance(host, str):
        return False
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False  # 도메인 이름은 localhost 도 허용하지 않는다 (hosts 변조 방지)


def _hook(event: str, args: tuple) -> None:
    if event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
        address = args[1]
        if address is None:  # 이미 연결된 소켓의 sendmsg
            return
        host = address[0] if isinstance(address, tuple) and address else address
    elif event in ("socket.getaddrinfo", "socket.gethostbyname"):
        host = args[0]
        if host is None:
            return
    else:
        return
    if not is_loopback(host):
        raise ExternalNetworkBlocked("외부 네트워크 연결이 차단되었습니다.")


def install() -> None:
    global _installed
    if not _installed:
        sys.addaudithook(_hook)
        _installed = True
