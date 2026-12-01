// Where a hypothetical event goes, as the map and the side column show it: plain functions over the answer of
// `POST /fleets/<id>/flow` and the topology it was asked on, independent of the graph library.

import { COLORS, edgeVisual, indexTopology, nodeVisual } from "./mapModel"

export const DISTRIBUTIONS = [
    { value: 0, label: "Your organisation only" },
    { value: 1, label: "This community only" },
    { value: 2, label: "Connected communities" },
    { value: 3, label: "All communities" },
    { value: 4, label: "Sharing group" },
]

export const DISTRIBUTION_LABEL = Object.fromEntries(DISTRIBUTIONS.map((entry) => [entry.value, entry.label]))

export const DEFAULT_DISTRIBUTION = 3
export const MAX_TAGS = 50

// A node's place in a flow. `cut_off`: the configuration gets the event there for sure, current health doesn't.
export const STATUS_LABEL = {
    source: "Published here",
    reached: "Reached",
    maybe: "May be reached",
    cut_off: "Cut off now",
    unreached: "Not reached",
}

// An edge's part in a flow. `stops`: the event is held at its sender and goes no further this way.
// `would_carry`: carries it in the "as configured" run, between servers that are cut off now.
// `redundant`: not the way the event gets to its receiver (refused as late, or stopped while another way delivers).
export const EDGE_STATE_LABEL = {
    carries: "Carries the event",
    maybe: "May carry the event",
    stops_health: "Stopped by link health",
    stops_rule: "Stopped by a rule",
    would_carry: "Would carry it with every link working",
    redundant: "Not the way it gets there: its receiver has the event another way",
    untouched: "The event doesn't get to its sender",
}

export const FLOW_COLORS = {
    source: COLORS.blue,
    sourceRing: COLORS.indigo,
    reachedFill: "#d4e8f7",
    reached: COLORS.blue,
    maybe: COLORS.sky,
    cutOffFill: "#fbe3e6",
    cutOff: COLORS.broken,
    stopRule: COLORS.greyDark,
}

// Stops that current health causes: the configuration alone would let the event through
export const HEALTH_STOP_CODES = new Set(["link_broken", "wont_forward"])

const SERVER_KINDS = new Set(["managed", "other_fleet", "external"])

// Names in reading order: "MISP 2" before "MISP 10"
export function compareLabels(a, b) {
    return String(a || "").localeCompare(String(b || ""), undefined, { numeric: true, sensitivity: "base" })
}
const STATUS_ORDER = { source: 0, reached: 1, maybe: 2, cut_off: 3, unreached: 4 }

// ---- The query

// A query as the page keeps it: `{source: <node key>, org: {uuid, name} | null, distribution, sharingGroup: <uuid> |
// null, tags: [names], mode: "health" | "config"}`
export function emptyQuery(source = null) {
    return { source, org: null, distribution: DEFAULT_DISTRIBUTION, sharingGroup: null, tags: [], mode: "health" }
}

// Is it complete enough to be asked? (a sharing-group event needs its group)
export function queryReady(query, index) {
    if (!query || !query.source) {
        return false
    }
    const node = index && index.nodes.get(query.source)
    if (!node || node.kind !== "managed" || node.server_id === undefined) {
        return false
    }
    return query.distribution !== 4 || Boolean(query.sharingGroup)
}

// The body of `POST /fleets/<id>/flow`; `mode` overrides the query's (the comparison run)
export function apiQuery(query, index, mode) {
    const node = index.nodes.get(query.source)
    const body = {
        source: node.server_id,
        distribution: query.distribution,
        tags: (query.tags || []).map((tag) => String(tag).trim()).filter(Boolean).slice(0, MAX_TAGS),
        mode: mode || query.mode || "health",
    }
    if (query.org && query.org.uuid) {
        body.org = query.org.uuid
    }
    if (query.distribution === 4) {
        body.sharing_group = query.sharingGroup
    }
    return body
}

// Same question? (an older answer arriving late is dropped)
export function sameQuery(a, b) {
    return JSON.stringify(a || null) === JSON.stringify(b || null)
}

