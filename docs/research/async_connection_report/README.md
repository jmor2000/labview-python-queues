# Connecting LabVIEW to Python asynchronously

2 January 2027 · Claud Code

## Recommendation

Yes, there is a better way: connect LabVIEW straight to the Python app over TCP, using LabVIEW's built-in TCP functions and JSON messages. This removes the Python Node, and with it the Python 3.9 install on the LabVIEW side.

## Where the current design is limited

The queues are asynchronous, but LabVIEW reaches them through the Python Node, which is an ordinary function call. LabVIEW calls Python, Python calls the queue server, and the Python app collects the message from there.

- **Waiting holds up the call.** NI's [Python Node page](https://www.ni.com/docs/en-US/bundle/labview-api-ref/page/functions/python-node.html) lists no timeout or asynchronous setting, so a VI waits until the Python function returns.
- **Sending and receiving may block each other.** Nodes that share a session run in [the same process](https://www.ni.com/docs/en-US/bundle/labview-api-ref/page/functions/open-python-session.html). Whether one waiting call delays another is not stated there and needs a test in LabVIEW.
- **Python versions are tied to LabVIEW.** LabVIEW 2022 [supports Python 3.6 to 3.9](https://www.ni.com/docs/en-US/bundle/labview-api-ref/page/functions/open-python-session.html), and the 2025 Q1 release supports 3.9 to 3.12.
- **It cannot run on real-time targets.** The Python Node is [not supported](https://www.ni.com/docs/en-US/bundle/labview-api-ref/page/functions/python-node.html) on real-time or FPGA hardware.
- **Network use carries a security risk.** The queue server uses Python's pickle format, so anyone with the password could run code on that computer.

## Options compared

Direct TCP is the best fit because it needs nothing extra installed in LabVIEW and gives the VI real control over waiting.

| Option | Extra LabVIEW install | Main advantage | Main drawback | Best for |
| --- | --- | --- | --- | --- |
| **Direct TCP + JSON** | None | [Built-in timeouts](https://www.ni.com/docs/en-US/bundle/labview-api-ref/page/functions/tcp-read.html); works with any Python version | You write the reconnect and message handling | This project |
| **Current queue server** | Python 3.6 to 3.9 for LabVIEW 2022 | Already built; messages survive an app restart | Depends on the Python Node | Simple request and reply |
| [**gRPC**](https://github.com/ni/grpc-labview) | NI's open-source library | Defined message types; streaming examples | README says it is not complete and not covered by NI Technical Support | Larger systems with many services |
| [**MQTT**](https://www.vipm.io/package/labview_open_source_project_lib_mqtt_client) | Open-source client, plus a broker to run | One message can reach many receivers | Latest listed release is May 2022 | Many devices or computers |
| [**ZeroMQ**](https://vipm.io/package/labview-zmq) | Open-source library | Handles queuing and reconnecting | Latest listed release is November 2021; [in maintenance mode](https://labview-zmq.sourceforge.io/index.html@faq.html) | Teams already using it |

## Speed on this PC

A direct TCP connection was about 5 times faster per request than the queue server, and 7 times faster in a steady stream.

| Measure | Queue server (today) | Direct TCP |
| --- | --- | --- |
| Typical round trip | 0.18 ms | 0.035 ms |
| Slowest 1% of round trips | over 0.31 ms | over 0.10 ms |
| Steady stream | 7,300 messages/s | 50,800 messages/s |

Each test sent 3,000 JSON messages of the size the examples use. The client was 32-bit Python 3.9, standing in for LabVIEW, and the worker was Python 3.13. LabVIEW's own overhead is not included, so expect slower totals in a VI.

Both are fast enough for most test and measurement work. Speed alone is not a reason to change.

## Proposed version 3

One TCP connection carries everything, and a slow reply never stops LabVIEW from sending the next request.

![LabVIEW's send loop passes requests to a Python TCP server, which routes them to services 1, 2 and 3. Replies and logs return to a separate receive loop.](proposed_version_3.png)

*Proposed version 3: one TCP connection, two LabVIEW loops*

Each message is a 4-byte length followed by the same JSON used today. NI describes [a length header](https://www.ni.com/docs/en-US/bundle/labview-api-ref/page/functions/tcp-read.html) as the most flexible way to handle messages of varying size. The existing `xref` field still matches each reply to its request.

### Suggested steps

1. Build a Python TCP server with `asyncio`, which is included with Python.
2. Make four LabVIEW VIs: connect, send, receive and disconnect.
3. Convert example 1 and compare its speed with the current version in LabVIEW.
4. Add reconnecting, a password check and a limit on message size.
5. Convert examples 5 and 6, routing by service name instead of queue number.
6. Keep version 2 available until all three examples work.

Two things need designing that the queue server handles today. Messages waiting when the Python app stops would be lost unless they are stored. Sharing the connection between separate Python apps also needs a small always-on server.

## Not yet tested

- Nothing here was run in LabVIEW. The speed figures compare Python programs only.
- gRPC, MQTT and ZeroMQ were compared from their published pages, not installed or timed.
- The pages do not state whether these libraries have been tested with LabVIEW 2022.

## Sources

- NI: [Python Node](https://www.ni.com/docs/en-US/bundle/labview-api-ref/page/functions/python-node.html), [Open Python Session](https://www.ni.com/docs/en-US/bundle/labview-api-ref/page/functions/open-python-session.html), [TCP Read](https://www.ni.com/docs/en-US/bundle/labview-api-ref/page/functions/tcp-read.html)
- gRPC: [NI's repository](https://github.com/ni/grpc-labview)
- MQTT: [client package](https://www.vipm.io/package/labview_open_source_project_lib_mqtt_client)
- ZeroMQ: [LabVIEW package](https://vipm.io/package/labview-zmq), [project FAQ](https://labview-zmq.sourceforge.io/index.html@faq.html)
- Python: [multiprocessing](https://docs.python.org/3/library/multiprocessing.html), including its warning about unpickling data
