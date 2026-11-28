# PS-066 – Ambulance Dispatch and Priority Queueing Engine — Sample Data Pack

Prepared by 10 SECONDS for Team T028.

## Files

| File | What it holds | Row count |
|---|---|---|
| `ambulances.csv` | 12 ambulances (ALS / BLS / NEONATAL) with base coordinates and fuel range | 12 data rows |
| `hospitals.csv` | 8 hospitals with coordinates and specialties | 8 data rows |
| `hospital_beds.csv` | Beds available per hospital per specialty at the start | 23 data rows |
| `crews.csv` | 20 crews | 20 data rows |
| `crew_shifts.csv` | Which crew staffs which ambulance when (2 days) | 41 data rows |
| `calls.csv` | 150 emergency calls across 2 days | 150 data rows |
| `commands.txt` | Call arrivals and field status events per unit, cancellations, no-patient outcomes, diversions and prints | 993 command lines (excluding comments) |

Row numbers quoted below are 1-based data-row numbers (the header is row 0). Line numbers for `commands.txt` are physical line numbers including comment lines.

## Column reference

Conventions: dates `YYYY-MM-DD`; timestamps `YYYY-MM-DD HH:MM:SS` (24h, IST, no timezone suffix); money in Rs as plain decimals with 2 places (no commas, no symbol); percentages as plain numbers (12.5 means 12.5%); booleans `true`/`false`; IDs uppercase with a fixed prefix. An empty cell means "not applicable / not supplied" and only occurs in columns whose notes say so.

### `ambulances.csv`

| Column | Type | Units / format | Allowed values | Notes |
|---|---|---|---|---|
| ambulance_id | string | AMB-nn | — | final tie-break |
| ambulance_type | enum | — | ALS, BLS, NEONATAL | — |
| station_id | string | STN-n | — | — |
| base_lat | decimal | deg, 6 dp | — | an AVAILABLE unit is at its base |
| base_lon | decimal | deg, 6 dp | — | — |
| fuel_range_km | decimal | km, 2 dp | — | skip if < round trip (2 x base→scene) + 10 km |
| registration_no | string | — | — | — |

### `hospitals.csv`

| Column | Type | Units / format | Allowed values | Notes |
|---|---|---|---|---|
| hospital_id | string | HSP-nn | — | — |
| hospital_name | string | — | — | — |
| latitude | decimal | deg, 6 dp | — | — |
| longitude | decimal | deg, 6 dp | — | — |
| specialties | string | `;`-separated | CARDIAC, STROKE, TRAUMA, OBSTETRIC, NEONATAL, GENERAL | — |
| on_diversion | bool | — | — | state at the start |

### `hospital_beds.csv`

| Column | Type | Units / format | Allowed values | Notes |
|---|---|---|---|---|
| hospital_id | string | — | hospitals.csv | — |
| specialty | string | — | — | — |
| beds_available | int | — | — | a transported patient takes one bed |

### `crews.csv`

| Column | Type | Units / format | Allowed values | Notes |
|---|---|---|---|---|
| crew_id | string | CRW-nn | — | — |
| crew_lead | string | — | — | — |
| paramedic | string | — | — | — |
| driver | string | — | — | — |

### `crew_shifts.csv`

| Column | Type | Units / format | Allowed values | Notes |
|---|---|---|---|---|
| crew_id | string | — | crews.csv | — |
| ambulance_id | string | — | ambulances.csv | — |
| shift_start_ts | timestamp | — | — | duty hours count from here |
| shift_end_ts | timestamp | — | — | no crew = the ambulance is off the road |

### `calls.csv`

| Column | Type | Units / format | Allowed values | Notes |
|---|---|---|---|---|
| call_id | string | CALL-nnnn | — | numbered by call_ts |
| call_ts | timestamp | — | — | — |
| latitude | decimal | deg, 6 dp | — | — |
| longitude | decimal | deg, 6 dp | — | — |
| complaint_category | enum | — | CARDIAC_ARREST, UNRESPONSIVE, MAJOR_TRAUMA, BREATHING_DIFFICULTY, CHEST_PAIN, STROKE_SYMPTOMS, SEVERE_BLEEDING, OBSTETRIC_EMERGENCY, NEONATAL_DISTRESS, FRACTURE, MODERATE_PAIN, FEVER_WITH_RISK, MINOR_INJURY, FEVER, OTHER | specialty needed: CARDIAC_ARREST/CHEST_PAIN → CARDIAC, STROKE_SYMPTOMS → STROKE, MAJOR_TRAUMA/SEVERE_BLEEDING/FRACTURE → TRAUMA, OBSTETRIC → OBSTETRIC, NEONATAL → NEONATAL, else GENERAL |
| symptom_flags | string | `;`-separated | CYANOSIS | — |
| caller_reported_age | int | years | — | empty = not reported |
| patients | int | — | — | — |
| bpl | bool | — | — | — |
| government_referred | bool | — | — | — |