// The server an event is traced from when the lens opens: the selected managed server, else the one used last,
// else the one sending events to the most others
export function defaultSource(topology, { selected = null, remembered = null } = {}, index = indexTopology(topology)) {
    const isManaged = (key) => Boolean(key && index.nodes.has(key) && index.nodes.get(key).kind === "managed")
    if (isManaged(selected)) {
        return selected
    }
    if (isManaged(remembered)) {
        return remembered
    }
    let best = null
    for (const node of topology.nodes || []) {
        if (node.kind !== "managed") {
            continue
        }
        const out = (index.edgesOf.get(node.key) || []).filter((edge) => edge.from === node.key && edge.events).length
        if (best === null || out > best.out || (out === best.out && compareLabels(node.label, best.node.label) < 0)) {
            best = { node, out }
        }
    }
    return best ? best.node.key : null
}

// The query traced from another server: the organisation goes back to that server's host organisation; a
// sharing group the new server doesn't hold gives way to its first group, or to "all communities" when it has none
export function withSource(query, key, index) {
    const node = index.nodes.get(key)
    const groups = (node && node.sharing_groups) || []
    const next = Object.assign({}, query || emptyQuery(), { source: key, org: null })
    if (next.distribution === 4) {
        if (groups.some((group) => group.uuid === next.sharingGroup)) {
            return next
        }
        if (groups.length) {
            next.sharingGroup = groups[0].uuid
        } else {
            next.distribution = DEFAULT_DISTRIBUTION
            next.sharingGroup = null
        }
    }
    return next
}

// A query kept from an earlier visit, if it still makes sense on this map
export function restoreQuery(saved, index) {
    if (!saved || typeof saved !== "object" || typeof saved.source !== "string") {
        return null
    }
    const node = index.nodes.get(saved.source)
    if (!node || node.kind !== "managed") {
        return null
    }
    const query = Object.assign(emptyQuery(saved.source), {
        org: saved.org && typeof saved.org.uuid === "string" ? { uuid: saved.org.uuid, name: String(saved.org.name || "") } : null,
        distribution: DISTRIBUTION_LABEL[saved.distribution] !== undefined ? saved.distribution : DEFAULT_DISTRIBUTION,
        sharingGroup: typeof saved.sharingGroup === "string" ? saved.sharingGroup : null,
        tags: Array.isArray(saved.tags) ? saved.tags.filter((tag) => typeof tag === "string").slice(0, MAX_TAGS) : [],
        mode: saved.mode === "config" ? "config" : "health",
    })
    // Same server: only its sharing group is checked, the organisation stays
    return Object.assign(withSource(query, saved.source, index), { org: query.org })
}

// The Flow queries a finding opens: a cut-off from each of its sources, links as they are now; a sharing group gap
// from each server holding the group, as configured (that is how the gap was found)
export function findingQueries(finding) {
    if (!finding) {
        return []
    }
    if (finding.kind === "cutoff") {
        const distribution = Math.max(...(finding.distributions && finding.distributions.length ? finding.distributions : [DEFAULT_DISTRIBUTION]))
        return (finding.sources || []).map((source) => ({
            source,
            query: Object.assign(emptyQuery(source), { distribution, mode: "health" }),
        }))
    }
    if (finding.kind === "sg_gap") {
        const group = finding.sharing_group || {}
        return (finding.holders || []).map((holder) => ({
            source: holder.node,
            query: Object.assign(emptyQuery(holder.node), {
                org: holder.org && holder.org.uuid ? { uuid: holder.org.uuid, name: holder.org.name || "" } : null,
                distribution: 4,
                sharingGroup: group.uuid || null,
                mode: "config",
            }),
        }))
    }
    return []
}

// ---- The answer

function stopReasons(mechanismResult) {
    return (mechanismResult.reasons || []).filter((reason) => reason.level === "stop")
}

