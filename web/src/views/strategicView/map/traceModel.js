// A real event looked up on every server you manage, as the map and the side column show it: plain functions over
// the `event_trace` job (one answer per server) and the two flow answers asked from where the event was created
// ("as configured": where it should be; "as they are now": what current health lets through).

import { COLORS, indexTopology, nodeVisual } from "./mapModel"
import { DISTRIBUTION_LABEL, FLOW_COLORS, MAX_TAGS, analyseFlow, compareLabels, flowFocus, pathTo } from "./flowModel"

export const TRACE_KEY = "mfc.strategicView.trace."

// A node's place in a trace
export const TRACE_STATE_LABEL = {
    origin: "Created here",
    entry: "Traced from here",
    there: "Holds it",
    older: "Holds an older version",
    unexplained: "Holds it, by a way the map can't see",
    missing: "Should hold it, doesn't",
    absent: "Doesn't hold it",
    unsure: "Can't tell: its key isn't a site admin's",
    failed: "Couldn't be asked",
    asking: "Being asked…",
    not_asked: "Not asked: added after this trace",
    expected: "Should get it (not asked: you don't manage it)",
    expected_maybe: "May get it (not asked: you don't manage it)",
    outside: "Not asked: you don't manage it",
}

export const TRACE_COLORS = {
    thereFill: "#d4e8f7",
    there: COLORS.blue,
    olderFill: "#fcefd2",
    older: COLORS.degraded,
    unexplainedFill: "#e3e1f0",
    unexplained: COLORS.indigo,
    missingFill: "#fbe3e6",
    missing: COLORS.broken,
    quiet: COLORS.greyDark,
}

const ASKED_KINDS = new Set(["managed", "other_fleet"])
const SERVER_KINDS = new Set(["managed", "other_fleet", "external"])
const UUID_PATTERN = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i
const FINAL_JOB = new Set(["done", "partial", "failed", "cancelled"])

// ---- The question

// The event UUID in what was typed or pasted (a UUID, an event's URL, …), lowercased; null when there is none
export function findUuid(text) {
    const found = typeof text === "string" ? text.match(UUID_PATTERN) : null
    return found ? found[0].toLowerCase() : null
}

export function jobFinished(job) {
    return Boolean(job && FINAL_JOB.has(job.status))
}

// ---- The answers

// Each server's answer, by server ID: `{serverId, name, url, state: pending | present | absent | failed, copy,
// blocklisted, siteAdmin, fleetId, summary}`. `copy` is null when the server doesn't hold the event, or holds it
// without listing it
export function traceAnswers(job) {
    const answers = new Map()
    for (const result of (job && job.results) || []) {
        if (result.server_id === null || result.server_id === undefined) {
            continue
        }
        const response = result.response && typeof result.response === "object" ? result.response : {}
        let state = "failed"
        if (result.status === "pending") {
            state = "pending"
        } else if (result.status === "ok") {
            state = response.present ? "present" : "absent"
        }
        answers.set(result.server_id, {
            serverId: result.server_id,
            name: result.server_name || "",
            url: result.server_url || "",
            state,
            copy: state === "present" && response.event && typeof response.event === "object" ? response.event : null,
            blocklisted: state === "absent" && response.blocklisted ? response.blocklisted : null,
            siteAdmin: typeof response.site_admin === "boolean" ? response.site_admin : null,
            fleetId: response.fleet_id === undefined ? null : response.fleet_id,
            summary: result.summary || "",
        })
    }
    return answers
}

// Managed nodes on this map by server ID
export function serverNodes(topology) {
    const nodes = new Map()
    for (const node of topology.nodes || []) {
        if (ASKED_KINDS.has(node.kind) && node.server_id !== undefined && node.server_id !== null) {
            nodes.set(node.server_id, node)
        }
    }
    return nodes
}

