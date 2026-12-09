"""Health-rules engine: turns what is known about a server (its latest snapshot and connection test) into issues.

Health is computed on read and never stored. The only state kept is when each issue was first seen. Issue IDs are
stable (`{rule}:{server_id}[:{subject}]`), so acknowledgements, history or alerting can be keyed on them.

Rules are plain functions registered with `@rule(...)`. They receive a `ServerState` and a `Context` and yield
`Finding`s; the engine turns findings into `Issue`s. Other modules add rules the same way, without touching the engine.
Functions registered with `@enrich_issues` then add to the issues of a server what is known beyond it (what a broken
link cuts off on the fleet's map).

Each rule also says what to read again to recheck one of its issues on demand (`recheck`, see `RECHECKS`), so that the
user does not wait for the next scheduled refresh after fixing something (see `models.healthRecheck`).
"""

from dataclasses import dataclass, field
from functools import cached_property
import time
from typing import Callable, Iterable, List, Optional, Union

from application import redisModel

SEVERITIES = ("critical", "warning", "info")
SEVERITY_RANK = {severity: rank for rank, severity in enumerate(SEVERITIES)}
CATEGORIES = ("availability", "version", "workers", "sync", "sharing_groups", "services", "config", "freshness", "users",
              "queries")
# What a recheck reads again: a connection test, a full refresh of the server, one sync link, one saved query on the
# server, the organisations of the servers an issue names, or a full refresh followed by the Strategic View's
# findings of the owner's fleets (rules that read those findings)
RECHECKS = ("connection", "refresh", "link", "saved_query", "organisations", "map")

DEFAULT_WORKER_WARNING_THRESHOLD = 10
DEFAULT_WORKER_DANGER_THRESHOLD = 100
DEFAULT_CONNECTION_TEST_INTERVAL = 5 * 60
DEFAULT_FULL_REFRESH_INTERVAL = 30 * 60
# Seconds a connection test may take before the server is slow to answer
DEFAULT_SLOW_LATENCY = 2


@dataclass
class Finding:
    """What a rule reports. `subject` distinguishes several findings of one rule on one server (a queue, a sync link)"""
    severity: str
    title: str
    detail: str = ""
    subject: Optional[str] = None
    evidence: dict = field(default_factory=dict)
    action: Optional[dict] = None
    # Where the Strategic View shows it: `{fleet_id, link?, node?, finding?, org?}`
    map: Optional[dict] = None
    # What fixes it from MFC: a plugin's quick action, run on the issue's server (see `pluginFix`)
    fix: Optional[dict] = None


@dataclass
class Issue:
    id: str
    rule: str
    severity: str
    category: str
    server_id: int
    fleet_id: Optional[int]
    title: str
    detail: str = ""
    subject: Optional[str] = None
    evidence: dict = field(default_factory=dict)
    action: Optional[dict] = None
    first_seen: Optional[int] = None
    # What it cuts off on the fleet's map (`topology/healthView.impact`); it raises the issue in the order, never its
    # severity
    impact: Optional[dict] = None
    map: Optional[dict] = None
    recheck: str = "refresh"
    fix: Optional[dict] = None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "rule": self.rule,
            "severity": self.severity,
            "category": self.category,
            "server_id": self.server_id,
            "fleet_id": self.fleet_id,
            "title": self.title,
            "detail": self.detail,
            "subject": self.subject,
            "evidence": plain_copy(self.evidence),
            "action": plain_copy(self.action),
            "first_seen": self.first_seen,
            "impact": plain_copy(self.impact),
            "map": plain_copy(self.map),
            "recheck": self.recheck,
            "fix": plain_copy(self.fix),
        }


def plain_copy(value):
    """A copy of nested dicts and lists. What `dataclasses.asdict` gave, without its cost: it was most of the time
    spent answering a fleet's issues when a baseline drifts on every server (thousands of issues)"""
    if isinstance(value, dict):
        return {key: plain_copy(item) for key, item in value.items()}
    if isinstance(value, list):
        return [plain_copy(item) for item in value]
    if isinstance(value, tuple):
        return tuple(plain_copy(item) for item in value)
    return value


