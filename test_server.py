"""Offline server tests. Run: python3 -m unittest test_server"""
import json
import time
import unittest

import catalog
import server

BLOCKED = ["04", "08", "0400", "10", "1003", "1101", "14FFFFFF", "190209", "2701", "2E1E1C00",
           "2F0301", "31010203", "34", "3E00", "85", "02", "0C", "22", "ATZ", "ATSP6", "ATMA",
           "ATPP00SV01", "ATSH737", "STP", "041", "0410", "010C\r04", "0104\r", "22F40C04", " 03", ""]


class FlakyLink(server.ReplayLink):
    """Replay that can be unplugged or go silent on demand."""
    mode = "ok"

    def __init__(self):
        if FlakyLink.mode == "unplugged":
            raise server.AdapterGone("not found")
        super().__init__()

    def send(self, cmd, timeout=4.0):
        if FlakyLink.mode == "unplugged":
            raise server.AdapterGone("pulled out")
        lines = super().send(cmd, timeout)
        silent = FlakyLink.mode == "silent" and not cmd.startswith(("AT", "ST"))
        return ["NO DATA"] if silent else lines


class ServerTests(unittest.TestCase):
    def test_only_read_commands_are_sent(self):
        for link in (server.ReplayLink(), server.SerialLink.__new__(server.SerialLink)):
            for cmd in BLOCKED:
                with self.subTest(cmd=cmd), self.assertRaises(PermissionError):
                    link.send(cmd)      # SerialLink has no port here, so the check must come first

    def test_every_job_command_is_allowed(self):
        for job in server.build_jobs():
            for job.frames in (0, 1, 3, 9):
                server.check_allowed(job.command)

    def test_everything_the_vehicle_answered_is_polled(self):
        polled = {(r["header"], r["req"]) for r in catalog.REQUESTS}
        skipped = {("726", "222817"), ("726", "222818")}      # inner rear tires: not fitted
        for name in ("fixture.json", "fixture_drive.json"):
            for r in json.loads((server.HERE / name).read_text()):
                payload = catalog.reassemble(r["lines"]).get(r["rx"], b"\x7f")
                if payload[0] == 0x7F or r["req"] == "010C0D05110442":
                    continue
                if (r["header"], r["req"]) not in skipped:
                    self.assertIn((r["header"], r["req"]), polled)

    def test_reply_to_another_request_is_rejected(self):
        strip = server.Poller.strip
        self.assertEqual(strip("221E1C", bytes.fromhex("621E1C00C2")), b"\x00\xc2")
        self.assertIsNone(strip("221E1C", bytes.fromhex("621E1201")))
        self.assertIsNone(strip("221E1C", bytes.fromhex("7F2231")))
        self.assertIsNone(strip("010C", b""))
        self.assertEqual(strip("03", bytes.fromhex("4300")), b"\x00")

    def run_one(self, req, lines):
        class Fixed(server.ReplayLink):
            def send(self, cmd, timeout=4.0):
                return lines
        poller = server.Poller(server.Store(), None)
        poller.header = "7E0"
        row = next(r for r in catalog.REQUESTS if r["req"] == req)
        job = server.Job(row["tier"], "7E0", [row])
        poller.run_job(Fixed(), job, [job])
        return job, poller.store

    def test_malformed_replies_count_as_failures(self):
        for lines in (["7E803410C0B"], ["7E803410C"], ["BUFFER FULL"], ["CAN ERROR"], [],
                      ["7E81009416803363500"], ["7E8037F0112"]):
            with self.subTest(lines=lines):
                job, store = self.run_one("010C", lines)
                self.assertEqual((job.fails, store.readings), (1, {}))
        job, store = self.run_one("010C", ["7E804410C0BD3"])
        self.assertEqual((job.fails, store.readings["01.0c"]["value"]), (0, 756.75))

    def test_refused_adapter_setting_is_an_error(self):
        class Refuses(server.ReplayLink):
            def send(self, cmd, timeout=4.0):
                return ["?"] if cmd.startswith("ATSH726") else super().send(cmd, timeout)
        with self.assertRaises(server.AdapterGone):
            server.Poller(server.Store(), None).select(Refuses(), "726")

    def wait(self, store, state, seconds=8):
        end = time.time() + seconds
        while time.time() < end:
            if store.status["state"] == state:
                return
            time.sleep(0.05)
        self.fail(f"expected {state}, still {store.status}")

    def test_unplug_and_silence_are_reported_then_recover(self):
        FlakyLink.mode = "ok"
        store = server.Store()
        poller = server.Poller(store, FlakyLink)
        wait = poller.stop.wait
        poller.stop.wait = lambda s: wait(0.2)      # do not sit out the real retry delays
        poller.start()
        try:
            self.wait(store, "live")
            for mode, state in (("unplugged", "no_adapter"), ("silent", "no_vehicle")):
                time.sleep(0.5)
                FlakyLink.mode = mode
                self.wait(store, state)
                before = store.readings["01.0c"]["t"]
                time.sleep(0.3)
                self.assertEqual(store.readings["01.0c"]["t"], before, "old value must not look fresh")
                FlakyLink.mode = "ok"
                self.wait(store, "live")
                time.sleep(0.5)
                self.assertGreater(store.readings["01.0c"]["t"], before)
        finally:
            poller.stop.set()
            poller.join(5)


if __name__ == "__main__":
    unittest.main()
