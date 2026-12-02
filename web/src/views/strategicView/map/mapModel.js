// The fleet's data-flow map as the canvas draws it: how each server and each direction of data flow looks, what a
// selection or a finding brings forward, which edge carries a given sync link, and what changed between two loads.
// Plain functions over the `GET /fleets/<id>/topology` response, independent of the graph library.

// MFC's logo colours, plus MFC's link health colours for what goes wrong
export const COLORS = {
    sky: "#30a1db",
    blue: "#1d71b8",
    steel: "#2c649d",
    indigo: "#29235c",
    navy: "#003a5a",
    greyDark: "#616263",
    grey: "#9d9d9c",
    degraded: "#e09a00",
    broken: "#dc3545",
    managedFill: "#ffffff",
    otherFleetFill: "#eaf3fb",
    externalFill: "#e4e6e7",
}

export const NODE_KINDS = ["managed", "other_fleet", "external", "sync_org"]
export const DIM_OPACITY = 0.25

const RING_COLOR = { wont_forward: COLORS.broken, config_outdated: COLORS.degraded }

export const RING_LABEL = {
    ok: "OK",
    wont_forward: "Won't forward",
    config_outdated: "Config may be outdated",
}

export const KIND_LABEL = {
    managed: "Managed server",
    other_fleet: "Server of another fleet",
    external: "External server",
    sync_org: "Organisation via sync user",
}

export const LEVEL_LABEL = {
    ok: "Working",
    degraded: "Degraded",
    unknown: "Untested",
    broken: "Broken",
}

// Number of edges each node takes part in
export function degrees(topology) {
    const counts = new Map()
    for (const node of topology.nodes || []) {
        counts.set(node.key, 0)
    }
    for (const edge of topology.edges || []) {
        counts.set(edge.from, (counts.get(edge.from) || 0) + 1)
        counts.set(edge.to, (counts.get(edge.to) || 0) + 1)
    }
    return counts
}

// Size of a node on the map: managed servers grow with the flows they take part in, so hubs read as hubs
export function nodeRadius(node, degree) {
    if (node.kind === "managed") {
        return Math.round(Math.max(8, Math.min(13.5, 6 + 1.15 * Math.sqrt(degree || 0))) * 10) / 10
    }
    if (node.kind === "other_fleet") {
        return 11
    }
    if (node.kind === "sync_org") {
        return 4.6   // Half the side of a square: about the area of an external server's disc
    }
    return 5
}

