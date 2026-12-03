"""The App settings panel: the health of Fleet Commander itself and the maintenance of its database"""

import datetime
import json
import os
import stat
import time

import pytest
import redis
from huey import MemoryHuey, crontab


@pytest.fixture()
def fake_probes(monkeypatch):
    """Workers that answer in 30 ms, an empty queue and a reachable Redis"""
    import application.models.appHealth as appHealth
    probes = {
        "ping": 0.03,
        "counts": {"pending": 0, "scheduled": 0},
        "redis": {"latency": 0.001, "version": "7.2.4", "used_memory": 12 * 1024 ** 2, "maxmemory": 0},
    }

    def ping(timeout=2):
        if isinstance(probes["ping"], Exception):
            raise probes["ping"]
        return probes["ping"]

    def counts():
        return dict(probes["counts"])

    def redisFigures():
        if isinstance(probes["redis"], Exception):
            raise probes["redis"]
        return dict(probes["redis"])
    monkeypatch.setattr(appHealth, "pingWorkers", ping)
    monkeypatch.setattr(appHealth, "queueCounts", counts)
    monkeypatch.setattr(appHealth, "redisFigures", redisFigures)
    return probes


@pytest.fixture()
def clean_runs(app):
    import application
    from application.models import periodicRuns
    application.redisClient.delete(periodicRuns.KEY_PERIODIC_RUNS)
    yield
    application.redisClient.delete(periodicRuns.KEY_PERIODIC_RUNS)


@pytest.fixture()
def alembic_version(db):
    """Writes the revision the database claims to be at, then removes it (the test database is built without
    migrations)"""
    from sqlalchemy import text

    def _stamp(*revisions):
        with db.engine.begin() as connection:
            connection.execute(text("CREATE TABLE IF NOT EXISTS alembic_version (version_num VARCHAR(32) NOT NULL)"))
            connection.execute(text("DELETE FROM alembic_version"))
            for revision in revisions:
                connection.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"), {"v": revision})
    yield _stamp
    with db.engine.begin() as connection:
        connection.execute(text("DROP TABLE IF EXISTS alembic_version"))


def heads():
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    import application.models.appHealth as appHealth
    config = Config()
    config.set_main_option("script_location", str(appHealth.BACKEND_DIR / "migrations"))
    script = ScriptDirectory.from_config(config)
    return script, list(script.get_heads())


def check_by_key(status, key):
    return next(check for check in status["checks"] if check["key"] == key)


# Periodic runs ---------------------------------------------------------------------------------------------------

def test_a_run_is_recorded_with_its_outcome(clean_runs):
    from application.models import periodicRuns

    with periodicRuns.recording("someTask"):
        pass
    run = periodicRuns.readRuns()["someTask"]
    assert run["outcome"] == "ok" and run["error"] is None
    assert run["finished"] >= run["started"] and run["last_success"] == run["finished"]

    with pytest.raises(ValueError):
        with periodicRuns.recording("someTask"):
            raise ValueError("boom")
    run = periodicRuns.readRuns()["someTask"]
    assert run["outcome"] == "failed" and run["error"] == "ValueError: boom"
    # The last success is kept
    assert run["last_success"] is not None and run["last_success"] <= run["started"]


def test_errors_are_kept_short():
    from application.models import periodicRuns
    error = RuntimeError("(sqlite3.OperationalError) no such column: servers.pinned\n[SQL: SELECT servers.id, ...]")
    assert periodicRuns.errorText(error) == "RuntimeError: (sqlite3.OperationalError) no such column: servers.pinned"
    assert len(periodicRuns.errorText(ValueError("x" * 500))) == periodicRuns.ERROR_MAX_LENGTH
    assert periodicRuns.errorText(KeyError()) == "KeyError"


def test_recording_never_fails_the_task(clean_runs, monkeypatch):
    import application
    from application.models import periodicRuns

    class BrokenRedis:
        def hget(self, *args):
            raise redis.ConnectionError("down")
    monkeypatch.setattr(application, "redisClient", BrokenRedis())
    ran = []
    with periodicRuns.recording("someTask"):
        ran.append(True)
    assert ran == [True]


def test_the_periodic_task_decorator_records_runs(app, clean_runs):
    from application import FlaskRedisHuey
    from application.models import periodicRuns
    huey = FlaskRedisHuey("app-health-test", url="redis://localhost:1/0", flaskApp=app)

    @huey.periodic_task(crontab(minute="*"))
    def everyMinuteTask():
        return "done"

    assert everyMinuteTask.call_local() == "done"
    assert periodicRuns.readRuns()["everyMinuteTask"]["outcome"] == "ok"


