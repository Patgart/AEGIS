"""Runs parse_worker.py and restarts it when a message breaks it."""

import json
import struct
import subprocess
import sys
import threading

TIMEOUT = 60
START_TIMEOUT = 60
RECYCLE = 500


class ParserFailed(Exception):
    pass


class Parser:
    def __init__(self):
        self._process, self._served = None, 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.stop()

    def stop(self):
        if self._process:
            self._process.kill()
            self._process.communicate()
            self._process = None

    def parse(self, raw: bytes) -> dict:
        if self._process and (self._served >= RECYCLE or self._process.poll() is not None):
            self.stop()
        fresh = self._process is None
        if fresh:
            self._process = subprocess.Popen(
                [sys.executable, "-I", "-m", "aegis.parse_worker"],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                env={"HOME": "/nonexistent", "PYTHONDONTWRITEBYTECODE": "1"}, close_fds=True)
            self._served = 0
        self._served += 1
        process = self._process
        timer = threading.Timer(TIMEOUT + (START_TIMEOUT if fresh else 0), process.kill)
        timer.start()
        try:
            process.stdin.write(struct.pack(">I", len(raw)) + raw)
            process.stdin.flush()
            head = process.stdout.read(4)
            if len(head) == 4:
                size = struct.unpack(">I", head)[0]
                body = process.stdout.read(size)
                if len(body) == size:
                    return json.loads(body)
        except OSError:
            pass
        finally:
            timer.cancel()
        self.stop()
        raise ParserFailed("The file exceeded the limits for memory or time.")