// The host a node is reached at, short: `training2` for https://training2.example.org:8443, the whole IP for an IP
export function shortHost(node) {
    const url = (node.urls && node.urls[0]) || node.url || (node.key || "").replace(/^url:/, "")
    const host = String(url).replace(/^[a-z]+:\/\//i, "").split(/[/:?#]/)[0]
    if (!host || /^[0-9.]+$/.test(host) || /^\[?[0-9a-f:]+\]?$/i.test(host)) {
        return host
    }
    return host.split(".")[0]
}

// The label each node is drawn with. External servers are labelled with their organisation: when several share
// one, their host tells them apart ("ADMIN · training2").
export function displayLabels(topology) {
    const labels = new Map()
    const externalsByLabel = new Map()
    for (const node of topology.nodes || []) {
        labels.set(node.key, node.label || node.key)
        if (node.kind === "external") {
            const label = node.label || node.key
            externalsByLabel.set(label, (externalsByLabel.get(label) || 0) + 1)
        }
    }
    for (const node of topology.nodes || []) {
        if (node.kind === "external" && externalsByLabel.get(node.label || node.key) > 1) {
            const host = shortHost(node)
            if (host) {
                labels.set(node.key, `${node.label || node.key} · ${host}`)
            }
        }
    }
    return labels
}

// Label size: hubs get a label big enough to pass the canvas's 9 px label gate when the whole fleet is in view, so a
// zoomed-out map still names its hubs; the other labels appear as the map is zoomed in
export function labelSize(node, degree) {
    if (node.kind === "managed") {
        if (degree >= 12) {
            return 16
        }
        return degree >= 6 ? 11.5 : 10.5
    }
    return node.kind === "other_fleet" ? 11 : 9.5
}

// What a node looks like: shape = role, ring = flow-relevant state only, label below
export function nodeVisual(node, degree, label) {
    const radius = nodeRadius(node, degree)
    const visual = {
        shape: "circle",
        radius,
        fill: COLORS.managedFill,
        stroke: COLORS.indigo,
        strokeWidth: 2.4,
        dashed: false,
        label: label || node.label || node.key,
        labelColor: COLORS.navy,
        labelSize: labelSize(node, degree),
        badge: null,
    }
    if (node.kind === "managed") {
        const ringColor = RING_COLOR[node.ring]
        if (ringColor) {
            visual.stroke = ringColor
            visual.strokeWidth = 3.4
            visual.badge = {
                state: node.ring,
                color: ringColor,
                icon: node.ring === "wont_forward" ? "fa-solid fa-ban" : "fa-solid fa-clock",
                title: RING_LABEL[node.ring],
            }
        }
    } else if (node.kind === "other_fleet") {
        visual.shape = "hexagon"
        visual.fill = COLORS.otherFleetFill
        visual.stroke = COLORS.blue
        visual.strokeWidth = 2.5
    } else if (node.kind === "sync_org") {
        // An organisation, not a server: a square (the canvas can't dash one node's ring)
        visual.shape = "square"
        visual.stroke = COLORS.steel
        visual.strokeWidth = 1.8
        visual.labelColor = COLORS.greyDark
    } else {
        visual.fill = COLORS.externalFill
        visual.stroke = COLORS.grey
        visual.strokeWidth = 1.5
        visual.labelColor = COLORS.greyDark
    }
    return visual
}

// What an edge looks like. Colour = does data get through; dashed = uncertain (untested, or inferred from a sync
// user); faint = carries no events (only sightings, clusters…, or a disabled link). Arrow at the receiving end.
export function edgeVisual(edge) {
    const visual = {
        color: COLORS.steel,
        width: 1.4,
        opacity: 0.5,
        dashed: false,
        faint: false,
        redundancyMarker: !!edge.redundancy_degraded,
    }
    if (!edge.events) {
        return Object.assign(visual, { color: COLORS.grey, width: 1, opacity: 0.32, faint: true, redundancyMarker: false })
    }
    if (edge.level === "broken") {
        return Object.assign(visual, { color: COLORS.broken, width: 3, opacity: 1 })
    }
    if (edge.level === "degraded") {
        return Object.assign(visual, { color: COLORS.degraded, width: 2.2, opacity: 0.95 })
    }
    if (edge.level === "unknown" || edge.inferred) {
        return Object.assign(visual, { color: COLORS.grey, width: 1.4, opacity: 0.85, dashed: true })
    }
    return visual
}

// A short string that changes whenever the drawing of a node or edge must change (live updates restyle only those)
export function nodeSignature(node, degree, label) {
    return JSON.stringify([nodeVisual(node, degree, label), node.kind])
}

export function edgeSignature(edge) {
    return JSON.stringify(edgeVisual(edge))
}

export function indexTopology(topology) {
    const nodes = new Map((topology.nodes || []).map((node) => [node.key, node]))
    const edges = new Map((topology.edges || []).map((edge) => [edge.id, edge]))
    const edgesOf = new Map()
    for (const edge of topology.edges || []) {
        for (const key of [edge.from, edge.to]) {
            if (!edgesOf.has(key)) {
                edgesOf.set(key, [])
            }
            edgesOf.get(key).push(edge)
        }
    }
    return { nodes, edges, edgesOf, labels: displayLabels(topology) }
}

// What stays bright when a node or an edge is selected: the node, its edges and its neighbours; or the edge and its ends
export function neighbourhood(topology, id, index = indexTopology(topology)) {
    const nodes = new Set()
    const edges = new Set()
    if (index.nodes.has(id)) {
        nodes.add(id)
        for (const edge of index.edgesOf.get(id) || []) {
            edges.add(edge.id)
            nodes.add(edge.from)
            nodes.add(edge.to)
        }
    } else if (index.edges.has(id)) {
        const edge = index.edges.get(id)
        edges.add(edge.id)
        nodes.add(edge.from)
        nodes.add(edge.to)
    }
    return { nodes, edges }
}

// What a finding brings forward: the servers it is about and the edges where data stops
export function findingFocus(topology, finding, index = indexTopology(topology)) {
    const nodes = new Set()
    const edges = new Set()
    const addEdge = (edgeId) => {
        const edge = edgeId && index.edges.get(edgeId)
        if (edge) {
            edges.add(edge.id)
            nodes.add(edge.from)
            nodes.add(edge.to)
        }
    }
    const addNode = (key) => {
        if (key && index.nodes.has(key)) {
            nodes.add(key)
        }
    }
    if (!finding) {
        return { nodes, edges }
    }
    if (finding.kind === "cutoff") {
        for (const target of finding.targets || []) {
            addNode(target.node)
        }
        for (const source of finding.sources || []) {
            addNode(source)
        }
        for (const cause of finding.causes || []) {
            addEdge(cause.edge)
        }
    } else if (finding.kind === "sg_gap") {
        addNode(finding.target)
        for (const holder of finding.holders || []) {
            addNode(holder.node)
            for (const reason of holder.reasons || []) {
                addEdge(reason.edge)
            }
        }
    }
    return { nodes, edges }
}

export function allFindings(topology) {
    const findings = topology.findings || {}
    return [...(findings.cutoffs || []), ...(findings.sg_gaps || [])]
}

// Several findings brought forward at once (all the cut-offs a link is behind)
export function findingsFocus(topology, ids, index = indexTopology(topology)) {
    const nodes = new Set()
    const edges = new Set()
    const wanted = new Set(ids || [])
    for (const finding of allFindings(topology)) {
        if (!wanted.has(finding.id)) {
            continue
        }
        const focus = findingFocus(topology, finding, index)
        focus.nodes.forEach((key) => nodes.add(key))
        focus.edges.forEach((id) => edges.add(id))
    }
    return { nodes, edges }
}

// Who stands behind a cut-off's cause: a broken link (its health issue when there is one: a push and a pull of one link
// are one cause) or a server that won't forward. Grouped as Needs attention groups them, so both say the same
function causeRef(cause) {
    if (cause.level === "broken") {
        const link = String(cause.mechanism || "").split(":").slice(1).join(":")
        return { ref: cause.issue_id || `link:${link}`, kind: "link" }
    }
    return { ref: `server:${cause.owner}`, kind: "server" }
}

function labelOf(index, key) {
    if (index.labels && index.labels.has(key)) {
        return index.labels.get(key)
    }
    const node = index.nodes.get(key)
    return node ? node.label : key
}

// What the causes matching `isOwn` cut off, over every cut-off they are behind: `{findings: [ids, largest first],
// targets: [keys], sources: [keys], others: {links, servers}, kind}` (`kind`: what the own causes are, "link" or
// "server"), or null
export function cutOffImpact(topology, isOwn, index = indexTopology(topology)) {
    const found = []
    const targets = new Set()
    const sources = new Set()
    const others = new Map()
    const own = new Set()
    let kind = "link"
    for (const finding of (topology.findings && topology.findings.cutoffs) || []) {
        const causes = finding.causes || []
        if (!causes.some(isOwn)) {
            continue
        }
        found.push(finding)
        for (const target of finding.targets || []) {
            targets.add(target.node)
        }
        for (const source of finding.sources || []) {
            sources.add(source)
        }
        for (const cause of causes) {
            const ref = causeRef(cause)
            if (isOwn(cause)) {
                own.add(ref.ref)
                kind = ref.kind
            } else {
                others.set(ref.ref, ref.kind)
            }
        }
    }
    if (found.length === 0) {
        return null
    }
    own.forEach((ref) => others.delete(ref))
    const byLabel = (keys) => [...keys].sort((a, b) => labelOf(index, a).localeCompare(labelOf(index, b)) || (a < b ? -1 : 1))
    const kinds = [...others.values()]
    return {
        findings: found.sort((a, b) => (b.targets || []).length - (a.targets || []).length).map((finding) => finding.id),
        targets: byLabel(targets),
        sources: byLabel(sources),
        others: { links: kinds.filter((k) => k === "link").length, servers: kinds.filter((k) => k === "server").length },
        kind,
    }
}

// The cut-offs a link is behind: the broken mechanisms on this edge
export function edgeImpact(topology, edgeId, index) {
    return cutOffImpact(topology, (cause) => cause.edge === edgeId, index)
}

// The cut-offs a server is behind because it won't forward (its pushes don't go out)
export function serverImpact(topology, key, index) {
    return cutOffImpact(topology, (cause) => cause.level !== "broken" && cause.owner === key, index)
}

function namesText(names, limit = 3) {
    if (names.length > limit + 1) {
        return `${names.slice(0, limit).join(", ")} and ${names.length - limit} others`
    }
    return names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`
}

function countText(count, one, many) {
    return `${count} ${count === 1 ? one : many}`
}

// "Cuts C and D off from A, with 2 other broken links": Needs attention's wording
export function impactSentence(impact, index) {
    const names = (keys) => namesText(keys.map((key) => labelOf(index, key)))
    let text = `Cuts ${names(impact.targets)} off from ${names(impact.sources)}`
    const extras = []
    if (impact.others.links) {
        const other = impact.kind === "link" ? "other " : ""
        extras.push(countText(impact.others.links, `${other}broken link`, `${other}broken links`))
    }
    if (impact.others.servers) {
        const other = impact.kind === "server" ? "other " : ""
        extras.push(countText(impact.others.servers, `${other}server that won't forward`, `${other}servers that won't forward`))
    }
    if (extras.length) {
        text += `, with ${extras.join(" and ")}`
    }
    return text
}

// The edge carrying a sync link, from its `vid` (`<source server id>-<remote server id>`, the Connections page's
// deep link). A link that pushes and pulls sits on two edges: the event-carrying push wins, then the pull.
export function edgeOfLink(topology, vid) {
    if (vid === undefined || vid === null || vid === "") {
        return null
    }
    const wanted = String(vid)
    let found = null
    for (const edge of topology.edges || []) {
        for (const mechanism of edge.mechanisms || []) {
            if (mechanism.vid !== wanted) {
                continue
            }
            const rank = (mechanism.events ? 0 : 2) + (mechanism.kind === "push" ? 0 : 1)
            if (found === null || rank < found.rank) {
                found = { edge, mechanism, rank }
            }
        }
    }
    return found ? { edge: found.edge, mechanism: found.mechanism } : null
}

// The numbers the overview shows
export function summary(topology, now = Date.now() / 1000) {
    const counts = { managed: 0, other_fleet: 0, external: 0, sync_org: 0 }
    const rings = { wont_forward: 0, config_outdated: 0 }
    let oldestSnapshot = null
    for (const node of topology.nodes || []) {
        if (counts[node.kind] !== undefined) {
            counts[node.kind] += 1
        }
        if (node.kind === "managed") {
            if (rings[node.ring] !== undefined) {
                rings[node.ring] += 1
            }
            if (typeof node.snapshot_at === "number" && (oldestSnapshot === null || node.snapshot_at < oldestSnapshot)) {
                oldestSnapshot = node.snapshot_at
            }
        }
    }
    const flows = { total: 0, ok: 0, degraded: 0, unknown: 0, broken: 0 }
    for (const edge of topology.edges || []) {
        if (!edge.events) {
            continue
        }
        flows.total += 1
        flows[edge.level] = (flows[edge.level] || 0) + 1
    }
    return {
        counts,
        rings,
        flows,
        oldestSnapshot,
        oldestSnapshotAge: oldestSnapshot === null ? null : Math.max(0, now - oldestSnapshot),
        findings: allFindings(topology).length,
    }
}

// What changed between two loads of the map, so a live update restyles in place instead of redrawing everything
export function topologyDiff(previous, next) {
    const before = indexTopology(previous || { nodes: [], edges: [] })
    const after = indexTopology(next || { nodes: [], edges: [] })
    const degreesBefore = degrees(previous || {})
    const degreesAfter = degrees(next || {})
    const labelsBefore = displayLabels(previous || {})
    const labelsAfter = displayLabels(next || {})
    const diff = { addedNodes: [], removedNodes: [], changedNodes: [], addedEdges: [], removedEdges: [], changedEdges: [] }
    for (const [key, node] of after.nodes) {
        if (!before.nodes.has(key)) {
            diff.addedNodes.push(node)
        } else if (nodeSignature(before.nodes.get(key), degreesBefore.get(key), labelsBefore.get(key))
                   !== nodeSignature(node, degreesAfter.get(key), labelsAfter.get(key))) {
            diff.changedNodes.push(node)
        }
    }
    for (const key of before.nodes.keys()) {
        if (!after.nodes.has(key)) {
            diff.removedNodes.push(key)
        }
    }
    for (const [id, edge] of after.edges) {
        if (!before.edges.has(id)) {
            diff.addedEdges.push(edge)
        } else if (edgeSignature(before.edges.get(id)) !== edgeSignature(edge)) {
            diff.changedEdges.push(edge)
        }
    }
    for (const id of before.edges.keys()) {
        if (!after.edges.has(id)) {
            diff.removedEdges.push(id)
        }
    }
    diff.structural = diff.addedNodes.length + diff.removedNodes.length + diff.addedEdges.length + diff.removedEdges.length > 0
    return diff
}

// Servers matching a search, best first: label prefix, then word prefix, then anywhere; URL and host org count too
export function searchNodes(topology, query, limit = 8) {
    const q = (query || "").trim().toLowerCase()
    if (!q) {
        return []
    }
    const scored = []
    for (const node of topology.nodes || []) {
        const label = (node.label || "").toLowerCase()
        const extra = [node.url, ...(node.urls || []), node.host_org && node.host_org.name, node.fleet_name]
            .filter(Boolean).join(" ").toLowerCase()
        let score = null
        if (label.startsWith(q)) {
            score = 0
        } else if (label.split(/[\s\-_.]+/).some((word) => word.startsWith(q))) {
            score = 1
        } else if (label.includes(q)) {
            score = 2
        } else if (extra.includes(q)) {
            score = 3
        }
        if (score !== null) {
            scored.push({ node, score })
        }
    }
    scored.sort((a, b) => a.score - b.score || NODE_KINDS.indexOf(a.node.kind) - NODE_KINDS.indexOf(b.node.kind)
        || a.node.label.localeCompare(b.node.label))
    return scored.slice(0, limit).map((entry) => entry.node)
}
