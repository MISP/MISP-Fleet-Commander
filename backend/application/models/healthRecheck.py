"""Rechecking one issue on demand, so that a user who fixed something does not wait for the next scheduled refresh.

A recheck reads again only what the issue's rule reads (its `recheck`, see `RECHECKS` in `health.engine`), for the
issue's server, the way the scheduled monitoring would, then evaluates the server again. The answer says whether the
issue is still there, and which issues the recheck turned up that were not there before: an issue that clears because
the server stopped answering is not fixed, and the page says so.

It runs in the request: the page waits for a definite answer, and every check is bounded by the MISP request timeouts.
The data it reads is saved and published like any refresh, so other pages follow.
"""

import concurrent.futures
import time
import uuid
from typing import List, Optional

from flask import current_app

from application import redisModel
from application.DBModels import Server, db
from application.health import Context, evaluate_server
from application.models.health import HealthError, evaluateServers, issueServerId

# A recheck that never ended (a worker killed mid-way) stops blocking the next one after this long
LOCK_SECONDS = 5 * 60
# Servers whose organisations are listed at the same time, for an organisation mismatch
ORGANISATION_CONCURRENCY = 4


def lockKey(server_id: int, kind: str) -> str:
    return f"health-recheck:{server_id}:{kind}"


def findIssue(user, issue_id):
    """The server and the current issue behind an issue ID, with the IDs of every current issue of that server"""
    if not isinstance(issue_id, str) or issue_id == "":
        raise HealthError("`issue_id` is required")
    server_id = issueServerId(issue_id)
    server = Server.query.filter_by(id=server_id, user_id=user.id).first() if server_id is not None else None
    if server is None:
        raise HealthError("Unknown issue", 404)
    issues = evaluate_server(server, Context.for_user(user))
    issue = next((issue for issue in issues if issue.id == issue_id), None)
    if issue is None:
        raise HealthError("This issue is not current: it may have cleared since", 404)
    return server, issue, {issue.id for issue in issues}


def recheck(user, issue_id) -> dict:
    """Read again what the issue depends on, then evaluate its server again.
    `{issue_id, server_id, check, outcome: "cleared" | "remains", issue, appeared, issues, failed, checked_at}`:
    `issue` is the issue as it stands now (None once cleared), `appeared` the issues of the server that the recheck
    turned up, `issues` every current issue of the server, `failed` the servers that could not be read when that does
    not show as an issue (organisations)"""
    server, issue, before = findIssue(user, issue_id)
    kind = issue.recheck
    key, token = lockKey(server.id, kind), uuid.uuid4().hex
    if not redisModel.redisClient.set(key, token, nx=True, ex=LOCK_SECONDS):
        raise HealthError("This server is already being rechecked: try again when it ends", 409)
    try:
        failed = CHECKS[kind](user, server, issue) or []
    finally:
        if redisModel.redisClient.get(key) == token:
            redisModel.redisClient.delete(key)

    # What the check wrote was committed in other sessions (jobs, refreshes): read it, not what this one remembers
    db.session.expire_all()
    server = db.session.get(Server, server.id)
    issues = evaluateServers(user, [server]) if server is not None else []
    current = next((item for item in issues if item["id"] == issue_id), None)
    return {
        "issue_id": issue_id,
        "server_id": issue.server_id,
        "check": kind,
        "outcome": "remains" if current is not None else "cleared",
        "issue": current,
        "appeared": [item for item in issues if item["id"] not in before],
        "issues": issues,
        "failed": failed,
        "checked_at": int(time.time()),
    }


# Checks: each reads what one kind of rule reads, saves it and publishes the server's health, as the scheduled
# monitoring and the page's buttons do (they run the same tasks, here in the request). They return the servers that
# could not be read when that does not show as an issue of its own

def checkConnection(user, server, issue) -> None:
    from application.workers.tasks import doServerConnectionTestTask
    doServerConnectionTestTask.call_local(server.id)


def checkRefresh(user, server, issue) -> None:
    from application.workers.tasks import fetchServerInfoTask
    fetchServerInfoTask.call_local(server.id)


def checkLink(user, server, issue) -> None:
    """That one sync link (the issue's subject is the remote server's ID on that MISP)"""
    from application.workers.tasks import doLinkTestTask
    subject = issue.subject
    if subject is None or not str(subject).isdigit():
        return checkRefresh(user, server, issue)
    # The task skips a server whose links are already being tested: it would then answer from the old test
    if redisModel.redisClient.get(f"link-test-lock:{server.id}") is not None:
        raise HealthError("The sync links of this server are being tested right now: try again when it ends", 409)
    doLinkTestTask.call_local([server.id], remote_server_id=int(subject))


def checkSavedQuery(user, server, issue) -> None:
    """The saved query on this server only. Its subject is the saved query's ID (`<id>` or `<id>:unchecked`)"""
    from application.controllers.websocket import socketEmitter
    from application.models import jobRunner, savedQueries
    from application.models.userJobs import JobError
    savedId = str(issue.subject or "").split(":", 1)[0]
    if not savedId.isdigit():
        raise HealthError("This issue names no saved query", 400)
    try:
        job = savedQueries.recheckJob(user, int(savedId), server)
    except JobError as e:
        raise HealthError(e.message, e.status)
    jobRunner.run(job.id, socketEmitter, max_concurrency=1)


def checkOrganisations(user, server, issue) -> List[dict]:
    """The organisations of the server and of every server the mismatch names, listed again: the fix may have been
    made on any of them. Each new listing updates the fleet's findings and publishes the servers they change"""
    named = [entry.get("server_id") for entry in (issue.evidence or {}).get("servers", []) if isinstance(entry, dict)]
    ids = [server.id] + [server_id for server_id in dict.fromkeys(named) if isinstance(server_id, int)]
    servers = Server.query.filter(Server.id.in_(ids), Server.user_id == user.id).all()
    app = current_app._get_current_object()

    def listAgain(server_id: int) -> Optional[str]:
        from application.models import organisations
        with app.app_context():
            target = db.session.get(Server, server_id)
            if target is None:
                return None
            try:
                organisations.organisationsOf(target, refresh=True)
            except Exception as e:  # MispOpError, or anything else: the previous listing stays
                return getattr(e, "message", None) or str(e) or "The organisations could not be listed"
        return None

    failed = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(ORGANISATION_CONCURRENCY, len(servers)) or 1) as pool:
        errors = dict(zip([target.id for target in servers], pool.map(listAgain, [target.id for target in servers])))
    for target in servers:
        if errors.get(target.id):
            failed.append({"server_id": target.id, "server_name": target.name, "error": errors[target.id][:300]})
    return failed


def checkMap(user, server, issue) -> None:
    """A full refresh, then the findings of the Strategic View of the owner's fleets computed again here: the rules
    that read them (a sharing group's gap) would otherwise answer from those of before, until the change notice that
    the refresh schedules recomputes them a few seconds later"""
    from application.models import topology
    checkRefresh(user, server, issue)
    db.session.expire_all()
    redisModel.markTopologyComputing(user.id)
    try:
        topology.refreshFleets(user)
    finally:
        redisModel.clearTopologyComputing(user.id)


CHECKS = {
    "connection": checkConnection,
    "refresh": checkRefresh,
    "link": checkLink,
    "saved_query": checkSavedQuery,
    "organisations": checkOrganisations,
    "map": checkMap,
}
