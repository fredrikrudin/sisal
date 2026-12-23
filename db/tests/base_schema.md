# base_schema.sql

A small stand-in for the base schema, so that the scripts in [db/](../README.md) can run in a test.

| | |
|---|---|
| Runs in | A test database only, before script 1 |
| Used by | [conftest.py](conftest.py) |

It has the tables, columns and constraint names listed under [What the base schema must provide](../README.md#what-the-base-schema-must-provide), the trigger function `stamp_row()`, and actor 1, "setup".

**Never use it for a real database.** It has no access rules of its own and hardly any checks. When a script starts to use a new base table or column, add it here and to that list in the same change.
