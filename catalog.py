"""Offline dashboard catalog for the captured PCM and BCM."""
import re
import json
from pathlib import Path

ENGINE = ["Speed & load", "Air & boost", "Fuel", "Ignition", "Temperatures",
          "O2 & catalyst", "Torque", "EVAP", "Misfire"]
GROUPS = [
    ("Engine", ENGINE + ["Camshafts", "Lubrication"]),
    ("Transmission", ["Fluid", "Gear & state"]),
    ("Electrical", ["Battery", "Charging"]),
    ("Chassis", ["Tires", "Speed & distance"]),
    ("Diagnostics", ["Trouble codes", "Readiness", "Monitor tests"]),
    ("Vehicle & adapter", ["Identification", "Capabilities", "In-use performance", "Duplicate readings", "Climate"]),
]
GROUP = {sub: group for group, subs in GROUPS for sub in subs}
SPEED, AIR, FUEL, IGN, TEMP, O2, TORQUE, EVAP, MIS = ENGINE
READY = "Readiness"
DIST = "Speed & distance"
INFO = "Identification"
CAP = "Capabilities"


def reassemble(lines: list[str]) -> dict[str, bytes]:
    result, pending = {}, {}
    for line in lines:
        s = "".join(line.upper().split())
        if not re.fullmatch("[0-7][0-9A-F]{2}(?:[0-9A-F]{2}){1,8}", s):
            pending.pop(s[:3], None)
            continue
        addr, frame = s[:3], bytes.fromhex(s[3:])
        pci = frame[0]
        state = pending.pop(addr, None)
        if 0 < pci < len(frame):
            result[addr] = frame[1:1+pci]
        elif pci >> 4 == 1 and len(frame) == 8:
            size = (pci & 15) * 256 + frame[1]
            if size > 7:
                pending[addr] = size, 1, frame[2:]
        elif state and pci == 0x20 + state[1]:
            size, seq, body = state
            body += frame[1:]
            if len(body) >= size:
                result[addr] = body[:size]
            elif len(frame) == 8:
                pending[addr] = size, (seq + 1) % 16, body
    return result


def _hexes(s):
    return [int(x, 16) for x in s.split()]


WIDTH = {}
for size, codes in [
    (1, "04 05 06 07 08 09 0B 0D 0E 0F 11 13 1C 2E 2F 30 33 45 46 49 4A 4C 51 56 58 62 8E"),
    (2, "03 0C 15 19 1F 21 23 31 3C 3D 42 43 44 54 63 9E"),
    (4, "00 20 40 60 80 A0 01 34 38 41 9D A6"),
    (7, "68"), (9, "9F"),
]:
    WIDTH.update(dict.fromkeys(_hexes(codes), size))


def split_mode01(payload: bytes) -> dict[int, bytes]:
    if not payload.startswith(b'\x41'):
        return {}
    out = {}
    i = 1
    while i < len(payload):
        pid = payload[i]
        i += 1
        n = WIDTH.get(pid)
        if not n or i+n > len(payload) or pid in out:
            return {}
        out[pid] = payload[i:i+n]
        i += n
    return out


REQUESTS = []


def _register(service, codes, tier, addr="7E0"):
    for code in codes.split():
        key = f"{service}:{addr}:{code}" if service == "22" else f"{service}:{code}"
        REQUESTS.append(dict(key=key.rstrip(":"), header=addr, rx="72E" if addr == "726" else "7E8",
                             req=service+code, tier=tier))


for pid in sorted(WIDTH):
    tier = ("once" if pid % 32 == 0 or pid in (0x13, 0x1C, 0x51, 0x63) else
            "fast" if pid in _hexes("04 0B 0C 0D 11 49") else
            "slow" if pid in _hexes("01 05 0F 1F 21 2F 30 31 33 3C 3D 41 46 A6") else "medium")
    _register("01", f"{pid:02X}", tier)