// One MISP added twice (two URLs, same instance UUID) answers twice with the same copy: the answers grouped by
// instance, each group led by its first server (the selected fleet's first, then the lowest ID)
function byInstance(list, nodes) {
    const groups = new Map()
    for (const answer of list) {
        const node = nodes.get(answer.serverId)
        const key = node && node.instance_uuid ? `uuid:${node.instance_uuid}` : `server:${answer.serverId}`
        if (!groups.has(key)) {
            groups.set(key, [])
        }
        groups.get(key).push(answer)
    }
    const rank = (answer) => {
        const node = nodes.get(answer.serverId)
        return [node && node.kind === "managed" ? 0 : 1, answer.serverId]
    }
    return [...groups.values()].map((group) => group.slice().sort((a, b) => {
        const [ra, rb] = [rank(a), rank(b)]
        return ra[0] - rb[0] || ra[1] - rb[1]
    }))
}

// Where the event was created. The holders of an unlocked copy (made there, not by sync; one MISP added twice counts
// once); several: those whose host organisation created it; still not one: the viewer picks, as when no copy is the
// original (it came from outside what you manage: they pick where it entered). `chosen` (a server ID holding the
// event) always wins.
// When no copy is the original and one server holds it (once its MISP counts once), it entered there: no question.
// `{serverId, how: original | creator | entered | chosen | null, candidates[], originals[], holders[], creator, waiting}`
export function traceOrigin(answers, topology, chosen = null, finished = true) {
    const holders = [...answers.values()].filter((answer) => answer.state === "present")
    const originals = holders.filter((answer) => answer.copy && answer.copy.locked === false)
    const withCopy = holders.find((answer) => answer.copy && answer.copy.orgc)
    const origin = {
        serverId: null,
        how: null,
        candidates: [],
        originals: originals.map((answer) => answer.serverId),
        holders: holders.map((answer) => answer.serverId),
        creator: withCopy ? withCopy.copy.orgc : null,
        waiting: !finished,
    }
    if (chosen !== null && chosen !== undefined && holders.some((answer) => answer.serverId === chosen)) {
        return Object.assign(origin, { serverId: chosen, how: "chosen" })
    }
    const nodes = serverNodes(topology)
    const instances = byInstance(originals, nodes)
    if (instances.length === 1) {
        return Object.assign(origin, { serverId: instances[0][0].serverId, how: "original" })
    }
    if (instances.length > 1) {
        const byCreator = instances.filter((group) => {
            const answer = group[0]
            const host = (nodes.get(answer.serverId) || {}).host_org
            return host && answer.copy.orgc && host.uuid === answer.copy.orgc.uuid
        })
        if (byCreator.length === 1) {
            return Object.assign(origin, { serverId: byCreator[0][0].serverId, how: "creator" })
        }
        origin.candidates = instances.map((group) => group[0].serverId)
        return origin
    }
    const holdings = byInstance(holders, nodes)
    if (holdings.length === 1 && finished) {
        return Object.assign(origin, { serverId: holdings[0][0].serverId, how: "entered" })
    }
    origin.candidates = holdings.map((group) => group[0].serverId)
    return origin
}

// The servers on this map that are the origin's MISP under another URL
function twinsOf(origin, topology) {
    const twins = new Set()
    if (!origin || origin.serverId === null) {
        return twins
    }
    const nodes = serverNodes(topology)
    const node = nodes.get(origin.serverId)
    if (!node || !node.instance_uuid) {
        return twins
    }
    for (const other of nodes.values()) {
        if (other.server_id !== origin.serverId && other.instance_uuid === node.instance_uuid) {
            twins.add(other.server_id)
        }
    }
    return twins
}

