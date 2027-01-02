# Created by Jeff Morgan 2026
# Brought to you by Awaken IoT
# https://awakeniot.com/
#..........................................................................
# This code is to be used by labview to interact with the python data ques.
#..........................................................................
# NOTE: this file exists twice and both copies must stay identical:
#   python_app/apps/modules/pyQaccess.py   and   labview_app/pylabview/pyQaccess.py
# It must also run on Python 3.9 (LabVIEW). tests/test_bridge.py checks both.
from multiprocessing import AuthenticationError
from multiprocessing.managers import BaseManager
import queue, json, threading
from datetime import datetime
from functools import wraps

# NOTE: must match NUMBER_OF_QUEUES in pyQserver.py
NUMBER_OF_QUEUES = 10

class ConnectTimeout(Exception):
    """The server did not answer in time."""

def run_with_timeout(func, timeout):
    """
    Run func() on a helper thread and wait at most `timeout` seconds.
    Raises ConnectTimeout if it is still running, or whatever func() raised.

    multiprocessing always uses blocking sockets, so a socket timeout has no
    effect on it. A call that never returns is left behind on its daemon thread.
    """
    errors = []
    def work():
        try:
            func()
        except Exception as exc:
            errors.append(exc)
    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        raise ConnectTimeout()
    if errors:
        raise errors[0]

# ---------------------------------------------------------------------------
# Shared functions
# ---------------------------------------------------------------------------

def gen_timestamp() -> str:
    """Timestamp in 'YYYY-MM-DD HH:MM:SS.mmm' format."""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]

def gen_resp(ok:bool,err_code="",err_msg=""):
    return (ok,err_code,err_msg)

def gen_lvmsg(ok:bool,err_code="",err_msg="",payload=""):
    return (ok,err_code,err_msg,payload)

# ---------------------------------------------------------------------------
# Queue manager
# ---------------------------------------------------------------------------

class QueueManager(BaseManager):
    """Custom manager that knows how to look up the shared queues."""
    pass

# Register the queue accessors at import time.
for i in range(NUMBER_OF_QUEUES):
    QueueManager.register(f'lv_que_{i}')
# ----------------------------------------------------------------------------

# Handles safe que operations and exceptions
def _safe_queue_op(default_values=None):
    default_values = default_values or {}
    def decorator(func):
        @wraps(func)
        def wrapper(self, qid=0, *args, **kwargs):
            # fresh copy each call so callers can't mutate the shared default
            dv = dict(default_values)

            # 1. Connection Check
            if not self.connected:
                return gen_resp(False, err_code="not_connected", err_msg="not_connected"), dv

            # 2. Queue Ref (reject out-of-range / negative / non-int ids)
            try:
                qid = int(qid)
            except (TypeError, ValueError):
                return gen_resp(False, err_code="bad_qid", err_msg=f"got {qid!r}"), dv
            if not 0 <= qid < len(self.qbuffer):
                return gen_resp(False, err_code="bad_qid",
                                err_msg=f"got {qid!r}, valid 0..{len(self.qbuffer)-1}"), dv
            q = self.qbuffer[qid]

            # 3. Execution & Exception Handling
            try:
                return func(self, q, *args, **kwargs)
            except queue.Full:
                return gen_resp(False, err_code="queue_full", err_msg="Queue is full."), dv
            
            except queue.Empty:
                # Some functions (like flush) handle Empty as a success state
                # If the function didn't catch it, we handle it as an error
                return gen_resp(False, err_code="queue_empty", err_msg="Queue is empty / timeout reached."), dv
            
            except self._NETWORK_EXCS as exc:
                self.connected = False
                return gen_resp(False, err_code="network_error", err_msg=str(exc)), dv
            
            except Exception as exc:
                return gen_resp(False, err_code="internal_error", err_msg=str(exc)), dv
        return wrapper
    return decorator

