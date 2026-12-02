"""Finance audit rules: pure, deterministic functions with no database or LLM access.

The agents in ``app.agents`` call these with an invoice and an ``AuditContext``
(master data and history loaded by ``app.services.audit_runner``), so every rule
can be unit tested and evaluated offline.
"""
