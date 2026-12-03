// Organisations the fleet's servers don't agree on, as the map and the side column show them: plain functions over
// the answer of `GET /fleets/<id>/organisations` and the topology it was asked on, independent of the graph library.
//
// A conflict is one name under several UUIDs (`uuid`: sync makes copies, MISP matching organisations by UUID) or one
// UUID under several names (`name`: sync is not affected). Its variants are the UUIDs (or the names), each held by
// some servers; a server holding two UUIDs of one conflict holds a copy. A flow carries a conflict when it brings an
// organisation into a server holding its name under another UUID: its events land in a copy there (`copy`), or the
// first of them makes one (`would_copy`). No edge is drawn between servers that disagree without exchanging data: they
// show by the variant they hold once the conflict is picked. Before that, the map marks the servers away from most:
// those holding another variant than the most held one (all holders when no variant is held by more servers than the
// others), and those holding a copy.

import { COLORS, edgeVisual, indexTopology, nodeVisual } from "./mapModel"

// Variants in a fixed order (validated together for colour vision deficiencies), away from the map's amber, red and
// sky; a fifth variant and the next share grey
export const ORG_COLORS = {
    conflict: COLORS.degraded,
    variants: ["#6250d6", "#199e70", "#e87ba4", "#7a5c00"],
    other: COLORS.grey,
    notComparedFill: COLORS.externalFill,
}

export const FILTERS = {
    all: "All",
    uuid: "Other UUID",
    name: "Other name",
}

export const NODE_STATE_LABEL = {
    copy: "Holds an organisation twice",
    conflict: "Holds a name under another UUID than most",
    renamed: "Names an organisation otherwise than most",
    agrees: "Agrees with most servers",
    not_compared: "Not compared: no recent listing",
    outside: "Not compared: not a server of this fleet",
    variant: "Holds it",
    absent: "Doesn't hold it",
}

export const EDGE_STATE_LABEL = {
    copy: "Its events land in a copy",
    would_copy: "The first of its events makes a copy",
    quiet: "Carries no conflicting organisation",
}

// Names compared as the backend compares them: case and runs of whitespace don't matter
export function nameKey(name) {
    return String(name || "").split(/\s+/).filter(Boolean).join(" ").toLowerCase()
}

export function shortUuid(uuid) {
    return uuid ? `${String(uuid).slice(0, 8)}…` : ""
}

// Short labels telling UUIDs apart: their first 8 characters, and as many of their last ones as it takes when two of
// them begin alike (UUIDs made by some MISP versions share a time-based beginning)
export function shortUuids(uuids) {
    const unique = [...new Set((uuids || []).filter(Boolean).map(String))]
    const labels = new Map()
    for (const uuid of unique) {
        const head = uuid.slice(0, 8)
        if (!unique.some((other) => other !== uuid && other.slice(0, 8) === head)) {
            labels.set(uuid, `${head}…`)
            continue
        }
        let tail = 4
        while (tail < uuid.length - 8 && unique.some((other) => other !== uuid && other.slice(0, 8) === head && other.slice(-tail) === uuid.slice(-tail))) {
            tail += 1
        }
        labels.set(uuid, `${head}…${uuid.slice(-tail)}`)
    }
    return labels
}

// A UUID as the conflict's labels tell it apart from its other UUIDs
export function uuidLabel(conflict, uuid) {
    return (conflict && conflict.short && conflict.short.get(uuid)) || shortUuid(uuid)
}

export function variantColor(position) {
    return position !== null && position !== undefined && position < ORG_COLORS.variants.length ? ORG_COLORS.variants[position] : ORG_COLORS.other
}

// How a variant is told apart from the others: its UUID (one name under several UUIDs), or its name
export function variantLabel(conflict, variant) {
    return conflict.kind === "uuid" ? uuidLabel(conflict, variant.uuid) : `“${variant.names[0] || ""}”`
}

