"""The health of Fleet Commander itself, not of the MISP servers it watches: what the App settings panel shows.

Each check returns {key, title, status, summary, details, hint}, status being ok, warning, critical or unknown. The
wording is written here; the panel lays it out."""

from importlib import metadata
import os
from pathlib import Path
import platform
import shutil
import sqlite3
import time

from flask import current_app, request
import redis

import application
from application.models import periodicRuns

STARTED_AT = time.time()
BACKEND_DIR = Path(application.__file__).resolve().parent.parent
REPOSITORY_DIR = BACKEND_DIR.parent

STATUS_RANK = {'ok': 0, 'unknown': 0, 'warning': 1, 'critical': 2}

WORKER_PING_TIMEOUT = 2
QUEUE_BACKLOG_WARNING = 100
DISK_FREE_WARNING = 1024 ** 3
DISK_FREE_CRITICAL = 256 * 1024 ** 2

# Created by the first migration, with this password published in the README
DEFAULT_PASSWORD = 'Password1234'
DEVELOPMENT_SECRET = 'secret'


def check(key, title, status, summary, details=None, hint=None):
    return {'key': key, 'title': title, 'status': status, 'summary': summary, 'details': details or [], 'hint': hint}


def worst(statuses):
    worst = 'ok'
    for status in statuses:
        if STATUS_RANK.get(status, 0) > STATUS_RANK[worst]:
            worst = status
    return worst


def formatBytes(size):
    if size is None:
        return 'unknown'
    for unit in ('bytes', 'kB', 'MB', 'GB', 'TB'):
        if size < 1024 or unit == 'TB':
            if unit == 'bytes':
                return f'{int(size)} bytes'
            return f'{size:.1f} {unit}' if size < 10 else f'{size:.0f} {unit}'
        size /= 1024


def formatLatency(seconds):
    milliseconds = seconds * 1000
    return 'under 1 ms' if milliseconds < 1 else f'{milliseconds:.0f} ms'


def plural(count, word, words=None):
    return f'{count} {word if count == 1 else (words or word + "s")}'


# Database --------------------------------------------------------------------------------------------------------

def databasePath():
    """The SQLite file of the application"""
    return Path(application.db.engine.url.database).resolve()


def migrationsDirectory():
    directory = Path(current_app.extensions['migrate'].directory)
    return directory if directory.is_absolute() else BACKEND_DIR / directory


def schemaState():
    """{state, current, heads, pending: [{revision, message}] oldest first}. state: current, pending, ahead (the
    database has a revision this code does not know), empty (no migration ever ran), multiple-heads, error"""
    from alembic.config import Config
    from alembic.runtime.migration import MigrationContext
    from alembic.script import ScriptDirectory
    from alembic.script.revision import RevisionError
    from alembic.util import CommandError
    from sqlalchemy import inspect

    config = Config()
    config.set_main_option('script_location', str(migrationsDirectory()))
    script = ScriptDirectory.from_config(config)
    heads = list(script.get_heads())
    with application.db.engine.connect() as connection:
        initialized = inspect(connection).has_table('alembic_version')
        current = list(MigrationContext.configure(connection).get_current_heads()) if initialized else []
    state = {'state': 'current', 'current': current, 'heads': heads, 'pending': []}
    if not current:
        state['state'] = 'empty'
        lower = 'base'
    else:
        lower = tuple(current)
    try:
        pending = list(script.iterate_revisions('heads', lower))
    except (CommandError, RevisionError):
        state['state'] = 'ahead'
        return state
    if current:
        pending = [revision for revision in pending if revision.revision not in current]
    state['pending'] = [{'revision': revision.revision, 'message': revisionMessage(revision)} for revision in reversed(pending)]
    if len(heads) > 1:
        state['state'] = 'multiple-heads'
    elif current and state['pending']:
        state['state'] = 'pending'
    return state


def revisionMessage(revision):
    message = (revision.doc or '').strip().splitlines()[0] if revision.doc else ''
    return '' if message in ('', 'empty message') else message


