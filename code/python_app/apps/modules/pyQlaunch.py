# Created by Jeff Morgan 2026
# Brought to you by Awaken IoT
# https://awakeniot.com/
#..........................................................................
# This code is to be used by python apps to find, start and stop the shared
# queue server.
#..........................................................................
from multiprocessing import AuthenticationError
from multiprocessing.connection import Client
from multiprocessing.managers import dispatch
import time

from .pyQaccess import ConnectTimeout, LabVIEWQueueClient, run_with_timeout
from .pyQserver import start_server

# Windows needs about 2 s just to report that nothing is listening on a port,
# so keep this comfortably above that.
CONNECT_TIMEOUT = 5.0

def connect_or_start(client: LabVIEWQueueClient, ip: str, port: int, auth: str,
                     out_qid: int, max_size: int, wait_s: float = 10.0,
                     interval_s: float = 0.25) -> bool:
    """
    Connect the client to the queue server, starting the server if there is
    none. Returns True on success; otherwise prints the reason.

    The server is a detached process that outlives the app which started it, so
    other apps sharing it are not cut off. Use stop_server.cmd to stop it.
    """
    resp, _ = client.connect(ip, port, auth, qout_id=out_qid, timeout=CONNECT_TIMEOUT)
    if resp[0]:
        print(f"Using the queue server already running on port {port}. It keeps its "
              "original settings and any waiting messages; run stop_server.cmd to reset it.")
        return True

    if resp[1] not in ("auth_failed", "timeout"):
        # nothing is listening: start a server, then retry until it is ready
        server = start_server(ip, port, auth, max_size)
        print(f"🚀 Server started on PID {server.pid} (Port {port})")
        print("It keeps running after this app closes; run stop_server.cmd to stop it.")
        deadline = time.monotonic() + wait_s
        while True:
            resp, _ = client.connect(ip, port, auth, qout_id=out_qid, timeout=CONNECT_TIMEOUT)
            if resp[0]:
                return True
            if resp[1] in ("auth_failed", "timeout") or time.monotonic() >= deadline:
                break
            time.sleep(interval_s)

    if resp[1] == "auth_failed":
        print(f"A queue server is already running on port {port} with a different password. "
              "Use the same password, or stop that server first.")
    print(f"could not connect to the queue server: {resp[1]} - {resp[2]}")
    return False

def stop_server(ip: str, port: int, auth: str, timeout: float = CONNECT_TIMEOUT):
    """
    Ask a running queue server to shut down. Messages still in its queues are
    lost. Returns (ok, message).
    """
    def request():
        conn = Client((ip, port), authkey=auth.encode("utf-8"))
        try:
            dispatch(conn, None, "shutdown")
        finally:
            conn.close()
    try:
        run_with_timeout(request, timeout)
    except ConnectTimeout:
        return False, f"no answer from {ip}:{port} within {timeout} s"
    except AuthenticationError:
        return False, f"the server on {ip}:{port} uses a different password"
    except ConnectionRefusedError:
        return False, f"no queue server is running on {ip}:{port}"
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"
    return True, f"queue server on {ip}:{port} stopped"
