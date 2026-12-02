# Sub-processors (draft)

> Fill in the providers you actually choose for production before publishing.

| Provider | Purpose | Data | Location |
|---|---|---|---|
| [Supabase Inc.] | Managed PostgreSQL database; Google sign-in (if used) | All workspace records (sensitive fields already encrypted by Axiom) | [region chosen for the production project] |
| [Hosting provider, e.g. Hetzner / AWS / DigitalOcean] | Servers running the application, AI model and file storage | All workspace data, files encrypted by Axiom | [region] |
| [Object storage, if not self-hosted: AWS S3 / Cloudflare R2 / Backblaze B2] | Invoice files | Files, encrypted by Axiom before upload | [region] |
| [Email provider: Postmark / Resend / Amazon SES] | Password reset emails | Recipient email address | [region] |
| [Postmark] (only if email intake is used) | Receiving forwarded invoices | Forwarded emails and attachments | [region] |
| Google (only if a user chooses "Continue with Google") | Sign-in | Name and email address | Global |
| Paddle.com (only for card payments) | Reseller and Merchant of Record: checkout, card processing, sales tax/VAT, receipts | Admin's name, email, billing address, card details (held by Paddle; Axiom never receives them) | UK / global |

Not a sub-processor: the AI model. It runs on Axiom's own servers; invoice content is not sent to any AI company.
