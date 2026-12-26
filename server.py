#!/usr/bin/env python3
"""Live, read-only OBD-II dashboard. Run: python3 server.py  (or --replay for recorded data)."""
import argparse
import glob
import json
import re
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import catalog

HERE = Path(__file__).resolve().parent
PORT_GLOB = "/dev/serial/by-id/usb-*vLinker_FS*"
MODULES = {"7E0": "7E8", "726": "72E"}

# Every byte sent to the adapter must match this. Only read services are listed: there is no way
# to clear codes (04), control outputs (08/2F/31), open sessions (10/27) or write data (2E).
# An odd trailing digit is the ELM327 frame count: the adapter returns after that many frames
# instead of waiting for its timeout. It is never sent to the vehicle.
ALLOWED = re.compile(
    r"AT(D|E0|L0|S0|H1|M0|TP0|RV|I|SH(7E0|726)|CRA(7E8|72E))|STDI|STI"
    r"|01([0-9A-F]{2}){1,6}[1-9]?|0[37]|0A|0[69][0-9A-F]{2}[1-9]?|22[0-9A-F]{4}[1-9]?"
)

INTERVAL = {"fast": 0.0, "medium": 2.5, "slow": 20.0, "once": 600.0}
PRIORITY = {"22:7E0:1E12": 0.5, "22:7E0:0415": 1.0, "22:7E0:1E14": 1.0, "22:7E0:1E16": 1.0}
CYCLE_SECONDS = 0.18         # after the fast pass, fill the rest of this time with slower requests
SILENT_SECONDS = 4
HISTORY_SECONDS = 300
HISTORY_STEP = 0.5


class AdapterGone(Exception):
    pass


class VehicleSilent(Exception):
    pass


def check_allowed(cmd):
    if not ALLOWED.fullmatch(cmd):
        raise PermissionError(f"blocked non-read-only command: {cmd!r}")


class SerialLink:
    replay = False

    def __init__(self, path=None):
        import serial
        self.errors = (serial.SerialException, OSError)
        path = path or next(iter(sorted(glob.glob(PORT_GLOB))), None)
        if not path:
            raise AdapterGone("vLinker FS not found on USB")
        try:
            self.ser = serial.Serial(path, 115200, timeout=0.05, exclusive=True)
        except self.errors as e:
            raise AdapterGone(f"cannot open the adapter: {e}") from e

    def send(self, cmd, timeout=4.0):
        check_allowed(cmd)
        try:
            self.ser.reset_input_buffer()
            self.ser.write(cmd.encode("ascii") + b"\r")
            buf, end = b"", time.monotonic() + timeout
            while time.monotonic() < end:
                buf += self.ser.read(self.ser.in_waiting or 1)
                if b">" in buf:
                    break
            else:
                raise AdapterGone(f"no reply from the adapter to {cmd}")
        except self.errors as e:
            raise AdapterGone(f"adapter disconnected: {e}") from e
        text = buf.split(b">")[0].decode("ascii", "replace").replace("\x00", "")
        return [x.strip() for x in text.split("\r") if x.strip() and x.strip() != cmd]

    def close(self):
        try:
            self.ser.close()
        except self.errors:
            pass


class ReplayLink:
    """Answers from the recorded captures. The values are real but frozen."""
    replay = True

    def __init__(self, files=("fixture.json", "fixture_drive.json")):
        self.data, self.header = {}, "7E0"
        for name in files:
            for r in json.loads((HERE / name).read_text()):
                self.data[r["header"], r["req"]] = r["lines"]

    def send(self, cmd, timeout=4.0):
        check_allowed(cmd)
        time.sleep(0.02)
        if cmd.startswith("ATSH"):
            self.header = cmd[4:]
        if cmd == "ATRV":
            return ["14.7V"]
        if cmd == "STDI":
            return ["vLinker FS r2"]
        if cmd.startswith(("AT", "ST")):
            return ["OK"]
        if (self.header, cmd) in self.data:
            return self.data[self.header, cmd]
        if len(cmd) % 2:                      # drop the frame count
            return self.send(cmd[:-1])
        if cmd.startswith("01") and len(cmd) > 4:
            body = b""
            for i in range(2, len(cmd), 2):
                one = catalog.reassemble(self.data.get((self.header, "01" + cmd[i:i + 2]), []))
                body += one.get("7E8", b"\x41")[1:]
            return self._frames(b"\x41" + body)
        return ["NO DATA"]

    @staticmethod
    def _frames(p):
        if len(p) < 8:
            return ["7E8" + (bytes([len(p)]) + p).hex().upper()]
        out = ["7E8" + (bytes([0x10 | len(p) >> 8, len(p) & 255]) + p[:6]).hex().upper()]
        for n, i in enumerate(range(6, len(p), 7), 1):
            out.append("7E8" + (bytes([0x20 | n % 16]) + p[i:i + 7].ljust(7, b"\0")).hex().upper())
        return out

    def close(self):
        pass


