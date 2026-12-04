"""What the Strategic View finds, on the issues of Needs attention (see `topology/healthView.py`).

- A cut-off creates no issue of its own: the issue behind each of its causes (a broken link's `sync_link` issue, the
  `prio` worker issue of a server that won't forward) gains its impact. Impact raises an issue in the order, never its
  severity.
- A sharing group that lists a server its events don't reach is an issue of the server holding the group.

Both are read from the stored view of each fleet's latest findings: nothing here builds a graph (the graph is built
from health issues).
"""

from application.health.engine import Finding, enrich_issues, rule
from application.topology.graph import WORKER_STOP_RULES
from application.topology.healthView import gapsOf, impact

# Stop reasons spelled out in a sharing group gap's detail before "and N more"
SHOWN_REASONS = 3


def viewsFor(ctx, server) -> list:
    """The health views of the fleets of the server's owner, read once per owner and evaluation"""
    userId = getattr(server, "user_id", None)
    if userId is None:
        return []
    cache = ctx.topology_views
    if userId not in cache:
        from application.models.topology import healthViews
        cache[userId] = healthViews(userId)
    return cache[userId]


def carriesImpact(issue) -> bool:
    return issue.rule == "sync_link" or (issue.rule in WORKER_STOP_RULES and issue.subject in (None, "prio"))


@enrich_issues
def cutOffImpact(issues, state, ctx):
    candidates = [issue for issue in issues if carriesImpact(issue)]
    if not candidates:
        return
    views = viewsFor(ctx, state.server)
    if not views:
        return
    fleetId = getattr(state.server, "fleet_id", None)
    for issue in candidates:
        found = impact(views, issue.id, fleetId)
        if found is None:
            continue
        issue.impact = found
        if fleetId is None:
            continue
        place = dict(issue.map or {"fleet_id": fleetId})
        if issue.rule != "sync_link":
            place["node"] = f"server:{state.server.id}"
        if found["finding"]:
            place["finding"] = found["finding"]
        issue.map = place


def stopsText(reasons) -> str:
    messages = []
    for reason in reasons:
        message = (reason.get("message") or "").rstrip(".")
        if message and message not in messages:
            messages.append(message)
    if not messages:
        return "No server the event reaches sends events there."
    shown = "; ".join(messages[:SHOWN_REASONS])
    if len(messages) > SHOWN_REASONS:
        shown += f"; and {len(messages) - SHOWN_REASONS} more"
    return f"{shown}."


@rule("sg_gap", "sharing_groups", recheck="map")
def sharingGroupGap(state, ctx):
    """One issue per server a sharing group of this server lists (by one of its links) that an event created in the
    group here doesn't reach, even with every link working"""
    server = state.server
    fleetId = getattr(server, "fleet_id", None)
    if fleetId is None:
        return
    for gap in gapsOf(viewsFor(ctx, server), server.id, fleetId):
        group = gap["sharing_group"]
        place = {"fleet_id": fleetId, "finding": gap["finding"]}
        yield Finding(
            "warning",
            f"Sharing group “{group['name']}” lists {gap['target_label']}, but its events don't get there",
            stopsText(gap["reasons"]),
            subject=gap["subject"],
            evidence={"sharing_group": group, "target": {"key": gap["target"], "label": gap["target_label"]},
                      "link_id": gap["link_id"], "org": gap["org"], "reasons": gap["reasons"],
                      "finding": gap["finding"]},
            action=dict(place, kind="open_map"),
            map=place,
        )
