// What crosses the edge of what the viewer manages, as the map and the side column show it: plain functions over the
// answer of `GET /fleets/<id>/boundary` and the topology it was asked on, independent of the graph library.
//
// Inside = the viewer's servers (this fleet's and their other fleets'); outside = external servers and organisations
// reaching a server through a sync user. A crossing is one mechanism between the two; its border is the inside end,
// its peer the outside end.

import { COLORS, edgeVisual, indexTopology, nodeVisual } from "./mapModel"
import { DISTRIBUTION_LABEL, compareLabels } from "./flowModel"

export const INSIDE_KINDS = new Set(["managed", "other_fleet"])
export const OUTSIDE_KINDS = new Set(["external", "sync_org"])

export const BOUNDARY_COLORS = {
    out: COLORS.indigo,
    outFill: "#e4e2f0",
    in: COLORS.sky,
    inside: COLORS.grey,
}

// The column's filter: which crossings the list and the map's emphasis keep
export const FILTERS = {
    all: "All",
    out: "Leaving",
    in: "Entering",
    open: "Unfiltered",
    sync: "Via sync users",
}

export const EDGE_STATE_LABEL = {
    out_open: "Data leaves, unfiltered",
    out_filtered: "Data leaves through filters",
    in: "Data comes in",
    broken: "Crosses the edge, but broken",
    faint: "Crosses without events, or disabled",
    inside: "Between servers you manage",
}

export const NODE_STATE_LABEL = {
    receives: "Receives your data",
    sends: "Sends you data",
    quiet: "Nothing crosses with it",
    border: "Crosses the edge",
    inside: "No direct crossing",
}

export const TIMING_LABEL = {
    on_publish: "on publish",
    their_pull: "when they pull",
    our_pull: "at each scheduled pull",
    their_push: "when they publish",
}

// A crossing that moves events now or once its link works again
export function live(crossing) {
    return Boolean(crossing.events) && !crossing.disabled
}

export function isOpen(crossing) {
    return crossing.direction === "out" && live(crossing) && Boolean(crossing.filter) && crossing.filter.state === "open"
}

// Leaving / Entering keep what moves events: a disabled link or one carrying only sightings stays under "All"
export function matchesFilter(crossing, filter) {
    if (filter === "out") {
        return crossing.direction === "out" && live(crossing)
    }
    if (filter === "in") {
        return crossing.direction === "in" && live(crossing)
    }
    if (filter === "open") {
        return isOpen(crossing)
    }
    if (filter === "sync") {
        return crossing.kind === "sync_user"
    }
    return true
}

// An edge's part at the edge of what you manage. It takes its most open crossing: what *can* get through
export function edgeState(crossings) {
    if (!crossings || crossings.length === 0) {
        return { state: "inside" }
    }
    const direction = crossings[0].direction
    const working = crossings.filter(live)
    if (working.length === 0) {
        return { state: "faint", direction }
    }
    const uncertain = working.every((crossing) => crossing.inferred || crossing.level === "unknown")
    const open = working.some(isOpen)
    if (working.every((crossing) => crossing.level === "broken")) {
        return { state: "broken", direction, uncertain: false, open }
    }
    if (direction === "in") {
        return { state: "in", direction, uncertain, open: false }
    }
    return { state: open ? "out_open" : "out_filtered", direction, uncertain, open }
}

function push(map, key, value) {
    if (!map.has(key)) {
        map.set(key, [])
    }
    map.get(key).push(value)
}

