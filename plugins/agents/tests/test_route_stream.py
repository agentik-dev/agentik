"""Router admission, client and backend failures, using only in-process stand-ins."""
import importlib.machinery
import importlib.util
import io
import os
import socket
import sys
import threading
import time
import unittest
from email.message import Message
from pathlib import Path
from unittest import mock
from _timing import scaled

sys.dont_write_bytecode = True
ROUTER = Path(__file__).resolve().parents[1] / "plugin" / "lib" / "agentroute"


class RelayTest(unittest.TestCase):
    def setUp(self):
        loader = importlib.machinery.SourceFileLoader("stream_router", str(ROUTER))
        self.route = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        with mock.patch.dict(os.environ, {"AGENTROUTE_BACKENDS": "{}", "HOME": "/nonexistent"}, clear=True):
            loader.exec_module(self.route)
            self.route.configure({"AGENTROUTE_BACKENDS": "{}", "HOME": "/nonexistent",
                                  "AGENTROUTE_PING_AFTER_S": "0.001", "AGENTROUTE_PING_EVERY_S": "0.001"})
        self.rows = []
        self.route.write_ledger = self.rows.append
        self.handler = self.route.Handler.__new__(self.route.Handler)
        self.handler.command = "POST"
        self.handler.path = "/v1/messages"
        self.handler.headers = Message()
        for name in ("send_response", "send_header", "end_headers", "_chunk", "_send_json"):
            setattr(self.handler, name, mock.Mock())
        self.conn = mock.Mock()
        self.response = self.conn.getresponse.return_value
        self.response.status = 200
        self.response.read1.return_value = b""
        self.response.getheaders.return_value = []
        self.route.connect = mock.Mock(return_value=(self.conn, mock.Mock(netloc="stub")))

    def test_import_does_not_read_provider_files_or_print(self):
        loader = importlib.machinery.SourceFileLoader("cold_router", str(ROUTER))
        cold = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        with mock.patch.object(self.route.agents_providers, "load") as load, \
                mock.patch.dict(os.environ, {"AGENTROUTE_TIMEOUT_S": "bad"}, clear=True), \
                mock.patch.object(sys, "stderr", io.StringIO()) as err:
            loader.exec_module(cold)
        load.assert_not_called()
        self.assertEqual(err.getvalue(), "")
        self.assertFalse(hasattr(cold, "runtime"))

    def relay(self, sem=None, stream=True):
        self.handler._relay("stub", "/", b"{}", {"stream": stream}, {"route": "local"},
                            time.time(), lambda *args: {}, sem=sem)

    def test_bad_lengths_never_reach_body_reader(self):
        for value, status in [("-1", 400), ("+1", 400), ("X", 400),
                              (str(self.route.MAX_BODY_BYTES + 1), 413)]:
            with self.subTest(value=value):
                self.handler.headers = Message()
                self.handler.headers["Content-Length"] = value
                self.handler.rfile = mock.Mock()
                self.handler.rfile.read.return_value = b""
                self.handler._dispatch()
                self.handler.rfile.read.assert_not_called()
                self.assertEqual(self.handler._send_json.call_args.args[0], status)
        self.route.connect.assert_not_called()

    def test_short_body_is_not_forwarded(self):
        self.handler.headers["Content-Length"] = "3"
        self.handler.rfile = io.BytesIO(b"{}")
        self.handler._dispatch()
        self.assertEqual(self.handler._send_json.call_args.args[0], 400)
        self.route.connect.assert_not_called()

    def test_queued_request_is_not_committed_before_admission(self):
        sem = mock.Mock()
        waiting = threading.Event()
        queued = []
        self.handler.end_headers.side_effect = waiting.set
        self.response.read1.return_value = b""

        def acquire(**kwargs):
            if kwargs.get("blocking") is False:
                return False
            queued.append(waiting.wait(0.05))
            return True

        sem.acquire.side_effect = acquire
        self.handler._disconnected = lambda: False
        self.relay(sem)
        sem.release.assert_called_once()
        self.assertEqual(queued, [False])
        self.handler.send_response.assert_called_once_with(200)

    def test_disconnect_as_place_opens_never_starts_a_turn(self):
        server, client = socket.socketpair()
        self.addCleanup(server.close)
        self.addCleanup(client.close)
        self.handler.connection = server
        sem = mock.Mock()

        def acquire(**kwargs):
            if "timeout" not in kwargs:
                return False
            client.close()
            return True

        sem.acquire.side_effect = acquire
        self.relay(sem)
        sem.release.assert_called_once()
        self.route.connect.assert_not_called()
        self.handler.send_response.assert_not_called()
        self.assertEqual(self.rows[0]["status"], 499)

    def test_failed_ping_interrupts_the_backend_without_another_write(self):
        stopped = threading.Event()
        self.conn.sock.shutdown.side_effect = lambda how: stopped.set()
        self.handler._chunk.side_effect = TimeoutError()

        def wait_for_shutdown():
            stopped.wait(scaled(5))
            raise ConnectionResetError()

        self.conn.getresponse.side_effect = wait_for_shutdown
        with mock.patch.object(threading, "excepthook") as hook:
            self.relay()
        hook.assert_not_called()
        self.assertTrue(stopped.is_set())
        self.handler._chunk.assert_called_once()
        self.assertEqual(self.rows[0]["status"], 499)
        self.conn.close.assert_called_once()

    def test_client_write_timeout_does_not_trigger_error_frame(self):
        self.response.read1.return_value = b"data"
        self.handler._chunk.side_effect = TimeoutError()
        self.relay(stream=False)
        self.handler._chunk.assert_called_once_with(b"data")
        self.assertEqual(self.rows[0]["status"], 499)

    def test_backend_reset_does_trigger_error_frame(self):
        self.response.read1.side_effect = ConnectionResetError()
        self.relay(stream=False)
        first, last = self.handler._chunk.call_args_list
        self.assertIn(b"event: error", first.args[0])
        self.assertEqual(last.args, (b"",))
        self.assertTrue(self.rows[0]["truncated"])


if __name__ == "__main__":
    unittest.main()
