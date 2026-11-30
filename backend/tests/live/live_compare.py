"""What the engine predicted against what MISP did, per event and instance, and the report of a run"""

import json
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional

OK = 'ok'
MISSING = 'missing'              # Predicted reached, absent
UNEXPECTED = 'unexpected'        # Predicted unreached, present
COPY = 'copy differs'            # Present as predicted, but not one of the predicted copies
TIMING = 'timing'                # Arrived after another number of pull rounds than predicted
MAYBE = 'maybe'                  # The engine was not sure: reported, never a failure
FAILURES = (MISSING, UNEXPECTED, COPY, TIMING)

COPY_FIELDS = ('distribution', 'sharing_group', 'published', 'owner')


def normalised(copy: dict) -> tuple:
    def value(name):
        found = copy.get(name)
        return found.lower() if isinstance(found, str) else found
    return tuple(value(name) for name in COPY_FIELDS)


@dataclass
class Row:
    wiring: str
    event: str
    instance: str
    predicted: str
    actual: str
    verdict: str
    detail: str = ''
    reasons: List[str] = field(default_factory=list)

    @property
    def failed(self) -> bool:
        return self.verdict in FAILURES


def describe(copy: Optional[dict], orgNames: Dict[str, str]) -> str:
    if copy is None:
        return 'absent'
    owner = orgNames.get((copy.get('owner') or '').lower(), copy.get('owner'))
    group = f" sg={copy['sharing_group'][:8]}" if copy.get('sharing_group') else ''
    published = 'published' if copy.get('published') else 'unpublished'
    timing = f", round {copy['round']}" if copy.get('round') is not None else ''
    return f"d{copy.get('distribution')}{group} {published} owner={owner}{timing}"


def predictedText(node: dict, orgNames: Dict[str, str]) -> str:
    status = node.get('status')
    if status in (None, 'unreached'):
        return 'unreached'
    copies = ' | '.join(describe(dict(copy, round=None), orgNames) + ('' if copy.get('certain') else ' (maybe)')
                        for copy in node.get('copies') or [])
    return f"{status} after {node.get('pulls')} pull(s): {copies}"


def compare(node: dict, actual: Optional[dict]) -> tuple:
    """(verdict, detail) for one instance"""
    status = node.get('status', 'unreached')
    if status == 'source':
        return (OK, '') if actual is not None else (MISSING, 'the source lost its own event')
    if status == 'maybe':
        return MAYBE, 'present' if actual is not None else 'absent'
    if status == 'unreached':
        return (UNEXPECTED, '') if actual is not None else (OK, '')
    if actual is None:
        return MISSING, ''
    copies = {normalised(copy) for copy in node.get('copies') or []}
    if normalised(actual) not in copies:
        return COPY, ''
    if actual.get('round') != node.get('pulls'):
        return TIMING, f"predicted after {node.get('pulls')} pull round(s), arrived in round {actual.get('round')}"
    return OK, ''


def reasonsInto(prediction: dict, edges: Dict[str, dict], node: str) -> List[str]:
    """The engine's reasons on the mechanisms that lead into `node`"""
    found = []
    for edgeId, edge in (prediction.get('edges') or {}).items():
        if edges.get(edgeId, {}).get('to') != node:
            continue
        for mechanismId, outcome in edge.get('mechanisms', {}).items():
            for reason in outcome.get('reasons') or []:
                found.append(f"{mechanismId}: {outcome.get('result')}: {reason.get('code')}: {reason.get('message')}")
    return found


def rowsFor(wiring: str, event: str, prediction: dict, actual: Dict[str, Optional[dict]], mfc, edges: Dict[str, dict],
            orgNames: Dict[str, str]) -> List[Row]:
    rows = []
    for name in sorted(actual):
        node = prediction['nodes'].get(mfc.node(name), {'status': 'unreached'})
        verdict, detail = compare(node, actual[name])
        reasons = reasonsInto(prediction, edges, mfc.node(name)) if verdict != OK or node.get('status') != 'reached' \
            else []
        rows.append(Row(wiring, event, name, predictedText(node, orgNames), describe(actual[name], orgNames),
                        verdict, detail, reasons))
    return rows


def text(rows: List[Row]) -> str:
    lines = []
    for row in rows:
        mark = '!!' if row.failed else ('??' if row.verdict == MAYBE else '  ')
        lines.append(f"{mark} {row.wiring:<26} {row.event:<12} {row.instance}  {row.verdict:<12} "
                     f"predicted: {row.predicted}\n{'':<46}actual:    {row.actual}"
                     + (f"\n{'':<46}{row.detail}" if row.detail else ''))
        if row.failed or row.verdict == MAYBE:
            for reason in row.reasons:
                lines.append(f"{'':<46}- {reason}")
    return '\n'.join(lines)


def dump(rows: List[Row], path) -> None:
    with open(path, 'w') as handle:
        json.dump([asdict(row) for row in rows], handle, indent=2)
