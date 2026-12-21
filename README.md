# SISAL: Secure Identity System Authenticated Logon

SISAL issues ID cards, verifies people and decides who may enter a place or use a digital service.

| Folder | Contents |
|---|---|
| [`docs/`](docs/) | Design concept (`SISAL_design_concept.docx`) and the shorter system description |
| [`db/`](db/) | PostgreSQL scripts (PostgreSQL 15+, tested on 16). Run order: see chapter 14 of the design concept. `obsolete/external_cards_id06.sql` is replaced by `id06_data.sql` and must not be used |
| [`tools/sisal_keys.py`](tools/sisal_keys.py) | Keys with certificates instead of an HSM: signs site packages and protects data keys |
| [`web/`](web/) | Web front end: customer, user, admin and setup/settings views, MFA, encrypted database connections. See [web/README.md](web/README.md) |

Status: prototype. Not ready for production; see chapter 14 of the design concept and "Not done yet" in the web README.