## Command file format

`commands.txt` holds one command per line in the form `COMMAND_NAME|arg1|arg2|...`. Commands must be processed strictly in file order. Lines starting with `#` are comments and blank lines are ignored. An empty argument (two adjacent `|`) means "not supplied". Every command used in this pack:

| Command | Arguments (in order) | Meaning |
|---|---|---|
| `CALL` | `call_id|ts` | call arrives (details in calls.csv): triage, queue, dispatch |
| `EN_ROUTE` | `call_id|unit_no|ts` | unit_no 1 = first unit sent, 2 = second unit |
| `ON_SCENE` | `call_id|unit_no|ts` |  |
| `TRANSPORTING` | `call_id|unit_no|ts` | left the scene for the selected hospital |
| `AT_HOSPITAL` | `call_id|unit_no|ts` |  |
| `HANDOVER` | `call_id|unit_no|ts` | patient accepted; waiting time = HANDOVER − AT_HOSPITAL |
| `AVAILABLE` | `call_id|unit_no|ts` | unit back in service at its base |
| `CANCEL` | `call_id|ts` | caller cancels |
| `NO_PATIENT` | `call_id|ts` | crew found no patient |
| `DIVERSION` | `hospital_id|ts|state` | state ON / OFF |
| `PRINT_QUEUE` | `ts` | pending-call queue at that time |
| `PRINT_FLEET` | `ts` | fleet state at that time |
| `PRINT_COMPLIANCE` | `date` | response-time compliance for calls on that date |

## Planted scenarios

Every edge case in the brief, mapped to the exact record where it occurs, followed by extra traps.

- **EC-01 Patient aged exactly 75 and a call that would be P4 (raised to P3)**
  - Caller-reported age exactly 75 on a P4 complaint (MINOR_INJURY): the brief's rule raises only > 75 while the edge-case list expects P3 — state your reading; the age-76 FEVER call is unambiguously raised P4 → P3 — `calls.csv row 3 and row 4`
- **EC-02 Two ambulances with identical ETA and identical AVAILABLE-since time (tie broken by ambulance ID)**
  - P2 chest pain (ALS needed) at 03:10 day 1: AMB-04, AMB-05 and AMB-06 share the STN-2 base (identical ETA) and none has worked since the shift began at 00:00 (identical AVAILABLE-since) — tie broken by ambulance id → AMB-04 — `calls.csv row 6`
- **EC-03 Fuel range exactly equal to round trip plus 10 km**
  - P3 fracture 6.05 km from STN-4 at 04:20 day 1: AMB-10 has fuel_range_km 22.10 = 2 x 6.05 + 10 exactly — not below, so it is NOT skipped (it ties on ETA with AMB-12 at STN-4 and wins on AVAILABLE-since / id; AMB-11 worked the 00:50 call) — `ambulances.csv AMB-10 (row 10); calls.csv row 8`
- **EC-04 Crew at 10 hours 50 minutes when a P2 call arrives with a 70-minute expected trip**
  - AMB-08's crew CRW-20 started at 18:20 on day 1; the P2 chest-pain call at 05:10 on day 2 finds it at 10 h 50 min on duty. Scene 7.05 km from STN-3 (ETA 17 min at night speed), nearest cardiac hospital HSP-07 18 min away → expected trip 17 + 20 + 18 + 15 = 70 min, ending at exactly 12 h 00 min on duty — not 'exceeding' 12 h, so AMB-08 is not skipped — `crew_shifts.csv CRW-20 row; calls.csv row 93`