class Store:
    """Latest readings plus a short history, shared by the poller and the web clients."""

    def __init__(self):
        self.cond = threading.Condition()
        self.readings, self.history = {}, {}
        self.version = 0
        self.status = {"state": "starting", "detail": "", "adapter": "", "voltage": None,
                       "replay": False, "rate": 0.0, "answered": 0, "requests": 0}

    def set_status(self, **kw):
        with self.cond:
            self.status.update(kw)
            self.version += 1
            self.cond.notify_all()

    def update(self, rows, tier, period):
        now = time.time()
        with self.cond:
            self.version += 1
            for r in rows:
                self.readings[r["id"]] = {**r, "t": now, "period": period, "tier": tier, "v": self.version}
                if r["kind"] == "number" and isinstance(r["value"], (int, float)):
                    h = self.history.setdefault(r["id"], deque())
                    if not h or now - h[-1][0] >= HISTORY_STEP:
                        h.append((round(now, 2), r["value"]))
                    while h and now - h[0][0] > HISTORY_SECONDS:
                        h.popleft()
            self.cond.notify_all()

    def since(self, version, with_history=False):
        with self.cond:
            msg = {"now": time.time(), "status": dict(self.status),
                   "readings": [r for r in self.readings.values() if r["v"] > version]}
            if with_history:
                msg["groups"] = catalog.GROUPS
                msg["history"] = {k: list(v) for k, v in self.history.items()}
            return self.version, msg


class Job:
    def __init__(self, tier, header, reqs):
        self.tier, self.header, self.reqs = tier, header, reqs
        self.due, self.fails, self.frames = 0.0, 0, 0
        self.interval = PRIORITY.get(reqs[0]["key"], INTERVAL[tier])

    @property
    def command(self):
        req = self.reqs[0]["req"] + "".join(r["req"][2:] for r in self.reqs[1:])
        return f"{req}{self.frames}" if 0 < self.frames < 10 and len(req) > 2 else req

    def urgency(self, now):
        """Never-read items first, then whichever is latest relative to its own interval."""
        return (self.due == 0, (now - self.due) / self.interval)


def build_jobs():
    jobs, batch = [], {}
    for r in catalog.REQUESTS:
        if r["header"] not in MODULES:
            raise ValueError(f"unexpected module {r['header']}")
        check_allowed(r["req"])
        if r["req"].startswith("01") and r["tier"] != "once":
            batch.setdefault(r["tier"], []).append(r)
        else:
            jobs.append(Job(r["tier"], r["header"], [r]))
    for tier, rs in batch.items():
        jobs += [Job(tier, "7E0", rs[i:i + 6]) for i in range(0, len(rs), 6)]
    return jobs