// Every edge's part in the flow, the frontier (where the event stops) and what to keep bright.
// `result`: the answer for the query; `compare`: the "as configured" answer when the query is "as they are now".
export function analyseFlow(topology, result, compare = null, index = indexTopology(topology)) {
    const status = new Map()
    const nodes = result && result.nodes ? result.nodes : {}
    for (const node of topology.nodes || []) {
        const entry = nodes[node.key]
        status.set(node.key, entry && entry.status ? entry.status : "unreached")
    }
    if (compare && compare.nodes) {
        for (const [key, state] of status) {
            const configured = compare.nodes[key]
            if (state === "unreached" && configured && configured.status === "reached") {
                status.set(key, "cut_off")
            }
        }
    }

    // Edges that delivered a copy that landed
    const delivered = new Set()
    for (const entry of Object.values(nodes)) {
        for (const edgeId of entry.via || []) {
            delivered.add(edgeId)
        }
    }
    const edgeStates = new Map()
    const frontier = []
    const results = result && result.edges ? result.edges : {}
    for (const edge of topology.edges || []) {
        const answer = results[edge.id]
        if (!answer) {
            edgeStates.set(edge.id, "untouched")
            continue
        }
        const from = status.get(edge.from)
        const to = status.get(edge.to)
        if (answer.result !== "stops") {
            if (delivered.has(edge.id)) {
                edgeStates.set(edge.id, answer.result === "carries" && (from === "source" || from === "reached") ? "carries" : "maybe")
            } else {
                edgeStates.set(edge.id, "redundant")
            }
            continue
        }
        const mechanisms = Object.entries(answer.mechanisms || {}).map(([id, entry]) => ({ id, result: entry.result, reasons: stopReasons(entry) }))
        const stopping = mechanisms.filter((entry) => entry.reasons.length > 0)
        // Refused only for being late (`already_there`) or for going back to the source: not where the event stops
        if (stopping.length === 0 || to === "source" || to === "reached") {
            edgeStates.set(edge.id, "redundant")
            continue
        }
        const health = stopping.some((entry) => entry.reasons.some((reason) => HEALTH_STOP_CODES.has(reason.code)))
        edgeStates.set(edge.id, health ? "stops_health" : "stops_rule")
        frontier.push({ edge, health, mechanisms: stopping })
    }
    // Between servers cut off now: what the configuration would carry
    if (compare && compare.edges) {
        const configDelivered = new Set()
        for (const entry of Object.values(compare.nodes || {})) {
            for (const edgeId of entry.via || []) {
                configDelivered.add(edgeId)
            }
        }
        for (const edge of topology.edges || []) {
            const state = edgeStates.get(edge.id)
            if (configDelivered.has(edge.id) && status.get(edge.to) === "cut_off" && (state === "untouched" || state === "redundant")) {
                edgeStates.set(edge.id, "would_carry")
            }
        }
    }

    const label = (key) => (index.labels && index.labels.get(key)) || (index.nodes.get(key) || {}).label || key
    frontier.sort((a, b) => Number(b.health) - Number(a.health) || compareLabels(label(a.edge.to), label(b.edge.to)) || compareLabels(label(a.edge.from), label(b.edge.from)))

    return { status, edgeStates, frontier, nodes, compare: compare || null, offMap: (result && result.off_map) || [], query: result ? result.query : null }
}

// What stays bright with no selection: the source, what the event reaches (or is cut off from), the edges carrying
// it, and where it stops
export function flowFocus(view, topology, index = indexTopology(topology)) {
    const nodes = new Set()
    const edges = new Set()
    for (const [key, state] of view.status) {
        if (state !== "unreached") {
            nodes.add(key)
        }
    }
    for (const [id, state] of view.edgeStates) {
        if (state === "carries" || state === "maybe" || state === "would_carry" || state === "stops_health" || state === "stops_rule") {
            const edge = index.edges.get(id)
            edges.add(id)
            nodes.add(edge.from)
            nodes.add(edge.to)
        }
    }
    return { nodes, edges }
}

// The way the event took to a node (the edges that delivered each copy, back to the source); for a node cut off
// now, the way it takes "as configured"; for a node not reached, the way to the servers where it stops on its
// doorstep. An edge: itself, and the way to its sender.
export function pathTo(view, id, index) {
    const nodes = new Set()
    const edges = new Set()
    // A node often gets copies from several senders at the same pull count: only the quickest are its way (a sender
    // one hop closer, with no more pull waits); every sender when none says so
    const quickest = (entry, answers) => {
        const via = ((entry && entry.via) || []).map((id) => index.edges.get(id)).filter(Boolean)
        if (!Number.isFinite(entry && entry.hops)) {
            return via
        }
        const best = via.filter((edge) => {
            const sender = answers[edge.from]
            return sender && sender.hops === entry.hops - 1 && (sender.pulls || 0) <= (entry.pulls || 0)
        })
        return best.length ? best : via
    }
    const climb = (key, answers) => {
        const stack = [key]
        while (stack.length) {
            const current = stack.pop()
            if (nodes.has(current)) {
                continue
            }
            nodes.add(current)
            for (const edge of quickest(answers[current], answers)) {
                edges.add(edge.id)
                stack.push(edge.from)
            }
        }
    }
    if (index.edges.has(id)) {
        const edge = index.edges.get(id)
        edges.add(id)
        nodes.add(edge.to)
        climb(edge.from, view.nodes)
        return { nodes, edges }
    }
    if (!index.nodes.has(id)) {
        return { nodes, edges }
    }
    const state = view.status.get(id)
    if (state === "cut_off" && view.compare) {
        // The way the configuration takes: it crosses what stops the event now
        climb(id, view.compare.nodes || {})
        return { nodes, edges }
    }
    if (state === "unreached" || state === "cut_off") {
        nodes.add(id)
        for (const stop of view.frontier) {
            if (stop.edge.to === id) {
                edges.add(stop.edge.id)
                climb(stop.edge.from, view.nodes)
            }
        }
        return { nodes, edges }
    }
    climb(id, view.nodes)
    return { nodes, edges }
}

