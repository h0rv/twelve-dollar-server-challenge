"""HTTP transport. Each socket has one owner on a single TonIO worker."""

import os
import socket
import sys
from contextlib import ExitStack, closing
from typing import TYPE_CHECKING

import goroutines as go
import tonio.colored as t

if TYPE_CHECKING:
    from server import Admission


class Stream:
    __slots__ = ("_io", "_sock")

    def __init__(self, sock: socket.socket) -> None:
        self._sock = sock
        self._io: t.io.ScheduledIO | None = None
        try:
            sock.setblocking(False)
        except BaseException:
            sock.close()
            raise

    async def recv(self, size: int, /) -> bytes:
        while True:
            try:
                return self._sock.recv(size)
            except BlockingIOError:
                pass
            # Register only on the first wait. Arm before consuming readiness:
            # an edge between EAGAIN and arm must cause a syscall retry.
            if self._io is None:
                self._io = t.io.register(self._sock.fileno())
            if (waiter := self._io.arm_r()) is not None:
                await waiter
            self._io.consume_r()

    async def send(self, data: bytes, /) -> int:
        while True:
            try:
                return self._sock.send(data)
            except BlockingIOError:
                pass
            if self._io is None:
                self._io = t.io.register(self._sock.fileno())
            if (waiter := self._io.arm_w()) is not None:
                await waiter
            self._io.consume_w()

    def close(self) -> None:
        try:
            if self._io is not None:
                io, self._io = self._io, None
                io.close()
        finally:
            self._sock.close()


async def accept(listener: socket.socket, gate: Admission) -> None:
    with closing(t.io.register(listener.fileno())) as poll:
        while True:
            try:
                sock, _ = listener.accept()
            except BlockingIOError:
                if (waiter := poll.arm_r()) is not None:
                    await waiter
                poll.consume_r()
            except ConnectionAbortedError:
                continue
            except OSError as exc:
                if exc.errno not in gate.retry_errors:
                    raise
                await t.sleep(0.05)
            else:
                # Each listener can hold one socket while waiting for a slot.
                # Never reserve a slot while waiting for a new connection.
                try:
                    await gate.room()
                except BaseException:
                    sock.close()
                    raise
                gate.submit(Stream(sock))
                del sock


async def listen(gate: Admission, *, listeners: int = 8) -> None:
    if listeners < 1:
        raise ValueError("expected a positive listener count")
    if sys.platform != "linux":
        listeners = 1
    address = (os.environ["HOST"], int(os.environ["PORT"]))
    with ExitStack() as stack:
        sockets = []
        for _ in range(listeners):
            listener = stack.enter_context(socket.socket())
            listener.setblocking(False)
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if listeners > 1:
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            if sys.platform == "linux":
                listener.setsockopt(socket.IPPROTO_TCP, socket.TCP_DEFER_ACCEPT, 2)
            await t.spawn_blocking(listener.bind, address)
            sockets.append(listener)
        async with go.ErrGroup() as group:
            for listener in sockets:
                listener.listen(4096)
                group.go(accept(listener, gate))
