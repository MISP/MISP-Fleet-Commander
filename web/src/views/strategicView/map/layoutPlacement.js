// Where nodes go on the map when the layout doesn't say: servers outside what the viewer manages (external
// servers, organisations reaching us via sync users, servers of other fleets) sit just outside the fleet's managed
// servers, at the angle of the servers they are linked to; a server added since the layout was saved lands next to
// its neighbours. Nothing that already has a position moves.

const OUTER_KINDS = new Set(["external", "sync_org", "other_fleet"])
const OUTER_MARGIN = 70      // between the farthest managed server and the ring of outside nodes
const OUTER_SPACING = 34     // minimum distance between two nodes on that ring
const NEAR_DISTANCE = 90     // a new server's distance from its neighbours
const MIN_GAP = 40           // no new node closer than this to another node

export function isOuter(node) {
    return OUTER_KINDS.has(node.kind)
}

function neighboursOf(topology) {
    const neighbours = new Map()
    for (const edge of topology.edges || []) {
        if (!neighbours.has(edge.from)) {
            neighbours.set(edge.from, new Set())
        }
        if (!neighbours.has(edge.to)) {
            neighbours.set(edge.to, new Set())
        }
        neighbours.get(edge.from).add(edge.to)
        neighbours.get(edge.to).add(edge.from)
    }
    return neighbours
}

function mean(points) {
    if (!points.length) {
        return null
    }
    return {
        x: points.reduce((sum, p) => sum + p.x, 0) / points.length,
        y: points.reduce((sum, p) => sum + p.y, 0) / points.length,
    }
}

// The managed servers' centre and the radius of the circle holding them all
export function managedDisc(positions, topology) {
    const points = (topology.nodes || [])
        .filter((node) => node.kind === "managed" && positions[node.key])
        .map((node) => positions[node.key])
    const centre = mean(points) || { x: 0, y: 0 }
    const radius = points.reduce((max, p) => Math.max(max, Math.hypot(p.x - centre.x, p.y - centre.y)), 0)
    return { centre, radius }
}

function crowded(point, positions, ignore, gap) {
    for (const [key, p] of Object.entries(positions)) {
        if (key !== ignore && Math.hypot(p.x - point.x, p.y - point.y) < gap) {
            return true
        }
    }
    return false
}

// Puts `keys` on a ring just outside the managed servers, each at the angle of its positioned neighbours, the
// nearest free spot from there. Returns the new positions (`positions` is not modified).
export function placeOutside(positions, topology, keys) {
    const placed = Object.assign({}, positions)
    const out = {}
    const { centre, radius } = managedDisc(placed, topology)
    const neighbours = neighboursOf(topology)
    const wanted = keys.map((key) => {
        const anchor = mean([...(neighbours.get(key) || [])].filter((other) => placed[other] && !keys.includes(other))
            .map((other) => placed[other]))
        const angle = anchor && Math.hypot(anchor.x - centre.x, anchor.y - centre.y) > 1e-6
            ? Math.atan2(anchor.y - centre.y, anchor.x - centre.x)
            : null
        return { key, angle }
    })
    // Nodes with no positioned neighbour are spread evenly; the others are placed in angle order
    const loose = wanted.filter((entry) => entry.angle === null)
    loose.forEach((entry, i) => { entry.angle = -Math.PI / 2 + (2 * Math.PI * i) / Math.max(1, loose.length) })
    wanted.sort((a, b) => a.angle - b.angle || a.key.localeCompare(b.key))
    for (const { key, angle } of wanted) {
        let ring = radius + OUTER_MARGIN
        let spot = null
        while (spot === null) {
            const step = OUTER_SPACING / ring
            for (let i = 0; i <= Math.ceil(Math.PI / step) && spot === null; i++) {
                for (const sign of i === 0 ? [1] : [1, -1]) {
                    const a = angle + sign * i * step
                    const candidate = { x: centre.x + ring * Math.cos(a), y: centre.y + ring * Math.sin(a) }
                    if (!crowded(candidate, placed, key, OUTER_SPACING)) {
                        spot = candidate
                        break
                    }
                }
            }
            ring += OUTER_SPACING
        }
        spot = { x: Math.round(spot.x * 10) / 10, y: Math.round(spot.y * 10) / 10 }
        placed[key] = spot
        out[key] = spot
    }
    return out
}

// Puts each of `keys` next to its positioned neighbours (or below the managed servers when it has none), at the
// first free spot of a spiral around that point. Returns the new positions.
export function placeNear(positions, topology, keys) {
    const placed = Object.assign({}, positions)
    const out = {}
    const neighbours = neighboursOf(topology)
    const { centre, radius } = managedDisc(placed, topology)
    for (const key of keys) {
        const anchor = mean([...(neighbours.get(key) || [])].filter((other) => placed[other]).map((other) => placed[other]))
            || { x: centre.x, y: centre.y + radius + NEAR_DISTANCE }
        let spot = null
        for (let turn = 0; spot === null && turn < 400; turn++) {
            const distance = NEAR_DISTANCE * (1 + Math.floor(turn / 12) * 0.6)
            const a = (turn % 12) * (Math.PI / 6) + Math.floor(turn / 12) * 0.26
            const candidate = { x: anchor.x + distance * Math.cos(a), y: anchor.y + distance * Math.sin(a) }
            if (!crowded(candidate, placed, key, MIN_GAP)) {
                spot = candidate
            }
        }
        spot = spot || { x: anchor.x, y: anchor.y + NEAR_DISTANCE }
        spot = { x: Math.round(spot.x * 10) / 10, y: Math.round(spot.y * 10) / 10 }
        placed[key] = spot
        out[key] = spot
    }
    return out
}

// Positions for every node of the map: the saved ones, plus a place for each node that has none (managed servers
// first, so outside nodes take their angle from them). Returns `{positions, added}`.
export function completePositions(saved, topology) {
    const positions = {}
    const keys = new Set((topology.nodes || []).map((node) => node.key))
    for (const [key, p] of Object.entries(saved || {})) {
        if (keys.has(key) && p && Number.isFinite(p.x) && Number.isFinite(p.y)) {
            positions[key] = { x: p.x, y: p.y }
        }
    }
    const missing = (topology.nodes || []).filter((node) => !positions[node.key])
    const added = Object.assign({},
        placeNear(positions, topology, missing.filter((node) => !isOuter(node)).map((node) => node.key)))
    Object.assign(positions, added)
    const outside = placeOutside(positions, topology, missing.filter(isOuter).map((node) => node.key))
    Object.assign(positions, outside)
    Object.assign(added, outside)
    return { positions, added }
}

// After a computed layout: the outside nodes move to the ring around the managed servers
export function settleOutside(positions, topology) {
    const inner = {}
    const outerKeys = []
    for (const node of topology.nodes || []) {
        if (isOuter(node)) {
            outerKeys.push(node.key)
        } else if (positions[node.key]) {
            inner[node.key] = positions[node.key]
        }
    }
    return Object.assign(inner, placeOutside(inner, topology, outerKeys))
}