// What the column's tabs and the map need, computed once per answer
export function analyseBoundary(topology, boundary, index = indexTopology(topology)) {
    const crossings = ((boundary && boundary.crossings) || []).filter((crossing) => index.edges.has(crossing.edge))
    const byEdge = new Map()
    const byNode = new Map()
    for (const crossing of crossings) {
        push(byEdge, crossing.edge, crossing)
        push(byNode, crossing.inside, crossing)
        push(byNode, crossing.outside, crossing)
    }
    const edgeStates = new Map()
    for (const edge of topology.edges || []) {
        edgeStates.set(edge.id, edgeState(byEdge.get(edge.id)))
    }
    const nodeStates = new Map()
    for (const node of topology.nodes || []) {
        const mine = byNode.get(node.key) || []
        if (OUTSIDE_KINDS.has(node.kind)) {
            const working = mine.filter(live)
            nodeStates.set(node.key, working.some((c) => c.direction === "out") ? "receives" : working.some((c) => c.direction === "in") ? "sends" : "quiet")
        } else {
            nodeStates.set(node.key, mine.length ? "border" : "inside")
        }
    }
    const peers = peerList(crossings, index)
    return {
        kind: "boundary",
        crossings,
        byEdge,
        byNode,
        edgeStates,
        nodeStates,
        peers,
        borders: (boundary && boundary.borders) || {},
        offMap: (boundary && boundary.off_map) || [],
        counts: boundaryCounts(topology, crossings, peers),
        highlights: highlights(crossings, index),
    }
}

function labelOf(index, key) {
    return (index.labels && index.labels.get(key)) || (index.nodes.get(key) || {}).label || key
}

// Every outside peer with what crosses with it, the ones receiving your data unfiltered first
export function peerList(crossings, index) {
    const byPeer = new Map()
    for (const crossing of crossings) {
        push(byPeer, crossing.outside, crossing)
    }
    const peers = []
    for (const [key, mine] of byPeer) {
        const node = index.nodes.get(key)
        if (!node) {
            continue
        }
        const working = mine.filter(live)
        const out = mine.filter((c) => c.direction === "out")
        const incoming = mine.filter((c) => c.direction === "in")
        const borders = []
        for (const crossing of mine) {
            if (!borders.includes(crossing.inside)) {
                borders.push(crossing.inside)
            }
        }
        borders.sort((a, b) => compareLabels(labelOf(index, a), labelOf(index, b)))
        const receives = working.some((c) => c.direction === "out")
        const sends = working.some((c) => c.direction === "in")
        const open = working.some(isOpen)
        peers.push({
            key,
            node,
            label: labelOf(index, key),
            kind: node.kind,
            receives,
            sends,
            open,
            filtered: receives && !open,
            inferred: mine.every((c) => c.inferred),
            viaSync: mine.some((c) => c.kind === "sync_user"),
            broken: working.length > 0 && working.every((c) => c.level === "broken"),
            borders,
            crossings: mine,
            out,
            in: incoming,
            rank: receives && open ? 0 : receives ? 1 : sends ? 2 : 3,
        })
    }
    peers.sort((a, b) => a.rank - b.rank || compareLabels(a.label, b.label) || (a.key < b.key ? -1 : 1))
    return peers
}

export function peersMatching(view, filter) {
    if (!filter || filter === "all") {
        return view.peers
    }
    return view.peers.filter((peer) => peer.crossings.some((crossing) => matchesFilter(crossing, filter)))
}

// The column's counts: peers rather than mechanisms (one partner, one line)
export function boundaryCounts(topology, crossings, peers) {
    const managed = (topology.nodes || []).filter((node) => node.kind === "managed")
    const borders = new Set(crossings.map((crossing) => crossing.inside))
    return {
        peers: peers.length,
        receiving: peers.filter((peer) => peer.receives).length,
        sending: peers.filter((peer) => peer.sends).length,
        open: peers.filter((peer) => peer.open).length,
        viaSync: peers.filter((peer) => peer.viaSync).length,
        syncOnly: peers.filter((peer) => peer.kind === "sync_org").length,
        servers: managed.length,
        borders: managed.filter((node) => borders.has(node.key)).length,
        byFilter: {
            all: peers.length,
            out: peers.filter((peer) => peer.receives).length,
            in: peers.filter((peer) => peer.sends).length,
            open: peers.filter((peer) => peer.open).length,
            sync: peers.filter((peer) => peer.viaSync).length,
        },
    }
}

