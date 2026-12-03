"""Connectors to customers' accounting systems, set up by each workspace's admin with
their own credentials ("bring your own key"), so no app approval is needed:

  odoo        API key from the customer's Odoo (Odoo Online needs the Custom plan;
              self-hosted Odoo and Odoo.sh work on any plan)
  zoho_books  a "Self Client" the customer creates in Zoho's API console

Each pulls vendors and purchase orders. Data from outside is untrusted: every record
goes through the same validation as CSV import and the API (app.services.records).
"""
