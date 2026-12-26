# OBD-II live dashboard

A local web page that shows live data from a 2020 Ford Expedition MAX (3.5L EcoBoost) through a vLinker FS USB adapter. It shows 309 readings, grouped by engine, transmission, electrical, chassis, diagnostics, and vehicle.

**Read-only by design.** The server only sends read requests. It cannot clear trouble codes, change settings, or control anything on the vehicle. The page is only available on the computer running it.

## Run it

Needs Python 3.14 (the version it was tested with) and `pyserial`.

```bash
# Live data, then open http://localhost:8321
python3 server.py

# Recorded data, no vehicle or adapter needed
python3 server.py --replay

# Offline tests
python3 -m unittest test_server test_catalog
```

Live mode looks for a vLinker FS on Linux. Use `--device` for another serial port and `--port` for another web port. Other adapters have not been tested.

## Good to know

- Built and tested on one vehicle. Other models may answer differently.
- Readings tagged "unverified" use published formulas that have not been confirmed on this vehicle.
- Charts keep 5 minutes of data. Nothing is saved to disk.
- **Do not operate the page while driving.** Leave it to a passenger.
- This is a hobby project, not a diagnostic tool, and is not affiliated with Ford or the adapter's maker.

## Files

| File | Purpose |
|------|---------|
| `server.py` | Adapter connection, polling, read-only limits, web server |
| `index.html` | The page |
| `catalog.py` | What to request and how to decode it |
| `fixture.json`, `fixture_drive.json` | Recorded replies used by replay mode and the tests |
| `obdb_signals.json` | Published Ford signal definitions (see below) |
| `RESEARCH_CODEX.md` | Sources, confidence levels and open questions |
| `BRIEF.md` | The original build plan |

Built with Claude Code and OpenAI Codex.

## Third-party data

`obdb_signals.json` is adapted from the [OBDb](https://github.com/OBDb) project's [Ford-Expedition](https://github.com/OBDb/Ford-Expedition) and [Ford-F-150](https://github.com/OBDb/Ford-F-150) signal sets, licensed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).

Changes made: kept only the signals this vehicle answered, merged the two sets, removed duplicate definitions, and kept only each signal's name, format and source. The adapted file is shared under the same CC BY-SA 4.0 license.

## License

MIT, see [LICENSE](LICENSE). This covers everything except `obdb_signals.json`, which stays under CC BY-SA 4.0 as described above.