@dataclass
class Context:
    """Everything rules need besides the server's own data. Built once per evaluation, shared by all servers"""
    now: int
    worker_warning_threshold: int = DEFAULT_WORKER_WARNING_THRESHOLD
    worker_danger_threshold: int = DEFAULT_WORKER_DANGER_THRESHOLD
    latest_release: Optional[str] = None
    connection_test_interval: int = DEFAULT_CONNECTION_TEST_INTERVAL
    full_refresh_interval: int = DEFAULT_FULL_REFRESH_INTERVAL
    slow_latency: float = DEFAULT_SLOW_LATENCY
    # Baseline rules per fleet, read from the database on first use (see `drift.rulesFor`)
    baseline_rules: dict = field(default_factory=dict)
    # Organisations that do not line up in each fleet, read on first use (see `organisations.findingsFor`)
    organisation_findings: dict = field(default_factory=dict)
    # Saved queries watched on each owner's servers, read on first use (see `queries.checksFor`)
    saved_queries: dict = field(default_factory=dict)
    # What each owner's fleet maps found, read on first use (see `health/topology.viewsFor`)
    topology_views: dict = field(default_factory=dict)

    @classmethod
    def for_user(cls, user, now: Optional[int] = None, latest_release: Optional[str] = None) -> "Context":
        """Thresholds from the user's settings (the same ones the fleet table uses), intervals from the instance
        settings and the latest MISP release from GitHub (cached)"""
        import application.models.setting as settingModel
        import application.models.userSettings as userSettingsModel
        from application.health.versions import latest_release as lookupLatestRelease

        def userNumber(name, default):
            setting = userSettingsModel.getForUser(user.id, name) if user is not None else None
            try:
                return int(setting.value) if setting is not None and setting.value not in (None, "") else default
            except (TypeError, ValueError):
                return default

        def instanceNumber(name, default, scale):
            try:
                return int(settingModel.getRefreshValue(name)) * scale
            except (TypeError, ValueError, AttributeError):
                return default

        def instanceMinutes(name, default):
            return instanceNumber(name, default, 60)

        return cls(
            now=int(time.time()) if now is None else now,
            worker_warning_threshold=userNumber("UI.server_index.worker_warning_threshold", DEFAULT_WORKER_WARNING_THRESHOLD),
            worker_danger_threshold=userNumber("UI.server_index.worker_danger_threshold", DEFAULT_WORKER_DANGER_THRESHOLD),
            latest_release=latest_release if latest_release is not None else lookupLatestRelease(),
            connection_test_interval=instanceMinutes("health_connection_test_interval", DEFAULT_CONNECTION_TEST_INTERVAL),
            full_refresh_interval=instanceMinutes("health_full_refresh_interval", DEFAULT_FULL_REFRESH_INTERVAL),
            slow_latency=instanceNumber("health_slow_latency_ms", DEFAULT_SLOW_LATENCY, 0.001),
        )


class ServerState:
    """A server with its latest snapshot (`server-info`) and connection test (`server-status`), plus helpers that
    tolerate missing or failed sections"""

    def __init__(self, server, snapshot: Optional[dict], status: Optional[dict]):
        self.server = server
        self.snapshot = snapshot if isinstance(snapshot, dict) else None
        self.status = status if isinstance(status, dict) else None

    @property
    def query_result(self) -> dict:
        result = (self.snapshot or {}).get("query_result")
        return result if isinstance(result, dict) else {}

    def section(self, name: str):
        """A snapshot section, or None when it is missing or holds an error instead of data"""
        value = self.query_result.get(name)
        return None if section_error(value) is not None else value

    @property
    def server_settings(self) -> dict:
        settings = self.section("serverSettings")
        return settings if isinstance(settings, dict) else {}

    @cached_property
    def final_settings(self) -> dict:
        """`finalSettings` as {setting name: value}. Several rules read it: built once per evaluation"""
        entries = self.server_settings.get("finalSettings")
        if not isinstance(entries, list):
            return {}
        return {entry["setting"]: entry.get("value") for entry in entries if isinstance(entry, dict) and "setting" in entry}

    def setting(self, name: str):
        """One setting's value from `finalSettings` (None when not reported), found without building `final_settings`
        unless a rule built it already: a rule reading one setting needn't map the ~2000 a MISP reports"""
        if "final_settings" in self.__dict__:
            return self.final_settings.get(name)
        entries = self.server_settings.get("finalSettings")
        for entry in entries if isinstance(entries, list) else ():
            if isinstance(entry, dict) and entry.get("setting") == name:
                return entry.get("value")
        return None


