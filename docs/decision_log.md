T028 – PS-066: Decision Log

ID	Decision
D01	Python 3.10+ was selected as the implementation language for its readability and support for modular development and testing.
D02	The project was divided into separate modules for data loading, triage, dispatch, queue management, hospital selection, trip management and billing to improve maintainability.
D03	CSV files were selected for input data because they provide a simple and structured format for storing ambulance, crew, hospital and emergency-call information.
D04	An event-driven scheduler was used to process incoming calls and lifecycle commands in chronological order.
D05	A priority-based queue was implemented to ensure that higher-priority emergency calls are considered before lower-priority calls.
D06	Calls with the same priority are handled using their arrival order to maintain fairness.
D07	Waiting-time-based priority promotion was implemented so that calls waiting beyond twice their priority response target can move up one priority level.
D08	A call is promoted only once to prevent repeated escalation while it remains in the queue.
D09	Ambulance dispatch considers vehicle availability, required capability and estimated travel time before selecting a suitable unit.
D10	Ambulance travel-time calculations account for the applicable average speed and turnout time specified in the business rules.
D11	Hospital selection considers the required specialty, bed availability and diversion status.
D12	Trip lifecycle events are processed separately to maintain the history of dispatch, arrival, transport and completion activities.
D13	Billing was implemented as a separate module to handle applicable charges, cancellations, waivers and government referrals.
D14	Automated test cases were created for individual modules and important edge cases to validate business-rule implementation.
D15	The system generates separate CSV reports for dispatch decisions, queue states, trip history, charges and compliance to support validation and evaluation.

