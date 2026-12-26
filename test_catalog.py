"""Run offline with python3 -B -m unittest test_catalog."""
import json
from pathlib import Path
import unittest

import catalog as c

ROOT = Path(__file__).parent
REQUEST = {(r["header"], r["req"]): r["key"] for r in c.REQUESTS}
SKIP = {("726", "222817"), ("726", "222818")}


def capture(filename):
    return json.loads((ROOT / filename).read_text())


def read(key, hexdata):
    return c.decode(key, bytes.fromhex(hexdata))


class TestCatalog(unittest.TestCase):
    def test_requests(self):
        self.assertEqual(len(REQUEST), len(c.REQUESTS))
        self.assertEqual(len(set(REQUEST.values())), len(REQUEST))
        for r in c.REQUESTS:
            self.assertIn(r["req"][:2], ("01", "03", "06", "07", "09", "0A", "22"))
            self.assertIn(r["tier"], ("fast", "medium", "slow", "once"))
            self.assertEqual(int(r["header"], 16)+8, int(r["rx"], 16))
        for s in capture("obdb_signals.json"):
            pair = s["header"], "22"+s["did"]
            self.assertEqual(pair in REQUEST, pair not in SKIP)
        for r in c.REQUESTS:
            if r["req"][2:] in "1E12 1E14 0318 0403 0462 0415 05B1 1E23".split():
                self.assertIn(r["tier"], ("fast", "medium"))

    def test_all_captures(self):
        owners = {}
        seen = set()
        for file in ("fixture.json", "fixture_drive.json"):
            ids = set()
            for record in capture(file):
                addr, req = record["header"], record["req"]
                pair = addr, req
                with self.subTest(file=file, pair=pair):
                    payload = c.reassemble(record["lines"]).get(record["rx"])
                    if "NO DATA" in record["lines"]:
                        self.assertIsNone(payload)
                        self.assertNotIn(pair, REQUEST)
                        continue
                    self.assertTrue(payload)
                    if payload[0] == 127:
                        self.assertEqual(payload, bytes.fromhex("7F2231"))
                        self.assertNotIn(pair, REQUEST)
                        continue
                    self.assertEqual(payload[0], int(req[:2], 16)+64)
                    if pair in SKIP:
                        self.assertNotIn(pair, REQUEST)
                        self.assertFalse(c.decode("22:726:"+req[2:], payload[3:]))
                        continue
                    if req.startswith("01"):
                        parts = c.split_mode01(payload)
                        self.assertEqual(list(parts), list(bytes.fromhex(req[2:])))
                        values = [(REQUEST[addr, f"01{p:02X}"], d) for p, d in parts.items()]
                    else:
                        ident = bytes.fromhex(req[2:])
                        self.assertTrue(payload[1:].startswith(ident))
                        values = [(REQUEST[pair], payload[1 if req.startswith("06") else 1+len(ident):])]
                    for key, data in values:
                        seen.add(key)
                        rows = c.decode(key, data)
                        self.assertTrue(rows, key)
                        self.assertEqual(len(rows), len({row["id"] for row in rows}))
                        for row in rows:
                            self.assertEqual(set(row), set("id group sub name value unit kind min max confidence status note source".split()))
                            self.assertIn(row["sub"], dict(c.GROUPS)[row["group"]])
                            self.assertIn(row["confidence"], ("standard", "verified", "unverified"))
                            self.assertEqual(owners.setdefault(row["id"], key), key)
                            ids.add(row["id"])
                            if key.startswith("22:7E0:F4"):
                                self.assertEqual(row["sub"], "Duplicate readings")
                        json.dumps(rows, allow_nan=False)
            print(file, len(ids), "distinct readings")
        self.assertEqual(seen, set(REQUEST.values()))
        print(len(owners), "distinct readings across", len(seen), "requests")

    def test_transport(self):
        first = "7E81009416803363500"
        last = "7E821000000FFEEEEEE"
        self.assertEqual(c.reassemble([first, "72e 04 62 40 28 0b ff", last]),
                         {"7E8": bytes.fromhex("416803363500000000"), "72E": bytes.fromhex("6240280B")})
        for bad in ([first], [last], [first, last.replace("821", "822"), last],
                    ["7E8034100"], ["7E80G"], ["7E81005416803363500", last]):
            self.assertFalse(c.reassemble(bad))
        frames = ["7E81076"+"00"*6]+[f"7E82{i%16:X}"+"FF"*7 for i in range(1, 17)]
        self.assertEqual(len(c.reassemble(frames)["7E8"]), 118)

    def test_standard(self):
        for key, h, want in [("01:0C","0E23",904.75), ("01:05","46",30),
                             ("01:42","3909",14.601), ("01:A6","00215851",218529.7),
                             ("01:54","FFFE",-2), ("01:15","FFFF","not ready"),
                             ("09:06","01335F2A35","335F2A35"), ("03","020123C001","P0123, U0001")]:
            self.assertEqual(read(key,h)[0]["value"], want)
        self.assertEqual([r["value"] for r in read("01:68","03363500000000")], [14,13])
        self.assertEqual([r["value"] for r in read("01:9F","0F00FF00FF00000000")], [0,100,0,100])
        parts = c.split_mode01(bytes.fromhex("410C0E0F0D0005471122044D423940"))
        self.assertEqual([c.decode(f"01:{p:02X}",d)[0]["value"] for p,d in parts.items()],
                         [899.75,0,31,13.33333333,30.19607843,14.656])
        for h in ("410C00","420C0001","41FF00","4105000501"):
            self.assertFalse(c.split_mode01(bytes.fromhex(h)))

    def test_alerts(self):
        for service in ("03", "07", "0A"):
            row = read(service, "01 0300")[0]
            self.assertEqual((row["value"], row["status"]), ("P0300", "warning"))
            self.assertEqual(read(service, "00")[0]["status"], "good")
            self.assertFalse(read(service, "0103"))
        self.assertEqual(read("01:01", "8107E500")[0]["status"], "critical")
        self.assertEqual(read("01:01", "0007E500")[0]["status"], "good")

    def test_monitor(self):
        r = read("06:3A","3A83FE04EA80001355")[0]
        self.assertEqual((r["value"], r["status"]), (1258, "good"))
        self.assertIn("-32768", r["note"])
        self.assertEqual(read("06:3A","3A83FE135680001355")[0]["status"], "warning")
        self.assertIsNone(read("06:3C","3C82FE000000000000")[0]["status"])
        self.assertFalse(read("06:3A","3A83FE"))
        self.assertFalse(read("06:3A","3983FE04EA80001355"))

    def test_gear_confidence(self):
        selector = read("22:7E0:1E23", "67")[0]
        self.assertEqual((selector["name"], selector["value"]),
                         ("Drive mode (transmission selector)", "DRIVE"))
        for code, expected in ((0x3C, "REVERSE"), (0x32, "NEUTRAL")):
            row = c.decode("22:7E0:1E12", bytes([code]))[0]
            self.assertEqual((row["value"], row["confidence"]), (expected, "verified"))
            self.assertNotIn("ratio check", row["note"])
        for code in (*range(1, 11), 70):
            row = c.decode("22:7E0:1E12", bytes([code]))[0]
            self.assertEqual(row["value"], "PARK" if code == 70 else str(code))
            if code in (1, 5, 8, 70):
                self.assertEqual(row["confidence"], "verified")
            else:
                self.assertEqual(row["confidence"], "unverified")
                self.assertIn("OBDb Expedition", row["note"])
                self.assertIn("1E16", row["note"])

    def test_extended(self):
        for did, h, want in [("1E12","46","PARK"), ("1E12","3C","REVERSE"), ("1E12","32","NEUTRAL"), ("1E12","01","1"), ("1E23","67","DRIVE"),
                             ("1E1C","00C2",12.125), ("1E1C","03F9",63.5625),
                             ("1E1C","FFF0",-1), ("1E16","4B32",4.69970703125),
                             ("03CA","35",13), ("DD01","0355A1",218529), ("F442","38D2",14.546)]:
            row = read("22:7E0:"+did,h)[0]
            self.assertEqual(row["value"], want)
            self.assertEqual(row["confidence"], "verified")
        self.assertAlmostEqual(read("22:7E0:0353","0198")[0]["value"],102,places=1)
        self.assertAlmostEqual(read("22:726:402A","AC")[0]["value"],14.6)
        self.assertAlmostEqual(read("22:726:2813","0319")[0]["value"],273.38,places=1)
        self.assertEqual(read("22:7E0:0318","FFC5")[0]["value"],-3.6875)
        self.assertEqual([r["value"] for r in read("22:726:41A9","0C080000")],
                         [False,False,True,True,False,True,False,False])
        for did in "0461 280B 1E35 1126 0416 FD18 09CD 1E04".split():
            row = read("22:"+("726" if did=="280B" else "7E0")+":"+did,"01FF")[0]
            self.assertEqual((row["kind"],row["value"],row["confidence"]),("raw","01FF","unverified"))
        self.assertFalse(read("22:7E0:1E1C","00"))
        self.assertFalse(read("04","00"))


if __name__ == "__main__":
    unittest.main()