_register("06", "00 20 40 60 80 A0", "once")
_register("06", "01 02 05 06 21 22 35 36 39 3A 3C 3D 81 82 A1 A2 A3 A4 A5 A6 A7", "slow")
_register("09", "00 04 06 08 0A", "once")
for service in ("03", "07", "0A"):
    REQUESTS.append(dict(key=service, header="7E0", rx="7E8", req=service, tier="slow"))


def _row(key, sub, name, value, unit="", *, suffix="", confidence="standard",
         source="SAE J1979", note="", status=None, kind=None, span=(None, None)):
    if kind is None:
        kind = "bool" if isinstance(value, bool) else "text" if isinstance(value, str) else "number"
    return {"id": key.lower().replace(":", ".") + suffix, "group": GROUP[sub],
            "sub": sub, "name": name, "value": value, "unit": unit, "kind": kind,
            "min": span[0], "max": span[1], "confidence": confidence, "status": status,
            "note": note, "source": source}


# Subgroup, name, unit, multiplier, offset.
_SIMPLE = {
    0x04: (SPEED, "Calculated load", "%", 100/255, 0),
    0x05: (TEMP, "Coolant temperature", "°C", 1, -40),
    0x0B: (AIR, "Manifold absolute pressure", "kPa", 1, 0),
    0x0C: (SPEED, "Engine speed", "rpm", .25, 0),
    0x0D: (DIST, "Vehicle speed", "km/h", 1, 0),
    0x0E: (IGN, "Timing advance", "°", .5, -64),
    0x0F: (TEMP, "Intake air temperature", "°C", 1, -40),
    0x11: (AIR, "Throttle position", "%", 100/255, 0),
    0x1F: (SPEED, "Run time", "s", 1, 0),
    0x21: (DIST, "Distance with MIL on", "km", 1, 0),
    0x23: (FUEL, "Rail gauge pressure", "kPa", 10, 0),
    0x2E: (EVAP, "Commanded purge", "%", 100/255, 0),
    0x2F: (FUEL, "Tank level", "%", 100/255, 0),
    0x30: (READY, "Warm-ups since clear", "", 1, 0),
    0x31: (DIST, "Distance since clear", "km", 1, 0),
    0x33: (AIR, "Barometric pressure", "kPa", 1, 0),
    0x3C: (O2, "Catalyst B1S1", "°C", .1, -40),
    0x3D: (O2, "Catalyst B2S1", "°C", .1, -40),
    0x42: ("Charging", "Control module voltage", "V", .001, 0),
    0x43: (SPEED, "Absolute load", "%", 100/255, 0),
    0x44: (FUEL, "Commanded equivalence ratio", "", 1/32768, 0),
    0x45: (AIR, "Relative throttle", "%", 100/255, 0),
    0x46: (TEMP, "Ambient air", "°C", 1, -40),
    0x49: (SPEED, "Accelerator pedal D", "%", 100/255, 0),
    0x4A: (SPEED, "Accelerator pedal E", "%", 100/255, 0),
    0x4C: (AIR, "Commanded throttle actuator", "%", 100/255, 0),
    0x54: (EVAP, "Vapor pressure", "Pa", 1, 0),
    0x62: (TORQUE, "Actual engine torque", "%", 1, -125),
    0x63: (TORQUE, "Reference torque", "N·m", 1, 0),
    0x8E: (TORQUE, "Friction torque", "%", 1, -125),
    0xA6: (DIST, "Odometer", "km", .1, 0),
}
for pid, name in zip(_hexes("06 07 08 09 56 58"),
                     ["Short B1", "Long B1", "Short B2", "Long B2", "Long secondary B1", "Long secondary B2"]):
    _SIMPLE[pid] = FUEL, name + " fuel trim", "%", 100/128, -100