// The body of `POST /fleets/<id>/flow` for the event as its origin holds it; null when that copy can't be read
export function traceQuery(answer, mode = "config") {
    const copy = answer && answer.copy
    if (!copy || !Object.prototype.hasOwnProperty.call(DISTRIBUTION_LABEL, copy.distribution)) {
        return null
    }
    if (copy.distribution === 4 && !(copy.sharing_group && copy.sharing_group.uuid)) {
        return null
    }
    const body = {
        source: answer.serverId,
        distribution: copy.distribution,
        tags: (copy.tags || []).map((tag) => String(tag.name || "").trim()).filter(Boolean).slice(0, MAX_TAGS),
        mode,
    }
    if (copy.orgc && copy.orgc.uuid) {
        body.org = copy.orgc.uuid
    }
    if (copy.distribution === 4) {
        body.sharing_group = copy.sharing_group.uuid
    }
    return body
}

// The version the copies are compared with: the origin's, else the newest one found
export function referenceTime(answers, originAnswer) {
    if (originAnswer && originAnswer.copy && Number.isFinite(originAnswer.copy.timestamp)) {
        return originAnswer.copy.timestamp
    }
    let newest = null
    for (const answer of answers.values()) {
        const time = answer.copy && answer.copy.timestamp
        if (Number.isFinite(time) && (newest === null || time > newest)) {
            newest = time
        }
    }
    return newest
}

// ---- The trace

// Every node's state in the trace, the edges as Flow draws them ("as they are now" compared to "as configured"),
// where it stops, and the servers asked that this map doesn't show. `health` / `config`: the flow answers (null until
// the origin is known, or when its copy can't be read)
export function analyseTrace(topology, answers, origin, health = null, config = null, index = indexTopology(topology)) {
    const flow = health ? analyseFlow(topology, health, config, index) : null
    const originAnswer = origin && origin.serverId !== null ? answers.get(origin.serverId) || null : null
    const reference = referenceTime(answers, originAnswer)
    const expected = config && config.nodes ? config.nodes : null
    const status = new Map()
    const byKey = new Map()
    const blocked = new Set()
    const twins = twinsOf(origin, topology)
    const twinKeys = new Set()
    const onMap = new Set()
    for (const node of topology.nodes || []) {
        const configured = expected ? (expected[node.key] || {}).status || "unreached" : null
        const asked = ASKED_KINDS.has(node.kind) && node.server_id !== undefined && node.server_id !== null
        if (!asked) {
            status.set(node.key, configured === "reached" ? "expected" : configured === "maybe" ? "expected_maybe" : "outside")
            continue
        }
        onMap.add(node.server_id)
        const answer = answers.get(node.server_id)
        if (!answer) {
            status.set(node.key, "not_asked")
            continue
        }
        byKey.set(node.key, answer)
        if (answer.blocklisted) {
            blocked.add(node.key)
        }
        if (twins.has(node.server_id) && answer.state === "present") {
            twinKeys.add(node.key)
        }
        status.set(node.key, nodeState(answer, origin, configured, reference, twins))
    }

    // The servers asked that this map doesn't show, per fleet
    const offMap = new Map()
    for (const answer of answers.values()) {
        if (onMap.has(answer.serverId)) {
            continue
        }
        const fleetId = answer.fleetId
        if (!offMap.has(fleetId)) {
            const name = fleetId !== null && topology.fleets ? topology.fleets[String(fleetId)] : null
            offMap.set(fleetId, { fleetId, name: name || (fleetId === null ? "Other servers" : `Fleet ${fleetId}`), servers: [], holders: 0, failed: 0, pending: 0, origin: false })
        }
        const group = offMap.get(fleetId)
        group.servers.push(answer)
        if (answer.state === "present") {
            group.holders += 1
        } else if (answer.state === "failed") {
            group.failed += 1
        } else if (answer.state === "pending") {
            group.pending += 1
        }
        if (origin && origin.serverId === answer.serverId) {
            group.origin = true
        }
    }

    return {
        kind: "trace",
        status,
        byKey,
        blocked,
        reference,
        origin,
        originAnswer,
        flow,
        edgeStates: flow ? flow.edgeStates : new Map(),
        frontier: flow ? flow.frontier : [],
        nodes: flow ? flow.nodes : {},
        compare: config || null,
        predicted: Boolean(expected),
        offMap: [...offMap.values()].sort((a, b) => compareLabels(a.name, b.name)),
        twins: twinKeys,
    }
}

