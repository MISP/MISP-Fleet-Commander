// Sync links set up from the map: which servers the connect gesture may join, the request a plan is asked with, the
// plan's preview drawn on the map, the setup job's steps and outcome, a removal's impact. Free of Vue and of Pivotick
// so it can be tested on its own.

import { DISTRIBUTION_LABEL } from "./flowModel"

export const PROPOSAL_PREFIX = "proposal:"
export const EXTRAS = ["sightings", "galaxy_clusters", "analyst_data", "collections"]
export const EXTRA_LABEL = {
    sightings: "Sightings",
    galaxy_clusters: "Galaxy clusters",
    analyst_data: "Analyst data",
    collections: "Collections",
}
export const OPTIONS = ["caching_enabled", "unpublish_event", "publish_without_email", "skip_proxy", "remove_missing_tags"]
export const OPTION_LABEL = {
    caching_enabled: "Cache the remote's attribute values",
    unpublish_event: "Unpublish events when pushing them",
    publish_without_email: "Publish without email",
    skip_proxy: "Skip the proxy",
    remove_missing_tags: "Remove attribute tags missing on the remote (not recommended)",
}
export const STEP_STATUS_LABEL = {
    running: "Running",
    ok: "Done",
    warning: "Done, with a note",
    error: "Failed",
    skipped: "Not done",
    kept: "Kept",
}

export function serverIdOf(key) {
    const id = typeof key === "string" && key.startsWith("server:") ? Number(key.slice(7)) : NaN
    return Number.isInteger(id) ? id : null
}

export function proposalEdgeId(from, to) {
    return `${PROPOSAL_PREFIX}${from}>${to}`
}

export function isProposalEdge(id) {
    return typeof id === "string" && id.startsWith(PROPOSAL_PREFIX)
}

// ---- The gesture

// Whether a link can be drawn from `source` to `target` (`ends`: the API's `{nodes: {key: {ok, reason}}}`), and why not
export function connectionCheck(ends, source, target) {
    if (!ends || !ends.nodes) {
        return { ok: false, reason: "Checking which servers can be joined…" }
    }
    if (source === target) {
        return { ok: false, reason: "The same server" }
    }
    for (const key of [source, target]) {
        const end = ends.nodes[key]
        if (!end || !end.ok) {
            return { ok: false, reason: end && end.reason ? end.reason : "Not a server you manage on this map" }
        }
    }
    return { ok: true, reason: null }
}

export function endCheck(ends, key) {
    const end = ends && ends.nodes ? ends.nodes[key] : null
    if (!end) {
        return { ok: false, reason: ends ? "Not a server you manage on this map" : "Checking which servers can be joined…" }
    }
    return { ok: Boolean(end.ok), reason: end.reason || null }
}

// The servers a picker offers: every managed server on the map (others of the map's nodes can't be ends), each with
// whether it can be picked and why not; sorted by name
export function pickerChoices(topology, ends, labels) {
    return (topology.nodes || [])
        .filter((node) => node.kind === "managed" || node.kind === "other_fleet")
        .map((node) => {
            const check = endCheck(ends, node.key)
            return {
                key: node.key,
                label: (labels && labels.get(node.key)) || node.label,
                url: node.url || "",
                fleet: node.kind === "other_fleet" ? node.fleet_name || "another fleet" : "",
                ok: check.ok,
                reason: check.reason,
            }
        })
        .sort((a, b) => a.label.localeCompare(b.label, undefined, { sensitivity: "base" }) || a.key.localeCompare(b.key))
}

// ---- The request

export function defaultForm(source = null, target = null) {
    return {
        source,
        target,
        mechanism: "push",
        both: false,
        paused: false,
        email: "",
        roleId: null,
        url: "",
        name: "",
        extras: {},
        options: {},
        selfSigned: null,
        internal: false,
    }
}

// The API body of a plan or create request; empty fields are left to the server's defaults
export function planRequest(form) {
    const body = {
        source: serverIdOf(form.source),
        target: serverIdOf(form.target),
        mechanism: form.mechanism,
        both: Boolean(form.both),
        paused: Boolean(form.paused),
        internal: Boolean(form.internal),
        extras: Object.assign({}, form.extras),
        options: Object.assign({}, form.options),
    }
    for (const [field, name] of [["email", "email"], ["url", "url"], ["name", "name"]]) {
        const value = typeof form[field] === "string" ? form[field].trim() : ""
        if (value) {
            body[name] = value
        }
    }
    if (Number.isInteger(form.roleId)) {
        body.role_id = form.roleId
    }
    if (typeof form.selfSigned === "boolean") {
        body.self_signed = form.selfSigned
    }
    return body
}

