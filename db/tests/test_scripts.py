"""The scripts themselves: complete, documented and safe to call. That they run at all is checked by the `templates` fixture."""
from __future__ import annotations

from conftest import DB, ORDER

# These only answer what the caller may do, and the row rules use them. A new one here needs a good reason
ROW_RULES = {"me", "my_account", "my_scopes", "effective_data_roles", "may_at", "may_everywhere", "may_person", "may_see_right_at", "may_give",
             "may_log", "is_unplaced"}
SCRIPTS = {p.stem for p in DB.glob("*.sql")}


def test_every_script_is_in_the_run_order():
    assert len(ORDER) == len(set(ORDER))
    assert set(ORDER) == SCRIPTS - {"site_database", "site_offline_local"}          # each site's own database


def test_every_script_has_a_document():
    for p in [*DB.glob("*.sql"), *DB.glob("tests/*.sql"), *DB.glob("obsolete/*.sql")]:
        assert p.with_suffix(".md").exists(), p.name
        if "obsolete" not in p.parts:
            assert p.read_text(encoding="utf-8").startswith(f"-- Documentation: {p.stem}.md"), p.name


def test_functions_with_the_owners_rights_are_safe(world):
    """They must fix the search path, or a caller could put a table of their own in front. And PUBLIC may not call them,
    so that a new function is open to nobody until a role is given it."""
    r = world.owner("""SELECT p.oid::regprocedure::text, COALESCE(array_to_string(p.proconfig, ','), '') LIKE '%search_path=%',
                              has_function_privilege('public', p.oid, 'execute')
                         FROM pg_proc p WHERE p.pronamespace = 'public'::regnamespace AND p.prosecdef AND p.prorettype <> 'trigger'::regtype""")
    assert len(r) > 100
    assert [n for n, path, _ in r if not path] == []
    assert {n.split("(")[0] for n, _, public in r if public} <= ROW_RULES


def test_roles_own_nothing_and_public_reads_nothing(world):
    r = world.owner("""SELECT c.relname FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace AND c.relkind IN ('r','v')
                        AND (pg_get_userbyid(c.relowner) LIKE 'app\\_%' OR has_table_privilege('public', c.oid, 'select'))""")
    assert r == []