def checkSchema():
    title = 'Database schema'
    try:
        state = schemaState()
    except Exception as e:
        return check('schema', title, 'unknown', 'Could not read the schema revision', [str(e)]), None
    pending = state['pending']
    revision = ', '.join(state['current']) or 'none'
    if state['state'] == 'current':
        return check('schema', title, 'ok', 'Up to date', [f'Revision {revision}']), state
    if state['state'] == 'ahead':
        return check('schema', title, 'critical', 'The database is newer than this version of Fleet Commander',
                     [f'Database revision {revision}, unknown to this code (latest {", ".join(state["heads"])})'],
                     'Run the version of Fleet Commander that last updated this database, or restore a backup.'), state
    if state['state'] == 'multiple-heads':
        return check('schema', title, 'warning', 'The migrations of this code have several heads',
                     [f'Heads {", ".join(state["heads"])}', f'Database revision {revision}'],
                     'The code needs a merge migration before the schema can be updated.'), state
    details = [f'{revision.get("message") or "Revision"} ({revision["revision"]})' for revision in pending]
    if state['state'] == 'empty':
        return check('schema', title, 'critical', 'The database has not been initialized', details,
                     'Update the schema, here or with `flask db upgrade`.'), state
    return check('schema', title, 'critical', f'{plural(len(pending), "update")} to apply', details,
                 'Features that rely on them fail until the schema is updated, here or with `flask db upgrade`.'), state


def sqliteFigures(path):
    """{size, wal_size, unused, page_size, journal_mode} of the database file"""
    figures = {'size': None, 'wal_size': 0, 'unused': None, 'journal_mode': None}
    try:
        figures['size'] = path.stat().st_size
    except OSError:
        return figures
    walPath = Path(f'{path}-wal')
    if walPath.exists():
        figures['wal_size'] = walPath.stat().st_size
    try:
        connection = sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=5)
        try:
            pageSize = connection.execute('PRAGMA page_size').fetchone()[0]
            freePages = connection.execute('PRAGMA freelist_count').fetchone()[0]
            figures['unused'] = pageSize * freePages
            figures['journal_mode'] = connection.execute('PRAGMA journal_mode').fetchone()[0]
        finally:
            connection.close()
    except sqlite3.Error:
        pass
    return figures


def diskFree(path):
    try:
        return shutil.disk_usage(path.parent).free
    except OSError:
        return None


def checkStorage(figures, free):
    title = 'Storage'
    size = figures['size']
    if size is None:
        return check('storage', title, 'unknown', 'The database file cannot be read')
    total = size + figures['wal_size']
    summary = f'Database {formatBytes(total)}'
    details = []
    if figures['unused']:
        details.append(f'{formatBytes(figures["unused"])} unused inside the file, left by deleted data')
    if free is None:
        details.append('Free disk space unknown')
        return check('storage', title, 'ok', summary, details)
    details.append(f'{formatBytes(free)} free on its disk')
    if free < DISK_FREE_CRITICAL:
        return check('storage', title, 'critical', f'Only {formatBytes(free)} free next to the database', details,
                     'Free disk space: once the disk is full, nothing is recorded anymore.')
    if free < DISK_FREE_WARNING:
        return check('storage', title, 'warning', f'{formatBytes(free)} free next to the database', details,
                     'Free disk space, or shorten the retention of the usage metrics.')
    return check('storage', title, 'ok', summary, details)


def backupDirectory():
    return databasePath().parent / 'backups'


def listBackups():
    """{count, total_size, latest: {name, size, created}}"""
    directory = backupDirectory()
    backups = []
    if directory.is_dir():
        for entry in directory.iterdir():
            if entry.is_file() and entry.suffix == '.db':
                stat = entry.stat()
                backups.append({'name': entry.name, 'size': stat.st_size, 'created': stat.st_mtime})
    backups.sort(key=lambda backup: backup['created'])
    return {
        'directory': str(directory),
        'count': len(backups),
        'total_size': sum(backup['size'] for backup in backups),
        'latest': backups[-1] if backups else None,
    }


# Workers and scheduler -------------------------------------------------------------------------------------------

def hueyApp():
    from application.workers.tasks import huey_app
    return huey_app


def pingWorkers(timeout=WORKER_PING_TIMEOUT):
    """Seconds a worker took to answer, None if none did in time"""
    from application.controllers.instance import workers_health_check
    started = time.monotonic()
    if workers_health_check(timeout=timeout):
        return time.monotonic() - started
    return None


def queueCounts():
    huey = hueyApp()
    return {'pending': huey.pending_count(), 'scheduled': huey.scheduled_count()}


