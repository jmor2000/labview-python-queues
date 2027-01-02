# Created by Jeff Morgan 2026
# Brought to you by Awaken IoT
# https://awakeniot.com/
#..........................................................................
# This code is to be used by python to host shared python data ques
#..........................................................................
import multiprocessing
from multiprocessing.managers import BaseManager
from datetime import datetime
import json
import logging
import os
import queue
import subprocess
from pathlib import Path
import sys

class QueueManager(BaseManager): pass

# Share of a queue that log messages may fill; the rest is kept for replies.
LOG_FILL_LIMIT = 0.8

class SharedQueue(queue.Queue):
    """A queue.Queue that can also refuse low priority items before it is full."""
    def put_low_priority(self, item):
        """Add item without waiting; raises queue.Full above LOG_FILL_LIMIT."""
        if self.maxsize > 0 and self.qsize() >= self.maxsize * LOG_FILL_LIMIT:
            raise queue.Full
        self.put_nowait(item)

# NOTE: must match NUMBER_OF_QUEUES in pyQaccess.py
NUMBER_OF_QUEUES = 10

# Environment variable used to hand the auth key to a detached server, so the
# key never appears on the command line (visible in the process list).
_AUTHKEY_ENV = "PYQ_SERVER_AUTHKEY"

def shared_q_server(ip:str, port:int, key:str, que_size:int):
    """
    Starts a multiprocessing server to host shared python queues
    """
    print(f"1.registering queues...")
    for i in range(NUMBER_OF_QUEUES):
        # A plain thread-safe queue.Queue is correct here: the manager server
        # serves every client from threads inside this one process.
        # (multiprocessing.Queue would add a pipe + feeder thread per op,
        # make put() complete asynchronously, and break qsize() on macOS.)
        ique = SharedQueue(maxsize=que_size)
        # Use 'q=ique' to bind the current queue to the lambda immediately
        QueueManager.register(f'lv_que_{i}', callable=lambda q=ique: q)
        print(f"lv_que_{i} <-")
    auth_key_b = key.encode('utf-8')   # same encoding as pyQaccess

    print(f"2.creating manager...")
    m = QueueManager(address=(ip, port), authkey=auth_key_b)
    s = m.get_server()

    print(f"3.going live at {ip}:{port}...")
    s.serve_forever()

def start_server(ip:str, port:int, key:str, que_size:int, detached:bool=True):
    """
    Launches the python queue server to run asynchronously.

    detached=True  (default) the server runs as an independent process that
                   keeps running after the calling app exits, so other apps
                   (and LabVIEW) sharing it are not cut off. It is also
                   immune to Ctrl+C in the caller's console.
                   Returns a subprocess.Popen (has .pid).
    detached=False the server is a daemon child of the caller and dies when
                   the caller exits. Returns a multiprocessing.Process.

    The server needs a moment to start listening; callers should retry
    connecting for a few seconds.
    """
    if not detached:
        server_process = multiprocessing.Process(
            target=shared_q_server, daemon=True,
            args=(ip, port, key, que_size),
        )
        server_process.start()
        return server_process

    env = dict(os.environ)
    env[_AUTHKEY_ENV] = key
    kwargs = dict(
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=env,
        close_fds=True,
    )
    if os.name == "nt":
        kwargs["creationflags"] = (subprocess.DETACHED_PROCESS
                                   | subprocess.CREATE_NEW_PROCESS_GROUP)
    else:
        kwargs["start_new_session"] = True
    return subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), ip, str(port), str(que_size)],
        **kwargs,
    )

# ---------------------------------------------------------------------------
# Config Load
# ---------------------------------------------------------------------------
def load_config(file_path):
    """Loads and returns the JSON configuration."""
    path = Path(file_path)
    
    if not path.exists():
        print(f"Error: The file '{file_path}' does not exist.")
        return False, {}
        
    try:
        with open(path, 'r') as f:
            config_data = json.load(f)
            return True, config_data
    except json.JSONDecodeError as e:
        print(f"Error: Failed to decode JSON. {e}")
        return False, {}
    except Exception as e:
        print(f"An unexpected error occurred: {e}")
        return False, {}


# def connect_to_server(ip:str, port:int, key:str):
#     """Connects to an existing queue server and returns the shared queues."""
#     QueueManager.register('lv_que_0') #<== DEFAULT OUT
#     QueueManager.register('lv_que_9')
#     try:
#         m2 = QueueManager(address=(ip, port), authkey=key.encode('utf-8'))
#         m2.connect()
#         return True, m2.lv_que_9(), m2.lv_que_0()
#     except ConnectionRefusedError:
#         print(f"Connection refused. Is the server running at {ip}:{port}?")
#         return False, None, None
#     except Exception as e:
#         print(f"An unexpected error occurred: {e}")
#         return False, None, None