def section_error(value) -> Optional[str]:
    """Why a snapshot section holds no usable data (a fetch error or an HTTP error answer), or None"""
    if isinstance(value, dict):
        if "error" in value:
            return str(value["error"])
        statusCode = value.get("_status_code")
        if isinstance(statusCode, int) and statusCode >= 400:
            return str(value.get("message") or value.get("name") or f"HTTP {statusCode}")
    return None


Recheck = Union[str, Callable[[Optional[str]], str]]


@dataclass
class Rule:
    name: str
    category: str
    evaluate: Callable[[ServerState, Context], Iterable[Finding]]
    requires_reachable: bool = True
    recheck: Recheck = "refresh"

    def recheck_of(self, subject: Optional[str]) -> str:
        """What a recheck of this rule's issue about `subject` reads again"""
        kind = self.recheck(subject) if callable(self.recheck) else self.recheck
        if kind not in RECHECKS:
            raise ValueError(f"Rule `{self.name}` gave an unknown recheck `{kind}`")
        return kind


RULES: List[Rule] = []
ENRICHERS: List[Callable[[List["Issue"], ServerState, Context], None]] = []


def rule(name: str, category: str, requires_reachable: bool = True, recheck: Recheck = "refresh"):
    """Register a rule. Rules with `requires_reachable` (the default) read the snapshot's content; they are skipped
    while the server fails its connection test, so that one root cause is reported once and old data does not
    produce misleading issues. `recheck` is one of `RECHECKS` (a full refresh by default), or a function of the
    finding's subject when the rule reads several sources"""
    if category not in CATEGORIES:
        raise ValueError(f"Unknown category `{category}`")
    if not callable(recheck) and recheck not in RECHECKS:
        raise ValueError(f"Unknown recheck `{recheck}`")

    def decorator(fn):
        if any(registered.name == name for registered in RULES):
            raise ValueError(f"Rule `{name}` is already registered")
        RULES.append(Rule(name=name, category=category, evaluate=fn, requires_reachable=requires_reachable,
                          recheck=recheck))
        return fn
    return decorator


def enrich_issues(fn):
    """Register a function that adds to a server's issues (in place) once its rules have run"""
    ENRICHERS.append(fn)
    return fn


def issue_id(rule_name: str, server_id: int, subject: Optional[str] = None) -> str:
    return f"{rule_name}:{server_id}" if subject is None else f"{rule_name}:{server_id}:{subject}"


def _runRules(rules: Iterable[Rule], state: ServerState, ctx: Context) -> List[Issue]:
    issues = []
    for registered in rules:
        try:
            findings = list(registered.evaluate(state, ctx) or [])
        except Exception as e:  # A broken rule must not hide the other issues
            print(f"Health rule `{registered.name}` failed on server {state.server.id}: {e}")
            continue
        for finding in findings:
            if finding.severity not in SEVERITY_RANK:
                raise ValueError(f"Rule `{registered.name}` returned an unknown severity `{finding.severity}`")
            subject = None if finding.subject is None else str(finding.subject)
            issues.append(Issue(
                id=issue_id(registered.name, state.server.id, subject),
                rule=registered.name,
                severity=finding.severity,
                category=registered.category,
                server_id=state.server.id,
                fleet_id=getattr(state.server, "fleet_id", None),
                title=finding.title,
                detail=finding.detail,
                subject=subject,
                evidence=finding.evidence,
                action=finding.action,
                map=finding.map,
                recheck=registered.recheck_of(subject),
                fix=finding.fix,
            ))
    return issues


def pluginFix(plugin_id: str, label: str) -> Optional[dict]:
    """A fix by the quick action of plugin `plugin_id`, when that plugin is loaded. The UI offers it to the users who
    enabled the plugin: plugins run for those users only"""
    import application
    plugin = next((plugin for plugin in application.loadedPlugins or [] if plugin.get("id") == plugin_id), None)
    if plugin is None or not plugin.get("features", {}).get("quickAction"):
        return None
    return {"plugin": plugin_id, "plugin_name": plugin.get("name") or plugin_id, "label": label}


def is_blocking(issue: Issue) -> bool:
    """A critical availability issue: the snapshot's content cannot be trusted while it lasts"""
    return issue.category == "availability" and issue.severity == "critical"


