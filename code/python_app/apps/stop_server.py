"""
Stops the background queue server. Messages still in its queues are lost.

    py stop_server.py
    py stop_server.py --ip localhost --port 5969 --key abracadabra

The defaults match CONFIG in the example apps; change them together.
"""
import argparse, sys
from modules.pyQlaunch import stop_server

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Stop the background queue server")
    ap.add_argument("--ip", default="localhost")
    ap.add_argument("--port", type=int, default=5969)
    ap.add_argument("--key", default="abracadabra")
    args = ap.parse_args()

    ok, message = stop_server(args.ip, args.port, args.key)
    print(message)
    sys.exit(0 if ok else 1)
