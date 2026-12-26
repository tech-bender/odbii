# Expedition PCM and BCM research · 2026-12-26

## Scope and evidence

High means directly captured, reproducible arithmetic, or explicit manufacturer documentation for the stated scope. Medium means a related model or year, or an independent community definition. Low means unresolved. Dashboard confidence uses standard for SAE fields, verified for cross-checks or matching Ford test definitions, and unverified for remaining candidate interpretations. A verified cross-check applies to the observed range only.

* **High, captures** — [idle](fixture.json) and [drive](fixture_drive.json) show 7E0 → 7E8 PCM and 726 → 72E BCM. Mode 09 gives PCM-PowertrainCtrl, CALID PGJN0BC.H32, CVN 335F2A35. These identify the reported calibration and verification number. They cannot establish stock software or the hardware revision alone. No authoritative public match for the exact CALID surfaced.
* **High, local record** — [brief](BRIEF.md) reports 11-bit 500 kbit/s ISO 15765-4, vLinker FS r2, STN1170 4.3.2, ELM327 2.3 emulation at 115200 baud. The two 7E1 transmission reads and tested 720 requests returned no data. This only establishes the tested routing. PCM F45C and BCM DD01/DD04/DD05 returned negative response 7F 22 31. Omit these from polling.
* **High for model specification, medium for vehicle identification** — [Ford 2020 Expedition specifications, pp. 1–2](https://media.ford.com/content/dam/fordmedia/North%20America/US/product/2020/expedition/2020-Expedition-Tech-Specs.pdf) cover the MAX 3.5 L EcoBoost V6, ten-speed automatic and first gear 4.696. The [2020 brochure](https://www.auto-brochures.com/makes/Ford/Expedition/Ford_US%20Expedition_2020.pdf#page=12) identifies the 10R80. Exact trim remains unverified.
* **Medium for family, low for fitted part** — [Alientech vehicle list, p. 181](https://www.turmax.com/alientech/files/img_news/powergate3_list_1.90.pdf#page=181) associates a 2020 U553 Platinum with Bosch MG1CS015. [BitBox vehicle list, p. 33](https://www.mk3.com/uploads/files/products/product/MK22875/BitBox_CarList_2024_07_30.pdf#page=33) groups Expedition 3.5T with MG1CS015/016. Neither establishes MG1CS018 or the specific unit installed here.

## Standard data and monitors

**High** — [PID reference](https://en.wikipedia.org/wiki/OBD-II_PIDs) and [Expedition parameter tables](https://pelican.clutch.engineering/cars/ford/expedition/parameters) support the standard fields. For this PCM 13 = 33 selects B1S1/B1S2/B2S1/B2S2. Downstream 15/19 FFFF is shown as not ready per brief. 54 is signed Pa. 68 mask 03 selects two intake readings of 14 and 13 °C. 9D gives engine and vehicle fuel rates of 0.52 g/s each. 9E gives 26.8 kg/h exhaust flow.

**High for byte order, medium for injector assignment** — 9F mask 0F enables A then B for bank 1, then A then B for bank 2. Each byte is a share of injected fuel × 255. Idle gives 0%, 100% on both banks. [Ford 2019 OBD summary, p. 217](https://www.fordservicecontent.com/Ford_Content/catalog/motorcraft/OBDSM1900.pdf#page=217) and [2018, p. 214](https://www.fordservicecontent.com/Ford_Content/catalog/motorcraft/OBDSM1802-2018.pdf#page=214) associate A with direct and B with port injection. Physical assignment remains unverified for this calibration.

**High for captured records** — [Ford gasoline OBD operations, 2020–2023](https://www.fordservicecontent.com/Ford_Content/Catalog/OBDII/OBD-Operations-Summary-Gasoline-2020-2023-Update.pdf) is a multi-application reference. Hex values below are MID/TID. Match the pair because Ford reuses test IDs.

| MID | TID and interpretation | Confidence and PDF pages |
|---|---|---|
| 01/05 | 87 rich-to-lean, 88 lean-to-rich upstream O2 timing, banks 1/2 | High, 37 |
| 02/06 | 85 downstream fuel-cut response slope, 86 elapsed time | High, 49 |
| 21/22 | 81 catalyst oxygen storage by bank | High, 3–5 |
| 35/36 | Variable cam timing by bank. Ford describes 80/81 advance/retard errors. Capture contains 82–85 | High family, low individual meanings, 77 |
| 39/3A | 82 initial pressure on 39, 83 vacuum decay on 3A | Medium, 8. Ford includes heavy-duty variants |
| 3C | 81/82 positive/negative natural vacuum tests, 83 normalized average | High, 10 |
| 3D | 80/81 blocked line screening/confirmation, 82 vapor valve, 88 purge vacuum, 89 check valve | Medium, 8, 14–17. Hardware variant unresolved |
| 81/82 | 80 mixture imbalance by bank | High, 22 |
| A1 | 80/81 overall misfire rates, 84 inferred catalyst temperature | High, 5–6 |
| A2–A7 | Cylinders 1–6 in order. 0B weighted ten-cycle history, 0C last/current cycle count, 80 catalyst risk over 200 revolutions, 81 emissions over 1,000 | High, 6 and [MID mapping](https://www.rlescalambre.net/06-non-continuous-continuous-monitor-test-results) |

**High for arithmetic** — apply the brief's signed rule to value and both bounds for UASID ≥ 80 hex. 3A/83 FE yields −32768 ≤ 1258 ≤ 4949, a pass. Use ECU limits in native counts. Equal or inverted limits get no verdict. Ford warns that uncompleted EVAP tests can have default zero results. An in-range sample does not establish monitor completion. MIL on is critical and any nonempty DTC list is warning by requested dashboard policy. These labels express display priority, not a diagnosis.

## Ford enhanced reads

Published baseline for all 131 entries is the supplied [signal snapshot](obdb_signals.json) from [OBDb Expedition](https://github.com/OBDb/Ford-Expedition) and [F-150](https://github.com/OBDb/Ford-F-150). [Pelican Expedition](https://pelican.clutch.engineering/cars/ford/expedition/parameters) presents related definitions and is not independent validation. Use Expedition first for overlapping fields, preserve separate bit flags, and supplement gear enums with F-150 states. Display pressure in kPa. All remaining snapshot definitions are **medium as published candidates, unverified on this PCM/BCM**.

| Header and DID | Evidence and confidence |
|---|---|
| 7E0 1E12, 1E23 | **High** from Claude's recorded context. Idle 46 hex = 70 Park, drive 01 first gear, selector 67 hex = 103 DRIVE. The local 1E12 map covers 1–10 only. Park comes from the observation and related gear maps. 103 is in the F-150 selector map. |
| 7E0 1E16 | **High** for measured gear ratio. 4B32 / 4096 = 4.6997 in first vs Ford 4.696. Override the axle label. |
| 7E0 1E1C | **High** for signed word / 16 °C. 00C2 → 12.125 and 03F9 → 63.5625. [WiCAN Transit](https://github.com/meatpiHQ/wican-fw/blob/main/vehicle_profiles/ford/transit.json) also uses this scale. |
| 7E0 1E14, 1E1A, 1E1F | **Medium** actual converter slip, commanded pressure and engaged gear. 02C7 / 4 = 177.75 rpm and 01 agrees with first gear at this point. |
| 7E0 03CA, 0353 | **High** for observed scales. Byte − 40 gives 13 °C matching ambient and 68, then 24 °C driving. WiCAN also subtracts 40. Sensor location unverified. 0353 converts to 101.99 kPa vs 33 at 102. |
| 7E0 0462 | **Medium** wastegate duty, word × 100 / 32768. Both captures zero, insufficient to confirm slope. |
| 7E0 DD01, F40C, F4A6 | **High** DD01 218529 km vs A6 218529.7. Drive 218535 vs F4A6 218535.9. F40C 904 rpm vs idle 0C 904.75. Other F4 mirrors remain unverified unless independently checked. |
| 726 402A, 7E0 F442 | **High** 402A byte / 20 + 6 gives 14.6 V vs 42 at 14.601. Drive 14.5 vs F442 at 14.546 V. |
| 726 4028, 4029, 402B | **Medium** charge 11 → 26%, temperature 8 → 12 °C, current byte − 127 gives +29 → +18 A. **Low** for polarity. Running voltage suggests positive charging. |
| 726 2813–2816 | **Medium** Expedition word / 20 psi, LF RF RR LR. Idle 39.65, 38.65, 38.65, 39.15 psi. [Other Ford models](https://www.fordownersclub.com/forums/topic/123305-self-made-digital-cluster-need-help-to-find-obd2-pids/) use conflicting offsets and wheel order. Excluded 2817/2818 per vehicle configuration. |

**High for 1E12 codes 1, 5 and 8** — Claude reported live 1E16 ratios of 4.70, 1.5195 and 0.8533 respectively, matching the [Ford 10R80 ratios, p. 2](https://media.ford.com/content/dam/fordmedia/North%20America/US/product/2020/expedition/2020-Expedition-Tech-Specs.pdf#page=2) of 4.696, 1.520 and 0.854. Code 70 remains verified by the parked observation. **High** for Reverse 0x3C (60) and Neutral 0x32 (50) based on direct owner observations of 1E12. **Medium** for gears 2–4, 6–7 and 9–10 from the OBDb Expedition map. These remain unverified pending direct ratio comparisons under FLAG-08.

## Additional read-only candidates

**Medium for names, low for availability.** [Expedition parameter table](https://pelican.clutch.engineering/cars/ford/expedition/parameters) lists PCM 7E0 reads 2211B5 output shaft speed, 2205BE turbo inlet pressure and 221616 total misfires. Verify module and calibration support before interpreting. No extra probes added or sent.

## Interface changes

No signature or field changes. The catalog reads obdb_signals.json alongside catalog.py. GROUPS includes Camshafts, Lubrication, Climate and Duplicate readings. IDs use lowercase dotted request keys with field suffixes. Mode 06 includes the MID even for support masks. Replay combines two different capture times.

## Open Flags

| Flag | Missing evidence and impact | Who can resolve |
|---|---|---|
| FLAG-01 | Exact trim, PCM label and Ford CALID/CVN lookup. Blocks hardware suffix, PGJN0BC meaning and stock calibration claims. | Owner and Ford service data |
| FLAG-02 | 1E04 has no established bit layout. 1E35 0FFC and 1126 FF may be saturated. Blocks state, desired slip and run time interpretation. All raw. | Ford transmission/PCM data or Claude with reference readings |
| FLAG-03 | 0461 implies about −20 °C, 280B implies 97 °C. 0416 has conflicting glow plug/oil switch definitions. FD18 and 09CD lack applicable validation. Blocks five labels/scales. All raw. | Ford definitions or Claude with matched instruments |
| FLAG-04 | 35/36 TIDs 82–85, exact EVAP variant and remaining UASID scales unresolved. Blocks specific VCT labels and engineering units. | Ford calibration-specific Mode 06 tables |
| FLAG-05 | 402B discharge polarity, battery charge accuracy and TPMS position/scale lack independent comparison. Blocks verified direction and tire/battery claims. | Owner or Claude with instrument and cluster readings |
| FLAG-06 | 9F physical injector mapping and 03CA sensor location lack calibration-specific confirmation. Blocks definitive hardware labels. | Ford powertrain documentation |
| FLAG-07 | 09/08 counters 21–28 and 01/41 drive-cycle flag interpretation need exact applicable definitions. Blocks descriptive labels. Numeric counters and raw flags remain visible. | Applicable J1979 data annex or Ford |
| FLAG-08 | Other unverified snapshot signals, including F-150 alternatives and proposed reads, lack independent validation. Blocks promotion to verified and adding new polls. | Claude with matched reference captures |
| FLAG-09 | [Ford’s selectable drive modes](https://www.fordservicecontent.com/Ford_Content/Catalog/owner_information/2020-Expedition-QRG-Version-1_QG_EN-US_9_2019.pdf#page=10) need a confirmed signal and enum. 1E23 reports transmission selection only. Blocks Normal/Sport/Tow-Haul display. | Ford documentation or Claude with mode-labelled captures |