export function formReady(form) {
    return Boolean(form.source && form.target && form.source !== form.target)
}

// ---- The preview on the map

// The edges the panel draws itself: events flow source → target (and back when both ways). `phase`: proposed (the
// panel is open), pending (the job runs), failed (rolled back: shown red for a moment)
export function proposalEdges(form, phase) {
    if (!formReady(form)) {
        return []
    }
    const edges = [{ id: proposalEdgeId(form.source, form.target), from: form.source, to: form.target, state: phase }]
    if (form.both) {
        edges.push({ id: proposalEdgeId(form.target, form.source), from: form.target, to: form.source, state: phase })
    }
    return edges
}

// What the map shows while a plan is open: the servers that would newly receive events (Flow's "reached" look), the
// two ends, the drawn edges; `focus` keeps them bright
export function proposalView(form, plan, phase) {
    const gains = new Map()
    const reach = plan && plan.reach
    for (const entry of (reach && reach.gains) || []) {
        gains.set(entry.node, entry.status === "maybe" ? "maybe" : "reached")
    }
    for (const entry of (reach && reach.outside) || []) {
        gains.set(entry.node, entry.status === "maybe" ? "maybe" : "reached")
    }
    const edges = proposalEdges(form, phase)
    const nodes = new Set([form.source, form.target].filter(Boolean))
    for (const key of gains.keys()) {
        nodes.add(key)
    }
    return {
        kind: "provision",
        nodeStates: gains,
        ends: new Set([form.source, form.target].filter(Boolean)),
        edges,
        focus: { nodes, edges: new Set(edges.map((edge) => edge.id)) },
    }
}

// What the map shows while a removal is weighed: the servers it would cut off (Flow's "cut off now" look)
export function removalView(plan, edgeId) {
    const nodeStates = new Map()
    const impact = (plan && plan.impact) || {}
    for (const entry of (impact.stops || []).concat(impact.outside || [])) {
        nodeStates.set(entry.node, entry.status === "maybe" ? "maybe_cut" : "cut_off")
    }
    const nodes = new Set(nodeStates.keys())
    for (const key of [plan && plan.holder, plan && plan.remote]) {
        if (key) {
            nodes.add(key)
        }
    }
    return { kind: "removal", nodeStates, edges: [], focus: { nodes, edges: new Set(edgeId ? [edgeId] : []) } }
}

// ---- Words

function nameOf(labels, key) {
    return (labels && labels.get(key)) || key
}