class Poller(threading.Thread):
    def __init__(self, store, make_link):
        super().__init__(daemon=True)
        self.store, self.make_link = store, make_link
        self.stop = threading.Event()

    def run(self):
        silent_since = None
        while not self.stop.is_set():
            link = None
            try:
                link = self.make_link()
                self.connect(link)
                silent_since = None
                self.poll(link)
            except AdapterGone as e:
                self.store.set_status(state="no_adapter", detail=str(e), rate=0.0, voltage=None)
                self.stop.wait(3)
            except VehicleSilent as e:
                # Back off so repeated queries do not keep the vehicle's modules awake.
                silent_since = silent_since or time.monotonic()
                wait = 15 if time.monotonic() - silent_since < 600 else 120
                self.store.set_status(state="no_vehicle", rate=0.0,
                                      detail=f"{e}. Next try in {wait} s")
                self.close(link)
                link = None
                self.stop.wait(wait)
            except Exception as e:  # keep the page alive and say what broke
                self.store.set_status(state="error", detail=f"{type(e).__name__}: {e}", rate=0.0)
                self.stop.wait(5)
            finally:
                self.close(link)

    @staticmethod
    def close(link):
        if link:
            link.close()

    @staticmethod
    def configure(link, cmd):
        """A refused setting could send later requests to the wrong module, so start over."""
        if "OK" not in link.send(cmd):
            raise AdapterGone(f"the adapter refused {cmd}")

    def voltage(self, link):
        m = re.search(r"(\d+\.\d+)V", " ".join(link.send("ATRV")))
        self.store.set_status(voltage=float(m[1]) if m else None)

    def connect(self, link):
        self.store.set_status(state="connecting", detail="Looking for the vehicle", replay=link.replay)
        for c in ("ATD", "ATE0", "ATL0", "ATS0", "ATH1", "ATM0", "ATTP0"):
            self.configure(link, c)
        self.store.set_status(adapter=" ".join(link.send("STDI")))
        self.voltage(link)
        self.select(link, "7E0")
        if b"\x41" != catalog.reassemble(link.send("0100", 30)).get("7E8", b"")[:1]:
            raise VehicleSilent("The adapter works, but the vehicle is not answering (ignition off?)")
        self.store.set_status(state="live", detail="")

    def select(self, link, header):
        self.configure(link, "ATSH" + header)
        self.configure(link, "ATCRA" + MODULES[header])
        self.header = header

    def poll(self, link):
        jobs = build_jobs()
        fast = [j for j in jobs if j.tier == "fast"]
        other = [j for j in jobs if j.tier != "fast"]
        passes, volt_due = deque(), 0.0
        self.last_reply = time.monotonic()
        while not self.stop.is_set():
            start = time.monotonic()
            for j in fast:
                if j in jobs and j.due <= start:
                    self.run_job(link, j, jobs)
            due = sorted((j for j in other if j.due <= start), key=lambda j: j.urgency(start), reverse=True)
            # Stay on the current module where possible: switching costs two extra commands.
            pick = due[:1] + [j for j in due[1:] if j.header == due[0].header]
            for n, j in enumerate(pick):
                if n and time.monotonic() - start > CYCLE_SECONDS:
                    break
                self.run_job(link, j, jobs)
            if time.monotonic() - self.last_reply > SILENT_SECONDS:
                raise VehicleSilent("The vehicle stopped answering")
            if time.monotonic() - start < 0.01:            # nothing was due: do not spin
                self.stop.wait(0.05)
            if len(jobs) != len(fast) + len(other):       # a batch was split up
                fast = [j for j in jobs if j.tier == "fast"]
                other = [j for j in jobs if j.tier != "fast"]
            passes.append(start)
            while passes and start - passes[0] > 5:
                passes.popleft()
            if start >= volt_due:
                volt_due = start + 5
                self.voltage(link)
                span = start - passes[0]
                self.store.set_status(rate=round((len(passes) - 1) / span, 1) if span else 0.0,
                                      requests=len(jobs), answered=sum(j.fails == 0 for j in jobs))

    def run_job(self, link, job, jobs):
        if job.header != self.header:
            self.select(link, job.header)
        lines = link.send(job.command)
        payload = catalog.reassemble(lines).get(MODULES[job.header], b"")
        rows, missing = [], []
        parts = catalog.split_mode01(payload) if len(job.reqs) > 1 else None
        for r in job.reqs:
            if parts is not None:
                data = parts.get(int(r["req"][2:], 16))
            else:
                data = self.strip(r["req"], payload)
            decoded = catalog.decode(r["key"], data) if data else []
            rows += decoded
            if not decoded:                    # no reply, wrong reply, or not decodable
                missing.append(r)
        interval = job.interval
        if rows:
            self.store.update(rows, job.tier, interval)
            self.last_reply = time.monotonic()
        now = time.monotonic()
        if missing:
            job.frames = 0
        if missing and len(job.reqs) > 1:
            job.fails += 1
            if job.fails >= 3:            # ask for the members of a failing batch one by one
                jobs.remove(job)
                jobs += [Job(job.tier, job.header, [r]) for r in job.reqs]
            job.due = now + interval
        elif missing:
            job.fails += 1
            job.due = now + (max(interval, 1) if job.fails < 3 else 120)
        else:
            job.fails = 0
            job.frames = len(lines)
            job.due = now + interval

    @staticmethod
    def strip(req, payload):
        """Remove the echoed service and PID bytes. None if this is not the reply to req."""
        service, ident = int(req[:2], 16), bytes.fromhex(req[2:])
        if payload[:1] != bytes([service + 0x40]):
            return None
        if service == 6:
            return payload[1:] if payload[1:2] == ident else None
        return payload[1 + len(ident):] if payload[1:1 + len(ident)] == ident else None


def make_handler(store, port):
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.headers.get("Host") not in hosts:      # blocks DNS-rebinding pages
                return self.send_error(403)
            if self.path == "/":
                return self.page()
            if self.path == "/events":
                return self.events()
            self.send_error(404)

        def page(self):
            body = (HERE / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                             "connect-src 'self'; img-src data:; base-uri 'none'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

        def events(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            version, first = 0, True
            try:
                while True:
                    version, msg = store.since(version, first)
                    first = False
                    self.wfile.write(b"data: " + json.dumps(msg).encode() + b"\n\n")
                    self.wfile.flush()
                    time.sleep(0.2)
                    with store.cond:
                        store.cond.wait_for(lambda: store.version > version, timeout=2)
            except OSError:
                pass

        def log_message(self, *args):
            pass

    return Handler


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", type=int, default=8321, help="web port (default 8321)")
    ap.add_argument("--device", help="serial device (default: find the vLinker FS)")
    ap.add_argument("--replay", action="store_true", help="show the recorded capture instead of live data")
    a = ap.parse_args()
    store = Store()
    server = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(store, a.port))
    server.daemon_threads = True
    poller = Poller(store, ReplayLink if a.replay else lambda: SerialLink(a.device))
    poller.start()
    print(f"OBD dashboard: http://localhost:{a.port}  ({'REPLAY' if a.replay else 'live'})  Ctrl+C to stop")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        poller.stop.set()
        poller.join(5)


if __name__ == "__main__":
    main()
