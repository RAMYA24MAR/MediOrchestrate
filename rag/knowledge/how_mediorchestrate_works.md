# How MediOrchestrate Works

MediOrchestrate is a local healthcare workflow demonstration that separates language understanding, routing, deterministic agents, retrieval, and human approval.

## Natural Language Input

A user can describe an operational request using ordinary language. The local LLM converts the request into a structured intent and parameters.

## Intent Parser

The Intent Parser translates supported natural-language requests into structured information such as an intent, patient identifier, department, or appointment identifier.

The parser must not invent missing required information. If required information is missing or the request is ambiguous, clarification is required.

## Orchestrator

The Orchestrator is the central deterministic router. It receives a structured intent and dispatches the request to the appropriate existing workflow.

Supported operational workflows include booking, rebooking, resource-conflict checking, and care coordination.

## Booking

The Booking Agent finds a suitable doctor and available appointment slot. A successful booking creates a proposed appointment rather than automatically confirming it.

## Rebooking

The Rebooking Agent handles requests to move an existing appointment. The original appointment and the newly proposed appointment remain distinguishable.

## Resource Conflict Checking

The Resource Conflict Agent checks whether a resource is available for an appointment time. It does not silently resolve conflicts by changing the appointment.

## Care Coordination

The Care Coordination Agent combines existing clinical history, medication-safety review, and appointment information into a structured read-only summary.

## Retrieval-Augmented Generation

The RAG component retrieves relevant information from the local MediOrchestrate knowledge documents. Retrieved knowledge can be supplied to the local LLM as grounded context.

## Human Approval

Operational actions that require approval remain proposed or pending until an appropriate human review and approval workflow is completed.

## Read-Only Knowledge Retrieval

RAG retrieval reads the local knowledge corpus and its generated index. It does not modify patient records or operational appointment data.

## Safety Boundary

The LLM does not directly modify the database. Database-changing operational actions remain behind the deterministic agents and their existing validation rules.
