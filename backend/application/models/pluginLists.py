"""What a plugin acting on a server's content offers to pick: the taxonomies, galaxies, object templates or warninglists
the target servers have now, listed from each of them. Each server ships its own copy of these libraries, pinned to its MISP
version and possibly with its own additions, and the action looks every item up on the server it runs on: what the
servers list is what can be acted on.

Items are merged across the servers, with how many have each one and how many have it enabled (or active). A server
that cannot be listed is reported, not guessed from an older listing: it could not be acted on now either."""

import asyncio
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from application.models import mispOps

# The user waits for the listing when opening the form, as for a reference server
LISTING_TIMEOUT = 30
# A server that does not even accept the connection is given up on early: the others are listed meanwhile, but the
# form waits for the slowest
CONNECT_TIMEOUT = 5
MAX_CONCURRENCY = 10


@dataclass(frozen=True)
class Kind:
    index: Tuple[str, str, str]   # (url, model, what), as in `mispOps`
    rows: Callable[[list], list]   # index records → [{key, label, enabled, description, group}]
    words: Tuple[str, str]         # how the state reads: ('enabled', 'disabled')


def kinds() -> Dict[str, Kind]:
    # The reference server's lists name and group the items the way the baseline editor shows them
    from application.models.baselineReference import galaxyList, taxonomyList, templateList, warninglistList
    return {
        'taxonomy': Kind(mispOps.TAXONOMY_INDEX, taxonomyList, ('enabled', 'disabled')),
        'galaxy': Kind(mispOps.GALAXY_INDEX, galaxyList, ('enabled', 'disabled')),
        'object_template': Kind(mispOps.OBJECT_TEMPLATE_INDEX, templateList, ('active', 'inactive')),
        'warninglist': Kind(mispOps.WARNINGLIST_INDEX, warninglistList, ('enabled', 'disabled')),
    }


@dataclass
class Listing:
    kind: Kind
    listed: List = field(default_factory=list)     # servers listed, in the order given
    rows: Dict[int, list] = field(default_factory=dict)   # server id → its rows
    unlisted: List[dict] = field(default_factory=list)    # [{server_id, name, error}]

    def options(self) -> List[dict]:
        """The items of every listed server, once each, sorted by group then label. `coverage` counts the listed
        servers having the item (`present`) and having it enabled (`on`)"""
        merged: Dict[str, dict] = {}
        for server in self.listed:
            for row in self.rows.get(server.id, []):
                entry = merged.get(row['key'])
                if entry is None:
                    entry = merged[row['key']] = {
                        'text': row['label'],
                        'value': row['key'],
                        'description': row.get('description') or '',
                        'group': row.get('group') or '',
                        'present': 0,
                        'on': 0,
                    }
                entry['present'] += 1
                entry['on'] += 1 if row.get('enabled') else 0
        total = len(self.listed)
        options = []
        for entry in merged.values():
            present, on = entry.pop('present'), entry.pop('on')
            entry['coverage'] = {'present': present, 'on': on, 'total': total}
            entry['hint'] = hint(self.kind.words, present, on, total)
            if present < total:
                entry['hint_variant'] = 'warning'  # Acting on it fails where it is missing
            elif on == total:
                entry['hint_variant'] = 'success'  # Already as wanted everywhere, when enabling
            options.append(entry)
        grouped = any(option['group'] for option in options)
        for option in options:
            if grouped:
                # Under its group's header, a galaxy reads without the namespace its label starts with
                prefix = f"{option['group']} :: "
                if option['group'] and option['text'].startswith(prefix):
                    option['short'] = option['text'][len(prefix):]
                option['group'] = option['group'] or 'Other'
            else:
                del option['group']
        return sorted(options, key=lambda option: (option.get('group', '').lower(), option['text'].lower(),
                                                   option['value']))

    def parameters(self, parameters: List[dict]) -> dict:
        """The answer of `BasePlugin.actionParameters`"""
        return {
            'action_parameters': parameters,
            'listed': len(self.listed),
            'unlisted': self.unlisted,
        }


def hint(words: Tuple[str, str], present: int, on: int, total: int) -> str:
    """How an item stands on the servers: `enabled` for one server, `2/5 enabled · missing on 1` for several"""
    if total == 1:
        return words[0] if on else words[1]
    text = f'{on}/{total} {words[0]}'
    if present < total:
        text += f' · missing on {total - present}'
    return text


def fetchIndexes(servers: list, url: str) -> Dict[int, object]:
    """Server id → the decoded answer of `url` (or an error object), fetched from every server at once"""
    from application.models.utils import asyncFetcherManyServer
    answers: Dict[int, object] = {}

    def collect(server_id, result):
        answers[server_id] = result

    asyncio.run(asyncFetcherManyServer(servers, url, collect, timeout=LISTING_TIMEOUT, max_concurrency=MAX_CONCURRENCY,
                                       connect_timeout=CONNECT_TIMEOUT))
    return answers


def listAcross(servers: list, kindName: str, fetch: Optional[Callable] = None) -> Listing:
    """The items of kind `kindName` on each of `servers`. `fetch` stands in for `fetchIndexes` in tests"""
    kind = kinds()[kindName]
    url, model, what = kind.index
    listing = Listing(kind)
    reachable = []
    for server in servers:
        if not server.authkey:
            listing.unlisted.append(unlisted(server, 'This server has no API key'))
        else:
            reachable.append(server)
    answers = (fetch or fetchIndexes)(reachable, url) if reachable else {}
    for server in reachable:
        try:
            records = mispOps.decodedRecords(answers.get(server.id, {'error': 'No answer'}), model, what)
            listing.rows[server.id] = kind.rows(records)
            listing.listed.append(server)
        except mispOps.MispOpError as e:
            listing.unlisted.append(unlisted(server, e.message))
        except Exception as e:
            listing.unlisted.append(unlisted(server, f'Could not list the {what}: {e}'))
    return listing


def unlisted(server, error: str) -> dict:
    return {'server_id': server.id, 'name': server.name, 'error': error}


def previewToggle(servers: list, kindName: str, picked: List[str], state: bool, keyOf: Callable[[str], str],
                  fetch: Optional[Callable] = None) -> dict:
    """The preview of a toggle plugin: on each server, the picked items that would change, those already as asked and
    those the server does not hold. `keyOf` reads a picked value the way the action looks it up on a server"""
    from application.models.plugins import previewEntry, previewItem
    listing = listAcross(servers, kindName, fetch=fetch)
    wanted, other = listing.kind.words if state else tuple(reversed(listing.kind.words))
    errors = {entry['server_id']: entry['error'] for entry in listing.unlisted}
    entries = []
    for server in servers:
        if server.id in errors:
            entries.append(previewEntry(server, error=errors[server.id]))
            continue
        rows = {keyOf(row['key']): row for row in listing.rows.get(server.id, [])}
        change, unchanged, impossible = [], [], []
        for value in picked:
            row = rows.get(keyOf(value))
            if row is None:
                impossible.append(previewItem(value, value, 'not on this server'))
            elif bool(row['enabled']) == state:
                unchanged.append(previewItem(value, row['label'], f'already {wanted}'))
            else:
                change.append(previewItem(value, row['label'], f'{other} → {wanted}'))
        entries.append(previewEntry(server, change, unchanged, impossible))
    return {'servers': entries}


def pickedValues(values) -> List[str]:
    """The non-empty values of a picker, once each, in the order picked"""
    picked = []
    for value in values if isinstance(values, list) else []:
        if isinstance(value, str) and value.strip() and value.strip() not in picked:
            picked.append(value.strip())
    return picked