// The numbers of the result: servers only (organisations reached through a sync user are counted apart)
export function flowCounts(view, topology) {
    const counts = { servers: 0, reached: 0, maybe: 0, cut_off: 0, unreached: 0, immediate: 0, next_pull: 0, orgs: 0, orgsReached: 0 }
    for (const node of topology.nodes || []) {
        const state = view.status.get(node.key)
        if (state === "source") {
            continue
        }
        if (node.kind === "sync_org") {
            counts.orgs += 1
            if (state === "reached" || state === "maybe") {
                counts.orgsReached += 1
            }
            continue
        }
        if (!SERVER_KINDS.has(node.kind)) {
            continue
        }
        counts.servers += 1
        counts[state] = (counts[state] || 0) + 1
        if (state === "reached" || state === "maybe") {
            const timing = (view.nodes[node.key] || {}).timing
            if (timing === "immediate") {
                counts.immediate += 1
            } else if (timing === "next_pull") {
                counts.next_pull += 1
            }
        }
    }
    return counts
}

// The servers of the result, by status, then fewest hops, then name
export function flowNodeList(view, topology, index = indexTopology(topology)) {
    const label = (key) => (index.labels && index.labels.get(key)) || (index.nodes.get(key) || {}).label || key
    const rows = []
    for (const node of topology.nodes || []) {
        const state = view.status.get(node.key)
        if (state === "source") {
            continue
        }
        const entry = view.nodes[node.key] || {}
        rows.push({ node, key: node.key, label: label(node.key), status: state, hops: entry.hops, timing: entry.timing, pulls: entry.pulls })
    }
    rows.sort((a, b) => STATUS_ORDER[a.status] - STATUS_ORDER[b.status]
        || (a.hops === undefined ? 99 : a.hops) - (b.hops === undefined ? 99 : b.hops)
        || compareLabels(a.label, b.label))
    const groups = { reached: [], maybe: [], cut_off: [], unreached: [] }
    for (const row of rows) {
        (groups[row.status] || groups.unreached).push(row)
    }
    return groups
}

// How a copy arrives, in words: "All communities", "This community only (downgraded)", "Sharing group Partners"
export function copyLabel(copy, query, groupName = (uuid) => uuid) {
    if (!copy) {
        return ""
    }
    let text = copy.distribution === 4 && copy.sharing_group
        ? `Sharing group ${groupName(copy.sharing_group) || copy.sharing_group}`
        : DISTRIBUTION_LABEL[copy.distribution] || `Distribution ${copy.distribution}`
    if (query && copy.distribution < query.distribution && query.distribution !== 4) {
        text += " (downgraded on the way)"
    }
    if (copy.published === false) {
        text += ", unpublished"
    }
    return text
}

// Everything the "In this flow" block says about a node
export function nodeFlowDetail(view, key, index) {
    const state = view.status.get(key) || "unreached"
    const entry = view.nodes[key] || {}
    const detail = {
        status: state,
        hops: entry.hops,
        pulls: entry.pulls,
        timing: entry.timing,
        copies: entry.copies || [],
        via: (entry.via || []).map((id) => index.edges.get(id)).filter(Boolean),
        stops: view.frontier.filter((stop) => stop.edge.to === key),
        configured: null,
    }
    if (state === "cut_off" && view.compare && view.compare.nodes && view.compare.nodes[key]) {
        const configured = view.compare.nodes[key]
        detail.configured = { hops: configured.hops, timing: configured.timing, via: (configured.via || []).map((id) => index.edges.get(id)).filter(Boolean) }
    }
    return detail
}