// The servers away from most: holding another variant than the most held one (every holder when none is held by more
// servers than the others), or a copy
export function oddServers(conflict) {
    const [first, second] = conflict.variants
    const majority = first && (!second || first.servers.length > second.servers.length)
    const odd = new Set()
    conflict.variants.forEach((variant, position) => {
        if (position > 0 || !majority) {
            variant.servers.forEach((holder) => odd.add(holder.node))
        }
    })
    conflict.copies.forEach((copy) => odd.add(copy.node))
    return odd
}

function push(map, key, value) {
    const list = map.get(key)
    if (list) {
        list.push(value)
    } else {
        map.set(key, [value])
    }
}

export function conflictsMatching(view, filter = "all") {
    return filter === "all" || !FILTERS[filter] ? view.conflicts : view.conflicts.filter((conflict) => conflict.kind === filter)
}

// The variant each server of a conflict is drawn with: the one under the conflict's name, else the first it holds
function variantsOf(conflict) {
    const found = new Map()
    const wanted = nameKey(conflict.name)
    for (const exact of [true, false]) {
        conflict.variants.forEach((variant, position) => {
            for (const holder of variant.servers) {
                if (!found.has(holder.node) && (!exact || nameKey(holder.name) === wanted)) {
                    found.set(holder.node, position)
                }
            }
        })
    }
    return found
}

// `picked`: the ID of the conflict the column shows, or null
export function analyseOrganisations(topology, answer, index = indexTopology(topology), picked = null) {
    const conflicts = ((answer && answer.conflicts) || []).map((conflict) => {
        const copy = Object.assign({}, conflict, {
            servers: (conflict.servers || []).filter((key) => index.nodes.has(key)),
            edges: (conflict.edges || []).filter((item) => index.edges.has(item.edge)),
            kept: (conflict.kept || []).filter((item) => index.edges.has(item.edge)),
            short: shortUuids((conflict.variants || []).map((variant) => variant.uuid)),
        })
        copy.odd = oddServers(copy)
        return copy
    })
    const byId = new Map(conflicts.map((conflict) => [conflict.id, conflict]))
    const byUuid = new Map()
    const byNode = new Map()
    const oddUuid = new Set()
    const oddName = new Set()
    const byEdge = new Map()
    const copyHolders = new Set()
    for (const conflict of conflicts) {
        for (const variant of conflict.variants) {
            if (!byUuid.has(variant.uuid)) {
                byUuid.set(variant.uuid, conflict)
            }
        }
        for (const key of conflict.servers) {
            push(byNode, key, conflict)
        }
        for (const item of conflict.edges) {
            push(byEdge, item.edge, { conflict, item })
        }
        for (const copy of conflict.copies) {
            copyHolders.add(copy.node)
        }
        conflict.odd.forEach((key) => (conflict.kind === "uuid" ? oddUuid : oddName).add(key))
    }
    const compared = new Set(((answer && answer.compared) || []).filter((key) => index.nodes.has(key)))
    const notCompared = new Set(((answer && answer.not_compared) || []).filter((key) => index.nodes.has(key)))
    const pickedConflict = picked ? byId.get(picked) || null : null
    const variantOf = pickedConflict ? variantsOf(pickedConflict) : new Map()
    const pickedCopies = new Set(pickedConflict ? pickedConflict.copies.map((copy) => copy.node) : [])

    const nodeStates = new Map()
    for (const node of topology.nodes || []) {
        nodeStates.set(node.key, nodeState(node, { oddUuid, oddName, copyHolders, notCompared, pickedConflict, variantOf, pickedCopies }))
    }
    const edgeStates = new Map()
    for (const edge of topology.edges || []) {
        const items = (byEdge.get(edge.id) || []).filter((entry) => !pickedConflict || entry.conflict.id === pickedConflict.id)
        edgeStates.set(edge.id, items.some((entry) => entry.item.state === "copy") ? "copy" : items.length ? "would_copy" : "quiet")
    }
    const uuidCount = conflicts.filter((conflict) => conflict.kind === "uuid").length
    return {
        kind: "organisations",
        conflicts,
        byId,
        byUuid,
        byNode,
        byEdge,
        copyHolders,
        odd: new Set([...oddUuid, ...oddName]),
        compared,
        notCompared,
        picked: pickedConflict,
        variantOf,
        nodeStates,
        edgeStates,
        counts: {
            conflicts: conflicts.length,
            copies: copyHolders.size,
            carried: byEdge.size,
            compared: compared.size,
            notCompared: notCompared.size,
            byFilter: { all: conflicts.length, uuid: uuidCount, name: conflicts.length - uuidCount },
        },
    }
}