def terminate_server(server_process):
    """
    Stops a server returned by start_server (detached or not) and waits for it to exit.
    """
    if server_process:
        server_process.terminate()
        if hasattr(server_process, "join"):
            server_process.join()       # multiprocessing.Process
        else:
            server_process.wait()       # subprocess.Popen

def gen_timestamp() -> str:
    """Timestamp in 'YYYY-MM-DD HH:MM:SS.mmm' format."""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]

def gen_meta_template(timestamp=False):
    """
    This is the default message template to add to data queues

    id       = id of sender   
    type     = type of message, e.g. log, data, cmd, error, sys
    subtype  = subtype is optional, to help define data structure of data
    ts       = timestamp string
    iref     = internal reference, e.g. for log the current step
    xref     = external reference, e.g. your labview app sends a id per message sent

    """
    meta = {
        "id"  :"",
        "type":"",
        "subtype":"",
        "ts"  :"",
        "iref":"",
        "xref":""
    }
    if timestamp:
        meta["ts"] = gen_timestamp()
    return meta

class _SharedLogFormatter(logging.Formatter):
    """
    Formats a LogRecord as:
        '<YYYY-MM-DD HH:MM:SS.mmm> - <LVL5>- <xref>- <iref>- <message>'

    Mirrors the textual format the previous print-based SharedLog emitted.
    iref / xref are read from the record (set via `extra=` in SharedLog._emit)
    and are skipped when empty.
    """
    def format(self, record: logging.LogRecord) -> str:
        ts = self.formatTime(record, self.datefmt)
        # strftime can't render millis portably, so append them ourselves.
        ts   = f"{ts}.{int(record.msecs):03d}"
        line = f"{ts} - {record.levelname:<5}"
        iref = getattr(record, "iref", "")
        xref = getattr(record, "xref", "")
        if xref:
            line += f"- {xref}"
        if iref:
            line += f"- {iref}"
        line += f"- {record.getMessage()}"
        return line


class _QueueLogHandler(logging.Handler):
    """
    logging.Handler that pushes each record onto a multiprocessing queue
    using the same JSON envelope shape SharedLog produced before:
    """
    def __init__(self,
                 name: str,
                 que_out: multiprocessing.Queue,
                 line_formatter: logging.Formatter):
        super().__init__()
        self._sender   = name
        # SharedQueue keeps room for replies; any other queue gets a plain put.
        self._put      = getattr(que_out, "put_low_priority", None) or que_out.put_nowait
        self._line_fmt = line_formatter
        self.dropped   = 0       # records dropped because the queue was full
        self._failing  = False   # True after a non-Full error was reported

    def emit(self, record: logging.LogRecord) -> None:
        try:
            text_line = self._line_fmt.format(record)
            data_data = {
                "level":     record.levelname,
                "text":      record.getMessage(),
                "text_line": text_line,
            }
            meta_data = gen_meta_template(timestamp=True)
            meta_data["id"]   = self._sender
            meta_data["type"] = "log"
            meta_data["iref"] = getattr(record, "iref", "")
            meta_data["xref"] = getattr(record, "xref", "")

            envelope = {"meta":meta_data,"data":data_data}
            self._put(json.dumps(envelope))
            self._failing = False
        except queue.Full:
            # Nobody is reading the queue, or only the room kept for replies
            # is left. Drop quietly (the terminal handler
            # still shows the line) instead of printing a traceback per record.
            self.dropped += 1
        except Exception:
            # Logging must never crash the caller. Report only the first
            # failure of a run (e.g. lost connection) to avoid traceback spam.
            if not self._failing:
                self._failing = True
                self.handleError(record)


