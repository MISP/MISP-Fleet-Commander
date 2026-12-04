"""Organisations that do not line up across a fleet: the same UUID under other names, or the same name under other
UUIDs. Read from the digests each listing of a server's organisations leaves (see `models.organisationDigests`).

These matter because of sync: MISP matches organisations by UUID, and when sync brings a UUID it does not know under a
name that is taken, it creates a second organisation named `name_<random>`.

The organisation MISP creates on install is the exception: every server has its own, under the same default name and a
random UUID. Those are different organisations by design, so a clash over that name (and the copies sync makes of one)
is left out.
"""

import re
from typing import Optional

from application.health.engine import Finding, rule

# Servers named in an issue's detail before "and N more"
SHOWN_SERVERS = 3

# Names MISP gives the organisation it creates on install, when `MISP.org` is not set (`ORGNAME` on older versions),
# compared as `organisationDigests.normalisedName` does
INSTALL_ORGANISATION_NAMES = frozenset({"admin", "orgname"})


def findingsFor(ctx, server) -> dict:
    """The findings of the server's fleet, computed once per evaluation context"""
    fleet_id = getattr(server, "fleet_id", None)
    cache = ctx.organisation_findings
    if fleet_id not in cache:
        from application.models import organisationDigests
        cache[fleet_id] = organisationDigests.fleetFindings(fleet_id, getattr(server, "user_id", None))
    return cache[fleet_id]


def shortUuid(uuid: str) -> str:
    return f"{uuid[:8]}…"


def looksCaptured(theirName: str, ourName: str) -> bool:
    """MISP's name for an organisation sync brought in while the name was taken"""
    return re.fullmatch(re.escape(" ".join(ourName.split()).lower()) + r"_\d+",
                        " ".join(theirName.split()).lower()) is not None


def isInstallName(name: str) -> bool:
    return " ".join(str(name or "").split()).lower() in INSTALL_ORGANISATION_NAMES


def expectedClash(kind: str, entry: list, ourName: str) -> bool:
    """A clash over the name of the organisation each server creates on install: `other_uuid` and `split_there`
    clash over our name, `split_here` over theirs"""
    if kind in ("other_uuid", "split_there"):
        return isInstallName(ourName)
    if kind == "split_here":
        return isInstallName(entry[1])
    return False


def where(serverIds, names) -> str:
    if len(serverIds) == 1:
        return names.get(serverIds[0], f"server #{serverIds[0]}")
    return f"{len(serverIds)} servers"


def fragment(kind: str, entry: list, ourName: str, names: dict) -> str:
    server = names.get(entry[0], f"server #{entry[0]}")
    if kind == "other_uuid":
        return f"{server}: another UUID ({shortUuid(entry[1])})"
    if kind == "split_there":
        return f"{server}: named “{entry[1]}”, next to another “{ourName}” ({shortUuid(entry[2])})"
    if kind == "split_here":
        return f"{server}: named “{entry[1]}”, which is another organisation here ({shortUuid(entry[2])})"
    return f"{server}: named “{entry[1]}”"


def mismatchFinding(uuid: str, found: dict, names: dict) -> Optional[Finding]:
    ourName = found.get("name") or uuid
    found = {kind: [entry for entry in found.get(kind, []) if not expectedClash(kind, entry, ourName)]
             for kind in ("other_uuid", "split_there", "split_here", "renamed")}
    uuidServers = sorted({entry[0] for kind in ("other_uuid", "split_there", "split_here")
                          for entry in found.get(kind, [])}, key=lambda id: (names.get(id, "").lower(), id))
    nameServers = sorted({entry[0] for entry in found.get("renamed", [])},
                         key=lambda id: (names.get(id, "").lower(), id))
    if not uuidServers and not nameServers:
        return None
    fragments, evidence = [], []
    for kind in ("other_uuid", "split_there", "split_here", "renamed"):
        for entry in sorted(found.get(kind, []), key=lambda entry: (names.get(entry[0], "").lower(), entry[0])):
            fragments.append(fragment(kind, entry, ourName, names))
            item = {"server_id": entry[0], "server": names.get(entry[0]), "kind": kind}
            if kind == "other_uuid":
                item["uuid"] = entry[1]
            else:
                item["name"] = entry[1]
                if kind != "renamed":
                    item["uuid"] = entry[2]
            evidence.append(item)
    shown = "; ".join(fragments[:SHOWN_SERVERS])
    if len(fragments) > SHOWN_SERVERS:
        shown += f"; and {len(fragments) - SHOWN_SERVERS} more"
    if uuidServers:
        captured = any(looksCaptured(entry[1], ourName) for entry in found.get("split_there", []))
        consequence = ("Sync created that copy: MISP matches organisations by UUID, and renames an unknown one whose "
                       "name is taken." if captured else
                       "MISP matches organisations by UUID: synced data creates a second organisation where the name "
                       "is taken by another UUID.")
        return Finding(
            "warning",
            f"Organisation “{ourName}” has another UUID on {where(uuidServers, names)}",
            f"{shown}. {consequence}",
            subject=uuid,
            evidence={"uuid": uuid, "name": ourName, "servers": evidence},
            action={"kind": "open_tab", "target": "organisations", "uuid": uuid},
        )
    return Finding(
        "info",
        f"Organisation “{ourName}” has another name on {where(nameServers, names)}",
        f"{shown}. Sync matches organisations by UUID and keeps each server's name.",
        subject=uuid,
        evidence={"uuid": uuid, "name": ourName, "servers": evidence},
        action={"kind": "open_tab", "target": "organisations", "uuid": uuid},
    )


@rule("organisation_mismatch", "sync", recheck="organisations")
def organisationMismatch(state, ctx):
    server = state.server
    if getattr(server, "fleet_id", None) is None:
        return
    # Read once per fleet: whether this server's organisations were listed is in it (no question to Redis per server)
    fleet = findingsFor(ctx, server)
    if server.id not in fleet["compared"]:
        return
    names = fleet["servers"]
    for uuid, found in sorted(fleet["findings"].get(server.id, {}).items(),
                              key=lambda item: ((item[1].get("name") or "").lower(), item[0])):
        finding = mismatchFinding(uuid, found, names)
        if finding is not None:
            # The Strategic View's Organisations lens, on the conflict this organisation is in
            finding.map = {"fleet_id": server.fleet_id, "org": uuid}
            yield finding
