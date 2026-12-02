import { describe, expect, it } from "vitest"
import {
    COLORS, displayLabels, edgeImpact, edgeOfLink, edgeVisual, findingFocus, findingsFocus, impactSentence, indexTopology, labelSize,
    neighbourhood, nodeRadius, nodeVisual, searchNodes, serverImpact, shortHost, summary, topologyDiff,
} from "@/views/strategicView/map/mapModel"
import { completePositions, managedDisc, placeOutside, settleOutside } from "@/views/strategicView/map/layoutPlacement"
import { REDUNDANCY_MARKER, edgeStyle, graphOptions, nodeStyle, rawGraph } from "@/views/strategicView/map/pivotickAdapter"

function mechanism(fields) {
    return Object.assign({ kind: "push", events: true, level: "ok", reasons: [], inferred: false }, fields)
}

function edge(from, to, fields = {}, mechanisms = [mechanism({ id: `${from}>${to}:m`, owner: from })]) {
    return Object.assign({ id: `${from}>${to}`, from, to, events: true, level: "ok", redundancy_degraded: false, immediate: true, inferred: false, mechanisms }, fields)
}

// Hub A pushes to B and C; C relays to D; A also pushes to an external server; an organisation syncs with B
function fleet() {
    return {
        fleet_id: 1,
        nodes: [
            { key: "server:1", kind: "managed", label: "Hub A", ring: "ok", snapshot_at: 1000, url: "https://a.example", host_org: { name: "Org A" } },
            { key: "server:2", kind: "managed", label: "Bravo SOC", ring: "wont_forward", snapshot_at: 400 },
            { key: "server:3", kind: "managed", label: "Charlie CERT", ring: "config_outdated", snapshot_at: 900 },
            { key: "server:4", kind: "managed", label: "Delta", ring: "ok", snapshot_at: null },
            { key: "server:9", kind: "other_fleet", label: "Lab", fleet_id: 2, fleet_name: "Lab fleet" },
            { key: "uuid:ext-1", kind: "external", label: "Partner CERT", urls: ["https://partner.example"] },
            { key: "org:o-1", kind: "sync_org", label: "Org via user" },
        ],
        edges: [
            edge("server:1", "server:2", {}, [
                mechanism({ id: "p1", owner: "server:1", vid: "1-12" }),
                mechanism({ id: "l1", kind: "pull", owner: "server:2", vid: "2-5", level: "broken" }),
            ]),
            edge("server:1", "server:3", { level: "broken" }, [mechanism({ id: "p2", owner: "server:1", vid: "1-13", level: "broken" })]),
            edge("server:3", "server:4", { level: "degraded" }),
            edge("server:1", "uuid:ext-1", { level: "unknown" }, [mechanism({ id: "p3", owner: "server:1", vid: "1-20", level: "unknown" })]),
            edge("server:2", "server:1", { events: false, level: "unknown" }, [
                mechanism({ id: "p4", owner: "server:2", vid: "2-5", events: false, also: ["sightings"] }),
            ]),
            edge("org:o-1", "server:2", { inferred: true, level: "unknown" }, [mechanism({ id: "s1", kind: "sync_user", owner: "server:2", inferred: true, level: "unknown" })]),
            edge("server:1", "server:9"),
        ],
        findings: {
            cutoffs: [{
                id: "cutoff:abc", kind: "cutoff",
                targets: [{ node: "server:3" }, { node: "server:4" }],
                sources: ["server:1"],
                causes: [{ mechanism: "p2", edge: "server:1>server:3" }],
            }],
            sg_gaps: [{
                id: "sg_gap:g:server:4", kind: "sg_gap", target: "server:4",
                holders: [{ node: "server:2", reasons: [{ edge: "server:3>server:4" }, { edge: null }] }],
            }],
        },
    }
}

