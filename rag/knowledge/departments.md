# Departments

MediOrchestrate contains a small set of operational departments used by the appointment workflow.

## Cardiology

Cardiology handles appointment requests related to cardiovascular care. Booking requests may specify Cardiology as the requested department.

## Neurology

Neurology handles appointment requests related to neurological care. Booking requests may specify Neurology as the requested department.

## Orthopedics

Orthopedics handles appointment requests related to musculoskeletal and orthopedic care. Booking requests may specify Orthopedics as the requested department.

## General Medicine

General Medicine handles general medical appointment requests and may be used when a more specific department is not requested.

## Radiology

Radiology handles requests involving radiology services and imaging-related appointments.

## Department Selection

The Booking Agent uses the requested department name when determining which active doctors are suitable for an appointment request. An unknown department should not be guessed or silently replaced with another department.
