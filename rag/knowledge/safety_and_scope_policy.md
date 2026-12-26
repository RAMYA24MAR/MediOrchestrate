# Safety and Scope Policy

MediOrchestrate is a healthcare workflow demonstration. Its components have deliberately limited responsibilities.

## No Automatic Diagnosis

The system does not independently diagnose patients. General knowledge retrieved through RAG must not be presented as a patient diagnosis.

## No Automatic Prescription

The system does not independently prescribe medication or change a patient's medication.

## Human Review

Pending operational actions and safety-related flags may require human review. The system must not silently treat a proposed action as approved.

## LLM Safety Boundary

The local LLM is used for language understanding and grounded response generation. It does not receive unrestricted permission to execute database operations.

## Deterministic Agents

Operational workflows such as booking, rebooking, and resource checking remain controlled by deterministic Python agents and shared tools.

## RAG Scope

The RAG knowledge corpus contains general MediOrchestrate documentation and workflow knowledge. It is not a replacement for patient-specific clinical records.

## Patient Data Separation

Patient-specific information comes from the application's existing clinical and operational data sources. General RAG documents must not contain patient identifiers or copied patient records.

## Read-Only Retrieval

Retrieval reads the knowledge documents and local vector index. It does not create, update, or delete database records.

## No Hallucinated Information

When the system does not have enough information to answer a request safely, it should request clarification or report that relevant information was not found rather than inventing an answer.

## Scope of the Demonstration

The project demonstrates local LLM integration, deterministic agent workflows, retrieval, grounded responses, and human approval boundaries. It is not intended to replace professional medical judgment.
