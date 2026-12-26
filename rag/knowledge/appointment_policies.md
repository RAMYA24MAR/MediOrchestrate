# Appointment Policies

## Cancellation

MediOrchestrate documents appointment cancellation as a hospital operational policy, but appointment cancellation is not currently an automated operational workflow in the system.

Patients who need to cancel an appointment should contact the appropriate hospital staff or follow the hospital's established cancellation process. MediOrchestrate's Knowledge Agent can explain the documented cancellation policy, but it does not independently cancel appointments.

## Rebooking

MediOrchestrate supports appointment rebooking as an operational workflow. A rebooking request identifies an existing appointment and a requested new date or time.

The Rebooking Agent checks the requested availability and creates a new appointment proposal when a suitable slot is available. The original appointment and the newly proposed appointment remain distinguishable.

Rebooking requires human review before the proposed appointment becomes final.

## Proposed Appointments

An appointment proposal created by MediOrchestrate is not treated as final until the required human approval step is completed.

Hospital staff retain final authority over appointment approval and other operational decisions.

## Human Oversight

MediOrchestrate is designed as a decision-support and care-coordination layer. AI agents may retrieve information, validate operational conditions, identify suitable options, and prepare proposals.

The system does not independently make clinical decisions or override hospital staff.

## Knowledge Agent Scope

The Knowledge Agent answers questions using the documented MediOrchestrate knowledge corpus.

If a requested policy or procedure is not present in the available documentation, the Knowledge Agent should state that sufficient information is unavailable rather than inventing a policy.