@pytest.mark.parametrize("schedule, text", [
    (crontab(minute="*"), "Every minute"),
    (crontab(minute="*/5"), "Every 5 minutes"),
    (crontab(minute="7"), "Hourly at :07"),
    (crontab(hour="3", minute="17"), "Daily at 03:17 UTC"),
    (crontab(minute="0", hour="*/6"), "Every 6 hours"),
    (crontab(minute="*/7"), "216 times a day"),
])
def test_schedules_are_described(schedule, text):
    from application.models import periodicRuns
    assert periodicRuns.describeSchedule(schedule) == text


def test_task_states(clean_runs):
    import application
    from application.models import periodicRuns
    huey = MemoryHuey("states", utc=True)

    @huey.periodic_task(crontab(minute="*"))
    def everyMinute():
        pass

    @huey.periodic_task(crontab(minute="7"))
    def hourly():
        pass

    @huey.periodic_task(crontab(hour="3", minute="17"))
    def daily():
        pass

    @huey.periodic_task(crontab(minute="*"))
    def broken():
        pass

    now = datetime.datetime(2026, 12, 3, 10, 30, 20, tzinfo=datetime.timezone.utc).timestamp()

    def record(name, started, **fields):
        application.redisClient.hset(periodicRuns.KEY_PERIODIC_RUNS, name, json.dumps(
            {"started": started, "finished": started + 1, "outcome": "ok", **fields}))
    record("everyMinute", now - 20)
    # Due at 10:07, not run since 09:07
    record("hourly", now - 3600 - 23 * 60)
    record("broken", now - 30, outcome="failed", error="KeyError: 'x'")

    states = {state["name"]: state for state in periodicRuns.taskStates(huey, now)}
    assert states["everyMinute"]["state"] == "ok" and states["everyMinute"]["every_minute"]
    assert states["hourly"]["state"] == "late" and states["hourly"]["schedule"] == "Hourly at :07"
    assert states["daily"]["state"] == "never" and states["daily"]["last"] is None
    assert states["broken"]["state"] == "failed"
    assert states["everyMinute"]["label"] == "Every minute"


def test_task_labels():
    from application.models import periodicRuns
    assert periodicRuns.taskLabel("rollupMetrics") == "Usage metrics roll-up and retention"
    assert periodicRuns.taskLabel("someNewTask") == "Some new task"


# Checks ----------------------------------------------------------------------------------------------------------

def test_status_is_for_administrators_only(client, auth_headers, make_user, fake_probes):
    user = make_user("app-health-reader@test.local")
    admin = make_user("app-health-admin@test.local", is_admin=True)

    assert client.get("/instance/app/status", headers=auth_headers(user)).status_code == 403
    assert client.post("/instance/app/actions/backup", headers=auth_headers(user)).status_code == 403
    response = client.get("/instance/app/status", headers=auth_headers(admin))
    assert response.status_code == 200
    status = response.json
    assert [check["key"] for check in status["checks"]] == ["schema", "workers", "scheduler", "redis", "storage",
                                                             "security"]
    assert set(status["actions"]) == {"update_schema", "backup", "compact", "integrity_check"}
    assert any(entry["label"] == "Python" for entry in status["about"])
    assert status["status"] in ("ok", "warning", "critical")


def test_schema_up_to_date(app, alembic_version):
    import application.models.appHealth as appHealth
    _, head = heads()
    alembic_version(*head)

    result, state = appHealth.checkSchema()
    assert state["state"] == "current" and state["pending"] == []
    assert result["status"] == "ok" and result["summary"] == "Up to date"
    assert appHealth.actionAvailability(state, {"size": 1, "wal_size": 0, "unused": 0}, 10 ** 9,
                                        appHealth.listBackups())["update_schema"]["available"] is False


def test_schema_with_pending_updates(app, alembic_version):
    import application.models.appHealth as appHealth
    script, head = heads()
    revisions = list(script.iterate_revisions("heads", "base"))
    alembic_version(revisions[2].revision)

    result, state = appHealth.checkSchema()
    assert state["state"] == "pending"
    # Oldest first, without the current one
    assert [pending["revision"] for pending in state["pending"]] == [revisions[1].revision, revisions[0].revision]
    assert result["status"] == "critical" and result["summary"] == "2 updates to apply"
    assert result["details"][-1].endswith(f"({head[0]})")
    actions = appHealth.actionAvailability(state, {"size": 1000, "wal_size": 0, "unused": 0}, 10 ** 9,
                                           appHealth.listBackups())
    assert actions["update_schema"]["available"] and actions["update_schema"]["pending"] == 2