def evaluate_state(state: ServerState, ctx: Context) -> List[Issue]:
    """Run every rule on one server, without touching first-seen tracking"""
    ensure_rules_loaded()
    issues = _runRules([registered for registered in RULES if not registered.requires_reachable], state, ctx)
    if not any(is_blocking(issue) for issue in issues):
        issues += _runRules([registered for registered in RULES if registered.requires_reachable], state, ctx)
    for enrich in ENRICHERS:
        try:
            enrich(issues, state, ctx)
        except Exception as e:  # Nothing it adds is worth losing the issues for
            print(f"Health enricher `{enrich.__name__}` failed on server {state.server.id}: {e}")
    return sort_issues(issues)


def blocking_issue(state: ServerState, ctx: Context) -> Optional[Issue]:
    """The issue that stops rules reading the snapshot's content (unreachable, authentication failed, no API key)"""
    ensure_rules_loaded()
    issues = _runRules([registered for registered in RULES if not registered.requires_reachable], state, ctx)
    return next((issue for issue in issues if is_blocking(issue)), None)


def evaluate_server(server, ctx: Context, snapshot: Optional[dict] = None, status: Optional[dict] = None,
                    track_first_seen: bool = True) -> List[Issue]:
    """Issues of one server. Its snapshot (the slim copy: rules read no more) and connection test are read from Redis
    unless given"""
    if snapshot is None:
        snapshot = redisModel.getServerInfoSlim(server.uuid)
    if status is None:
        status = redisModel.getServerStatus(server.uuid)
    issues = evaluate_state(ServerState(server, snapshot, status), ctx)
    if track_first_seen:
        attach_first_seen(server.id, issues, ctx.now)
    return sort_issues(issues)


def evaluate_servers(servers: Iterable, ctx: Context) -> List[Issue]:
    issues = []
    for server in servers:
        issues.extend(evaluate_server(server, ctx))
    return sort_issues(issues)


def impact_weight(issue: Issue) -> tuple:
    """How much an issue cuts off: servers, then the servers they no longer get events from"""
    impact = issue.impact or {}
    return len(impact.get("targets") or ()), len(impact.get("sources") or ())


def sort_issues(issues: List[Issue]) -> List[Issue]:
    """Most severe first; in one severity, what cuts the most off first; then oldest first"""
    def order(issue):
        targets, sources = impact_weight(issue)
        return (SEVERITY_RANK[issue.severity], -targets, -sources,
                issue.first_seen if issue.first_seen is not None else float("inf"), issue.server_id, issue.id)
    return sorted(issues, key=order)


def worst_severity(issues: Iterable[Issue]) -> Optional[str]:
    ranks = [SEVERITY_RANK[issue.severity] for issue in issues]
    return SEVERITIES[min(ranks)] if ranks else None


def attach_first_seen(server_id: int, issues: List[Issue], now: int) -> None:
    """Record when each current issue appeared and forget the ones that cleared, so that an issue that clears and
    comes back starts a new "since"."""
    attach_first_seen_many({server_id: issues}, now)


def attach_first_seen_many(issues_by_server: dict, now: int) -> None:
    """`attach_first_seen` for several servers (server ID → its issues) in two round trips to Redis"""
    firstSeen = redisModel.syncHealthFirstSeenMany(
        {server_id: [issue.id for issue in issues] for server_id, issues in issues_by_server.items()}, now)
    for server_id, issues in issues_by_server.items():
        for issue in issues:
            issue.first_seen = firstSeen[server_id].get(issue.id, now)


def evaluate_many(entries: Iterable, ctx: "Context") -> dict:
    """Issues of several servers, given as `(server, snapshot, status)`: server ID → its issues, most severe first.
    First-seen tracking for all of them in two round trips to Redis, not two per server"""
    found = {server.id: evaluate_server(server, ctx, snapshot=snapshot, status=status, track_first_seen=False)
             for server, snapshot, status in entries}
    attach_first_seen_many(found, ctx.now)
    return {server_id: sort_issues(issues) for server_id, issues in found.items()}


_rulesLoaded = False


def ensure_rules_loaded():
    global _rulesLoaded
    if not _rulesLoaded:
        import application.health.rules  # noqa: F401  (registers the built-in rules)
        import application.health.drift  # noqa: F401  (baseline drift)
        import application.health.organisations  # noqa: F401  (organisations across a fleet)
        import application.health.queries  # noqa: F401  (saved queries)
        import application.health.topology  # noqa: F401  (what the fleet maps find)
        _rulesLoaded = True
