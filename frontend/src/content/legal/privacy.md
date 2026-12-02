# Privacy Policy

Last updated: [date]

This policy explains what [Company legal name] ("we", "us"), the provider of Axiom, does with personal data. Axiom checks supplier invoices for errors, duplicates and fraud for businesses ("customers").

## Who is responsible

- **For data inside a customer's workspace** (invoices, vendor records, purchase orders, the staff register, audit results), the customer is the controller and we process it only on their instructions, as set out in our Data Processing Agreement.
- **For account and billing data** (your name, email address, sign-in records), we are the controller.

Contact: [privacy@yourcompany.com], [postal address].

## What we collect

- **Account data:** name, work email address, role, and your password (stored only as a one-way bcrypt hash). If you turn on two-factor sign-in, an encrypted authenticator secret and hashed recovery codes.
- **Workspace data uploaded by customers:** invoice files and what is read from them (vendor names, amounts, tax IDs, bank account numbers), vendor master data, purchase orders, goods receipts, tax rules, and, if the customer uses it, a staff register (employee names, codes, national or tax IDs and salary bank accounts) used only to detect conflicts of interest.
- **Activity records:** which user did what and when, and the IP address it came from. These form a tamper-evident log the customer can inspect.
- **Email intake:** if a customer forwards invoices by email, the sender address, subject and attachments of those emails.
- **Payment data:** card payments are taken by Paddle.com, our reseller and Merchant of Record, which is the controller of the payment details it collects. We never receive card numbers; Paddle tells us only the plan, the subscription status and the workspace it belongs to.
- **Google sign-in:** if you choose "Continue with Google", we receive your name and email address from Google (through Supabase, our sign-in provider).

We do not sell personal data, use it for advertising, or use customer data to train AI models.

## How data is protected

- **In transit:** HTTPS (TLS) for every connection.
- **At rest:** invoice files and sensitive fields (bank accounts, tax IDs, findings, review notes, activity details) are encrypted with AES (Fernet: AES-128-CBC with HMAC-SHA256). Keys are held separately from the data and can be rotated.
- **The AI model runs on our own servers.** Invoice content is not sent to any outside AI provider.
- **Access:** each customer's data is separated by workspace; roles (admin, analyst, viewer) limit what each user can do; the staff register is visible to admins only and its identifiers are never displayed in full; two-factor sign-in is available and can be required for a whole workspace.
- **Accountability:** every change is recorded in a hash-chained activity log that reveals any alteration.

## Browser storage

Axiom does not use advertising or tracking cookies. To keep you signed in, the app stores your sign-in tokens in your browser's local storage; signing out removes them. If you use Google sign-in, Supabase stores a short-lived sign-in record the same way. When you open the payment page, Paddle may set its own cookies, which its privacy notice covers.

## Where data is stored

Data is stored in [region, e.g. "the Middle East (Bahrain)" or "Singapore"] with the providers listed in our sub-processor list ([link]). [If data leaves your customers' country, name the transfer mechanism here.]

## How long we keep it

- Workspace data: until the customer deletes it, or [30] days after the subscription ends.
- Deleted invoices: the file is erased immediately; a record that it existed and was deleted remains in the activity log.
- Activity log: [7 years], as a security and audit record. Its entries refer to the workspace by an internal ID and show identifiers masked.
- Backups: overwritten within [30] days.

## Your rights

Depending on where you are (for example under the UAE PDPL, Saudi PDPL, Pakistan's data protection law once in force, or the GDPR), you may ask to access, correct, export or delete your personal data, or object to its use.

- Workspace admins can export everything the workspace holds (Admin, "Export workspace") and permanently delete the workspace at any time.
- If your data is in a customer's workspace (for example, you are an employee listed in a staff register), contact that organisation first; we will help them respond.
- Otherwise write to [privacy@yourcompany.com]. We answer within [30] days.

## Children

Axiom is a business service. It is not meant for anyone under 18, and we do not knowingly collect their data.

## Breaches

If a breach affects personal data, we inform affected customers without undue delay and within 72 hours of becoming aware of it, with what we know and what we are doing.

## Changes

We will notify workspace admins by email at least [30] days before a material change to this policy.
