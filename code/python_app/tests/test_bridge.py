"""
Automated checks for the queue server, client and example apps.

    py -m unittest discover -s tests -v        (from the python_app folder)

Uses its own servers on free ports, so a live server is never touched.
"""
import importlib, importlib.util, io, json, logging, queue, socket, subprocess, sys
import threading, time, unittest
from contextlib import redirect_stdout
from pathlib import Path

PYTHON_APP = Path(__file__).resolve().parents[1]
LABVIEW_COPY = PYTHON_APP.parent / "labview_app" / "pylabview" / "pyQaccess.py"
sys.path.insert(0, str(PYTHON_APP / "apps"))

from modules import pyQaccess, pyQlaunch, pyQserver

KEY = "test-key"


def load_labview_copy():
    spec = importlib.util.spec_from_file_location("labview_pyQaccess", LABVIEW_COPY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def quiet(func, *args, **kwargs):
    """Call func, returning (result, everything it printed)."""
    out = io.StringIO()
    with redirect_stdout(out):
        result = func(*args, **kwargs)
    return result, out.getvalue()


class ServerCase(unittest.TestCase):
    def start(self, port, size=10):
        server = pyQserver.start_server("localhost", port, KEY, size)
        self.addCleanup(self.stop, server)
        client = pyQaccess.LabVIEWQueueClient()
        deadline = time.monotonic() + 15
        while not quiet(client.connect, "localhost", port, KEY)[0][0][0]:
            self.assertLess(time.monotonic(), deadline, "server did not start")
            time.sleep(0.1)
        client.disconnect()
        return server

    @staticmethod
    def stop(server):
        if server.poll() is None:
            server.terminate()
            server.wait()


class TestClient(ServerCase):
    """What the LabVIEW VIs call, run against LabVIEW's own copy of the file."""

    @classmethod
    def setUpClass(cls):
        cls.access = load_labview_copy()

    def test_both_copies_are_identical(self):
        app_copy = Path(pyQaccess.__file__)
        self.assertEqual(app_copy.read_text("utf-8"), LABVIEW_COPY.read_text("utf-8"))

    def test_round_trip_and_bad_queue_ids(self):
        A, port = self.access, free_port()
        self.start(port)
        c = A.ObjInitialize()
        self.assertEqual(A.Connect(c, "localhost", port, KEY, 0), (True, "", "", ""))
        self.assertTrue(A.Add_data(c, 1, "hello", 1.0)[0])
        self.assertEqual(json.loads(A.Size(c, 1)[3]), {"size": 1})
        self.assertEqual(A.Get_data(c, 1, 1.0), (True, "", "", "hello"))
        self.assertEqual(A.Get_data(c, 1, 0.0)[1], "queue_empty")
        for bad in (10, -1):
            self.assertEqual(A.Add_data(c, bad, "x", 1.0)[1], "bad_qid")
        self.assertEqual(json.loads(A.Size(c, 9)[3]), {"size": 0})
        A.Disconnect(c)
        self.assertEqual(A.Size(c, 1)[1], "not_connected")

    def test_reconnect_after_server_restart_without_disconnect(self):
        A, port = self.access, free_port()
        server = self.start(port)
        c = A.ObjInitialize()
        A.Connect(c, "localhost", port, KEY, 0)
        A.Size(c, 1)
        self.stop(server)
        self.assertEqual(A.Add_data(c, 1, "x", 1.0)[1], "network_error")
        self.start(port)
        self.assertTrue(A.Connect(c, "localhost", port, KEY, 0)[0])
        for _ in range(3):
            self.assertTrue(A.Add_data(c, 1, "x", 1.0)[0])
        self.assertEqual(len(c.qbuffer), 10)
        A.Disconnect(c)

    def test_disconnect_is_quick_when_server_is_gone(self):
        A, port = self.access, free_port()
        server = self.start(port)
        c = A.ObjInitialize()
        A.Connect(c, "localhost", port, KEY, 0)
        self.stop(server)
        t0 = time.monotonic()
        A.Disconnect(c)
        self.assertLess(time.monotonic() - t0, 1.0)

    def test_disconnect_leaves_other_clients_working(self):
        A, port = self.access, free_port()
        self.start(port)
        a, b = A.ObjInitialize(), A.ObjInitialize()
        A.Connect(a, "localhost", port, KEY, 0)
        A.Connect(b, "localhost", port, KEY, 0)
        A.Disconnect(a)
        self.assertTrue(A.Add_data(b, 1, "x", 1.0)[0])
        A.Disconnect(b)

    def test_timeout_works_and_does_not_block_others(self):
        A, port = self.access, free_port()
        self.start(port)
        with socket.socket() as silent:          # accepts, but never answers
            silent.bind(("127.0.0.1", 0))
            silent.listen()
            result = []
            def stuck():
                t0 = time.monotonic()
                resp, _ = A.LabVIEWQueueClient().connect(
                    "localhost", silent.getsockname()[1], KEY, timeout=1.0)
                result.append((resp[1], time.monotonic() - t0))
            th = threading.Thread(target=stuck, daemon=True)
            th.start()
            time.sleep(0.2)
            other = A.LabVIEWQueueClient()
            self.assertTrue(other.connect("localhost", port, KEY)[0][0])
            self.assertFalse(result, "second connect had to wait for the stuck one")
            other.disconnect()
            th.join(5)
        self.assertEqual(result[0][0], "timeout")
        self.assertLess(result[0][1], 2.0)

    def test_wrong_password(self):
        A, port = self.access, free_port()
        self.start(port)
        self.assertEqual(A.Connect(A.ObjInitialize(), "localhost", port, "nope", 0)[1], "auth_failed")


class TestLauncher(ServerCase):
    def test_start_reuse_wrong_password_and_stop(self):
        port = free_port()
        client = pyQaccess.LabVIEWQueueClient()
        # remove the server even if an assertion below fails
        self.addCleanup(pyQlaunch.stop_server, "localhost", port, KEY)

        ok, text = quiet(pyQlaunch.connect_or_start, client, "localhost", port, KEY, 0, 10)
        self.assertTrue(ok, text)
        self.assertIn("Server started", text)

        ok, text = quiet(pyQlaunch.connect_or_start, client, "localhost", port, KEY, 0, 10)
        self.assertTrue(ok, text)
        self.assertIn("already running", text)
        self.assertNotIn("Server started", text)

        t0 = time.monotonic()
        other = pyQaccess.LabVIEWQueueClient()
        ok, text = quiet(pyQlaunch.connect_or_start, other, "localhost", port, "nope", 0, 10)
        self.assertFalse(ok)
        self.assertIn("different password", text)
        self.assertLess(time.monotonic() - t0, 2.0)

        self.assertFalse(pyQlaunch.stop_server("localhost", port, "nope")[0])
        client.disconnect()
        self.assertTrue(pyQlaunch.stop_server("localhost", port, KEY)[0])
        time.sleep(1.0)
        self.assertIn("no queue server", pyQlaunch.stop_server("localhost", port, KEY)[1])

    def test_stop_ends_the_process(self):
        port = free_port()
        server = self.start(port)
        ok, message = pyQlaunch.stop_server("localhost", port, KEY)
        self.assertTrue(ok, message)
        self.assertEqual(server.wait(5), 0)


class TestSharedLog(ServerCase):
    def test_logs_leave_room_for_replies(self):
        port = free_port()
        self.start(port, size=10)
        c = pyQaccess.LabVIEWQueueClient()
        c.connect("localhost", port, KEY)
        q = c.queue_out
        log, _ = quiet(pyQserver.SharedLog, "room", q)
        for i in range(20):
            quiet(log.info, f"line {i}")
        self.assertEqual(q.qsize(), 8)
        q.put("reply 1", timeout=0.5)
        q.put("reply 2", timeout=0.5)
        with self.assertRaises(queue.Full):
            q.put("reply 3", timeout=0.1)
        del q
        c.disconnect()

    def test_unlimited_and_plain_queues(self):
        unlimited = pyQserver.SharedQueue(maxsize=0)
        for i in range(50):
            unlimited.put_low_priority(i)
        self.assertEqual(unlimited.qsize(), 50)
        plain = queue.Queue()
        quiet(lambda: pyQserver.SharedLog("plain", plain).info("x"))
        self.assertEqual(json.loads(plain.get_nowait())["data"]["text"], "x")

    def test_same_name_uses_the_new_queue(self):
        old, new = queue.Queue(), queue.Queue()
        def run():
            pyQserver.SharedLog("again", old).info("one")
            pyQserver.SharedLog("again", new).info("two")
        _, text = quiet(run)
        self.assertEqual((old.qsize(), new.qsize()), (1, 1))
        self.assertEqual(text.count("two"), 1)


class TestApps(unittest.TestCase):
    def test_arguments_are_optional(self):
        for name, default in (("myapp", "Your-Python-App"), ("myapp_sharedlog", "Your-Python-App")):
            parse = importlib.import_module(name).parse_args
            self.assertEqual(parse(["x"]), (default, logging.INFO))
            self.assertEqual(parse(["x", "Apple"]), ("Apple", logging.INFO))
            self.assertEqual(parse(["x", "Apple", "debug"]), ("Apple", logging.DEBUG))

    def test_multi_service_arguments(self):
        parse = importlib.import_module("myapp_multi_service").parse_args
        self.assertEqual(parse(["x"]), ("Your_Service_1", logging.INFO, 1, 10))
        self.assertEqual(parse(["x", "A", "info", "2"]), ("A", logging.INFO, 2, 10))
        self.assertEqual(parse(["x", "A", "debug", "3", "30"]), ("A", logging.DEBUG, 3, 30))

    def test_messages(self):
        for name, args, expected in (("myapp", (), 12.0), ("myapp_sharedlog", (), 12.0),
                                     ("myapp_multi_service", (20,), 40.0)):
            app = importlib.import_module(name)
            log = pyQserver.SharedLog(f"t-{name}", queue.Queue())
            good = json.dumps({"meta": {"xref": "r1"}, "data": {"msg": "2"}})
            (reply, xref), _ = quiet(app.handle_message, good, log, *args)
            self.assertEqual((json.loads(reply)["data"]["msg"], xref), (expected, "r1"))
            for bad in ("not json", "[1]", '{"meta": {}}', '{"meta": {"xref": "r"}, "data": {"msg": "abc"}}'):
                (reply, _), _ = quiet(app.handle_message, bad, log, *args)
                self.assertIsNone(reply)


if __name__ == "__main__":
    unittest.main()