function nodeState(answer, origin, configured, reference, twins = new Set()) {
    if (answer.state === "pending") {
        return "asking"
    }
    if (answer.state === "failed") {
        return "failed"
    }
    if (origin && (origin.serverId === answer.serverId || (twins.has(answer.serverId) && answer.state === "present"))) {
        const traced = origin.how === "entered" || origin.how === "chosen"
        return traced && !(answer.copy && answer.copy.locked === false) ? "entry" : "origin"
    }
    if (answer.state === "present") {
        const time = answer.copy && answer.copy.timestamp
        if (reference !== null && Number.isFinite(time) && time < reference) {
            return "older"
        }
        return configured === null || configured === "reached" || configured === "maybe" || configured === "source" ? "there" : "unexplained"
    }
    // Not there
    if (answer.siteAdmin === false && (configured === null || configured === "reached")) {
        return "unsure"
    }
    return configured === "reached" ? "missing" : "absent"
}

// Why a copy the configuration gets there isn't there: definite first, then what is likely, then what is possible
export function missingReasons(view, key, index) {
    const reasons = []
    const answer = view.byKey.get(key)
    if (answer && answer.blocklisted) {
        const since = answer.blocklisted.created ? ` since ${answer.blocklisted.created}` : ""
        reasons.push({ code: "blocklist", definite: true, text: `It is on this server's event blocklist${since}`, detail: answer.blocklisted.comment || "" })
    }
    if (view.flow && view.flow.status.get(key) === "cut_off") {
        const way = pathTo(view.flow, key, index)
        const stops = view.frontier.filter((stop) => stop.health && way.edges.has(stop.edge.id))
        const messages = []
        for (const stop of stops) {
            for (const mechanism of stop.mechanisms) {
                for (const reason of mechanism.reasons) {
                    if (!messages.includes(reason.message)) {
                        messages.push(reason.message)
                    }
                }
            }
        }
        reasons.push({ code: "cut_off", text: "Current link health doesn't get it there", detail: messages.slice(0, 2).join(" · "), edges: stops.map((stop) => stop.edge.id) })
    }
    if (view.originAnswer && view.originAnswer.copy && view.originAnswer.copy.published === false) {
        reasons.push({ code: "unpublished", text: "The original isn't published: nothing goes out until it is" })
    }
    const configured = view.compare && view.compare.nodes ? view.compare.nodes[key] : null
    if (configured && configured.pulls > 0) {
        reasons.push({ code: "pull", text: configured.pulls === 1 ? "It waits for a pull on its way" : `It waits for ${configured.pulls} pulls on its way` })
    }
    if (configured && Number.isFinite(configured.hops) && configured.hops > (configured.pulls || 0)) {
        reasons.push({ code: "push_once", text: "Pushes are sent once, at publish: a link or worker down then, and the copy never left", detail: "Publish it again, or let a pull fetch it" })
    }
    reasons.push({ code: "changed", text: "The configuration may have changed since it was published" })
    return reasons
}

