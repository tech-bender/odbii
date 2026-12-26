# OBD-II live dashboard: shared brief (Claude + Codex)

## Goal
The user wants a **live local web dashboard of all data the OBD adapter can read**, grouped by
major item (engine, transmission, etc.), then by sub-category. They also asked both agents to
**web search everything they can find about this ECU**.

Keep it simple: a plain Python app run with `python3 server.py`. No Docker, no framework, no build
step, no CDN. It listens on `127.0.0.1` only. The only dependency is `pyserial`, already installed.

## STRICT RULE: Flag, don't search (applies to every agent and subagent)
- If any question, missing item, missing file, unknown fact or undecided requirement blocks or affects the work, **raise a flag**. Do not search for the answer, guess, or fill it in without user approval.
- Allowed without approval: reading files named in your task/brief and the code under review.
- A flag is a numbered entry (FLAG-NN) in an "Open Flags" list in your output: what is missing, why it matters, what it blocks, and who can answer.
- After flagging, skip only the blocked item and finish everything that doesn't depend on it. Never present flagged items as done.
- When a situation isn't covered by other instructions, treat this rule as governing.
- Subagent briefs must repeat this rule verbatim.

The user HAS approved web research about this ECU and its PIDs. Anything still unconfirmed after
that is a flag, not a guess.

## Vehicle and adapter (observed 2026-12-26)
- 2020 Ford Expedition MAX (from VIN decode, not yet confirmed by the user). Do not put the VIN in files or web searches.
- One OBD-II responder: PCM, request `7E0`, reply `7E8`, name `PCM-PowertrainCtrl`, calibration `PGJN0BC.H32`, CVN `335F2A35`.
- ISO 15765-4, CAN 11-bit, 500 kbps. `7E1` gives NO DATA, so the transmission DIDs are answered by the PCM.
- BCM answers on `726` -> `72E`. `720` gives NO DATA.
- Adapter: vLinker FS r2, STN1170 v4.3.2, ELM327 v2.3 emulation, 115200 baud.
- Timing: single PID about 60 ms, or 21 ms with a `1` suffix; a 4-PID request took 80 ms.
- All raw replies are in `fixture.json` (engine idling, about 14.6 V). It is a list of `{header, rx, req, lines[]}`.

## Safety rules (hard)
- **Codex: do not open the serial port.** Work only from `fixture.json`. Claude owns the port and does the live runs.
- Read-only services only: 01, 03, 06, 07, 09, 0A, 22. Never 04, 08, 10, 11, 14, 27, 2E, 2F, 31, 34-37, 3E or 85.
- No system installs, services, git commits or edits outside this project folder.

## File ownership
| File | Owner |
|------|-------|
| `server.py` (serial, polling, SSE, replay), `index.html`, `fixture.json`, `test_server.py`, `BRIEF.md` | Claude |
| `catalog.py`, `test_catalog.py`, `RESEARCH_CODEX.md` | Codex |

Afterwards each agent reviews the other's files and reports findings instead of editing them.

## Interface: `catalog.py` (Python 3.14, standard library only)
```python
GROUPS: list[tuple[str, list[str]]]   # ordered (group, [subgroups])
REQUESTS: list[dict]                  # {"key","header","rx","req","tier"}; tier: "fast" | "medium" | "slow" | "once"
def reassemble(lines: list[str]) -> dict[str, bytes]
    # {"7E8": payload}. ISO-TP: use the declared length, drop padding, check sequence numbers.
    # Payload starts at the response service byte (41, 46, 62...). Bad or incomplete -> omitted.
def split_mode01(payload: bytes) -> dict[int, bytes]   # multi-PID reply -> {pid: data}
def decode(key: str, data: bytes) -> list[dict]        # data excludes the service and PID/DID bytes
```
- Keys: `"01:0C"`, `"06:A2"`, `"03"`, `"07"`, `"0A"`, `"09:04"`, `"22:7E0:1E1C"`, `"22:726:4028"`.
- `REQUESTS` holds one entry per PID. The server batches mode 01 entries of the same tier, up to 6 per request.
- Mode 06 data is everything after `46`, because each record repeats its MID.
- Modes 03/07/0A data is everything after `43`/`47`/`4A`, including the count byte.