// "A", "A and B", "A, B and C", "A, B and 3 more"
export function listNames(names, limit = 3) {
    if (names.length === 0) {
        return ""
    }
    if (names.length === 1) {
        return names[0]
    }
    if (names.length > limit + 1) {
        return `${names.slice(0, limit).join(", ")} and ${names.length - limit} more`
    }
    return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`
}

function sourcesOf(entries) {
    const sources = []
    for (const entry of entries) {
        for (const source of entry.sources || []) {
            if (!sources.includes(source)) {
                sources.push(source)
            }
        }
    }
    return sources
}

// "misp-b and 2 more newly receive events from misp-a and misp-c"; null when nothing changes
export function gainSentence(reach, labels) {
    const gains = (reach && reach.gains) || []
    if (gains.length === 0) {
        return null
    }
    const targets = listNames(gains.map((entry) => nameOf(labels, entry.node)), 1)
    const sources = listNames(sourcesOf(gains).map((key) => nameOf(labels, key)))
    return `${targets} newly ${gains.length === 1 ? "receives" : "receive"} events from ${sources}`
}

// "Leaves what you manage: through misp-b to 2 servers you don't manage"
export function outsideSentence(reach, labels) {
    const outside = (reach && reach.outside) || []
    if (outside.length === 0) {
        return null
    }
    const names = listNames(outside.map((entry) => nameOf(labels, entry.node)))
    return `It opens a new way out of what you manage: ${names} ${outside.length === 1 ? "becomes" : "become"} reachable`
}

// "misp-b and 2 more stop receiving events from misp-a"; null when nothing stops
export function lossSentence(impact, labels) {
    const stops = (impact && impact.stops) || []
    if (stops.length === 0) {
        return null
    }
    const targets = listNames(stops.map((entry) => nameOf(labels, entry.node)), 1)
    const sources = listNames(sourcesOf(stops).map((key) => nameOf(labels, key)))
    return `${targets} ${stops.length === 1 ? "stops" : "stop"} receiving events from ${sources}`
}

// One line per server still reached another way: "misp-c, through misp-d"
export function stillLines(impact, labels) {
    return ((impact && impact.still) || []).map((entry) => {
        const through = listNames((entry.through || []).map((key) => nameOf(labels, key)))
        return `${nameOf(labels, entry.node)}${through ? `, through ${through}` : ""}`
    })
}

export function distributionLabel(value) {
    return DISTRIBUTION_LABEL[value] || `Distribution ${value}`
}

// ---- The setup job

function stepsOf(result) {
    const steps = result && result.response && Array.isArray(result.response.steps) ? result.response.steps : []
    return steps.slice().sort((a, b) => (a.seq || 0) - (b.seq || 0))
}

// The job's rows in the order they run (the API lists them so), each with its steps
export function jobRows(job) {
    return ((job && job.results) || []).map((result) => ({
        serverId: result.server_id,
        name: result.server_name,
        status: result.status,
        summary: result.summary || "",
        steps: stepsOf(result),
    }))
}

// The entry a setup created and still holds: `{serverId, id}`, or null
export function createdEntry(job) {
    for (const row of jobRows(job)) {
        for (const step of row.steps) {
            if (step.step === "entry" && step.created && step.id && !step.undone) {
                return { serverId: row.serverId, id: step.id }
            }
        }
    }
    return null
}

// Where a `sync_link` job stands: queued, running, done, test_failed (created, the test failed), rolled_back (failed,
// what it created removed), stopped (nothing written: the servers changed since the plan), failed, cancelled
export function setupPhase(job) {
    if (!job) {
        return null
    }
    if (job.status === "queued") {
        return "queued"
    }
    if (job.status === "running") {
        return "running"
    }
    if (job.status === "cancelled") {
        return "cancelled"
    }
    if (job.status === "done") {
        return "done"
    }
    const rows = jobRows(job)
    const steps = rows.flatMap((row) => row.steps)
    if (createdEntry(job) && steps.some((step) => step.step === "test" && step.status === "error")) {
        return "test_failed"
    }
    if (steps.some((step) => step.step === "rollback")) {
        return "rolled_back"
    }
    if (steps.some((step) => step.step === "check" && step.status === "error")) {
        return "stopped"
    }
    return "failed"
}

// The mechanism a finished setup adds to the map (`push:<holder>:<entry>`), as the map will show it once refreshed
export function setupMechanism(job) {
    const entry = createdEntry(job)
    const mechanism = job && job.params ? job.params.mechanism : null
    if (!entry || !mechanism) {
        return null
    }
    return `${mechanism === "pull" ? "pull" : "push"}:${entry.serverId}:${entry.id}`
}

// The edge of the map holding a mechanism, or null
export function edgeOfMechanism(topology, mechanismId) {
    if (!topology || !mechanismId) {
        return null
    }
    for (const edge of topology.edges || []) {
        if ((edge.mechanisms || []).some((mechanism) => mechanism.id === mechanismId)) {
            return edge
        }
    }
    return null
}

// A removable mechanism: a push or pull of an entry on a server we manage (a sync user's is disabled elsewhere)
export function removable(mechanism, index) {
    if (!mechanism || mechanism.inferred || (mechanism.kind !== "push" && mechanism.kind !== "pull")) {
        return false
    }
    if (mechanism.link_id === undefined || !mechanism.owner) {
        return false
    }
    const owner = index && index.nodes ? index.nodes.get(mechanism.owner) : null
    return Boolean(owner && (owner.kind === "managed" || owner.kind === "other_fleet"))
}

// A push or pull that can run now: an entry of a server we manage, with that direction on (`events`: a push that only
// carries sightings, or an unused entry, has it off)
export function syncable(mechanism, index) {
    return removable(mechanism, index) && Boolean(mechanism.events) && !mechanism.disabled
}