// Everything the "In this flow" block says about an edge: its part, and each mechanism's result with its reasons
export function edgeFlowDetail(view, result, edgeId, index) {
    const edge = index.edges.get(edgeId)
    const answer = result && result.edges ? result.edges[edgeId] : null
    const mechanisms = (edge ? edge.mechanisms || [] : []).map((mechanism) => {
        const outcome = answer && answer.mechanisms ? answer.mechanisms[mechanism.id] : null
        return { mechanism, result: outcome ? outcome.result : null, reasons: outcome ? outcome.reasons || [] : [] }
    })
    return { edge, state: view.edgeStates.get(edgeId) || "untouched", mechanisms }
}

// The sharing group gaps the map found for this group on this source (L5a), for a sharing-group event
export function groupGaps(topology, query) {
    if (!query || query.distribution !== 4 || !query.sharingGroup) {
        return []
    }
    const gaps = (topology.findings && topology.findings.sg_gaps) || []
    return gaps.filter((gap) => gap.sharing_group && gap.sharing_group.uuid === query.sharingGroup
        && (gap.holders || []).some((holder) => holder.node === query.source))
}

// ---- Looks

// A node in a flow: its fill says what the event does there; the ring keeps the server's own state when it has one
export function flowNodeVisual(node, degree, label, state) {
    const visual = nodeVisual(node, degree, label)
    const ringState = Boolean(visual.badge)
    const ring = (color, width) => {
        if (!ringState) {
            visual.stroke = color
            visual.strokeWidth = width
        }
    }
    visual.flowBadge = null
    if (state === "source") {
        visual.fill = FLOW_COLORS.source
        ring(FLOW_COLORS.sourceRing, 3)
        visual.flowBadge = { color: FLOW_COLORS.source, icon: "fa-solid fa-paper-plane", title: STATUS_LABEL.source }
    } else if (state === "reached") {
        visual.fill = FLOW_COLORS.reachedFill
        ring(FLOW_COLORS.reached, Math.max(2.4, visual.strokeWidth))
    } else if (state === "maybe") {
        visual.fill = COLORS.managedFill
        ring(FLOW_COLORS.maybe, Math.max(2.2, visual.strokeWidth))
        visual.flowBadge = { color: FLOW_COLORS.maybe, icon: "fa-solid fa-question", title: STATUS_LABEL.maybe }
    } else if (state === "cut_off") {
        visual.fill = FLOW_COLORS.cutOffFill
        ring(FLOW_COLORS.cutOff, Math.max(2.4, visual.strokeWidth))
        visual.flowBadge = { color: FLOW_COLORS.cutOff, icon: "fa-solid fa-unlink", title: STATUS_LABEL.cut_off }
    }
    return visual
}

// An edge in a flow: blue where the event travels, red where health stops it, grey with a stop bar where a rule does
export function flowEdgeVisual(edge, state) {
    const visual = Object.assign(edgeVisual(edge), { marker: "arrow" })
    if (state === "carries") {
        return Object.assign(visual, { color: FLOW_COLORS.reached, width: 2.4, opacity: 0.95, dashed: false, faint: false, redundancyMarker: false })
    }
    if (state === "maybe") {
        return Object.assign(visual, { color: FLOW_COLORS.maybe, width: 2, opacity: 0.95, dashed: true, faint: false, redundancyMarker: false })
    }
    if (state === "stops_health") {
        return Object.assign(visual, { color: COLORS.broken, width: 2.6, opacity: 1, dashed: false, faint: false, redundancyMarker: false, marker: "stop" })
    }
    if (state === "stops_rule") {
        return Object.assign(visual, { color: FLOW_COLORS.stopRule, width: 1.6, opacity: 0.95, dashed: false, faint: false, redundancyMarker: false, marker: "stop" })
    }
    if (state === "would_carry") {
        return Object.assign(visual, { color: COLORS.broken, width: 1.4, opacity: 0.55, dashed: true, faint: false, redundancyMarker: false })
    }
    // Not the event's way: a neutral line, so the link health colours of the base map don't compete with the flow's
    return Object.assign(visual, { color: COLORS.grey, width: 1, opacity: 0.45, dashed: false, faint: true, redundancyMarker: false })
}

export function flowNodeSignature(node, degree, label, state) {
    return JSON.stringify([flowNodeVisual(node, degree, label, state), node.kind])
}

export function flowEdgeSignature(edge, state) {
    return JSON.stringify(flowEdgeVisual(edge, state))
}