_DIDS = {}
_SUSPECT = set("0461 280B 1E35 1126 0416 FD18 09CD".split())
_VERIFIED = set("1E12 1E23 1E16 1E1C 03CA 402A F442 F4A6 DD01 0353 F40C".split())
_UNITS = dict(degrees="°", kilopascal="kPa", amps="A", volts="V", kilometers="km",
              seconds="s", milliamps="mA", psi="kPa", kilometersPerHour="km/h",
              newtonMeters="N·m", celsius="°C", percent="%", rpm="rpm")
_PSI = 6.894757293168
_SECTIONS = {
    "Camshafts": "0316 0317 0318 0319 031A 031B 03BB 03BC",
    "Lubrication": "0415 0416 054B",
    "Charging": "0304 0378 16E8",
    "Climate": "0393 099B 9800 FD18",
    SPEED: "032B 0914 1126",
    FUEL: "0307 030F 0324 03BD 03DC 041F 0429 046F 0548 054D 09CD",
    TEMP: "0334 038F 03BA 03CA 0460 0461 057D 0580 0700 0707 1279",
    O2: "035F",
    EVAP: "038E 1166",
    IGN: "03E8 03EC 0403 0404 05AC 05AD 05AE 05AF 05B0 05B1 116B",
    MIS: "0345 0382 0388 038A 038B 038C 0398 03C0",
    TORQUE: "03AF",
    DIST: "1505 DD01",
    "Trouble codes": "D137",
    "Fluid": "1E1C 1E1A",
}
_SECTION = {d: s for s, codes in _SECTIONS.items() for d in codes.split()}
_DYNAMIC = set("""0301 0307 030F 0324 032B 0338 033C 033E 035F 03AF 03BD 03DC 03EC
0403 0404 0415 041F 0427 0462 0466 046F 0548 054D 0914 091A 093C 116B 1505
1E04 1E12 1E14 1E16 1E1A 1E1F 1E23 1E35 05AC 05AD 05AE 05AF 05B0 05B1""".split())
_DYNAMIC.update(_SECTIONS["Camshafts"].split())


def _load_dids():
    records = json.loads(Path(__file__).with_name("obdb_signals.json").read_text())
    records.append({"header": "7E0", "did": "1E04", "signals": []})
    for record in records:
        addr, did = record["header"], record["did"]
        if did in ("2817", "2818"):
            continue
        if addr not in ("7E0", "726") or not re.fullmatch("[A-F0-9]{4}", did):
            raise ValueError("Invalid signal address")
        key = f"22:{addr}:{did}"
        _DIDS[key] = record["signals"]
        _register("22", did, "medium" if did in _DYNAMIC else "slow", addr)


_load_dids()
_KEYS = {r["key"] for r in REQUESTS}