// What is worth saying about a copy besides its state
export function copyNotes(view, key) {
    const answer = view.byKey.get(key)
    const notes = []
    if (!answer || answer.state !== "present") {
        return notes
    }
    const copy = answer.copy
    if (!copy) {
        notes.push("Its details aren't listed by the server (a protected event?)")
        return notes
    }
    const state = view.status.get(key)
    if (view.twins && view.twins.has(key)) {
        notes.push("The same MISP as the server it is traced from, added to the fleets twice under another URL")
    }
    if (copy.locked === false && state !== "origin" && state !== "entry") {
        notes.push("Also an original: it isn't locked, so it was made here rather than synced")
    }
    if (copy.published === false && state !== "origin" && state !== "entry") {
        notes.push("Stored unpublished: it goes no further from here")
    }
    if (view.reference !== null && Number.isFinite(copy.timestamp) && copy.timestamp > view.reference) {
        notes.push("Newer than the original: edited here")
    }
    const configured = view.compare && view.compare.nodes ? view.compare.nodes[key] : null
    const expectedCopies = configured && configured.copies ? configured.copies : []
    if (expectedCopies.length && Number.isInteger(copy.distribution) && !expectedCopies.some((entry) => entry.distribution === copy.distribution)) {
        const labels = [...new Set(expectedCopies.map((entry) => DISTRIBUTION_LABEL[entry.distribution]).filter(Boolean))]
        notes.push(`Arrived as ${DISTRIBUTION_LABEL[copy.distribution] || copy.distribution}; the map expects ${labels.join(" or ")}`)
    }
    return notes
}

// How a copy is, in a few words: "Original · published · All communities"
export function copyText(copy) {
    if (!copy) {
        return "Details not listed"
    }
    const parts = [copy.locked ? "Synced copy" : "Original", copy.published ? "published" : "not published"]
    if (copy.distribution === 4 && copy.sharing_group) {
        parts.push(`sharing group ${copy.sharing_group.name || copy.sharing_group.uuid}`)
    } else if (DISTRIBUTION_LABEL[copy.distribution]) {
        parts.push(DISTRIBUTION_LABEL[copy.distribution])
    }
    return parts.join(" · ")
}

// The numbers of the trace: servers asked (every fleet), holders, and the states of this map's servers (`states`)
export function traceCounts(view, answers) {
    const counts = { asked: answers.size, answered: 0, holders: 0, pending: 0, failed: 0, states: {} }
    for (const answer of answers.values()) {
        if (answer.state !== "pending") {
            counts.answered += 1
        }
        if (answer.state === "present") {
            counts.holders += 1
        } else if (answer.state === "pending") {
            counts.pending += 1
        } else if (answer.state === "failed") {
            counts.failed += 1
        }
    }
    for (const state of Object.keys(TRACE_STATE_LABEL)) {
        counts.states[state] = 0
    }
    for (const state of view.status.values()) {
        counts.states[state] += 1
    }
    return counts
}

// This map's servers by what the column lists them under, each sorted by name
export function traceLists(view, topology, index = indexTopology(topology)) {
    const label = (key) => (index.labels && index.labels.get(key)) || (index.nodes.get(key) || {}).label || key
    const lists = { missing: [], older: [], unexplained: [], unsure: [], there: [], absent: [], asking: [] }
    const listOf = { missing: "missing", older: "older", unexplained: "unexplained", unsure: "unsure", failed: "unsure", not_asked: "unsure", there: "there", absent: "absent", asking: "asking" }
    for (const node of topology.nodes || []) {
        const state = view.status.get(node.key)
        const list = listOf[state]
        if (!list) {
            continue
        }
        lists[list].push({ key: node.key, node, label: label(node.key), state, answer: view.byKey.get(node.key) || null, blocked: view.blocked.has(node.key) })
    }
    for (const rows of Object.values(lists)) {
        rows.sort((a, b) => compareLabels(a.label, b.label))
    }
    return lists
}

// What stays bright: the origin, every server with something to say (holds it, should, couldn't tell) and the
// event's way as Flow draws it
export function traceFocus(view, topology, index = indexTopology(topology)) {
    const focus = view.flow ? flowFocus(view.flow, topology, index) : { nodes: new Set(), edges: new Set() }
    for (const [key, state] of view.status) {
        if (state !== "absent" && state !== "outside") {
            focus.nodes.add(key)
        }
    }
    return focus
}