def test_schema_newer_than_the_code(app, alembic_version):
    import application.models.appHealth as appHealth
    alembic_version("0123456789ab")

    result, state = appHealth.checkSchema()
    assert state["state"] == "ahead"
    assert result["status"] == "critical" and "newer" in result["summary"]


def test_administrators_reach_the_app_settings_while_the_schema_is_behind(client, db, auth_headers, make_user,
                                                                          fake_probes):
    """Users are loaded with their servers: without a column the code expects in `servers`, loading them fails. Logging
    in and the App settings still work, so that the schema can be updated from there"""
    from sqlalchemy import text
    admin = make_user("app-health-behind@test.local", is_admin=True)
    headers = auth_headers(admin)
    with db.engine.begin() as connection:
        connection.execute(text("ALTER TABLE servers DROP COLUMN pinned"))
    try:
        db.session.expunge_all()
        login = client.post("/login", json={"email": "app-health-behind@test.local", "password": "Password1234"})
        assert login.status_code == 200, login.json
        response = client.get("/instance/app/status", headers=headers)
        assert response.status_code == 200, response.json
        assert response.json["checks"][0]["key"] == "schema"
    finally:
        db.session.rollback()
        with db.engine.begin() as connection:
            connection.execute(text("ALTER TABLE servers ADD COLUMN pinned BOOLEAN DEFAULT '0' NOT NULL"))
        db.session.expunge_all()


def test_schema_never_initialized(app):
    import application.models.appHealth as appHealth
    result, state = appHealth.checkSchema()
    assert state["state"] == "empty" and len(state["pending"]) == len(list(heads()[0].iterate_revisions("heads", "base")))
    assert result["status"] == "critical"


def test_workers_checks(app, fake_probes):
    import application.models.appHealth as appHealth
    assert appHealth.checkWorkers()["status"] == "ok"
    assert appHealth.checkWorkers()["summary"] == "Answered in 30 ms"

    fake_probes["ping"] = 0.0002
    assert appHealth.checkWorkers()["summary"] == "Answered in under 1 ms"

    fake_probes["counts"] = {"pending": 150, "scheduled": 2}
    result = appHealth.checkWorkers()
    assert result["status"] == "warning" and "150 tasks waiting" in result["summary"]

    fake_probes["ping"] = None
    fake_probes["counts"] = {"pending": 3, "scheduled": 0}
    result = appHealth.checkWorkers()
    assert result["status"] == "critical" and result["details"] == ["3 tasks waiting"]

    fake_probes["ping"] = redis.ConnectionError("refused")
    assert appHealth.checkWorkers()["status"] == "critical"


def test_scheduled_tasks_check():
    import application.models.appHealth as appHealth
    now = 10_000_000.0

    def task(state, started=None, every_minute=True, label="Task", error=None, next_due=None):
        last = {"started": started, "error": error} if started else None
        return {"label": label, "state": state, "every_minute": every_minute, "last": last, "next_due": next_due}

    assert appHealth.checkScheduledTasks([], now)["status"] == "unknown"
    assert appHealth.checkScheduledTasks([task("never")], now)["status"] == "unknown"
    assert appHealth.checkScheduledTasks([task("ok", now - 30)], now)["status"] == "ok"
    down = appHealth.checkScheduledTasks([task("late", now - 3600, next_due=now - 3540)], now)
    assert down["status"] == "critical" and down["summary"] == "Nothing ran for 60 minutes"
    mixed = appHealth.checkScheduledTasks([
        task("ok", now - 30),
        task("failed", now - 40, label="Saved queries", error="KeyError: 'x'"),
        task("late", now - 7200, every_minute=False, label="Roll-up", next_due=now - 600),
    ], now)
    assert mixed["status"] == "warning" and mixed["summary"] == "1 failed and 1 late"
    assert mixed["details"] == ["Saved queries: last run failed (KeyError: 'x')", "Roll-up: late, due 10 minutes ago"]


def test_storage_thresholds():
    import application.models.appHealth as appHealth
    figures = {"size": 400 * 1024 ** 2, "wal_size": 4 * 1024 ** 2, "unused": 38 * 1024 ** 2}
    ok = appHealth.checkStorage(figures, 20 * 1024 ** 3)
    assert ok["status"] == "ok" and ok["summary"] == "Database 404 MB"
    assert ok["details"][0].startswith("38 MB unused")
    assert appHealth.checkStorage(figures, 900 * 1024 ** 2)["status"] == "warning"
    assert appHealth.checkStorage(figures, 100 * 1024 ** 2)["status"] == "critical"
    assert appHealth.checkStorage({"size": None, "wal_size": 0, "unused": None}, None)["status"] == "unknown"