def _did(key, data):
    _, addr, did = key.split(":")
    sub = _SECTION.get(did, AIR)
    if did.startswith("F4"):
        sub = "Duplicate readings"
    elif addr == "726":
        sub = "Tires" if did.startswith("28") else "Battery"
    elif did.startswith("1E") and did not in _SECTION:
        sub = "Gear & state"
    signals = _DIDS[key]

    def raw(note):
        return [_row(key, sub, f"DID {did}", data.hex().upper(), kind="raw",
                     confidence="unverified", source="Ford capture", note=note)]

    if not signals or did in _SUSPECT:
        return raw("Interpretation unresolved. See RESEARCH_CODEX.md.")
    out = []
    # Alternate definitions of one field are ordered Expedition first.
    # 41A9 instead contains independent flags at different offsets.
    for sig in signals:
        fmt = sig["fmt"]
        start, width = fmt.get("bix", 0), fmt["len"]
        shift = len(data)*8 - start - width
        if shift < 0:
            return []
        n = (int.from_bytes(data) >> shift) & ((1 << width)-1)
        if fmt.get("sign") and n & (1 << (width-1)):
            n -= 1 << width
        value = n * fmt.get("mul", 1) / fmt.get("div", 1) + fmt.get("add", 0)
        unit = fmt.get("unit")
        label = sig["name"]
        note = f"DID {did} · {data.hex().upper()}"
        if did == "F405":
            label = "Temperature mirror (F405)"
        source = "OBDb " + sig["from"]
        verified = did in _VERIFIED
        if did in ("1E12", "1E1F", "1E23"):
            if did == "1E23":
                label = "Drive mode (transmission selector)"
            states = {}
            for variant in reversed(signals):
                states.update(variant["fmt"].get("map", {}))
            if did == "1E12":
                states |= {"70": {"value": "PARK"}, "60": {"value": "REVERSE"}, "50": {"value": "NEUTRAL"}}
            if str(n) not in states:
                return raw("Unknown gear code")
            value = states[str(n)]["value"]
            verified = (did == "1E12" and n in (1, 5, 8, 0x32, 0x3C, 70)) or (did == "1E23" and n == 103)
            if did == "1E12" and not verified:
                note += " · OBDb Expedition gear map. Gears 1, 5 and 8 matched measured 1E16 ratios. This gear has no direct ratio check yet."
            source = "OBDb + recorded gear observations"
        elif did == "1E16":
            label = "Measured gear ratio"
        elif did == "03CA":
            label, value = "Intake temperature (03CA)", n - 40
            source = "Cold-start comparison with PID 68 and ambient"
        elif did == "402B":
            note += " · +29 A and +18 A with the engine running near 14.6 V suggest positive means charging. Discharge direction unverified."
        elif unit == "offon":
            value = bool(n)
        elif value >= fmt.get("nullmax", float("inf")):
            return raw("Outside signal range")
        elif unit == "psi":
            value *= _PSI
        out.append(_row(key, sub, label, value, _UNITS.get(unit, ""),
                        suffix=f".{start}" if did == "41A9" else "",
                        note=note, source=source,
                        confidence="verified" if verified else "unverified"))
        if did != "41A9":
            break
    return out


def _o2_name(bank, position):
    """Position 1 is before the catalytic converter, position 2 is after it."""
    return f"{'Front' if position == 1 else 'Rear'} O2 sensor, bank {bank}"


