# Labview Python Queues v2.0

Version 2 grows the original two-queue bridge into a shared service with 10 queues. Several Python apps can now work with one LabVIEW app, and the queues stay alive when an app closes.

> [!IMPORTANT]
> Version 2 is not compatible with version 1. Update the LabVIEW and Python code together, and see [Upgrading from version 1](#upgrading-from-version-1).

## What's new

- **Repo name Change**, to avoid confusion with other plugins called "python-bridge-for-labview" this project/repo has been renamed "Labview-Python-Queues"
- **10 shared queues**, up from 2, so you can give each Python service its own queue.
- **A background queue service.** The first Python app starts it, other apps join it, and it keeps running when they close. Apps can restart without losing waiting messages.
- **Python logs in LabVIEW.** The new `SharedLog` shows log messages in the Python terminal and sends them to LabVIEW.
- **A standard message format.** Every message carries its sender, type, time and references, so a reply can be matched to its request.
- **New LabVIEW tools.** The `pytools` library builds messages in this format, and `initialise.vi` opens the Python session.
- **Clearer errors.** Every queue call returns a success flag, an error code and a message.
- **New examples:**
  - Example 5: two Python apps share the work and send their logs to LabVIEW.
  - Example 6: three Python services, each on its own queue.
- **New scripts** in `code\python_app`:
  - `stop_server.cmd` stops the background service.
  - `bench_mark.cmd` measures speed on your computer.
  - `run_tests.cmd` runs the automated tests.

## More reliable

- A badly formed message is logged and skipped, and the Python app carries on.
- LabVIEW can reconnect after the service restarts, without disconnecting first.
- Connecting to a server that doesn't answer stops after 5 seconds.
- Disconnecting is immediate, even if the service has already stopped.
- A wrong password or an invalid queue number gives a clear error.
- Logs can fill only 80% of a queue, which leaves room for replies.
- If LabVIEW stops reading, the Python app drops the reply after 1 second and keeps running.

## Upgrading from version 1

The In and Out queues have swapped numbers, so check every queue number in your VIs.

| | Version 1 | Version 2 |
|---|---|---|
| LabVIEW to Python | Queue 0 | Queue 1 |
| Python to LabVIEW | Queue 1 | Queue 0 |
| Port | 50000 | 5969 |
| Message | `{"double": 1.0}` | `{"meta": {"xref": "", ...}, "data": {"msg": 1.0}}` |
| Python class | `Lbv_Global_Que` | `LabVIEWQueueClient` |
| `ObjInitialize` | Takes the ip, port and password, and connects | Takes nothing; call `Connect` next |
| Queue size function | `Q_size` | `Size` |
| Function results | JSON string | `(ok, err_code, err_msg, payload)` |
| When the Python app closes | Queues are destroyed | Queues keep running |
| Code folder | `code_basic` | `code` |
| LabVIEW project | `python_labview_bridge.lvproj` | `labview_python_queues.lvproj` |

Examples 2 and 3 have been removed.

## Good to know

- **Old messages stay in the queues.** Flush the queue, or run `stop_server.cmd`, for a clean start.
- **New settings need a fresh service.** Run `stop_server.cmd` before changing the password or port. A new queue size takes effect once the service has been stopped and started again.
- **The examples accept connections from the same computer only.** The README explains how to use them over a network.
- **Change the example password before using a network.** Anyone who can reach the port and knows the password can run code on the computer hosting the queues.
- **Replies can still be lost** if nothing reads the queue and it fills up. The examples hold 1,000 messages per queue.

## Requirements

- Windows 11
- LabVIEW 2022, 32-bit
- Python 3.9, 32-bit, for LabVIEW. Your Python app can use the same version or a newer one.

The Python code is tested on Python 3.9 and 3.13.

## Getting started

1. Download the source code below and unzip it.
2. Double-click `code\python_app\ex1_run_app.cmd`.
3. Open `code\labview_app\labview_python_queues.lvproj`, then run `ex1_call_collect.vi`.
