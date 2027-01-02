# LabVIEW Python Queues

![LabVIEW Python Queues: messages travel between LabVIEW and Python through queues](docs/images/banner2.jpeg)

Connect a running LabVIEW app to a running Python app, and send messages both ways while both keep working.

Use it to add Python's packages and AI tools to your LabVIEW projects. It's free and open source, and there are no extra Python packages to install.

Brought to you by [Awaken IoT](https://awakeniot.com/). 

> [!NOTE]
Using version 1? Read [upgrade notes](RELEASE_NOTES.md#upgrading-from-version-1).

## What you need

| | Tested with | Get it |
|---|---|---|
| Windows | Windows 11 | |
| LabVIEW | 2022, 32-bit | [Full edition](https://www.ni.com/en/support/downloads/software-products/download.labview.html), or the free [Community edition](https://www.ni.com/en/support/downloads/software-products/download.labview-community.html) for non-commercial use |
| Python | 3.9, 32-bit | [Python 3.9.13](https://www.python.org/downloads/release/python-3913/): choose "Windows installer (32-bit)" |

> [!IMPORTANT]
> **Python must match your LabVIEW.** 32-bit LabVIEW needs 32-bit Python, and 64-bit LabVIEW needs 64-bit Python. To check yours, open **Help > About LabVIEW**.
>
> Using another LabVIEW version? See which [Python versions it supports](https://www.ni.com/en/support/documentation/supplemental/18/installing-python-for-calling-python-code.html).

One Python installation is enough to get started.

## Run your first example

**1. Download the project.** 
- On GitHub, choose **Code > Download ZIP**, then unzip it.

**2. Start the Python app.** 
- Open `code\python_app` and double-click `ex1_run_app.cmd`.
- Wait for this message, and leave the window open:

```
System ready. Waiting for LabVIEW data...
```

**3. Open the LabVIEW project.** 
- Open `code\labview_app` and double-click `labview_python_queues.lvproj`.
-  In the project, open `ex1_call_collect.vi`.

**4. Run the VI.** 
- Set **Python Version** to 3.9, then click **Run**.

**It works if each number you send comes back with 10 added.** 
- For example, send 2 and you get 12.
- The ex1_call_collect.vi should display 2 sine waves, 1 sent, and 1 returned (+10)

If something goes wrong, see [Troubleshooting](#troubleshooting). 
You can also watch a [short demo](docs/images/demo_basic.gif) (14 MB). 
It shows version 1, so some file names differ.

## How it works

LabVIEW and Python don't talk to each other directly. A small **queue server** sits between them and holds messages until the other side is ready.

![Your Python app and your LabVIEW app each exchange messages with the queue server between them](docs/images/diagram_code_basic.png)

| Direction | Queue in example 1 | Name in the diagram |
|---|---|---|
| LabVIEW to Python | 1 | Data Queue IN |
| Python to LabVIEW | 0 | Data Queue OUT |

There are 10 queues, numbered 0 to 9, and each holds up to 1,000 messages in the examples.

The first Python app you run starts the queue server. **It keeps running in the background when you close the app**, so either side can restart without losing waiting messages. To stop it and clear every queue, double-click `stop_server.cmd`.

### What a message looks like

Messages are text in JSON format. This one sends the number 2 to Python:

```json
{
  "meta": {"id": "my_vi", "type": "data", "subtype": "", "ts": "", "iref": "", "xref": "request_1"},
  "data": {"msg": 2}
}
```

- **`msg`** is your data.
- **`xref`** is your own reference. Python sends it back with the reply, so you can match the two.
- **`type`** tells you what arrived: `data` for a reply, or `log` for a Python log message.
- **`id`** is the name of the sender.

In LabVIEW, `wrap_pyq_data_msg.vi` builds this for you.

## Make it your own

**In Python:** make a copy of `code\python_app\apps\myapp.py` and find the function `handle_message`. This line does the work, so replace it with your own code:

```python
newval = val + 10.0
```

To run your copy, make a copy of `ex1_run_app.cmd` too and change the file name inside it. Restart the app after each change: press **Ctrl+C** in its window, then run it again.

**In LabVIEW:** start from `ex1_call_collect.vi`, which uses these VIs from the `pylabview` folder:

| VI | What it does |
|---|---|
| `initialise.vi` | Starts Python inside LabVIEW |
| `connect.vi` | Connects to the queue server |
| `enque.vi` | Sends a message |
| `deque.vi` | Collects a message |
| `count.vi` | Counts the messages waiting in a queue |
| `flush.vi` | Empties a queue |
| `disconnect.vi` | Disconnects from the queue server |

## More examples

Start all the `.cmd` files for an example before you run its VI. Close any other example apps first, because they use the same queues. Examples 2 to 4 are no longer included.

![Three Python apps share one queue server with a LabVIEW app. Each app has its own queue for requests, and all replies return on queue 0](docs/images/diagram_code_adv.png)

### Example 5: two apps share the work

Two copies of the same Python app, Apple and Banana, both read from queue 1. Whichever is free first takes the next message. Their replies and log messages both arrive in LabVIEW on queue 0.

Run `ex5_sharedlog_appA.cmd` and `ex5_sharedlog_appB.cmd`, then `ex5_sharedlog.vi`.

### Example 6: three different services

Three Python apps each do a different job. LabVIEW picks one by choosing its queue, and all replies and logs arrive on queue 0.

| App | Queue | What it does |
|---|---|---|
| PINAPPLE | 1 | Multiplies by 10 |
| COCONUT | 2 | Multiplies by 20 |
| MANGO | 3 | Multiplies by 30 |

Run `ex6_multi_service_1.cmd`, `ex6_multi_service_2.cmd` and `ex6_multi_service_3.cmd`, then `ex6_multi_service.vi`.

## Troubleshooting

| What you see | What to do |
|---|---|
| `'py' is not recognized` | Install Python from [python.org](https://www.python.org/downloads/release/python-3913/), and keep the "py launcher" option ticked. |
| LabVIEW reports an error when it starts Python | Check that Python matches your LabVIEW (32-bit or 64-bit), and that **Python Version** in the VI matches the version you installed. |
| LabVIEW can't find `PythonVersionsEnum.ctl` or `ToPythonVersionString.vi` | Browse to `examples\Connectivity\Python\support` in your own LabVIEW folder. The project expects 32-bit LabVIEW 2022. |
| `Connection failed: [WinError 10061]` once, when a Python app starts | Nothing to fix. No queue server was running yet, so the app starts one. |
| LabVIEW can't connect | Start the Python app first and wait for "System ready". |
| "already running ... with a different password" | Stop the old queue server with `stop_server.cmd`. It must use that server's password, as explained below. |
| Old or unexpected messages arrive | Close the example apps and run `stop_server.cmd`, then start again. |
| Replies go missing | Queue 0 may be full. Make sure your VI keeps reading it. |

Still stuck? [Open an issue on GitHub](https://github.com/jmor2000/labview-python-queues/issues). Include your LabVIEW and Python versions, and the error message.

## Changing the password or using a network

The examples only accept connections from the same computer.

> [!CAUTION]
> Anyone who can reach the queue server and knows the password can run code on that computer. Change the example password before using a network, and only use a network you trust.

1. Close your apps and run `stop_server.cmd`. Do this first, while it still has the old password.
2. In your Python app, find `CONFIG`. Change `auth` (the password), and set `ip` to the network address of the computer running Python. Don't use `0.0.0.0`.
3. Enter the same password and address in your VI.
4. Update the defaults in `code\python_app\apps\stop_server.py` to match.
5. Allow the port through the firewall on the Python computer. The examples use port 5969.

## Going further

- **Use a newer Python for your app.** LabVIEW can stay on Python 3.9 while your Python app uses a newer version. The Python code is tested on 3.9 and 3.13. The `.cmd` files use the newest version installed.
- **Measure the speed** on your computer with `bench_mark.cmd`.
- **Check your changes** to the Python code with `run_tests.cmd`.
- **See what changed** in the [release notes](RELEASE_NOTES.md).

## Licence and author

Free to use under the [MIT licence](LICENSE).

Built by [Jeff Morgan](https://www.linkedin.com/in/jeffrmorgan/) at [Awaken IoT](https://awakeniot.com/). If you're interested in tools like this, follow us on [LinkedIn](https://www.linkedin.com/company/awakeniot).