Each reading:
```python
{"id": "engine.rpm", "group": "Engine", "sub": "Speed & load", "name": "Engine speed",
 "value": 897.3, "unit": "rpm", "kind": "number",      # number | text | bool | raw
 "min": 0, "max": 7000,                                  # display range, or None
 "confidence": "standard",                               # standard | verified | unverified
 "status": None,                                         # None | good | warning | critical, only with a sourced threshold
 "note": "", "source": "SAE J1979"}
```
`id` must be stable and unique. Metric units; the page converts.

## Groups
Engine (Speed & load, Air & boost, Fuel, Ignition, Temperatures, O2 & catalyst, Torque, EVAP,
Misfire) / Transmission (Fluid, Gear & state) / Electrical (Battery, Charging) / Chassis (Tires,
Speed & distance) / Diagnostics (Trouble codes, Readiness, Monitor tests) / Vehicle & adapter.

## Decode traps already found
- Mode 06 UASIDs >= 0x80 are signed. `063A`: value 04EA, min 8000, max 1355 is a pass, not a fail.
- PID 54 is signed Pa. PIDs 68 and 9F start with a support-bits byte.
- PIDs 15 and 19 = `FFFF`: show "not ready", not 1.275 V.
- PID 13 = 33, so 15/19 are B1S2/B2S2 and 34/38 are B1S1/B2S1.
- Odometer cross-check: `22 DD01` = 0x0355A1 = 218,529 km; PID A6 = 0x00215851 / 10 = 218,529.7 km.
- `22 F40C` mirrors PID 0C (rpm).

## Needs research: unverified until sourced or cross-checked
| DID | Reply data | Notes so far |
|-----|-----------|--------------|
| 7E0 1E1C | 00C2 | Transmission fluid temp; raw/16 = 12.1 degC fits a cold start. Forum formulas conflict |
| 7E0 1E12 | 46 | Gear? Raw 0x46; selector position was not recorded |
| 7E0 1E04 | 0A000000 | Unknown |
| 7E0 03CA | 35 | Maybe charge air or intake temp (A-40 = 13 degC) |
| 7E0 0462 | 0000 | Maybe wastegate or boost |
| 726 4028 | 0B | Battery state of charge? 11% |
| 726 4029 | 30 | Battery temp, A-40 = 8 degC |
| 726 402A | AC | Battery voltage, A/20+6 = 14.6 V, agrees with PID 42 |
| 726 402B | 9C | Battery current, A-127 = +29 A; sign unconfirmed |
| 726 2813-2816 | 0319 0305 0305 030F | Tires LF RF RR LR? raw/20 psi = 39.7 38.7 38.7 39.2; an alternative formula exists |

Also wanted: PCM hardware (Bosch MG1CS018 is suspected, not confirmed), meaning of `PGJN0BC`,
Ford mode 06 MID/TID tables for the 3.5L EcoBoost, bank and injector-set mapping for PID 9F and
cylinder mapping for 06 A2-A7, 10R80 DIDs, and more **read-only** DIDs worth trying (list them with
sources; Claude will test them).
Ford's PDF: https://www.fordservicecontent.com/Ford_Content/Catalog/OBDII/OBD-Operations-Summary-Gasoline-2020-2023-Update.pdf

## Acceptance tests
1. Every request in `fixture.json` that returned data yields at least one reading.
2. Decoders match hand-calculated values from the fixture (rpm, ECT, voltage, odometer, 063A, the multi-PID reply).
3. Forbidden services are refused in the server's single send function.
4. No reply or unplug shows disconnected and stale values, then recovers.
5. Light and dark screenshots show no overflow or console errors.
6. A short live run records the update rate. Replay results and live results are reported separately.