function nodeState(node, { oddUuid, oddName, copyHolders, notCompared, pickedConflict, variantOf, pickedCopies }) {
    if (node.kind !== "managed") {
        return "outside"
    }
    if (notCompared.has(node.key)) {
        return "not_compared"
    }
    if (pickedConflict) {
        if (pickedCopies.has(node.key)) {
            return "copy"
        }
        return variantOf.has(node.key) ? "variant" : "absent"
    }
    if (copyHolders.has(node.key)) {
        return "copy"
    }
    if (oddUuid.has(node.key)) {
        return "conflict"
    }
    return oddName.has(node.key) ? "renamed" : "agrees"
}

// ---- Emphasis

// What stays bright: the picked conflict (its servers, the flows that carry it and those that keep it out); else, for
// the conflicts the filter keeps, the servers away from most and the flows carrying them, with their ends. Null when
// there is nothing to bring forward
export function orgFocus(view, filter = "all") {
    const nodes = new Set()
    const edges = new Set()
    const list = view.picked ? [view.picked] : conflictsMatching(view, filter)
    for (const conflict of list) {
        (view.picked ? conflict.servers : conflict.odd).forEach((key) => nodes.add(key))
        for (const item of conflict.edges) {
            edges.add(item.edge)
            nodes.add(item.source)
            nodes.add(item.target)
        }
        if (view.picked) {
            conflict.kept.forEach((item) => edges.add(item.edge))
        }
    }
    return nodes.size ? { nodes, edges } : null
}