def test_redis_unreachable(app, fake_probes):
    import application.models.appHealth as appHealth
    fake_probes["redis"] = redis.ConnectionError("refused")
    result, figures = appHealth.checkRedis()
    assert result["status"] == "critical" and figures is None


def test_security_findings(app, db, make_user):
    import application.models.appHealth as appHealth
    admin = make_user("app-health-default@test.local", is_admin=True)
    admin.must_change_password = True
    db.session.commit()
    try:
        with app.test_request_context("/", headers={"X-Forwarded-For": "203.0.113.9"}):
            result = appHealth.checkSecurity()
        texts = " ".join(result["details"])
        assert result["status"] == "critical"
        # The test configuration is the development one
        assert "development secret" in texts and "development configuration" in texts
        assert "app-health-default@test.local still has the published default password" in texts
        assert "TRUSTED_PROXIES is 0" in texts
    finally:
        admin.must_change_password = False
        db.session.commit()


def test_security_without_finding(app, monkeypatch):
    import application.models.appHealth as appHealth
    monkeypatch.setitem(app.config, "SECRET_KEY", "a generated secret")
    monkeypatch.setenv("FLASK_CONFIG", "config.ProductionConfig")
    with app.test_request_context("/"):
        result = appHealth.checkSecurity()
    assert result["status"] == "ok" and result["summary"] == "No known weakness"


def test_unfinished_key_rotation(app, monkeypatch):
    import application.models.appHealth as appHealth
    from cryptography.fernet import Fernet
    monkeypatch.setitem(app.config, "ENCRYPTION_KEY", f"{Fernet.generate_key().decode()},{Fernet.generate_key().decode()}")
    with app.test_request_context("/"):
        result = appHealth.checkSecurity()
    assert any("2 encryption keys are configured" in text for text in result["details"] + [result["summary"]])


def test_git_revision(tmp_path):
    import application.models.appHealth as appHealth
    main = tmp_path / "main"
    (main / ".git" / "refs" / "heads").mkdir(parents=True)
    (main / ".git" / "HEAD").write_text("ref: refs/heads/develop\n")
    (main / ".git" / "packed-refs").write_text("# pack-refs\n0123456789abcdef0123 refs/heads/develop\n")
    assert appHealth.gitRevision(main) == ("0123456789", "develop")

    # A worktree: .git is a file, the branch's ref is in the shared directory
    worktreeGitDir = main / ".git" / "worktrees" / "wt"
    worktreeGitDir.mkdir(parents=True)
    (worktreeGitDir / "HEAD").write_text("ref: refs/heads/feature\n")
    (worktreeGitDir / "commondir").write_text("../..\n")
    (main / ".git" / "refs" / "heads" / "feature").write_text("fedcba9876543210\n")
    worktree = tmp_path / "wt"
    worktree.mkdir()
    (worktree / ".git").write_text(f"gitdir: {worktreeGitDir}\n")
    assert appHealth.gitRevision(worktree) == ("fedcba9876", "feature")

    assert appHealth.gitRevision(tmp_path / "nowhere") is None


# Actions ---------------------------------------------------------------------------------------------------------

def test_backup(client, auth_headers, make_user, fake_probes):
    import application.models.appHealth as appHealth
    admin = make_user("app-health-admin@test.local", is_admin=True)

    response = client.post("/instance/app/actions/backup", headers=auth_headers(admin))
    assert response.status_code == 200, response.json
    assert response.json["ok"] and response.json["message"].startswith(f"Saved {appHealth.databasePath().stem}-")
    latest = response.json["status"]["actions"]["backup"]["latest"]
    path = appHealth.backupDirectory() / latest["name"]
    assert path.exists() and stat.S_IMODE(os.stat(path).st_mode) == 0o600

    import sqlite3
    copy = sqlite3.connect(path)
    try:
        assert copy.execute("SELECT count(*) FROM users").fetchone()[0] >= 1
    finally:
        copy.close()


def test_backup_needs_disk_space(client, auth_headers, make_user, fake_probes, monkeypatch):
    import application.models.appHealth as appHealth
    admin = make_user("app-health-admin@test.local", is_admin=True)
    monkeypatch.setattr(appHealth, "diskFree", lambda path: 10)

    response = client.post("/instance/app/actions/backup", headers=auth_headers(admin))
    assert response.status_code == 400
    assert response.json["message"].startswith("Not enough free disk space")
    assert response.json["status"]["actions"]["backup"]["available"] is False


