# AI datasets design

Store synthetic hospital facts once in normalized SQLite tables, then derive task-specific CSV files at export time. Extend patient and staff profiles; add structured vitals, clinical features, operational snapshots, and feedback. Keep raw events for audit and stable IDs across every dataset.

The ZIP export contains patients, staff, shifts, appointments, encounters, vitals, clinical, services, queues, movements, prescriptions, operations, feedback, events, hospital catalog, and a JSON manifest. All generated records are synthetic and deliberately include missing values and unusual operational cases.

No medical images, real identifiers, external coding service, or ML pipeline is included.