// A server: the flows carrying its conflicts in or out, and the servers at their other end; a flow: itself
export function orgSelectionFocus(view, id, index) {
    const nodes = new Set()
    const edges = new Set()
    if (index.nodes.has(id)) {
        const mine = (view.byNode.get(id) || []).filter((conflict) => !view.picked || conflict.id === view.picked.id)
        if (!mine.length) {
            return null
        }
        nodes.add(id)
        for (const conflict of mine) {
            for (const item of conflict.edges) {
                if (item.source === id || item.target === id) {
                    edges.add(item.edge)
                    nodes.add(item.source)
                    nodes.add(item.target)
                }
            }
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

// ---- What the column says

function labelOf(index, key) {
    if (index.labels && index.labels.has(key)) {
        return index.labels.get(key)
    }
    const node = index.nodes.get(key)
    return node ? node.label : key
}

function countText(count, one, many) {
    return `${count} ${count === 1 ? one : many}`
}

// "2 UUIDs · 5 servers · 1 copy · 2 flows carry it"
export function conflictFacts(conflict) {
    const parts = [conflict.kind === "uuid" ? countText(conflict.variants.length, "UUID", "UUIDs") : countText(conflict.variants.length, "name", "names")]
    parts.push(countText(conflict.servers.length, "server", "servers"))
    if (conflict.copies.length) {
        parts.push(countText(conflict.copies.length, "copy", "copies"))
    }
    if (conflict.edges.length) {
        const flows = new Set(conflict.edges.map((item) => item.edge)).size
        parts.push(`${countText(flows, "flow carries", "flows carry")} it`)
    }
    return parts
}

// "misp-a → misp-b"
export function flowName(item, index) {
    return `${labelOf(index, item.source)} → ${labelOf(index, item.target)}`
}

// What a flow does with the organisation
export function carrySentence(item) {
    if (item.state === "copy") {
        return item.there && item.there.name ? `Its events land in the copy “${item.there.name}”` : "Its events land in a copy"
    }
    return "The first of its events to get there makes a copy"
}

// Why a flow between two variants doesn't carry the organisation
export function keptSentence(item) {
    const reasons = (item.reasons || []).map((reason) => reason.message).filter(Boolean)
    return reasons.length ? reasons.join("; ") : "Its rules keep these events out"
}

// The conflicts a server takes part in: per conflict, the variants it holds (position, UUID, its name there) and the
// flows bringing them in or out
export function serverConflicts(view, key) {
    const list = (view.byNode.get(key) || []).filter((conflict) => !view.picked || conflict.id === view.picked.id)
    return list.map((conflict) => {
        const held = []
        conflict.variants.forEach((variant, position) => {
            for (const holder of variant.servers) {
                if (holder.node === key) {
                    held.push({ position, variant, name: holder.name })
                }
            }
        })
        return {
            conflict,
            held,
            copy: conflict.copies.some((copy) => copy.node === key),
            incoming: conflict.edges.filter((item) => item.target === key),
            outgoing: conflict.edges.filter((item) => item.source === key),
        }
    })
}

// What a flow carries across: one entry per organisation, with its conflict
export function flowConflicts(view, edgeId) {
    return (view.byEdge.get(edgeId) || []).filter((entry) => !view.picked || entry.conflict.id === view.picked.id)
}

// The server page's Organisations tab on that organisation
export function organisationRoute(key, uuid) {
    const match = /^server:(\d+)$/.exec(String(key))
    if (!match) {
        return null
    }
    const route = { name: "servers.view", params: { server_id: match[1] }, query: { tab: "organisations" } }
    if (uuid) {
        route.query.org = uuid
    }
    return route
}

// ---- Looks

// A server in the lens: its ring speaks of organisations only (health has the base map); a picked conflict fills
// each server with the variant it holds. Servers this lens doesn't compare keep their usual look
export function orgNodeVisual(node, degree, label, state, variant) {
    const visual = nodeVisual(node, degree, label)
    visual.flowBadge = null
    if (node.kind !== "managed") {
        return visual
    }
    visual.stroke = COLORS.indigo
    visual.strokeWidth = 2.4
    visual.badge = null
    if (variant !== null && variant !== undefined) {
        visual.fill = variantColor(variant)
        visual.stroke = variantColor(variant)
    }
    if (state === "copy") {
        visual.stroke = ORG_COLORS.conflict
        visual.strokeWidth = 3.4
        visual.badge = { state: "copy", color: ORG_COLORS.conflict, icon: "fa-solid fa-clone", title: "Holds a copy" }
    } else if (state === "conflict") {
        visual.stroke = ORG_COLORS.conflict
        visual.strokeWidth = 3
    } else if (state === "not_compared") {
        visual.fill = ORG_COLORS.notComparedFill
        visual.stroke = COLORS.grey
        visual.strokeWidth = 1.8
        visual.badge = { state: "not_compared", color: COLORS.grey, icon: "fa-solid fa-question", title: "Not compared" }
    } else if (state === "absent") {
        visual.stroke = COLORS.grey
        visual.strokeWidth = 1.6
    }
    return visual
}

// A flow in the lens: amber where it carries a conflicting organisation (solid: into a copy; dashed: it would make
// one), faint elsewhere
export function orgEdgeVisual(edge, state) {
    const visual = Object.assign(edgeVisual(edge), { faint: false, redundancyMarker: false })
    if (state === "copy") {
        return Object.assign(visual, { color: ORG_COLORS.conflict, width: 3, opacity: 1, dashed: false })
    }
    if (state === "would_copy") {
        return Object.assign(visual, { color: ORG_COLORS.conflict, width: 2.2, opacity: 0.95, dashed: true })
    }
    return Object.assign(visual, { color: COLORS.grey, width: 1, opacity: 0.4, dashed: false, faint: true })
}

export function orgNodeSignature(node, degree, label, state, variant) {
    return JSON.stringify([orgNodeVisual(node, degree, label, state, variant), node.kind, "organisations"])
}

export function orgEdgeSignature(edge, state) {
    return JSON.stringify([orgEdgeVisual(edge, state), "organisations"])
}