# PRIME CLASS ================================================================
class LabVIEWQueueClient:
    """
    Client object to interface LabVIEW with a remote Python Queue Manager.
    """
    _NETWORK_EXCS = (EOFError, OSError)

    def __init__(self):
        self.connected     = False
        self._manager      = None
        self._addr         = None
        self._authkey_str  = None
        self.qbuffer       = []
        self.queue_out     = None
        self.qout_id       = None

    # -- internal helpers ----------------------------------------------------
    
    def _get_queue_dynamically(self, mgr, name):
        try:
            # This is where the magic happens
            queue_constructor = getattr(mgr, name)
            return True, queue_constructor()
        except AttributeError:
            return False, None

    # -- functions : no-queue ----------------------------------------------------

    def connect(self,ip: str, port: int, authkey: str, qout_id=0, timeout=5.0):
        """
        Establishes connection to the Queue Manager.
        Returns (resp_tuple, {}). Safe to call again: any previous connection
        state is discarded first.
        """
        return_values = {} #None
        self.disconnect()
        if not 0 <= int(qout_id) < NUMBER_OF_QUEUES:
            return gen_resp(False,err_code="bad_qid",err_msg=f"qout_id {qout_id!r} out of range"), return_values
        try:
            mgr = QueueManager(
                address=(ip, port),
                authkey=authkey.encode("utf-8"),
            )
            # proves the server is there, answering, and accepts our key
            run_with_timeout(mgr.connect, timeout)

            # The proxies must be created on THIS thread: each thread gets its
            # own socket, and this is the thread that will use them.
            qbuffer = []
            for qi in range(NUMBER_OF_QUEUES):
                isok, que_i = self._get_queue_dynamically(mgr,f"lv_que_{qi}")
                if isok != True:
                    return gen_resp(False,err_code="queue in-id",err_msg=f"failed to find queue id 'lv_que_{qi}'"), return_values
                qbuffer.append(que_i)

            # commit state only once everything succeeded
            self._manager  = mgr
            self.qbuffer   = qbuffer
            self.qout_id   = int(qout_id)
            self.queue_out = self.qbuffer[self.qout_id]

            self._addr        = (ip, port)
            self._authkey_str = authkey
            self.connected    = True
            return gen_resp(True), return_values

        except ConnectTimeout:
            return gen_resp(False,err_code="timeout",
                            err_msg=f"no answer from {ip}:{port} within {timeout} s"), return_values
        except AuthenticationError as e:
            return gen_resp(False,err_code="auth_failed",
                            err_msg=f"{ip}:{port} rejected the password ({e})"), return_values
        except Exception as e:
            print(f"Connection failed: {e}")
            return gen_resp(False,err_code="Connection failed",err_msg=str(e)), return_values

    def reset_connection(self):
        """
        Drop this thread's socket to the server so the next queue call opens a
        fresh one. Needed after a call was interrupted mid-flight (e.g. Ctrl+C
        during get): the late reply would otherwise be read as the answer to
        the NEXT call. All proxies to one server share the per-thread socket.
        Uses multiprocessing proxy internals (_tls); never raises.
        """
        for q in self.qbuffer:
            try:
                conn = q._tls.connection
            except AttributeError:
                continue
            try:
                conn.close()
            except Exception:
                pass
            try:
                del q._tls.connection
            except AttributeError:
                pass

    def disconnect(self):
        """Best-effort cleanup. Safe to call repeatedly. Never raises."""
        return_values = {} #None
        self.reset_connection()
        # By default each discarded proxy phones the server to say goodbye. If
        # the server is gone that costs ~2 s per queue on Windows, so skip it
        # (harmless: the server keeps its queues for its whole lifetime).
        for q in self.qbuffer:
            try:
                q._close.cancel()
            except AttributeError:
                pass
        self.connected = False
        self.qout_id    = None
        self.queue_out = None
        self._manager  = None
        self.qbuffer   = []
        return gen_resp(True), return_values

    # -- functions : yes-queue ----------------------------------------------------

    @_safe_queue_op(default_values={"size": -1})
    def size(self, q):
        """count how many items are in the que"""
        return_values = {"size": q.qsize()}
        return gen_resp(True), return_values

    @_safe_queue_op(default_values={"drained": 0})
    def flush(self, q):
        drained = 0
        try:
            while True:
                q.get_nowait()
                drained += 1
        except queue.Empty:
            # We catch Empty here because for flush, it's the 'Success' exit condition
            return_values = {"drained": drained}
            return gen_resp(True), return_values

    @_safe_queue_op()
    def put(self, q, data: str, timeout: float):
        """Class method to safely push data into the que"""
        block = timeout > 0 if timeout else False
        q.put(data, block=block, timeout=timeout)
        return_values = {}
        return gen_resp(True), return_values

    @_safe_queue_op()
    def get(self, q, timeout: float):
        block = timeout > 0 if timeout else False
        return_values = q.get(block=block, timeout=timeout)
        return gen_resp(True), return_values
    
# ===========================================================================
        
# PY-LABVIEW-FUNCTIONS
# used by LABVIEW to interact with the LabVIEWQueueClient object

def ObjInitialize():
    client_obj = LabVIEWQueueClient()
    return client_obj

def Connect(client_obj,ip: str, port: int, password: str, qout_id: int):
    resp, values = client_obj.connect(ip,port,password,qout_id)
    payload = ""
    return gen_lvmsg(resp[0],resp[1],resp[2],payload)

def Disconnect(client_obj):
    resp, values = client_obj.disconnect()
    payload = ""
    return gen_lvmsg(resp[0],resp[1],resp[2],payload)

def Add_data(client_obj, que_id:int, task:str, timeout:float):
    resp, values = client_obj.put(que_id,task,timeout)
    payload = ""
    return gen_lvmsg(resp[0],resp[1],resp[2],payload)

def Get_data(client_obj, que_id:int, timeout:float):
    resp, values = client_obj.get(que_id,timeout)
    # if there is data its a string
    # if theres an exception its a empty dict
    if resp[0]:
        payload = values #<< this is a string
    else:
        payload = ""
    return gen_lvmsg(resp[0],resp[1],resp[2],payload)

def Flush(client_obj, que_id:int):
    resp, values = client_obj.flush(que_id)
    payload = json.dumps(values)
    return gen_lvmsg(resp[0],resp[1],resp[2],payload)

def Size(client_obj,que_id:int):
    resp, values = client_obj.size(que_id)
    payload = json.dumps(values)
    return gen_lvmsg(resp[0],resp[1],resp[2],payload)

def TestTupple(client_obj):
    resp = gen_resp(True,"A","B")
    payload = "C"
    return gen_lvmsg(resp[0],resp[1],resp[2],payload)