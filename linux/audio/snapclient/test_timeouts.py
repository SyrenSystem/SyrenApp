"""Delay replies to a real Snapclient over a private TCP connection."""

import os
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import unittest


HEADER = struct.Struct('<HHHiiiiI')
SETTINGS, TIME, HELLO = 3, 4, 5


def request(connection, expected):
    header = connection.recv(HEADER.size, socket.MSG_WAITALL)
    if len(header) != HEADER.size:
        raise AssertionError('Snapclient closed the connection before its next request')
    kind, identity, *_, size = HEADER.unpack(header)
    if kind != expected or len(connection.recv(size, socket.MSG_WAITALL)) != size:
        raise AssertionError(f'Expected a complete message of type {expected}, got {kind}')
    return identity


def reply(connection, kind, identity, body):
    seconds, microseconds = divmod(time.monotonic_ns() // 1000, 1000000)
    connection.sendall(HEADER.pack(kind, 0, identity, seconds, microseconds, 0, 0, len(body)) + body)


class TimeoutTests(unittest.TestCase):
    def setUp(self):
        self.listener = socket.create_server(('127.0.0.1', 0))
        self.addCleanup(self.listener.close)
        self.listener.settimeout(8)
        self.log = tempfile.TemporaryFile()
        self.addCleanup(self.log.close)
        command = ['snapclient', '--player', 'file:filename=null', '--logsink', 'stdout',
                   '--hostID', 'timeout-test', f'tcp://127.0.0.1:{self.listener.getsockname()[1]}']
        if runner := os.environ.get('SNAPCLIENT_RUNNER'):
            command = [runner, shutil.which('snapclient'), *command[1:]]
        client = subprocess.Popen(command, stdout=self.log, stderr=subprocess.STDOUT)
        self.addCleanup(client.wait, timeout=5)
        self.addCleanup(client.terminate)
        self.connection, _ = self.listener.accept()
        self.addCleanup(self.connection.close)
        self.connection.settimeout(8)
        self.hello = request(self.connection, HELLO)

    def send_settings(self):
        settings = b'{"bufferMs":2000,"volume":100,"muted":false,"latency":0}'
        reply(self.connection, SETTINGS, self.hello, struct.pack('<I', len(settings)) + settings)

    def test_slow_hello_starts_clock_sync_on_same_connection(self):
        time.sleep(2.5)
        self.send_settings()
        request(self.connection, TIME)

    def test_slow_clock_reply_keeps_connection_but_a_dead_server_times_out(self):
        self.send_settings()
        # Finish initial sync before delaying a regular clock reply.
        for _ in range(50):
            identity = request(self.connection, TIME)
            reply(self.connection, TIME, identity, struct.pack('<ii', 0, 0))
        identity = request(self.connection, TIME)
        time.sleep(2.5)
        reply(self.connection, TIME, identity, struct.pack('<ii', 0, 0))
        request(self.connection, TIME)
        started = time.monotonic()
        self.assertEqual(self.connection.recv(1), b'')
        self.assertGreater(time.monotonic() - started, 4)
        replacement, _ = self.listener.accept()
        with replacement:
            replacement.settimeout(3)
            request(replacement, HELLO)
        self.log.seek(0)
        self.assertIn(b'Discarding late clock sample', self.log.read())


if __name__ == '__main__':
    unittest.main()