describe("map model", () => {
    it("grows managed servers with their flows and keeps others small", () => {
        expect(nodeRadius({ kind: "managed" }, 0)).toBe(8)
        expect(nodeRadius({ kind: "managed" }, 100)).toBe(13.5)
        expect(nodeRadius({ kind: "external" }, 30)).toBe(5)
        expect(nodeRadius({ kind: "other_fleet" }, 3)).toBe(11)
    })

    it("draws the ring only for flow-relevant states, with a badge", () => {
        const topology = fleet()
        const ok = nodeVisual(topology.nodes[0], 4)
        expect(ok.stroke).toBe(COLORS.indigo)
        expect(ok.badge).toBeNull()
        const wontForward = nodeVisual(topology.nodes[1], 2)
        expect(wontForward.stroke).toBe(COLORS.broken)
        expect(wontForward.badge.state).toBe("wont_forward")
        expect(nodeVisual(topology.nodes[2], 2).badge.color).toBe(COLORS.degraded)
        expect(nodeVisual(topology.nodes[4], 1).shape).toBe("hexagon")
        expect(nodeVisual(topology.nodes[6], 1).shape).toBe("square")
    })

    it("colours an edge by whether data gets through", () => {
        expect(edgeVisual({ events: true, level: "ok" })).toMatchObject({ color: COLORS.steel, dashed: false, faint: false })
        expect(edgeVisual({ events: true, level: "broken" })).toMatchObject({ color: COLORS.broken, width: 3 })
        expect(edgeVisual({ events: true, level: "degraded" }).color).toBe(COLORS.degraded)
        expect(edgeVisual({ events: true, level: "unknown" }).dashed).toBe(true)
        expect(edgeVisual({ events: true, level: "ok", inferred: true }).dashed).toBe(true)
        expect(edgeVisual({ events: false, level: "broken", redundancy_degraded: true })).toMatchObject({ faint: true, redundancyMarker: false })
        expect(edgeVisual({ events: true, level: "ok", redundancy_degraded: true }).redundancyMarker).toBe(true)
    })

    it("brings forward a node's neighbourhood, or an edge and its ends", () => {
        const topology = fleet()
        const around = neighbourhood(topology, "server:3")
        expect([...around.nodes].sort()).toEqual(["server:1", "server:3", "server:4"])
        expect([...around.edges].sort()).toEqual(["server:1>server:3", "server:3>server:4"])
        const link = neighbourhood(topology, "server:1>server:2")
        expect([...link.nodes].sort()).toEqual(["server:1", "server:2"])
        expect(neighbourhood(topology, "nope").nodes.size).toBe(0)
    })

    it("brings forward what a finding is about", () => {
        const topology = fleet()
        const cutoff = findingFocus(topology, topology.findings.cutoffs[0])
        expect([...cutoff.nodes].sort()).toEqual(["server:1", "server:3", "server:4"])
        expect([...cutoff.edges]).toEqual(["server:1>server:3"])
        const gap = findingFocus(topology, topology.findings.sg_gaps[0])
        expect([...gap.nodes].sort()).toEqual(["server:2", "server:3", "server:4"])
        expect([...gap.edges]).toEqual(["server:3>server:4"])
    })

    it("says what a broken link or a server that won't forward cuts off, as Needs attention does", () => {
        const topology = fleet()
        // Two cut-offs: the broken push 1 → 3 alone; then with the pull of link 3-7 and server 2 not forwarding
        topology.findings.cutoffs = [
            {
                id: "cutoff:small", kind: "cutoff", targets: [{ node: "server:3" }], sources: ["server:1"],
                causes: [{ mechanism: "push:1:13", edge: "server:1>server:3", owner: "server:1", level: "broken", issue_id: "sync_link:1:13" }],
            },
            {
                id: "cutoff:big", kind: "cutoff", targets: [{ node: "server:4" }, { node: "uuid:ext-1" }], sources: ["server:1", "server:9"],
                causes: [
                    { mechanism: "push:1:13", edge: "server:1>server:3", owner: "server:1", level: "broken", issue_id: "sync_link:1:13" },
                    { mechanism: "push:3:7", edge: "server:3>server:4", owner: "server:3", level: "broken", issue_id: null },
                    { mechanism: "pull:3:7", edge: "server:4>server:3", owner: "server:3", level: "broken", issue_id: null },
                    { mechanism: "push:2:4", edge: "server:2>server:4", owner: "server:2", level: "ok", issue_id: null },
                ],
            },
        ]
        const index = indexTopology(topology)
        const impact = edgeImpact(topology, "server:1>server:3", index)
        expect(impact.findings).toEqual(["cutoff:big", "cutoff:small"])
        expect(impact.targets).toEqual(["server:3", "server:4", "uuid:ext-1"])
        expect(impact.sources).toEqual(["server:1", "server:9"])
        // The push and the pull of link 3-7 are one cause
        expect(impact.others).toEqual({ links: 1, servers: 1 })
        expect(impactSentence(impact, index)).toBe(
            "Cuts Charlie CERT, Delta and Partner CERT off from Hub A and Lab, with 1 other broken link and 1 server that won't forward")
        const server = serverImpact(topology, "server:2", index)
        expect(server.findings).toEqual(["cutoff:big"])
        expect(impactSentence(server, index)).toBe("Cuts Delta and Partner CERT off from Hub A and Lab, with 2 broken links")
        expect(edgeImpact(topology, "server:3>server:4", index).others).toEqual({ links: 1, servers: 1 })
        expect(edgeImpact(topology, "server:1>server:2", index)).toBe(null)
        expect([...findingsFocus(topology, ["cutoff:small", "sg_gap:g:server:4"], index).nodes].sort())
            .toEqual(["server:1", "server:2", "server:3", "server:4"])
    })

    it("finds the edge of a deep-linked sync link, preferring the one carrying events", () => {
        const topology = fleet()
        expect(edgeOfLink(topology, "1-13").edge.id).toBe("server:1>server:3")
        const both = edgeOfLink(topology, "2-5")
        expect(both.edge.id).toBe("server:1>server:2")
        expect(both.mechanism.id).toBe("l1")
        expect(edgeOfLink(topology, "7-7")).toBeNull()
        expect(edgeOfLink(topology, "")).toBeNull()
    })

    it("counts what the overview shows", () => {
        const result = summary(fleet(), 1500)
        expect(result.counts).toEqual({ managed: 4, other_fleet: 1, external: 1, sync_org: 1 })
        expect(result.rings).toEqual({ wont_forward: 1, config_outdated: 1 })
        expect(result.flows).toEqual({ total: 6, ok: 2, degraded: 1, unknown: 2, broken: 1 })
        expect(result.oldestSnapshotAge).toBe(1100)
        expect(result.findings).toBe(2)
    })

    it("tells a restyle from a structural change", () => {
        const before = fleet()
        const after = fleet()
        after.edges[2].level = "ok"
        after.nodes[1].ring = "ok"
        const restyle = topologyDiff(before, after)
        expect(restyle.structural).toBe(false)
        expect(restyle.changedEdges.map((e) => e.id)).toEqual(["server:3>server:4"])
        expect(restyle.changedNodes.map((n) => n.key)).toEqual(["server:2"])
        after.nodes.push({ key: "server:5", kind: "managed", label: "Echo", ring: "ok" })
        after.edges = after.edges.filter((e) => e.id !== "server:1>server:9")
        const structural = topologyDiff(before, after)
        expect(structural.structural).toBe(true)
        expect(structural.addedNodes.map((n) => n.key)).toEqual(["server:5"])
        expect(structural.removedEdges).toEqual(["server:1>server:9"])
        // a lost edge shrinks the hub: its drawing changes too
        expect(structural.changedNodes.map((n) => n.key)).toContain("server:1")
    })

    it("tells apart external servers of the same organisation by their host, and sizes hub labels up", () => {
        const topology = {
            nodes: [
                { key: "url:training2.misp-community.org", kind: "external", label: "ADMIN", urls: ["https://training2.misp-community.org"] },
                { key: "url:misp-core", kind: "external", label: "ADMIN" },
                { key: "uuid:x", kind: "external", label: "ADMIN", urls: ["https://10.0.0.5:8443/"] },
                { key: "uuid:y", kind: "external", label: "CIRCL", urls: ["https://misp.circl.example"] },
                { key: "server:1", kind: "managed", label: "ADMIN" },
            ],
            edges: [],
        }
        const labels = displayLabels(topology)
        expect(labels.get("url:training2.misp-community.org")).toBe("ADMIN · training2")
        expect(labels.get("url:misp-core")).toBe("ADMIN · misp-core")
        expect(labels.get("uuid:x")).toBe("ADMIN · 10.0.0.5")
        expect(labels.get("uuid:y")).toBe("CIRCL")
        expect(labels.get("server:1")).toBe("ADMIN")
        expect(shortHost({ url: "https://hub.example.org:8443/x" })).toBe("hub")
        expect(labelSize({ kind: "managed" }, 20)).toBeGreaterThan(labelSize({ kind: "managed" }, 2))
        expect(nodeVisual({ kind: "external", label: "ADMIN" }, 1, "ADMIN · x").label).toBe("ADMIN · x")
    })

    it("searches labels first, then URLs", () => {
        const topology = fleet()
        expect(searchNodes(topology, "cha").map((n) => n.key)).toEqual(["server:3"])
        expect(searchNodes(topology, "soc").map((n) => n.key)).toEqual(["server:2"])
        expect(searchNodes(topology, "partner.example").map((n) => n.key)).toEqual(["uuid:ext-1"])
        expect(searchNodes(topology, "  ")).toEqual([])
    })
})