class SharedLog():
    """
    Logs to the terminal via Python's standard `logging` module AND ships each
    record onto a multiprocessing queue (typically the same queue used to send
    status back to LabVIEW or another external consumer).

    Supports the standard logging levels:
        debug, info, warning, error, critical
    `warn` is kept as a deprecated alias for `warning` so older call sites
    continue to work.

    self.count is a 5-element list tracking how many calls have been made at
    each level, in increasing severity order:
        [DEBUG, INFO, WARNING, ERROR, CRITICAL]
    """

    # Maps a standard logging level constant to the index in self.count.
    _LEVEL_INDEX = {
        logging.DEBUG:    0,
        logging.INFO:     1,
        logging.WARNING:  2,
        logging.ERROR:    3,
        logging.CRITICAL: 4,
    }

    class _DropConsecutiveDuplicatesFilter(logging.Filter):
        """
        Suppresses a log record if it is identical (same level + message) to
        the immediately preceding record this filter saw. The first
        occurrence always passes; a different record resets the guard so the
        next time the original message appears it will pass again.

        Attached to the queue handler only, so the terminal still shows
        every line.
        """
        def __init__(self):
            super().__init__()
            self._last_key = None  # (levelno, iref, xref, message) of the last passed record

        def filter(self, record: logging.LogRecord) -> bool:
            iref = getattr(record, "iref", "")
            xref = getattr(record, "xref", "")
            # xref is part of the key: the same text for two different
            # external requests is NOT a duplicate.
            key = (record.levelno, iref, xref, record.getMessage())
            if key == self._last_key:
                return False          # duplicate of previous -> drop
            self._last_key = key
            return True               # new/different -> pass through

    def __init__(self,
                 name: str,
                 que_out: multiprocessing.Queue,
                 level: int = logging.INFO):
        self.count     = [0, 0, 0, 0, 0]   # debug, info, warning, error, critical
        self.statusque = que_out
        self.name      = name

        # Shared formatter -- used for both the terminal handler and the
        # text_line field of each queue envelope, so they stay in sync.
        line_fmt = _SharedLogFormatter(datefmt="%Y-%m-%d %H:%M:%S")

        # A dedicated logger per name, so multiple SharedLog instances don't
        # collide and we don't pollute the root logger.
        self._logger = logging.getLogger(f"SharedLog.{name}")
        self._logger.setLevel(level)
        self._logger.propagate = False  # don't double-emit via root

        # Python keeps one logger per name for the life of the process. Replace
        # any handlers from an earlier SharedLog with this name, so lines are
        # not doubled and go to the queue given here (e.g. after a reconnect).
        for old in list(self._logger.handlers):
            self._logger.removeHandler(old)
            old.close()

        stream = logging.StreamHandler(sys.stdout)
        stream.setFormatter(line_fmt)
        self._logger.addHandler(stream)

        qh = _QueueLogHandler(name, que_out, line_fmt)
        # Drop runs of identical messages so the queue isn't flooded
        # when a tight loop keeps logging the same error.
        qh.addFilter(self._DropConsecutiveDuplicatesFilter())
        self._logger.addHandler(qh)

    # -- public API -----------------------------------------------------------

    def setLevel(self, level: int) -> None:
        """Drop records below this level. Accepts logging.DEBUG / INFO / ..."""
        self._logger.setLevel(level)

    def _emit(self, level: int, message: str, iref: str = "", xref: str = ""):
        idx = self._LEVEL_INDEX.get(level)
        if idx is not None:
            self.count[idx] += 1
        # iref / xref are passed via `extra=` so handlers can read them off
        # the LogRecord (see _SharedLogFormatter and _QueueLogHandler).
        self._logger.log(
            level,
            message,
            extra={"iref": iref, "xref": xref},
        )

    def debug(self, message: str, iref: str = "", xref: str = ""):
        """Standard level: DEBUG (10)."""
        self._emit(logging.DEBUG, message, iref, xref)

    def info(self, message: str, iref: str = "", xref: str = ""):
        """Standard level: INFO (20)."""
        self._emit(logging.INFO, message, iref, xref)

    def warning(self, message: str, iref: str = "", xref: str = ""):
        """Standard level: WARNING (30)."""
        self._emit(logging.WARNING, message, iref, xref)

    def error(self, message: str, iref: str = "", xref: str = ""):
        """Standard level: ERROR (40)."""
        self._emit(logging.ERROR, message, iref, xref)

    def critical(self, message: str, iref: str = "", xref: str = ""):
        """Standard level: CRITICAL (50)."""
        self._emit(logging.CRITICAL, message, iref, xref)

    def warn(self, message: str, iref: str = "", xref: str = ""):
        """Deprecated alias for warning()."""
        self.warning(message, iref, xref)


# ---------------------------------------------------------------------------
# Detached server entry point (used by start_server(detached=True))
#   python pyQserver.py <ip> <port> <que_size>   (auth key via PYQ_SERVER_AUTHKEY)
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    _key = os.environ.get(_AUTHKEY_ENV)
    if len(sys.argv) != 4 or not _key:
        print(f"usage: {_AUTHKEY_ENV}=<key> python pyQserver.py <ip> <port> <que_size>")
        sys.exit(2)
    shared_q_server(sys.argv[1], int(sys.argv[2]), _key, int(sys.argv[3]))