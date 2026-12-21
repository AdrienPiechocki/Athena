"""Hôte « native messaging » : lancé par l'extension Athena de Firefox.

Relaie les demandes d'Athena (socket Unix réservé à l'utilisateur) vers l'extension, et ses réponses en retour.
"""
from __future__ import annotations

import itertools
import json
import os
import queue
import socket
import struct
import sys
import threading

from .web import socket_dir

WAITING: dict[int, queue.Queue] = {}


def read_message(stream) -> dict | None:
    head = stream.read(4)
    if len(head) < 4:
        return None
    return json.loads(stream.read(struct.unpack("=I", head)[0]))


def write_message(stream, message: dict) -> None:
    data = json.dumps(message).encode()
    stream.write(struct.pack("=I", len(data)) + data)
    stream.flush()


def serve(server: socket.socket, out) -> None:
    ids, lock = itertools.count(1), threading.Lock()

    def client(conn: socket.socket) -> None:
        with conn, conn.makefile("rwb") as f:
            try:
                request = json.loads(f.readline())
                n = next(ids)
                WAITING[n] = queue.Queue()
                with lock:
                    write_message(out, {**request, "id": n})
                reply = WAITING[n].get(timeout=5)
                f.write(json.dumps(reply).encode() + b"\n")
            except (ValueError, OSError, queue.Empty):
                pass
            finally:
                WAITING.pop(locals().get("n"), None)

    while True:
        try:
            conn, _ = server.accept()
        except OSError:
            return
        threading.Thread(target=client, args=(conn,), daemon=True).start()


def main() -> int:
    folder = socket_dir()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / f"web-{os.getpid()}.sock"
    path.unlink(missing_ok=True)
    server = socket.socket(socket.AF_UNIX)
    server.bind(str(path))
    os.chmod(path, 0o600)
    server.listen()
    threading.Thread(target=serve, args=(server, sys.stdout.buffer), daemon=True).start()
    try:
        while (message := read_message(sys.stdin.buffer)) is not None:   # fin : le navigateur a fermé
            if message.get("id") in WAITING:
                WAITING[message["id"]].put(message.get("reply"))
    finally:
        server.close()
        path.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