def checkWorkers():
    title = 'Workers'
    try:
        answeredIn = pingWorkers()
        counts = queueCounts()
    except redis.RedisError as e:
        return check('workers', title, 'critical', 'The task queue cannot be reached', [str(e)],
                     'Check that Redis runs and that the workers can reach it.')
    details = [f'{plural(counts["pending"], "task")} waiting']
    if counts['scheduled']:
        details[0] += f', {counts["scheduled"]} scheduled for later'
    if answeredIn is None:
        return check('workers', title, 'critical', f'No worker answered within {WORKER_PING_TIMEOUT} seconds', details,
                     'Start the workers (`huey_consumer`, the `workers` service with Docker): refreshes, jobs, '
                     'queries and monitoring wait for them.')
    summary = f'Answered in {formatLatency(answeredIn)}'
    if counts['pending'] >= QUEUE_BACKLOG_WARNING:
        return check('workers', title, 'warning', f'{counts["pending"]} tasks waiting: the workers are falling behind',
                     [summary] + details[1:],
                     'Start more workers, or make the monitoring and refreshes less frequent.')
    return check('workers', title, 'ok', summary, details)


def checkScheduledTasks(tasks, now):
    title = 'Scheduled tasks'
    if not tasks:
        return check('scheduler', title, 'unknown', 'No scheduled task is registered')
    ran = [task for task in tasks if task['last']]
    if not ran:
        return check('scheduler', title, 'unknown', 'No run recorded yet',
                     ['Runs are recorded since this version; tasks due every minute show up within a minute or two '
                      'of the workers starting.'])
    lastStart = max(task['last'].get('started') or 0 for task in ran)
    everyMinute = any(task['every_minute'] for task in tasks)
    failed = [task for task in tasks if task['state'] == 'failed']
    late = [task for task in tasks if task['state'] == 'late']
    if everyMinute and now - lastStart > periodicRuns.SCHEDULER_DOWN_AFTER_SECONDS:
        minutes = int((now - lastStart) // 60)
        return check('scheduler', title, 'critical', f'Nothing ran for {minutes} minutes',
                     [f'{plural(len(tasks), "task")}, some due every minute'],
                     'The workers do not run the scheduled tasks: check that they run without `--no-periodic` '
                     '(`-n`) and that one of them is not stuck.')
    details = [f'{task["label"]}: last run failed ({(task["last"] or {}).get("error") or "no error message"})'
               for task in failed]
    details += [f'{task["label"]}: late, due {int((now - task["next_due"]) // 60)} minutes ago' for task in late]
    if failed or late:
        problems = []
        if failed:
            problems.append(f'{len(failed)} failed')
        if late:
            problems.append(f'{len(late)} late')
        return check('scheduler', title, 'warning', ' and '.join(problems).capitalize(), details,
                     'The workers\' log has the details of failed runs.' if failed else
                     'Busy workers delay the scheduled tasks: see the tasks waiting under Workers.')
    return check('scheduler', title, 'ok', f'{plural(len(tasks), "task")} on schedule',
                 [f'Last run {int(now - lastStart)} seconds ago' if now - lastStart < 120 else
                  f'Last run {int((now - lastStart) // 60)} minutes ago'])


# Redis -----------------------------------------------------------------------------------------------------------

def redisFigures():
    client = application.redisClient
    started = time.monotonic()
    client.ping()
    latency = time.monotonic() - started
    server = client.info('server')
    memory = client.info('memory')
    return {'latency': latency, 'version': server.get('redis_version'), 'used_memory': memory.get('used_memory'),
            'maxmemory': memory.get('maxmemory') or 0}


def checkRedis():
    title = 'Redis'
    try:
        figures = redisFigures()
    except redis.RedisError as e:
        return check('redis', title, 'critical', 'Cannot be reached', [str(e)],
                     'Fleet Commander keeps the servers\' status, the task queue and live updates in Redis: start it, '
                     'or check REDIS_URL and REDIS_PORT.'), None
    details = [f'Version {figures["version"]}' if figures['version'] else 'Version unknown',
               f'{formatBytes(figures["used_memory"])} of memory used'
               + (f' of {formatBytes(figures["maxmemory"])}' if figures['maxmemory'] else '')]
    return check('redis', title, 'ok', f'Answered in {formatLatency(figures["latency"])}', details), figures


# Security --------------------------------------------------------------------------------------------------------

def accountsWithDefaultPassword():
    """Emails of the administrators that still have the published password. Only those that must change their
    password are tested (bcrypt is slow): the provisioned administrator is one of them until it does"""
    from sqlalchemy.orm import lazyload, load_only
    from application.DBModels import User
    # Read alone: the joined servers fail to load while the schema is behind
    accounts = User.query.options(lazyload('*'), load_only(User.email, User.hashed_password)) \
        .filter_by(must_change_password=True, is_admin=True).all()
    return [account.email for account in accounts if account.verify_password(DEFAULT_PASSWORD)]


def encryptionKeys():
    """(number of keys, where they come from)"""
    from application import crypto
    keys = crypto.parseKeys(current_app.config.get('ENCRYPTION_KEY'))
    if keys:
        return len(keys), 'MFC_ENCRYPTION_KEY'
    keyFile = Path(current_app.config['ENCRYPTION_KEY_FILE'])
    return len(crypto.readKeyFile(keyFile)), str(keyFile)


def checkSecurity():
    title = 'Security'
    findings = []  # (status, text, hint)
    if current_app.config.get('SECRET_KEY') == DEVELOPMENT_SECRET:
        findings.append(('critical', 'Session tokens are signed with the development secret: anyone can forge a login',
                         'Use the production configuration (FLASK_CONFIG=config.ProductionConfig), or set SECRET_KEY.'))
    if current_app.debug or 'Development' in os.environ.get('FLASK_CONFIG', ''):
        findings.append(('warning', 'The development configuration is in use',
                         'Run with FLASK_CONFIG=config.ProductionConfig.'))
    try:
        defaults = accountsWithDefaultPassword()
    except Exception:
        application.db.session.rollback()
        defaults = []
    if defaults:
        findings.append(('critical', f'{", ".join(defaults)} still {"has" if len(defaults) == 1 else "have"} the '
                                     'published default password: whoever logs in first chooses the new one',
                         'Log in with that account and change its password, or delete it.'))
    try:
        keyCount, keySource = encryptionKeys()
    except Exception:
        keyCount, keySource = 0, None
    if keyCount > 1:
        findings.append(('warning', f'{keyCount} encryption keys are configured ({keySource}): a key rotation is not '
                                    'finished',
                         'Run `flask security rotate-key`, then keep only the first key.'))
    trustedProxies = str(current_app.config.get('TRUSTED_PROXIES') or '0').strip()
    if trustedProxies == '0' and request.headers.get('X-Forwarded-For'):
        findings.append(('warning', 'Requests come through a reverse proxy, but TRUSTED_PROXIES is 0',
                         'Set TRUSTED_PROXIES to the number of proxies: failed logins are otherwise counted for the '
                         'proxy\'s address, so anyone can lock any account out.'))
    if not findings:
        details = ['Session tokens signed with a generated secret' if not os.environ.get('SECRET_KEY')
                   else 'Session tokens signed with SECRET_KEY']
        if keySource:
            details.append(f'Encryption key from {keySource}: back it up apart from the database')
        return check('security', title, 'ok', 'No known weakness', details)
    status = worst(finding[0] for finding in findings)
    summary = findings[0][1] if len(findings) == 1 else plural(len(findings), 'finding')
    details = [finding[1] for finding in findings] if len(findings) > 1 else []
    hint = ' '.join(finding[2] for finding in findings)
    return check('security', title, status, summary, details, hint)


# About -----------------------------------------------------------------------------------------------------------

def gitRevision(repository=REPOSITORY_DIR):
    """(short commit, branch or None) of a git checkout, read from its files; None when the code is not one"""
    gitPath = repository / '.git'
    try:
        if gitPath.is_file():
            # A worktree: `.git` names its git directory, whose `commondir` holds the shared refs
            gitDir = Path(gitPath.read_text().strip().split('gitdir:', 1)[1].strip())
            if not gitDir.is_absolute():
                gitDir = (repository / gitDir).resolve()
        elif gitPath.is_dir():
            gitDir = gitPath
        else:
            return None
        commonDir = gitDir
        if (gitDir / 'commondir').is_file():
            commonDir = (gitDir / (gitDir / 'commondir').read_text().strip()).resolve()
        head = (gitDir / 'HEAD').read_text().strip()
        if not head.startswith('ref:'):
            return head[:10], None
        ref = head.split(':', 1)[1].strip()
        branch = ref.removeprefix('refs/heads/')
        for refsDir in (gitDir, commonDir):
            refFile = refsDir / ref
            if refFile.is_file():
                return refFile.read_text().strip()[:10], branch
        packed = commonDir / 'packed-refs'
        if packed.is_file():
            for line in packed.read_text().splitlines():
                parts = line.split()
                if len(parts) == 2 and parts[1] == ref:
                    return parts[0][:10], branch
        return None
    except (OSError, IndexError):
        return None


def packageVersion(name):
    """Version of an installed package, else of an importable module that tells it (MispQL from its source tree)"""
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        pass
    try:
        module = __import__(name)
    except ImportError:
        return None
    return getattr(module, '__version__', None)


def about(redisInfo):
    entries = []
    revision = gitRevision()
    if revision:
        commit, branch = revision
        entries.append({'label': 'Fleet Commander', 'value': f'{commit} ({branch})' if branch else commit})
    entries.append({'label': 'Web server started', 'value': STARTED_AT, 'type': 'time'})
    entries.append({'label': 'Python', 'value': platform.python_version()})
    for label, package in (('Flask', 'flask'), ('SQLAlchemy', 'sqlalchemy'), ('Alembic', 'alembic'),
                           ('Huey', 'huey'), ('MispQL', 'mispql')):
        version = packageVersion(package)
        if version:
            entries.append({'label': label, 'value': version})
    entries.append({'label': 'SQLite', 'value': sqlite3.sqlite_version})
    if redisInfo and redisInfo.get('version'):
        entries.append({'label': 'Redis server', 'value': redisInfo['version']})
    return entries


# Status ----------------------------------------------------------------------------------------------------------

UNUSED_SPACE_WORTH_COMPACTING = 1024 ** 2


def actionAvailability(schema, figures, free, backups):
    size = figures['size']
    needed = int((size or 0) * 1.1) + figures['wal_size']
    enoughSpace = free is None or free >= needed
    noSpace = f'{formatBytes(needed)} of free disk space is needed, {formatBytes(free)} is free'
    schemaState = schema['state'] if schema else None
    update = {'available': False, 'reason': None, 'pending': len(schema['pending']) if schema else 0}
    if schemaState in ('pending', 'empty'):
        update['available'] = enoughSpace
        update['reason'] = None if enoughSpace else noSpace
    elif schemaState == 'current':
        update['reason'] = 'The schema is up to date'
    elif schemaState == 'ahead':
        update['reason'] = 'The database is newer than this code'
    elif schemaState == 'multiple-heads':
        update['reason'] = 'The migrations need a merge first'
    else:
        update['reason'] = 'The schema revision cannot be read'
    unused = figures['unused'] or 0
    compact = {'available': unused >= UNUSED_SPACE_WORTH_COMPACTING and enoughSpace, 'unused': unused,
               'reason': None}
    if unused < UNUSED_SPACE_WORTH_COMPACTING:
        compact['reason'] = 'Nothing to reclaim' if unused == 0 else f'Only {formatBytes(unused)} to reclaim'
    elif not enoughSpace:
        compact['reason'] = noSpace
    return {
        'update_schema': update,
        'backup': {'available': size is not None and enoughSpace, 'size': size,
                   'reason': None if enoughSpace else noSpace, 'latest': backups['latest'], 'count': backups['count'],
                   'total_size': backups['total_size']},
        'compact': compact,
        'integrity_check': {'available': size is not None, 'reason': None},
    }


def status():
    now = time.time()
    schemaCheck, schema = checkSchema()
    path = databasePath()
    figures = sqliteFigures(path)
    free = diskFree(path)
    redisCheck, redisInfo = checkRedis()
    try:
        tasks = periodicRuns.taskStates(hueyApp(), now)
    except Exception:
        tasks = []
    checks = [
        schemaCheck,
        checkWorkers(),
        checkScheduledTasks(tasks, now),
        redisCheck,
        checkStorage(figures, free),
        checkSecurity(),
    ]
    backups = listBackups()
    return {
        'checked_at': now,
        'status': worst(check['status'] for check in checks),
        'checks': checks,
        'tasks': tasks,
        'database': {'path': str(path), 'size': figures['size'], 'wal_size': figures['wal_size'],
                     'unused': figures['unused'], 'free': free, 'journal_mode': figures['journal_mode']},
        'actions': actionAvailability(schema, figures, free, backups),
        'about': about(redisInfo),
    }
