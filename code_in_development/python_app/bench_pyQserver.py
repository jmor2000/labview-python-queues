"""
Benchmark for the pyQserver shared-queue server.

Measures, through the same code paths the apps and LabVIEW use:
  1. connect time               (LabVIEWQueueClient.connect)
  2. single-op latency          raw proxy put / get_nowait / qsize
  3. LabVIEW wrapper latency    pyQaccess.Add_data / Get_data (what the Python Node calls)
  4. payload size sweep         put+get time vs. message size
  5. new-thread first call      cost of opening + authenticating a per-thread socket
  6. request -> reply latency   via an echo worker process (like myapp_sharedlog)
  7. burst throughput           N messages through the echo worker (sequential and pipelined)

By default it starts its OWN private server on a separate port, so it never
touches a live server your apps or LabVIEW are using.

Usage (from the python_app folder):
    py bench_pyQserver.py                 # defaults: 2000 ops, own server on port 5990
    py bench_pyQserver.py -n 10000
    py bench_pyQserver.py --skip-echo     # only the single-process tests
    py bench_pyQserver.py --use-existing --port 5969 --key abracadabra --q-a 7 --q-b 8
        (benchmark a running server; queues q-a / q-b are FLUSHED, so pick
         ones nothing else is using)
"""
import argparse
import json
import multiprocessing
import os
import queue
import statistics
import sys
import threading
import time

from modules.pyQserver import start_server, terminate_server
from modules import pyQaccess as P


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def make_msg(i: int, pad: int = 0) -> str:
    """Envelope shaped like the real LabVIEW/app messages; pad adds bytes."""
    return json.dumps({
        "meta": {"id": "bench", "type": "data", "subtype": "",
                 "ts": "2026-01-01 00:00:00.000", "iref": "bench", "xref": f"X{i}"},
        "data": {"msg": str(i), "pad": "x" * pad},
    })


def stats_us(samples_s):
    """Return a one-line summary in microseconds."""
    us = sorted(s * 1e6 for s in samples_s)
    n = len(us)
    p = lambda q: us[min(n - 1, int(q * n))]
    return (f"mean {statistics.fmean(us):8.1f}  p50 {p(0.50):8.1f}  "
            f"p95 {p(0.95):8.1f}  p99 {p(0.99):8.1f}  max {us[-1]:9.1f} us  (n={n})")


def timed(fn, n):
    """Call fn() n times, return list of per-call durations (s)."""
    out = []
    pc = time.perf_counter
    for _ in range(n):
        t0 = pc()
        fn()
        out.append(pc() - t0)
    return out


def connect_client(ip, port, key, wait_s=10.0):
    c = P.LabVIEWQueueClient()
    deadline = time.monotonic() + wait_s
    while True:
        t0 = time.perf_counter()
        resp, _ = c.connect(ip, port, key, qout_id=0, timeout=2.0)
        dt = time.perf_counter() - t0
        if resp[0]:
            return c, dt
        if time.monotonic() >= deadline:
            raise SystemExit(f"could not connect to {ip}:{port}: {resp[1]} {resp[2]}")
        time.sleep(0.2)


def drain(q):
    try:
        while True:
            q.get_nowait()
    except queue.Empty:
        pass


# ---------------------------------------------------------------------------
# echo worker (separate process, behaves like a minimal myapp_sharedlog)
# ---------------------------------------------------------------------------

STOP = "__bench_stop__"

