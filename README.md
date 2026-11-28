\# PS-066 – Ambulance Dispatch and Priority Queueing Engine



\## Project Overview



The Ambulance Dispatch and Priority Queueing Engine is a Python-based backend system designed to manage emergency ambulance requests efficiently. It prioritizes incoming calls based on medical urgency and dispatches suitable ambulances based on availability, capability, estimated arrival time, crew availability, and other operational constraints.



The system processes input data and command files to simulate ambulance dispatch operations and generates CSV reports for dispatch decisions, queue states, trip history, billing, and response-time compliance.



\## Key Features



\- \*\*Emergency Triage:\*\* Classifies emergency calls into priorities P1–P4.

\- \*\*Priority Queue Management:\*\* Organizes calls based on priority and arrival order.

\- \*\*Ambulance Dispatch:\*\* Selects suitable ambulances based on capability, ETA, fuel range, and crew availability.

\- \*\*Priority Promotion:\*\* Promotes overdue calls according to the waiting-time rules.

\- \*\*Pre-emption:\*\* Supports higher-priority emergency dispatches under defined conditions.

\- \*\*Trip Lifecycle Management:\*\* Tracks ambulance status changes throughout a trip.

\- \*\*Hospital Management:\*\* Considers hospital specialties, bed availability, and diversion status.

\- \*\*Billing:\*\* Calculates applicable ambulance charges and patient amounts.

\- \*\*Compliance Reporting:\*\* Generates response-time compliance reports.



\## Technologies Used



\- Python 3.10+

\- CSV-based input and output

\- Pytest for automated testing



\## Project Structure



```text

T028-PS-066/

│

├── data/          # Input datasets and command files

├── docs/          # Sample data pack documentation

├── output/        # Generated CSV reports

├── src/           # Main application modules

├── tests/         # Automated test cases

├── .gitignore

└── README.md

```



\## How to Run



Open PowerShell in the project directory.



Activate the virtual environment:



```powershell

.\\venv\\Scripts\\Activate.ps1

```



Run the ambulance dispatch engine:



```powershell

python -m src.main\_scheduler

```



\## Running Tests



Execute the automated test suite:



```powershell

python -m pytest -q

```



The latest completed test run passed \*\*75 tests and 9 subtests\*\*.



\## Generated Output Files



The application generates the following CSV files in the `output/` directory:



| File | Description |

|---|---|

| dispatch\_decisions.csv | Ambulance dispatch and queue decisions |

| queue\_states.csv | Queue snapshots after relevant events |

| trip\_history.csv | Ambulance trip lifecycle events |

| charges.csv | Call-wise billing information |

| compliance.csv | Response-time compliance statistics |



\## Documentation



\### 1. Input Data Documentation



The system uses structured CSV files and a command file as input. The supplied sample data pack contains:



\- `ambulances.csv` – Ambulance IDs, types, station locations and fuel ranges.

\- `hospitals.csv` – Hospital locations, specialties and diversion status.

\- `hospital\_beds.csv` – Available beds for different hospital specialties.

\- `crews.csv` – Crew details, including crew lead, paramedic and driver.

\- `crew\_shifts.csv` – Crew assignments and duty timings for ambulances.

\- `calls.csv` – Emergency call details, including location, complaint category, patient count, age and other information.

\- `commands.txt` – Chronological events used to simulate call arrivals, ambulance status changes, cancellations, hospital diversions and report generation.



\### 2. Command Processing



The `commands.txt` file contains events that must be processed in their given order. The supported commands include:



\- `CALL` – Registers a new emergency call and initiates triage and dispatch.

\- `EN\_ROUTE` – Records when an ambulance starts travelling to the emergency location.

\- `ON\_SCENE` – Records the ambulance's arrival at the scene.

\- `TRANSPORTING` – Records the beginning of patient transportation.

\- `AT\_HOSPITAL` – Records arrival at the selected hospital.

\- `HANDOVER` – Records patient handover to the hospital.

\- `AVAILABLE` – Marks the ambulance as available for another assignment.

\- `CANCEL` and `NO\_PATIENT` – Handle cancelled calls and cases where no patient is found.

\- `DIVERSION` – Updates hospital diversion status.

\- `PRINT\_QUEUE`, `PRINT\_FLEET` and `PRINT\_COMPLIANCE` – Generate queue, fleet and compliance snapshots.



\### 3. Business Rules and Edge-Case Scenarios



The engine is designed to handle emergency dispatch conditions and special scenarios, including:



\- Priority classification and age-based priority adjustments.

\- Ambulance capability and fuel-range restrictions.

\- Ambulance selection using estimated arrival time and tie-breaking rules.

\- Crew duty-hour restrictions.

\- Priority promotion for calls waiting beyond the specified threshold.

\- Pre-emption of eligible lower-priority calls for critical emergencies.

\- Hospital specialty, bed availability and diversion conditions.

\- Multiple ambulance dispatches for calls involving multiple patients.

\- Cancellation, no-patient and billing conditions.

\- Hospital waiting-time charges and response-time compliance.



The supplied sample data pack includes eight planted edge cases (EC-01 to EC-08) and additional scenarios to validate boundary conditions and operational behaviour.



\### 4. Output Documentation



After processing the input data and commands, the engine generates five CSV reports:



\- `dispatch\_decisions.csv` – Records dispatch decisions, ambulance assignments, ETA, hospital selection and decision reasons.

\- `queue\_states.csv` – Records the state of the pending-call queue after relevant events.

\- `trip\_history.csv` – Maintains the chronological status history of each dispatched ambulance unit.

\- `charges.csv` – Provides call-wise billing details, including base charges, distance charges, waivers and patient amounts.

\- `compliance.csv` – Reports call counts, compliant responses, compliance percentages and median response times for each priority.



The generated reports follow the specified column names, ordering and formatting conventions of the sample data pack.



\## Testing and Validation



The application has been executed using the supplied sample data pack. Automated tests have passed, and the generated CSV output files have been checked for their expected headers and row counts.


## Demo Video

A 5-minute demonstration of the Ambulance Dispatch and Priority Queueing Engine, covering the main workflow and two edge cases.

Watch Project Demo: https://drive.google.com/file/d/1_edIoJUIufGypfLn_xBY18hljZGjXdrx/view?usp=sharing