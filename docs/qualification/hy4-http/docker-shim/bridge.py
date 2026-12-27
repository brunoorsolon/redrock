#!/usr/bin/env python3
"""Connect the isolated grading container only to its attempt's loopback adapter."""

import socket
import socketserver
import sys
import threading


def copy(src, dst):
    try:
        while data := src.recv(65536):
            dst.sendall(data)
    except OSError:
        pass
    finally:
        try:
            dst.shutdown(socket.SHUT_WR)
        except OSError:
            pass


class Relay(socketserver.BaseRequestHandler):
    def handle(self):
        with socket.socket(socket.AF_UNIX) as upstream:
            upstream.connect("/hy4.sock")
            thread = threading.Thread(target=copy, args=(self.request, upstream), daemon=True)
            thread.start()
            copy(upstream, self.request)


with socketserver.ThreadingTCPServer(("127.0.0.1", int(sys.argv[1])), Relay) as server:
    server.daemon_threads = True
    server.serve_forever()
