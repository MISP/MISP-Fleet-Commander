"""MISP's database updates in health: failed migrations, updates stopped after repeated failures, updates pending
(held by the update lock or not)"""

import pytest

from test_health import evaluate, snapshot


@pytest.fixture(autouse=True)
def _app(app):
    return app


def diagnostic(**fields):
    """MISP's `dbSchemaDiagnostics` of an up-to-date 2.5 server, with the given fields changed"""
    return {"actual_db_version": "159", "expected_db_version": "159", "update_locked": False, "remaining_lock_time": 0,
            "update_fail_number_reached": False, "migrations_applied": 10, "migrations_pending": 0,
            "migrations_pending_ids": [], "migrations_failed": 0, "migrations_failed_ids": [], "error": "",
            "diagnostic": {"galaxies": [{"column_name": "distribution", "error_type": "column_different",
                                         "is_critical": True}]},
            **fields}


def dbIssues(**fields):
    return [issue for issue in evaluate(snapshot(dbSchemaDiagnostics=diagnostic(**fields))) if issue.rule == "db_updates"]


DIAGNOSTIC = {"kind": "open_tab", "target": "diagnostic"}


def test_an_up_to_date_server_has_no_issue():
    # Column differences are left out: stock installs report cosmetic ones as critical
    assert dbIssues() == []
    # MISP 3.0: the legacy version moved past the frozen one, migrations are what counts
    assert dbIssues(actual_db_version="164", expected_db_version="159", migrations_applied=147, diagnostic=[]) == []
    # The expected schema could not be read
    assert dbIssues(expected_db_version="?") == []


def test_no_diagnostic_no_issue():
    assert [issue for issue in evaluate() if issue.rule == "db_updates"] == []  # The fixture leaves it out
    assert [issue for issue in evaluate(snapshot(dbSchemaDiagnostics=[])) if issue.rule == "db_updates"] == []


def test_pending_updates():
    [issue] = dbIssues(actual_db_version="157", migrations_pending=2, migrations_pending_ids=["m1", "m2"])
    assert (issue.severity, issue.category, issue.subject, issue.title) == (
        "warning", "version", "pending", "Database updates pending")
    assert issue.detail == "The database is at version 157, MISP expects 159. 2 migrations pending: m1, m2."
    assert (issue.action, issue.fix) == (DIAGNOSTIC, None)


def test_pending_updates_held_by_the_lock():
    [issue] = dbIssues(migrations_pending=1, migrations_pending_ids=["m1"], update_locked=True, remaining_lock_time=3000)
    assert issue.detail == "1 migration pending: m1. MISP's update lock holds them for 50 min more."
    assert issue.evidence["lock_remaining"] == 3000


def test_a_lock_with_nothing_pending_is_no_issue():
    # An update is running, or the lock expires by itself
    assert dbIssues(update_locked=True, remaining_lock_time=600) == []


def test_stopped_updates():
    [issue] = dbIssues(update_locked=True, update_fail_number_reached=True, actual_db_version="158",
                       migrations_pending=1)
    assert (issue.severity, issue.subject, issue.title) == ("critical", "stopped", "Database updates stopped")
    assert issue.detail == ("MISP stopped running its database updates after repeated failures. Check its update logs, "
                            "then release the update lock in MISP to let it try again.")
    assert (issue.action, issue.fix) == (DIAGNOSTIC, None)  # Pending updates are not reported twice


def test_failed_migrations():
    ids = [f"m{n}" for n in range(1, 8)]
    [issue] = dbIssues(migrations_failed=7, migrations_failed_ids=ids)
    assert (issue.severity, issue.subject) == ("critical", "failed")
    assert issue.detail == "7 migrations failed: m1, m2, m3, m4, m5 and 2 more."


def test_the_issues_come_from_the_copy_health_reads():
    """Health reads the slim copy of each snapshot: it keeps the state of database updates"""
    from application.snapshotCopies import slim
    data = slim(snapshot(dbSchemaDiagnostics=diagnostic(update_locked=True, update_fail_number_reached=True)))
    assert [issue.subject for issue in evaluate(data) if issue.rule == "db_updates"] == ["stopped"]