describe("layout placement", () => {
    const managed = { "server:1": { x: 0, y: 0 }, "server:2": { x: 100, y: 0 }, "server:3": { x: -100, y: 0 }, "server:4": { x: -100, y: 100 } }

    it("puts outside nodes beyond the managed servers, towards their neighbours", () => {
        const topology = fleet()
        const { centre, radius } = managedDisc(managed, topology)
        const placed = placeOutside(managed, topology, ["uuid:ext-1", "org:o-1", "server:9"])
        for (const key of ["uuid:ext-1", "org:o-1", "server:9"]) {
            const p = placed[key]
            expect(Math.hypot(p.x - centre.x, p.y - centre.y)).toBeGreaterThan(radius + 40)
        }
        // the organisation syncs with server:2, on the right: it lands on the right
        expect(placed["org:o-1"].x).toBeGreaterThan(centre.x)
        // two nodes towards the same neighbour don't overlap
        const a = placed["uuid:ext-1"]
        const b = placed["server:9"]
        expect(Math.hypot(a.x - b.x, a.y - b.y)).toBeGreaterThanOrEqual(30)
    })

    it("keeps saved positions and only places what is missing", () => {
        const topology = fleet()
        const saved = Object.assign({}, managed, { "server:404": { x: 5, y: 5 }, "uuid:ext-1": { x: 500, y: 500 } })
        delete saved["server:4"]
        const { positions, added } = completePositions(saved, topology)
        expect(positions["server:1"]).toEqual({ x: 0, y: 0 })
        expect(positions["uuid:ext-1"]).toEqual({ x: 500, y: 500 })
        expect(positions["server:404"]).toBeUndefined()
        expect(Object.keys(added).sort()).toEqual(["org:o-1", "server:4", "server:9"])
        for (const [key, p] of Object.entries(positions)) {
            for (const [other, q] of Object.entries(positions)) {
                if (key < other) {
                    expect(Math.hypot(p.x - q.x, p.y - q.y)).toBeGreaterThan(25)
                }
            }
        }
    })

    it("moves only the outside nodes after a computed layout", () => {
        const topology = fleet()
        const computed = Object.assign({}, managed, { "uuid:ext-1": { x: 1, y: 1 }, "org:o-1": { x: 2, y: 2 }, "server:9": { x: 3, y: 3 } })
        const settled = settleOutside(computed, topology)
        expect(settled["server:1"]).toEqual({ x: 0, y: 0 })
        expect(settled["uuid:ext-1"]).not.toEqual({ x: 1, y: 1 })
        expect(Object.keys(settled).length).toBe(7)
    })
})