def test_one_action_at_a_time(client, auth_headers, make_user, fake_probes):
    import application
    import application.models.appMaintenance as appMaintenance
    admin = make_user("app-health-admin@test.local", is_admin=True)
    application.redisClient.set(appMaintenance.LOCK_KEY, "update_schema:abc", ex=60)
    try:
        response = client.post("/instance/app/actions/compact", headers=auth_headers(admin))
    finally:
        application.redisClient.delete(appMaintenance.LOCK_KEY)
    assert response.status_code == 409
    assert response.json["message"] == "Updating the database schema is in progress: wait for it to finish"


def test_compact_and_integrity_check(client, auth_headers, make_user, fake_probes):
    admin = make_user("app-health-admin@test.local", is_admin=True)

    response = client.post("/instance/app/actions/compact", headers=auth_headers(admin))
    assert response.status_code == 200, response.json
    assert response.json["message"].startswith("Reclaimed ")

    response = client.post("/instance/app/actions/integrity_check", headers=auth_headers(admin))
    assert response.status_code == 200, response.json
    assert response.json["ok"] and response.json["message"] == "No damage found"


def test_unknown_action(client, auth_headers, make_user):
    admin = make_user("app-health-admin@test.local", is_admin=True)
    assert client.post("/instance/app/actions/drop_everything", headers=auth_headers(admin)).status_code == 404


def test_schema_update_backs_up_then_migrates(client, auth_headers, make_user, fake_probes, alembic_version,
                                              monkeypatch):
    import application.models.appMaintenance as appMaintenance
    admin = make_user("app-health-admin@test.local", is_admin=True)
    script, head = heads()
    revisions = list(script.iterate_revisions("heads", "base"))
    alembic_version(revisions[1].revision)
    output = (f"INFO  [alembic.runtime.migration] Context impl SQLiteImpl.\n"
              f"INFO  [alembic.runtime.migration] Running upgrade {revisions[1].revision} -> {head[0]}, "
              f"Servers can be pinned to the top of their fleet's table\n")
    monkeypatch.setattr(appMaintenance, "runMigrations", lambda: (0, output))

    response = client.post("/instance/app/actions/update_schema", headers=auth_headers(admin))
    assert response.status_code == 200, response.json
    assert response.json["message"] == "Applied 1 update"
    assert response.json["details"][0] == f"Servers can be pinned to the top of their fleet's table ({head[0]})"
    assert response.json["details"][1].startswith("Backup taken before: ")
    assert response.json["details"][1].endswith("-before-update.db")

    monkeypatch.setattr(appMaintenance, "runMigrations", lambda: (1, "Traceback\nsqlite3.OperationalError: boom"))
    response = client.post("/instance/app/actions/update_schema", headers=auth_headers(admin))
    assert response.status_code == 500
    assert response.json["message"] == "The update failed" and "OperationalError: boom" in response.json["output"]


def test_schema_update_refused_when_up_to_date(client, auth_headers, make_user, fake_probes, alembic_version):
    admin = make_user("app-health-admin@test.local", is_admin=True)
    alembic_version(*heads()[1])
    response = client.post("/instance/app/actions/update_schema", headers=auth_headers(admin))
    assert response.status_code == 400 and response.json["message"] == "The schema is already up to date"


def test_schema_update_runs_the_real_migrations(flask_cli):
    """From an older revision to the latest, in a process of its own like the web server"""
    script, head = heads()
    revisions = list(script.iterate_revisions("heads", "base"))
    flask_cli.upgrade(revisions[2].revision)

    code = (
        "from wsgi import app\n"
        "import json\n"
        "with app.test_request_context('/'):\n"
        "    from application.models import appHealth, appMaintenance\n"
        "    before = appHealth.schemaState()['state']\n"
        "    outcome = appMaintenance.updateSchema()\n"
        "    print(json.dumps({'before': before, 'after': appHealth.schemaState()['state'], 'outcome': outcome}))\n"
    )
    result = flask_cli.python(code, REDIS_PORT="1")
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout.strip().splitlines()[-1])
    assert report["before"] == "pending" and report["after"] == "current"
    assert report["outcome"]["message"] == "Applied 2 updates"
    backups = list((flask_cli.db_path.parent / "backups").glob("cli-*-before-update.db"))
    assert len(backups) == 1
