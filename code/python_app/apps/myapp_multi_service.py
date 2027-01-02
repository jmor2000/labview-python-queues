import queue, json, logging
from modules.pyQlaunch import connect_or_start
from modules.pyQserver import SharedLog, gen_meta_template
from modules.pyQaccess import LabVIEWQueueClient
import sys, traceback


def handle_message(raw_data, labview_log: SharedLog, inc_val: int):
    """
    Process one message from LabVIEW. Returns (reply, xref): the reply string
    to send back and LabVIEW's reference, or (None, xref) if the message was
    bad (it is logged and skipped; the app keeps running).

    Messages in both directions use the same envelope as the log messages:
        {"meta": {"id", "type", "subtype", "ts", "iref", "xref"},
         "data": {"msg": <value>}}
    """
    # A. Read DATA -----------------------------------------------------
    try:
        envelope = json.loads(raw_data)
        imeta = envelope['meta']
        idata = envelope['data']
        xref = imeta['xref']
        ivalue = idata['msg']
    except json.JSONDecodeError:
        labview_log.error(f"Received malformed data: {raw_data}")
        return None, ""
    except (KeyError, TypeError):
        labview_log.error(f"Message needs meta.xref and data.msg: {raw_data}")
        return None, ""

    # B. Process Data --------------------------------------------------
    # convert msg val to float
    # note: this value can be anything you want, for example another JSON
    try:
        val = float(ivalue)
    except (TypeError, ValueError):
        labview_log.error(f"'msg' is not a number: {ivalue!r}", iref="step-b", xref=xref)
        return None, xref
    # log the action
    # debug level: skipped at the default INFO level, so a normal request
    # costs no extra queue traffic. Use log_level DEBUG to see it again.

    # C. Log success --------------------------------------------------
    labview_log.info(f'Processing: {val} * {inc_val}', iref="step-b", xref=xref)
    
    # note: I am updating the send data JSON with a new value
    newval = val * inc_val

    # C. Return data ---------------------------------------------------
    meta_msg = gen_meta_template(timestamp=True)
    meta_msg['id']   = labview_log.name   # which app answered (e.g. "Apple")
    meta_msg['type'] = "data"
    meta_msg['iref'] = "Calc"
    meta_msg['xref'] = xref               # echo LabVIEW's reference back
    data_msg = {"msg": newval}
    return json.dumps({"meta": meta_msg, "data": data_msg}), xref  


def main(app_name:str,que_id:int,log_level=logging.INFO, inc_val=10):
    # Configuration - In a real project, these could come from a .env file
    CONFIG = {
        "auth": 'abracadabra',
        "ip": "localhost",
        "port": 5969,
        "max_size": 1000,
        "connect_timeout": 10.0,   # seconds to wait for a freshly started server
        "put_timeout": 1.0,        # seconds to wait for room in q_out before dropping a reply
        "in_qid" : que_id,
        "out_qid" : 0,
        "log_qid" : 0,             # queue for log messages; set to e.g. 9 to keep
                                   # logs out of the reply queue (LabVIEW must then
                                   # read logs from that queue)
        "log_level": log_level, # logging.DEBUG also sends a line per message
    }
    # 1. Connect Client (starts the shared server if there is none) ---
    client = LabVIEWQueueClient()
    if not connect_or_start(client, CONFIG["ip"], CONFIG["port"], CONFIG["auth"],
                            CONFIG["out_qid"], CONFIG["max_size"],
                            wait_s=CONFIG["connect_timeout"]):
        return

    q_in  = client.qbuffer[CONFIG["in_qid"]]
    q_out = client.queue_out

    # Feature to share python logs with your labview app
    q_log = client.qbuffer[CONFIG["log_qid"]]
    labview_log = SharedLog(app_name, q_log, level=CONFIG["log_level"])
    labview_log.info("System ready. Waiting for LabVIEW data...")

    # 2. Processing Loop -----------------------------------------
    dropped_replies = 0
    while True:
        try:
            try:
                raw_data = q_in.get(timeout=0.1)
            except queue.Empty:
                # No data received within timeout, just loop again
                continue

            reply, xref = handle_message(raw_data, labview_log,inc_val)
            if reply is not None:
                try:
                    q_out.put(reply, timeout=CONFIG["put_timeout"])
                except queue.Full:
                    # LabVIEW isn't reading q_out. Drop this reply rather
                    # than freezing the loop; keep serving new requests.
                    dropped_replies += 1
                    labview_log.warning(
                        f"Output queue full, reply dropped ({dropped_replies} so far)",
                        iref="step-c", xref=xref)



            # no sleep needed: q_in.get(timeout=0.1) already waits when idle

        except KeyboardInterrupt:
            # Ctrl+C may have interrupted a queue call mid-flight; start a
            # clean socket so this last log line isn't mismatched.
            client.reset_connection()
            labview_log.warning('loop ending...', iref=app_name)
            break
        except Exception:
            # Queue / connection failure: nothing more this app can do.
            labview_log.error("❌ Error in loop", iref=app_name)
            print(traceback.format_exc())
            break
    #<<<-----Processing Loop END
    client.disconnect()
    print("end.")

def parse_args(argv):
    """
    Every argument is optional:
        py myapp_multi_service.py <app name> <debug|info> <queue id> <multiplier>
    """
    app_name  = argv[1] if len(argv) > 1 else "Your_Service_1"
    log_level = logging.DEBUG if len(argv) > 2 and argv[2] == "debug" else logging.INFO
    que_id    = int(argv[3]) if len(argv) > 3 else 1
    inc_val   = int(argv[4]) if len(argv) > 4 else 10
    return app_name, log_level, que_id, inc_val

if __name__ == "__main__":
    app_name, log_level, que_id, inc_val = parse_args(sys.argv)
    print(app_name,"-",log_level,que_id,inc_val)
    main(app_name, que_id, log_level, inc_val)