describe("pivotick adapter", () => {
    it("pins nodes that have a position, labels them below", () => {
        const topology = fleet()
        const graph = rawGraph(topology, { "server:1": { x: 3, y: 4 } })
        const hub = graph.nodes.find((n) => n.id === "server:1")
        expect(hub).toMatchObject({ x: 3, y: 4, fx: 3, fy: 4 })
        expect(hub.style).toMatchObject({ text: "Hub A", textVerticalShift: -1, shape: "circle" })
        expect(graph.nodes.find((n) => n.id === "server:2").fx).toBeUndefined()
        expect(graph.edges).toHaveLength(7)
    })

    it("nests edge styles, never animates dashes, marks degraded redundancy", () => {
        expect(edgeStyle({ events: true, level: "ok" }).edge).toMatchObject({ markerEnd: "arrow", markerStart: null, animateDash: false, curveStyle: "bidirectional" })
        expect(edgeStyle({ events: true, level: "ok", redundancy_degraded: true }).edge.markerStart).toBe(REDUNDANCY_MARKER)
        expect(nodeStyle(fleet().nodes[1], 2).badges[0]).toMatchObject({ position: "ne", iconClass: "fa-solid fa-ban" })
    })

    it("opens without simulating when every node is pinned, and puts the managed servers in the hull", () => {
        const keys = new Set(["server:1"])
        const pinned = graphOptions({ pinned: true, callbacks: {}, tooltip: () => null, hullLabel: () => "Fleet", managedKeys: keys })
        expect(pinned.simulation.warmupTicks).toBe(0)
        expect(pinned.UI.mode).toBe("viewer")
        const free = graphOptions({ pinned: false, callbacks: {}, tooltip: () => null, hullLabel: () => "Fleet", managedKeys: keys })
        expect(free.simulation.warmupTicks).toBeUndefined()
        const partition = pinned.UI.simplify.rules[0].partition({ nodes: [{ id: "server:1" }, { id: "uuid:x" }] })
        expect([...partition.entries()]).toEqual([["server:1", "fleet"]])
        expect(pinned.render.markerStyleMap[REDUNDANCY_MARKER].fill).toBe(COLORS.degraded)
    })
})
