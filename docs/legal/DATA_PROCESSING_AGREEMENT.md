# Data Processing Agreement (draft)

> DRAFT for legal review. Text in [brackets] must be decided before use. The Terms of
> Service and Privacy Policy shown on the site are in `frontend/src/content/legal/`.

Between the customer ("controller") and [Company legal name] ("processor"), forming part of the Axiom Terms of Service.

## 1. Subject and duration

The processor processes personal data only to provide Axiom (invoice checking, review workflow, reporting) for as long as the customer's workspace exists, plus the deletion period in section 9.

## 2. Data and people concerned

| People | Data |
|---|---|
| Customer's users | name, work email, role, sign-in and activity records, IP addresses |
| Suppliers' contacts and sole traders | names, addresses, tax IDs, bank account numbers appearing on invoices or in vendor records |
| Customer's employees (staff register, optional) | name, employee code, national or tax ID, salary bank account |

No special-category data is required; the customer should not upload it.

## 3. Instructions

The processor acts only on the customer's documented instructions (these terms and the customer's use of the product), unless the law requires otherwise, in which case it tells the customer first where permitted.

## 4. Confidentiality

Everyone at the processor with access to customer data is bound by confidentiality, and access is limited to those who need it to run the service.

## 5. Security measures (as implemented)

- TLS for all traffic; HSTS; strict browser security headers.
- Encryption at rest of stored documents and sensitive fields (AES, Fernet), keys held apart from the data, rotatable.
- The AI model runs inside the processor's private network; invoice content is not sent to third-party AI providers.
- Tenant isolation on every query; role-based access; staff-register identifiers admin-only and masked.
- Two-factor sign-in (optionally required per workspace); login lockout; sessions ended on password change or reset.
- Tamper-evident (HMAC hash-chained), append-only activity log.
- Data stores (database, cache, object storage, AI model) on a private network without public access.
- [Backups: frequency, encryption, restore testing.] [Vulnerability management and penetration testing.] [Staff security training.]

## 6. Sub-processors

The customer authorises the sub-processors in `SUBPROCESSORS.md`. The processor gives [30] days' notice of a new one; the customer may object on reasonable grounds and, if no solution is found, end the agreement.

## 7. Assistance

The processor helps the customer respond to requests from individuals (the product's export and deletion features cover most), and with security, breach notification and impact assessments, as far as reasonable.

## 8. Breach notification

The processor notifies the customer without undue delay, and within 72 hours of becoming aware of a personal data breach, with the information then available.

## 9. Deletion and return

The customer can export all data and delete the workspace at any time. On termination the processor deletes customer data within [30] days, and backups within a further [30] days. The append-only activity log is kept for [7 years] as a security record; it identifies the workspace by an internal ID and shows identifiers masked.

## 10. Audits

The processor makes available the information needed to show compliance [security overview, certifications when obtained] and allows audits by the customer or its auditor with [30] days' notice, at most once a year, at the customer's cost, unless after a breach.

## 11. International transfers

[State the hosting region and, where data leaves the customer's jurisdiction, the legal mechanism used.]