// "A", "A and B", "A, B and C"
export function joinNames(names) {
    if (names.length <= 1) {
        return names.join("")
    }
    return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`
}

// The few crossings easy to miss: they let "Your organisation only" or "This community only" events out. One item per
// peer and kind, naming every server it happens at
export function highlights(crossings, index) {
    const byKey = new Map()
    for (const crossing of crossings) {
        if (crossing.direction !== "out" || !live(crossing)) {
            continue
        }
        let kind = null
        if (crossing.kind === "push" && crossing.distributions && crossing.distributions["0"] === "yes") {
            kind = "internal_push"
        } else if (crossing.kind === "sync_user" && crossing.own_org_is_host) {
            kind = "host_org_user"
        }
        if (!kind) {
            continue
        }
        const key = `${kind}|${crossing.outside}`
        if (!byKey.has(key)) {
            byKey.set(key, { id: key, kind, peer: crossing.outside, edge: crossing.edge, borders: [], org: crossing.own_org })
        }
        const item = byKey.get(key)
        if (!item.borders.includes(crossing.inside)) {
            item.borders.push(crossing.inside)
        }
    }
    const found = []
    for (const item of byKey.values()) {
        const peer = labelOf(index, item.peer)
        const names = item.borders.map((key) => labelOf(index, key)).sort(compareLabels)
        const several = names.length > 1
        if (item.kind === "internal_push") {
            item.title = `"${DISTRIBUTION_LABEL[0]}" and "${DISTRIBUTION_LABEL[1]}" events leave to ${peer}`
            item.detail = `${joinNames(names)} ${several ? "push" : "pushes"} over an internal link to ${several ? "their" : "its"} own host organisation.`
        } else {
            const org = (item.org && item.org.name) || "the host organisation"
            item.title = `"${DISTRIBUTION_LABEL[0]}" events of ${org} leave to ${peer}`
            item.detail = `${peer} pulls from ${joinNames(names)} with a sync user of ${org}, ${several ? "their" : "its"} host organisation.`
        }
        delete item.org
        found.push(item)
    }
    found.sort((a, b) => compareLabels(labelOf(index, a.peer), labelOf(index, b.peer)) || compareLabels(a.kind, b.kind))
    return found
}

// ---- What stays bright

// No selection: the crossings the filter keeps, with their two ends
export function boundaryFocus(view, filter = "all") {
    const nodes = new Set()
    const edges = new Set()
    for (const crossing of view.crossings) {
        if (matchesFilter(crossing, filter)) {
            edges.add(crossing.edge)
            nodes.add(crossing.inside)
            nodes.add(crossing.outside)
        }
    }
    return { nodes, edges }
}

// A selection: its crossings and their ends. Null when it has none: the map's usual neighbourhood then applies
export function selectionFocus(view, id, index) {
    const nodes = new Set()
    const edges = new Set()
    if (index.nodes.has(id)) {
        const mine = view.byNode.get(id) || []
        if (mine.length === 0) {
            return null
        }
        nodes.add(id)
        for (const crossing of mine) {
            edges.add(crossing.edge)
            nodes.add(crossing.inside)
            nodes.add(crossing.outside)
        }
        return { nodes, edges }
    }
    const edge = index.edges.get(id)
    if (!edge) {
        return null
    }
    edges.add(id)
    nodes.add(edge.from)
    nodes.add(edge.to)
    return { nodes, edges }
}

// ---- Words

// Who sends to whom, and how: [{text, bold}]
export function crossingSentence(crossing, index) {
    const bold = (text) => ({ text, bold: true })
    const plain = (text) => ({ text, bold: false })
    const border = labelOf(index, crossing.inside)
    const peer = labelOf(index, crossing.outside)
    const as = crossing.user && crossing.user.email ? ` as ${crossing.user.email}` : ""
    if (crossing.kind === "push") {
        return [bold(border), plain(" pushes to "), bold(peer)]
    }
    if (crossing.kind === "pull") {
        return [bold(border), plain(" pulls from "), bold(peer)]
    }
    if (crossing.direction === "out") {
        return [bold(peer), plain(" pulls from "), bold(border), plain(as)]
    }
    return [bold(peer), plain(" pushes to "), bold(border), plain(as)]
}

// The distributions of an outbound crossing, widest first: [{value, label, state, arrivesAs}]. A filter that lists
// nothing lets no distribution out
export function distributionChips(crossing) {
    const states = crossing.distributions || {}
    const arrives = crossing.arrives_as || {}
    const nothing = Boolean(crossing.filter && crossing.filter.blocks_all)
    const chips = []
    for (const value of [3, 2, 1, 0]) {
        const state = nothing && states[String(value)] ? "no" : states[String(value)]
        if (!state) {
            continue
        }
        const target = arrives[String(value)]
        chips.push({
            value,
            label: DISTRIBUTION_LABEL[value],
            state,
            arrivesAs: state === "yes" && target !== undefined ? DISTRIBUTION_LABEL[target] : null,
        })
    }
    return chips
}

function quotedList(values) {
    return values.map((value) => `"${value}"`).join(", ")
}

function orgList(orgs) {
    return orgs.map((org) => (org && (org.name || org.uuid)) || "?").join(", ")
}

// A rule set in words, one line per part
export function ruleLines(rules) {
    if (!rules) {
        return []
    }
    const lines = []
    const tags = rules.tags || {}
    const orgs = rules.orgs || {}
    if (tags.OR && tags.OR.length) {
        lines.push(`Only events tagged ${quotedList(tags.OR)}`)
    }
    if (tags.NOT && tags.NOT.length) {
        lines.push(`No events tagged ${quotedList(tags.NOT)}`)
    }
    if (orgs.OR && orgs.OR.length) {
        lines.push(`Only events created by ${orgList(orgs.OR)}`)
    }
    if (orgs.NOT && orgs.NOT.length) {
        lines.push(`No events created by ${orgList(orgs.NOT)}`)
    }
    return lines
}

// The filter of a crossing: {state, title, lines, source, notes}
export function filterSummary(crossing, index) {
    const filter = crossing.filter || { state: "open" }
    const border = labelOf(index, crossing.inside)
    const peer = labelOf(index, crossing.outside)
    const link = filter.link && filter.link.name ? `"${filter.link.name}"` : "its link"
    let source = ""
    if (filter.by === "push_rules") {
        source = `Push rules of ${link} on ${border}`
    } else if (filter.by === "pull_rules") {
        source = `Pull rules of ${link} on ${border}`
    } else if (filter.by === "tied_link") {
        source = `Push rules of ${link} on ${border}: the sync user is tied to that link`
    }
    const notes = (filter.notes || []).map((entry) => entry.message)
    if (filter.blocks_all) {
        return { state: "filtered", title: `Nothing is listed for ${peer}`, lines: ruleLines(filter.rules), source, notes }
    }
    if (filter.state === "open") {
        let title = "No filter"
        if (crossing.kind === "push") {
            title = "No filter: every event its distribution lets out"
        } else if (crossing.kind === "pull") {
            title = `No pull rule: everything ${peer} lets ${border} see`
        } else if (crossing.direction === "out") {
            title = filter.by === "tied_link" ? "No filter: its link has no push rule" : "No filter: the sync user is tied to no link"
        } else {
            title = `No filter of yours: ${border} takes what ${peer} pushes`
        }
        return { state: "open", title, lines: [], source: filter.by === "tied_link" ? source : "", notes }
    }
    const title = filter.state === "unclear" ? "Filtered, partly unclear" : "Filtered"
    return { state: filter.state, title, lines: ruleLines(filter.rules), source, notes }
}

// The sharing groups of an outbound crossing: {count, maybe, held, names, more}
export function groupsSummary(crossing, shown = 3) {
    const groups = crossing.sharing_groups
    if (!groups) {
        return null
    }
    const cross = groups.cross || []
    return {
        count: cross.length,
        maybe: (groups.maybe || []).length,
        held: groups.held,
        names: cross.slice(0, shown).map((group) => group.name),
        more: Math.max(0, cross.length - shown),
    }
}

// How an inbound crossing's events are kept: one line
export function storedLine(crossing, index) {
    const border = labelOf(index, crossing.inside)
    const parts = []
    if (crossing.stored_downgrade === "yes") {
        parts.push(`stored one level down ("${DISTRIBUTION_LABEL[2]}" → "${DISTRIBUTION_LABEL[1]}")`)
    } else if (crossing.stored_downgrade === "maybe") {
        parts.push("stored one level down, unless the remote user may sync internally (unknown)")
    }
    if (crossing.publishes === true) {
        parts.push(`published, so ${border} forwards them`)
    } else if (crossing.publishes === false) {
        parts.push("unpublished: they go no further")
    } else {
        parts.push("published if the sync user may publish (unknown)")
    }
    const text = parts.join("; ")
    return text.charAt(0).toUpperCase() + text.slice(1)
}

// The sync-user volume, as Usage monitoring measured it
export function activityLine(activity) {
    if (!activity) {
        return ""
    }
    if (activity.requests_24h === null || activity.requests_24h === undefined) {
        return "Requests not measured (Usage monitoring off)"
    }
    return `${activity.requests_24h} request${activity.requests_24h === 1 ? "" : "s"} in 24 h`
}

// What crosses at a border server, grouped by peer
export function borderGroups(view, key, index) {
    const groups = new Map()
    for (const crossing of view.byNode.get(key) || []) {
        if (crossing.inside !== key) {
            continue
        }
        if (!groups.has(crossing.outside)) {
            groups.set(crossing.outside, { peer: crossing.outside, label: labelOf(index, crossing.outside), out: [], in: [] })
        }
        groups.get(crossing.outside)[crossing.direction === "out" ? "out" : "in"].push(crossing)
    }
    return [...groups.values()].sort((a, b) => compareLabels(a.label, b.label))
}

// ---- Looks

// A node at the boundary: outside peers say whether they receive your data or only send you some; servers you
// manage keep their own look (emphasis brings the border servers forward)
export function boundaryNodeVisual(node, degree, label, state) {
    const visual = nodeVisual(node, degree, label)
    visual.flowBadge = null
    if (state === "receives") {
        visual.fill = BOUNDARY_COLORS.outFill
        visual.stroke = BOUNDARY_COLORS.out
        visual.strokeWidth = Math.max(2, visual.strokeWidth)
    } else if (state === "sends") {
        visual.fill = COLORS.managedFill
        visual.stroke = BOUNDARY_COLORS.in
        visual.strokeWidth = Math.max(2, visual.strokeWidth)
    }
    return visual
}

// An edge at the boundary: indigo where data leaves (thick when unfiltered, a gate at the sender when filtered), sky
// where it comes in, red when broken; edges between servers you manage are neutral
export function boundaryEdgeVisual(edge, entry) {
    const visual = Object.assign(edgeVisual(edge), { marker: "arrow", gate: false })
    const state = (entry && entry.state) || "inside"
    const dashed = Boolean(entry && entry.uncertain)
    const plain = { faint: false, redundancyMarker: false }
    if (state === "out_open") {
        return Object.assign(visual, plain, { color: BOUNDARY_COLORS.out, width: 3, opacity: 0.95, dashed })
    }
    if (state === "out_filtered") {
        return Object.assign(visual, plain, { color: BOUNDARY_COLORS.out, width: 1.8, opacity: 0.95, dashed, gate: true })
    }
    if (state === "in") {
        return Object.assign(visual, plain, { color: BOUNDARY_COLORS.in, width: 2, opacity: 0.95, dashed })
    }
    if (state === "broken") {
        return Object.assign(visual, plain, { color: COLORS.broken, width: 2.4, opacity: 1, dashed: false, gate: entry.direction === "out" && !entry.open })
    }
    if (state === "faint") {
        return Object.assign(visual, plain, { color: COLORS.grey, width: 1, opacity: 0.55, dashed: false, faint: true })
    }
    return Object.assign(visual, plain, { color: COLORS.grey, width: 1, opacity: 0.4, dashed: false, faint: true })
}

export function boundaryNodeSignature(node, degree, label, state) {
    return JSON.stringify([boundaryNodeVisual(node, degree, label, state), node.kind, "boundary"])
}

export function boundaryEdgeSignature(edge, entry) {
    return JSON.stringify([boundaryEdgeVisual(edge, entry), "boundary"])
}