def echo_worker(ip, port, key, q_a, q_b, ready):
    c, _ = connect_client(ip, port, key)
    q_in, q_out = c.qbuffer[q_a], c.qbuffer[q_b]
    ready.set()
    while True:
        try:
            m = q_in.get(timeout=0.5)
        except queue.Empty:
            continue
        if m == STOP:
            break
        q_out.put(m)


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ip", default="localhost")
    ap.add_argument("--port", type=int, default=5990)
    ap.add_argument("--key", default="bench-key")
    ap.add_argument("--use-existing", action="store_true",
                    help="benchmark an already running server instead of starting one")
    ap.add_argument("-n", type=int, default=2000, help="operations per test")
    ap.add_argument("--q-a", type=int, default=7, help="queue id used as 'in'")
    ap.add_argument("--q-b", type=int, default=8, help="queue id used as 'out'")
    ap.add_argument("--skip-echo", action="store_true", help="skip the 2-process tests")
    args = ap.parse_args()
    N = args.n

    print(f"Python {sys.version.split()[0]} on {sys.platform}, n={N}")

    server = None
    if not args.use_existing:
        # detached=False: the bench server dies with this script.
        server = start_server(args.ip, args.port, args.key, que_size=max(100000, N * 2),
                              detached=False)
        print(f"started private server on {args.ip}:{args.port} (pid {server.pid})")

    try:
        # 1. connect -----------------------------------------------------
        c, conn_dt = connect_client(args.ip, args.port, args.key)
        c2, conn_dt2 = connect_client(args.ip, args.port, args.key)   # warm second connect
        print(f"\n[1] connect: first {conn_dt*1000:.1f} ms (includes server start-up "
              f"if just launched), repeat {conn_dt2*1000:.1f} ms")
        c2.disconnect()

        qa, qb = c.qbuffer[args.q_a], c.qbuffer[args.q_b]
        drain(qa); drain(qb)
        msg = make_msg(1)
        print(f"    message size: {len(msg)} bytes")

        # 2. raw proxy ops ------------------------------------------------
        print("\n[2] raw proxy ops (one network round trip each)")
        print("    put        ", stats_us(timed(lambda: qa.put(msg), N)))
        print("    get_nowait ", stats_us(timed(qa.get_nowait, N)))
        print("    qsize      ", stats_us(timed(qa.qsize, N)))
        local = queue.Queue()
        print("    local queue.Queue put+get (reference)",
              stats_us(timed(lambda: (local.put(msg), local.get()), N)))

        # 3. LabVIEW-facing wrappers ---------------------------------------
        print("\n[3] pyQaccess wrappers (what the LabVIEW Python Node calls)")
        print("    Add_data   ", stats_us(timed(lambda: P.Add_data(c, args.q_a, msg, 1.0), N)))
        print("    Get_data   ", stats_us(timed(lambda: P.Get_data(c, args.q_a, 0), N)))
        print("    Size       ", stats_us(timed(lambda: P.Size(c, args.q_a), N)))
        for _ in range(N):
            P.Add_data(c, args.q_a, msg, 1.0)
        t0 = time.perf_counter()
        r = P.Flush(c, args.q_a)
        print(f"    Flush of {N} items: {(time.perf_counter()-t0)*1000:.1f} ms  -> {r[3]}")

        # 4. payload size sweep -------------------------------------------
        print("\n[4] payload size sweep (put + get, one item at a time)")
        for pad in (0, 1_000, 16_000, 256_000):
            m = make_msg(0, pad)
            n = max(50, N // (1 + pad // 4000))
            s = timed(lambda: (qa.put(m), qa.get_nowait()), n)
            mb_s = len(m) * n / sum(s) / 1e6
            print(f"    {len(m):>8} B  {stats_us(s)}  ~{mb_s:.1f} MB/s")

        # 5. first call on a new thread -------------------------------------
        print("\n[5] first queue call on a NEW thread (opens + authenticates a socket)")
        samples = []
        def one():
            t0 = time.perf_counter()
            qa.qsize()
            samples.append(time.perf_counter() - t0)
        for _ in range(min(100, N)):
            th = threading.Thread(target=one)
            th.start(); th.join()
        print("    first call ", stats_us(samples))
        print("    -> if LabVIEW calls Python from changing threads, each new thread pays this")

        # 6 + 7. echo worker tests ---------------------------------------
        if not args.skip_echo:
            ready = multiprocessing.Event()
            w = multiprocessing.Process(target=echo_worker,
                                        args=(args.ip, args.port, args.key,
                                              args.q_a, args.q_b, ready))
            w.start()
            if not ready.wait(15):
                raise SystemExit("echo worker did not start")
            drain(qa); drain(qb)

            print("\n[6] request -> reply latency through a worker process (ping-pong)")
            def ping():
                qa.put(msg)
                qb.get(timeout=5)
            print("    raw proxies", stats_us(timed(ping, N)))
            def ping_lv():
                P.Add_data(c, args.q_a, msg, 1.0)
                P.Get_data(c, args.q_b, 5.0)
            print("    LV wrappers", stats_us(timed(ping_lv, N)))

            print("\n[7] burst throughput: send N, then receive N")
            t0 = time.perf_counter()
            for i in range(N):
                qa.put(msg)
            t_send = time.perf_counter() - t0
            for i in range(N):
                qb.get(timeout=10)
            t_all = time.perf_counter() - t0
            print(f"    send {N/t_send:8.0f} msg/s   end-to-end {N/t_all:8.0f} msg/s "
                  f"({t_all*1000:.0f} ms total)")

            print("\n    pipelined: sender thread + receiver thread at the same time")
            def sender():
                for i in range(N):
                    qa.put(msg)
            def receiver():
                for i in range(N):
                    qb.get(timeout=10)
            t0 = time.perf_counter()
            ts, tr = threading.Thread(target=sender), threading.Thread(target=receiver)
            ts.start(); tr.start(); ts.join(); tr.join()
            t_all = time.perf_counter() - t0
            print(f"    end-to-end {N/t_all:8.0f} msg/s ({t_all*1000:.0f} ms total)")

            qa.put(STOP)
            w.join(10)
            if w.is_alive():
                w.terminate()

        drain(qa); drain(qb)
        c.disconnect()
    finally:
        if server is not None:
            terminate_server(server)
            print("\nprivate server stopped")


if __name__ == "__main__":
    main()
