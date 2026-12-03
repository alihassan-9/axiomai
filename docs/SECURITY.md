# Axiom Security Overview

For IT, risk and compliance teams evaluating Axiom. Every statement here describes
what the product does today; items marked *planned* do not exist yet.

## Your data stays yours

- **The AI runs on our servers.** Invoice content is read by a model we host on a
  private network. It is not sent to OpenAI, Google, Anthropic or any other AI company,
  and it is never used to train a model.
- **Pass/fail decisions are made by fixed rules, not the AI.** Every finding cites the
  evidence it is based on, so reviewers and auditors can check it.
- **Export or delete at any time.** Workspace admins can download everything (records
  and original files) or permanently delete the workspace from the Admin page.

## Encryption

| Where | How |
|---|---|
| In transit | HTTPS (TLS) only; HSTS; strict browser security headers |
| Stored files | Encrypted by the application before storage (AES via Fernet: AES-128-CBC + HMAC-SHA256) |
| Sensitive fields | Bank accounts, tax IDs, staff-register identifiers, extracted invoice data, findings, review notes and activity-log details are encrypted in the database the same way |
| Keys | Held outside the database, rotatable without downtime (old keys still decrypt until data is re-saved) |
| Passwords | bcrypt hashes only |

## Network

Only the HTTPS entry point is reachable from the internet. The database connection
is TLS-encrypted; Redis, file storage and the AI model sit on a private network with
no public address. The application refuses to start in production with unsafe
settings (default secrets, missing keys, plain-HTTP or public AI endpoints).

## Abuse and denial-of-service protection

- Request rate limits per workspace (signed in) and per visitor address (signed out),
  using the visitor's real address as forwarded by the HTTPS proxy.
- At most 5 new workspaces per address per hour; chat questions are limited per
  workspace, since each one runs the AI model.
- Every input is size-capped (uploads 25 MB and 50 PDF pages, passwords, tokens and
  chat messages), and slow-sending connections are cut off by the proxy.
- AI calls and file storage run off the request loop, so one slow request cannot stall
  others.
- The AI only ever sees the asking workspace's own data, is told to treat document text
  as data rather than instructions, and never decides pass or fail: fixed rules do.
- The interactive API documentation is switched off in production.
- Large-scale (network-level) DDoS needs a provider in front of the server; see
  Deployment.

## Access control

- Each customer's data is isolated by workspace on every query.
- Roles: admin, analyst, viewer. The staff register (used for conflict-of-interest
  checks) is admin-only and never shows identifiers in full.
- Two-factor sign-in with authenticator apps and one-time recovery codes; admins can
  require it for the whole workspace.
- Five wrong passwords or codes lock that account for 15 minutes from the address they
  came from, so a stranger cannot lock the real user out; one address guessing across
  many accounts, or many addresses guessing at one account, is locked too. The response
  does not reveal whether the address has an account.
- Password change or reset signs the user out on every device; users can also end all
  sessions themselves.
- Short-lived access tokens (15 minutes) with rotating refresh tokens.

## Fraud and internal control features

- **Segregation of duties:** the person who ran an audit cannot approve its review.
- **Tamper-evident activity log:** every change is recorded in an HMAC hash chain;
  any edit, deletion or insertion breaks the chain and the Admin page shows where. On
  PostgreSQL the log cannot be updated or deleted at all.
- **Conflict of interest:** vendors sharing a bank account, tax ID or name with a
  current or former employee always go to human review.
- Duplicate and split invoices, changed vendor bank details, blocked vendors, prices
  and quantities above the purchase order and goods received, tax errors.

## Reliability

- Every audit of a workspace sees every invoice uploaded before it, even when many are
  uploaded together, so duplicates cannot slip through in a batch.
- Interrupted audits are re-run automatically after a restart.
- Automated test suite (250 tests, including real PostgreSQL) and a 71-case finance
  regression suite run on every change.

## Not yet in place (planned)

- Independent penetration test and SOC 2 / ISO 27001 certification.
- Single sign-on with corporate identity providers (SAML / Microsoft Entra ID).
- Customer-managed encryption keys.
- Direct connections to accounting systems (CSV import is available now).

Security contact: [security@yourcompany.com]. Please report vulnerabilities there.