// The way to a node or an edge, as in Flow; just the item when there is no prediction
export function tracePath(view, id, index) {
    if (view.flow) {
        return pathTo(view.flow, id, index)
    }
    const nodes = new Set()
    const edges = new Set()
    if (index.edges.has(id)) {
        const edge = index.edges.get(id)
        edges.add(id)
        nodes.add(edge.from)
        nodes.add(edge.to)
    } else {
        nodes.add(id)
    }
    return { nodes, edges }
}

// Is a node a server (for "N of M servers")?
export function isServer(node) {
    return SERVER_KINDS.has(node.kind)
}

// ---- Looks

const BADGES = {
    origin: { color: FLOW_COLORS.source, icon: "fa-solid fa-paper-plane" },
    entry: { color: FLOW_COLORS.source, icon: "fa-solid fa-right-to-bracket" },
    there: { color: TRACE_COLORS.there, icon: "fa-solid fa-check" },
    older: { color: TRACE_COLORS.older, icon: "fa-solid fa-clock" },
    unexplained: { color: TRACE_COLORS.unexplained, icon: "fa-solid fa-route" },
    missing: { color: TRACE_COLORS.missing, icon: "fa-solid fa-xmark" },
    unsure: { color: TRACE_COLORS.quiet, icon: "fa-solid fa-eye-slash" },
    failed: { color: TRACE_COLORS.quiet, icon: "fa-solid fa-triangle-exclamation" },
    asking: { color: COLORS.grey, icon: "fa-solid fa-hourglass-half" },
    expected_maybe: { color: FLOW_COLORS.maybe, icon: "fa-solid fa-question" },
}

// A node in a trace: its fill says what the server holds against what it should; the ring keeps the server's own
// state when it has one. `blocked`: the event's UUID is on its blocklist
export function traceNodeVisual(node, degree, label, state, blocked = false) {
    const visual = nodeVisual(node, degree, label)
    const ringState = Boolean(visual.badge)
    const ring = (color, width) => {
        if (!ringState) {
            visual.stroke = color
            visual.strokeWidth = width
        }
    }
    if (state === "origin" || state === "entry") {
        visual.fill = FLOW_COLORS.source
        ring(FLOW_COLORS.sourceRing, 3)
    } else if (state === "there") {
        visual.fill = TRACE_COLORS.thereFill
        ring(TRACE_COLORS.there, Math.max(2.4, visual.strokeWidth))
    } else if (state === "older") {
        visual.fill = TRACE_COLORS.olderFill
        ring(TRACE_COLORS.older, Math.max(2.4, visual.strokeWidth))
    } else if (state === "unexplained") {
        visual.fill = TRACE_COLORS.unexplainedFill
        ring(TRACE_COLORS.unexplained, Math.max(2.4, visual.strokeWidth))
    } else if (state === "missing") {
        visual.fill = TRACE_COLORS.missingFill
        ring(TRACE_COLORS.missing, Math.max(2.4, visual.strokeWidth))
    } else if (state === "expected") {
        visual.fill = COLORS.managedFill
        ring(TRACE_COLORS.there, Math.max(2, visual.strokeWidth))
    } else if (state === "expected_maybe") {
        visual.fill = COLORS.managedFill
        ring(FLOW_COLORS.maybe, Math.max(2, visual.strokeWidth))
    }
    let badge = BADGES[state] || null
    if (blocked && (state === "missing" || state === "absent")) {
        badge = { color: state === "missing" ? TRACE_COLORS.missing : TRACE_COLORS.quiet, icon: "fa-solid fa-ban" }
    }
    visual.flowBadge = badge ? { color: badge.color, icon: badge.icon, title: blocked && badge.icon === "fa-solid fa-ban" ? "On its event blocklist" : TRACE_STATE_LABEL[state] } : null
    return visual
}

export function traceNodeSignature(node, degree, label, state, blocked) {
    return JSON.stringify([traceNodeVisual(node, degree, label, state, blocked), node.kind])
}