- **EC-05 Pre-emption candidate with ETA advantage of exactly 4 minutes**
  - Day 2 from 02:00: five P2 chest-pain calls take every ALS except AMB-08, an obstetric call takes NEONATAL AMB-09, AMB-07 is off the road; AMB-08 is DISPATCHED to a P3 call at 02:13. At 02:15 a P1 cardiac arrest arrives with no ALS AVAILABLE: AMB-08's ETA (from its base) is exactly 4 minutes better than the best AVAILABLE unit (BLS/NEONATAL at STN-1 or STN-4) — 'at least 4 minutes' → pre-empt; the P3 call returns to the head of P3 — `calls.csv rows 85, 86, 87, 88, 89, 90, row 91, row 92`
- **EC-06 Hospital goes on diversion when the ambulance is exactly 5 minutes away**
  - TRAUMA transport at 05:00 day 1: the destination hospital goes on DIVERSION exactly 5 minutes before the unit's AT_HOSPITAL time — 'more than 5 minutes away' is false, no re-route — `calls.csv row 9; commands.txt lines 58, 65`
- **EC-07 Call cancelled at the exact ON_SCENE timestamp**
  - P3 call at 02:30 day 1 (served from STN-3): ON_SCENE at 2026-10-07 02:38:00 and CANCEL with the identical timestamp — decide whether that is 'before ON_SCENE' (no charge) or not (Rs 500) — `commands.txt lines 27, 32`
- **EC-08 Hospital wait of exactly 30 minutes and of 31 minutes**
  - Two night transports on day 2: AT_HOSPITAL → HANDOVER of exactly 30 minutes (no waiting charge) and of 31 minutes (one 15-minute block, Rs 200 to the hospital) — `commands.txt lines 520, 529, 533 and lines 525, 532, 535`
- **Extra traps (not in the brief, but realistic):**
  - P1 trip for a BPL patient — charges waived entirely — `calls.csv row 1`
  - Breathing difficulty with the CYANOSIS flag → P1 (without the flag it is P3) — `calls.csv row 2`
  - P1 major trauma with 4 patients — one additional unit per 2 extra patients → 2 units dispatched (status events carry unit_no 1 and 2) — `calls.csv row 7`
  - Government-referred call ends NO_PATIENT — no Rs 500 call-out fee — `commands.txt line 71`
  - Caller-reported age 0 (< 1 year) on a P4 complaint → raised to P3 — `calls.csv row 11`

## What is NOT in this pack

Expected outputs are not provided for this set. Validate your engine with your own test suite against the rules in your brief (BR-01 … BR-nn). A separate hidden input set with the same schema will be used at final evaluation; outputs are compared field-for-field, so follow the column formats above exactly in your own output.

## Output format expected at evaluation

Produce these CSV files (header row, same conventions as above, rows sorted as stated). Where the brief is silent on a format detail the choice below is binding for evaluation.

### `dispatch_decisions.csv`

One row per dispatched unit (and one row per queued / held decision).

Columns, in order: `call_id`, `priority`, `decision_ts`, `ambulance_id`, `unit_no`, `eta_minutes`, `hospital_id`, `reasons`

### `queue_states.csv`

Queue after every CALL and every AVAILABLE / CANCEL event.

Columns, in order: `event_line`, `ts`, `position`, `call_id`, `priority`, `waiting_minutes`

### `trip_history.csv`

One row per unit status change.

Columns, in order: `call_id`, `unit_no`, `ambulance_id`, `status`, `ts`

### `charges.csv`

One row per call.

Columns, in order: `call_id`, `ambulance_type`, `base_charge`, `transport_km`, `km_charge`, `callout_fee`, `waiver`, `government_share`, `hospital_wait_charge`, `patient_amount`

### `compliance.csv`

One row per priority per PRINT_COMPLIANCE.

Columns, in order: `date`, `priority`, `calls`, `compliant`, `compliance_pct`, `median_response_minutes`

Binding choices: distances are haversine with R = 6371.0 km rounded to 2 dp; ETA minutes = ceil(distance / speed x 60 + 2) using the speed in force at the decision time; a DISPATCHED / EN_ROUTE unit's ETA for pre-emption is measured from its base; 'best AVAILABLE alternative' = the lowest-ETA AVAILABLE unit of any type. `reasons` is a `;`-separated list of codes such as CAPABILITY, FUEL_SKIP, CREW_SKIP, TIE_AVAILABLE_SINCE, TIE_ID, PREEMPT, OVERRIDE_BEDS, SECOND_UNIT, HOLD_MCI.