def _mode01(key, pid, data):
    if len(data) != WIDTH[pid]:
        return []
    n = int.from_bytes(data, signed=pid == 0x54)
    a = data[0]
    if pid in _SIMPLE:
        sub, name, unit, mul, add = _SIMPLE[pid]
        return [_row(key, sub, name, round(n*mul+add, 8), unit)]
    if pid == 1:
        rows = [_row(key, READY, "MIL on", bool(a & 128),
                     status="critical" if a & 128 else "good"),
                _row(key, READY, "Stored DTC count", a & 127, suffix=".count")]
        for flags, incomplete, labels in [
            (data[1], data[1] >> 4, ["Misfire", "Fuel system", "Components"]),
            (data[2], data[3], ["Catalyst", "Heated catalyst", "EVAP", "Secondary air",
                                None, "Oxygen sensor", "Oxygen heater", "EGR/VVT"])]:
            for i, label in enumerate(labels):
                if label and flags & (1 << i):
                    rows.append(_row(key, READY, label, "Incomplete" if incomplete & (1 << i)
                                     else "Complete", suffix="."+label.lower().replace(" ", "_").replace("/", "_")))
        return rows
    if pid == 0x41:
        return [_row(key, READY, "Drive cycle monitor flags", data.hex().upper(), kind="raw")]
    if pid == 3:
        states = {1: "Open loop (cold)", 2: "Closed loop", 4: "Open loop (load or cut)",
                  8: "Open loop (fault)", 16: "Closed loop (fault)", 0: "Inactive"}
        return [_row(key, FUEL, f"Fuel system {i}", states.get(x, f"{x:02X}"), suffix=f".{i}")
                for i, x in enumerate(data, 1)]
    if pid == 0x13:
        return [_row(key, O2, "O2 sensors present", ", ".join(
            f"B{i//4+1}S{i%4+1}" for i in range(8) if a & (1 << i)) or "None")]
    if pid in (0x15, 0x19):
        bank = 1 if pid == 0x15 else 2
        sensor, code = _o2_name(bank, 2), f"B{bank}S2"
        if n == 65535:
            return [_row(key, O2, sensor+" · voltage", "not ready", note=code)]
        rows = [_row(key, O2, sensor+" · voltage", a/200, "V", note=code)]
        if data[1] != 255:
            rows.append(_row(key, O2, sensor+" · trim", data[1]*100/128-100, "%", suffix=".trim", note=code))
        return rows
    if pid in (0x34, 0x38):
        bank = 1 if pid == 0x34 else 2
        sensor, code = _o2_name(bank, 1), f"B{bank}S1"
        return [_row(key, O2, sensor+" · lambda", (n >> 16)/32768,
                     note=code+". 1.00 is the ideal air/fuel mixture; above is lean, below is rich."),
                _row(key, O2, sensor+" · current", (n & 65535)/256-128, "mA", suffix=".current", note=code)]
    if pid == 0x1C:
        return [_row(key, INFO, "OBD compliance", "OBD and OBD-II" if a == 3 else f"{a:02X}")]
    if pid == 0x51:
        return [_row(key, FUEL, "Fuel type", "Gasoline" if a == 1 else f"{a:02X}")]
    if pid == 0x9D:
        return [_row(key, FUEL, label+" fuel rate", value/50, "g/s", suffix=f".{i}")
                for i, (label, value) in enumerate([("Engine", n >> 16), ("Vehicle", n & 65535)])]
    if pid == 0x9E:
        return [_row(key, O2, "Exhaust flow", n/5, "kg/h")]
    if pid in (0x68, 0x9F):
        rows = []
        for i, x in enumerate(data[1:]):
            if not (a & (1 << i)):
                continue
            if pid == 0x68:
                rows.append(_row(key, TEMP, f"Intake B{i//3+1}S{i%3+1}", x-40, "°C", suffix=f".{i}"))
            else:
                rows.append(_row(key, FUEL, f"Bank {i//2+1} fuel share from system {'AB'[i%2]}",
                                 x*100/255, "%", suffix=f".{i}",
                                 note="Share of injected fuel for this bank. Ford documents A as direct and B as port injection on earlier systems. Assignment unverified here."))
        return rows or [_row(key, CAP, key+" support", f"{a:02X}", kind="raw")]
    return []


def _monitor_name(mid, tid):
    bank = 1 if mid in (1, 2, 0x21, 0x35, 0x81) else 2
    if 0xA1 <= mid <= 0xA7:
        label = "Engine" if mid == 0xA1 else f"Cylinder {mid-0xA1}"
        name = {11: "10-cycle weighted misfires", 12: "last/current cycle misfires",
                128: "catalyst risk misfire rate", 129: "emissions misfire rate",
                132: "inferred catalyst temperature"}.get(tid)
        return MIS, label+" · "+name if name else None
    if mid in (1, 5, 2, 6):
        name = {0x87: "rich to lean time", 0x88: "lean to rich time",
                0x85: "fuel cut response rate", 0x86: "fuel cut response time"}.get(tid)
        return O2, f"{_o2_name(bank, 2-mid%2)} · {name}" if name else None
    if mid in (0x21, 0x22) and tid == 0x81:
        return O2, f"Catalyst oxygen storage B{bank}"
    if mid in (0x81, 0x82) and tid == 0x80:
        return FUEL, f"Air/fuel imbalance B{bank}"
    if mid in (0x35, 0x36):
        return "Camshafts", None
    if mid in (0x39, 0x3A, 0x3C, 0x3D):
        return EVAP, {
            (0x39, 130): "Phase 0 pressure", (0x3A, 131): "Phase 2 vacuum bleed",
            (0x3C, 129): "Natural vacuum positive pressure",
            (0x3C, 130): "Natural vacuum negative pressure",
            (0x3C, 131): "Natural vacuum test average",
            (0x3D, 128): "Blocked line screening", (0x3D, 129): "Blocked line confirmation",
            (0x3D, 130): "Vapor blocking valve", (0x3D, 136): "Purge vacuum",
            (0x3D, 137): "Dual-path check valve",
        }.get((mid, tid))
    return "Monitor tests", None


