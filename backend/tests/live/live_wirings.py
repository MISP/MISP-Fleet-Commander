"""The scenarios of the live run: each wiring connects the lab's MISPs (a, b, c) in one way, then publishes a batch of
events. The engine predicts where each event goes; the run checks that MISP does the same.

Organisations: `a`, `b`, `c` are the instances' own organisations, `x` is one more. A link `X→Y` is X's Server entry
for Y; it authenticates on Y as a sync user of X's organisation, made for it."""

from dataclasses import dataclass, field
from typing import Dict, Optional, Tuple

INSTANCES = ('a', 'b', 'c')
ORGS = ('a', 'b', 'c', 'x')


@dataclass(frozen=True)
class Link:
    owner: str
    remote: str
    push: bool = False
    pull: bool = False
    internal: bool = False
    unpublish_event: bool = False
    # {'tags': {'OR': [names], 'NOT': [names]}, 'orgs': {'OR': [org keys], 'NOT': [org keys]}}: tag names become the
    # owner's tag IDs (push rules), organisation keys their UUIDs
    push_rules: Optional[dict] = None
    pull_rules: Optional[dict] = None
    # Role of the link's sync user on the remote: `sync` (MISP's own), `sync_no_publish`, `sync_internal`
    role: str = 'sync'
    # The link authenticates with a key the remote does not know
    bad_key: bool = False
    # The owner ties to this entry the sync user the remote's links log in as (MISP's `User.server_id`): what that user
    # pulls from the owner then goes through this entry's push rules
    tie: bool = False

    @property
    def key(self) -> Tuple[str, str]:
        return self.owner, self.remote


@dataclass(frozen=True)
class Group:
    """A sharing group created on `on`. `servers` lists Server entries of `on` (by remote instance)"""
    key: str
    on: str
    orgs: Tuple[str, ...]
    roaming: bool = True
    servers: Tuple[str, ...] = ()


@dataclass(frozen=True)
class Event:
    key: str
    source: str = 'a'
    distribution: int = 3
    group: Optional[str] = None
    creator: Optional[str] = None       # Organisation key; default: the source's own organisation
    tags: Tuple[str, ...] = ()
    why: str = ''


@dataclass(frozen=True)
class Wiring:
    key: str
    title: str
    links: Tuple[Link, ...]
    events: Tuple[Event, ...]
    groups: Tuple[Group, ...] = ()
    host_orgs: Dict[str, str] = field(default_factory=dict)        # instance → organisation key it takes as host org
    org_blocklist: Dict[str, Tuple[str, ...]] = field(default_factory=dict)
    block_rule_tags: Dict[str, Tuple[str, ...]] = field(default_factory=dict)
    # (target, source) pairs the map's findings must report as cut off
    cutoffs: Tuple[Tuple[str, str], ...] = ()

    def host_org(self, instance: str) -> str:
        return self.host_orgs.get(instance, instance)

    def link(self, owner: str, remote: str) -> Optional[Link]:
        return next((link for link in self.links if link.key == (owner, remote)), None)


def d(n: int, **kwargs) -> Event:
    return Event(f'd{n}', distribution=n, **kwargs)