def _monitor(key, pid, data):
    if len(data) % 9:
        return []
    rows = []
    for i in range(0, len(data), 9):
        mid, tid, uas = data[i:i+3]
        if mid != pid:
            return []
        v, lo, hi = [int.from_bytes(data[j:j+2], signed=uas >= 128)
                     for j in (i+3, i+5, i+7)]
        sub, label = _monitor_name(mid, tid)
        status = None if lo >= hi else "good" if lo <= v <= hi else "warning"
        tag = f"{mid:02X}/{tid:02X}"
        rows.append(_row(key, sub, f"{label or 'Monitor'} ({tag})", v,
                         "events" if tid in (11, 12) and uas == 0x24 else "raw",
                         suffix=f".{tid:02x}", status=status,
                         note=f"UASID {uas:02X} · ECU limits {lo} to {hi} · raw comparison only",
                         source="Ford OBD summary + ECU limits", confidence="verified" if label else "unverified"))
    return rows


_COUNTERS = ["OBD conditions", "Ignition cycles"] + [
    f"{monitor} · {counter}"
    for monitor in ("Catalyst B1", "Catalyst B2", _o2_name(1, 1), _o2_name(2, 1), "EGR/VVT",
                    "Secondary air", "EVAP", _o2_name(1, 2), _o2_name(2, 2))
    for counter in ("completions", "conditions")
]


def _vehicle(key, pid, data):
    count, body = data[0], data[1:]
    width = {4: 16, 6: 4, 8: 2, 10: 20}[pid]
    if not count or len(body) != count*width:
        return []
    rows = []
    for i in range(count):
        part = body[i*width:(i+1)*width]
        if pid == 8:
            known = i < len(_COUNTERS)
            name = _COUNTERS[i] if known else f"Monitor counter {i+1}"
            rows.append(_row(key, "In-use performance", name, int.from_bytes(part),
                             confidence="standard" if known else "unverified", suffix=f".{i}"))
        else:
            value = part.hex().upper() if pid == 6 else part.replace(b'\0', b'').decode("ascii", "replace")
            rows.append(_row(key, INFO, {4: "Calibration ID", 6: "CVN", 10: "ECU name"}[pid],
                             value, suffix=f".{i}"))
    return rows


def decode(key: str, data: bytes) -> list[dict]:
    if key not in _KEYS or not data:
        return []
    if key in _DIDS:
        return _did(key, data)
    if key in ("03", "07", "0A"):
        if len(data) != 1+2*data[0]:
            return []
        codes = [f"{'PCBU'[a >> 6]}{a & 63:02X}{b:02X}" for a, b in zip(data[1::2], data[2::2])]
        return [_row(key, "Trouble codes", {"03": "Stored", "07": "Pending", "0A": "Permanent"}[key],
                     ", ".join(codes) or "None", status="warning" if codes else "good")]
    service, code = key.split(":")
    pid = int(code, 16)
    if pid % 32 == 0:
        if service == "06":
            if data[0] != pid:
                return []
            data = data[1:]
        if len(data) != 4:
            return []
        supported = [f"{pid+i+1:02X}" for i in range(32) if int.from_bytes(data) & (1 << (31-i))]
        return [_row(key, CAP, key+" supported", " ".join(supported) or "None")]
    return {"01": _mode01, "06": _monitor, "09": _vehicle}[service](key, pid, data)