WIRINGS = (
    Wiring(
        'push-chain', 'A pushes to B, B pushes to C',
        links=(Link('a', 'b', push=True), Link('b', 'c', push=True)),
        groups=(
            Group('abc', 'a', ('a', 'b', 'c')),
            Group('ab', 'a', ('a', 'b')),
            Group('abc-listed', 'a', ('a', 'b', 'c'), roaming=False, servers=('b',)),
            Group('abc-unlisted', 'a', ('a', 'b', 'c'), roaming=False),
        ),
        events=(
            d(0, why='your organisation only: never pushed'),
            d(1, why='this community: not pushed over a non-internal link'),
            d(2, why='connected communities: arrives at B as this community, goes no further'),
            d(3, why='all communities: B forwards it to C'),
            Event('sg-abc', distribution=4, group='abc', why='roaming SG of the three organisations'),
            Event('sg-ab', distribution=4, group='ab', why="roaming SG without C's organisation: stops at B"),
            Event('sg-listed', distribution=4, group='abc-listed', why="non-roaming SG listing A's link to B"),
            Event('sg-unlisted', distribution=4, group='abc-unlisted', why='non-roaming SG listing no link'),
        )),
    Wiring(
        'pull-chain', 'B pulls from A, C pulls from B',
        links=(Link('b', 'a', pull=True), Link('c', 'b', pull=True)),
        groups=(Group('abc', 'a', ('a', 'b', 'c')), Group('ab', 'a', ('a', 'b'))),
        events=(
            d(0), d(1, why='downgraded to your organisation only on pull'),
            d(2, why='downgraded at each pull'), d(3),
            Event('d0-own', distribution=0, creator='b',
                  why="owned by B's organisation: its sync user sees it whatever the distribution"),
            Event('sg-abc', distribution=4, group='abc'),
            Event('sg-ab', distribution=4, group='ab', why="C's sync user is not in the SG"),
        )),
    Wiring(
        'pull-then-push', 'C pulls from A and pushes to A and B',
        links=(Link('c', 'a', pull=True, push=True), Link('c', 'b', push=True)),
        events=(
            d(3, why='pulled by C, then pushed on to B (not back to A)'),
            d(2, why='C keeps it as this community: not pushed on'),
        )),
    Wiring(
        'internal-push', "A pushes to B over an internal link; B runs as A's organisation; B pushes to C",
        host_orgs={'b': 'a'},
        links=(Link('a', 'b', push=True, internal=True), Link('b', 'c', push=True)),
        events=(d(0), d(1), d(2)),
    ),
    Wiring(
        'internal-pull', "B pulls from A over an internal link with an internal sync user; B runs as A's organisation",
        host_orgs={'b': 'a'},
        links=(Link('b', 'a', pull=True, internal=True, role='sync_internal'),),
        events=(d(1), d(2)),
    ),
    Wiring(
        'internal-pull-plain-user', 'The same, but the sync user may not sync internally',
        host_orgs={'b': 'a'},
        links=(Link('b', 'a', pull=True, internal=True),),
        events=(d(1), d(2)),
    ),
    Wiring(
        'rules', 'Push and pull rules',
        links=(
            Link('a', 'b', push=True, push_rules={'tags': {'OR': ['lab:share']}, 'orgs': {'NOT': ['x']}}),
            Link('b', 'c', push=True, push_rules={'tags': {'NOT': ['lab:stop']}}),
            Link('c', 'a', pull=True, pull_rules={'tags': {'OR': ['lab:pull']}}),
        ),
        events=(
            Event('plain', why='no tag: neither pushed nor pulled'),
            Event('share', tags=('lab:share',)),
            Event('share-stop', tags=('lab:share', 'lab:stop')),
            Event('pull', tags=('lab:pull',)),
            Event('x-share', creator='x', tags=('lab:share',), why="the creator is excluded by A's push rules"),
        )),
    Wiring(
        'remote-rules-tags', "C pulls from B; B applies the push rules of its entry for C to C's sync user",
        links=(Link('c', 'b', pull=True), Link('b', 'c', push_rules={'tags': {'NOT': ['lab:private']}}, tie=True)),
        events=(
            Event('plain', source='b'),
            Event('private', source='b', tags=('lab:private',)),
        )),
    Wiring(
        'remote-rules-orgs', "The same with an organisation rule, which B compares with organisation IDs",
        links=(Link('c', 'b', pull=True), Link('b', 'c', push_rules={'orgs': {'OR': ['b']}}, tie=True)),
        events=(Event('plain', source='b'),),
    ),
    Wiring(
        'receivers', "B blocks an organisation and a tag; C's sync user may not publish",
        links=(Link('a', 'b', push=True), Link('a', 'c', push=True, role='sync_no_publish'),
               Link('c', 'b', push=True)),
        org_blocklist={'b': ('x',)},
        block_rule_tags={'b': ('lab:blocked',)},
        events=(
            Event('plain'),
            Event('x-plain', creator='x', why='B blocks the creator'),
            Event('blocked-tag', tags=('lab:blocked',), why='B blocks the tag'),
        )),
    Wiring(
        'unpublish-and-broken', 'A pushes to B unpublished, B pushes to C; A pushes to C with a wrong key',
        links=(Link('a', 'b', push=True, unpublish_event=True), Link('b', 'c', push=True),
               Link('a', 'c', push=True, bad_key=True)),
        events=(d(3, why='B keeps it unpublished, so it goes no further; A cannot reach C'),),
        cutoffs=(('c', 'a'),),
    ),
)
