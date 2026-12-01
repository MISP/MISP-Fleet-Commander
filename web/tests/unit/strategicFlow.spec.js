import { describe, expect, it } from "vitest"
import { COLORS, indexTopology } from "@/views/strategicView/map/mapModel"
import {
    FLOW_COLORS, analyseFlow, apiQuery, copyLabel, defaultSource, edgeFlowDetail, emptyQuery, findingQueries, flowCounts, flowEdgeVisual,
    flowFocus, flowNodeList, flowNodeVisual, groupGaps, nodeFlowDetail, pathTo, queryReady, restoreQuery, sameQuery, withSource,
} from "@/views/strategicView/map/flowModel"
import { STOP_MARKER, flowEdgeStyle, flowNodeStyle } from "@/views/strategicView/map/pivotickAdapter"

const GROUP = "11111111-1111-4111-8111-111111111111"
const OTHER_GROUP = "22222222-2222-4222-8222-222222222222"

function mechanism(fields) {
    return Object.assign({ kind: "push", events: true, level: "ok", reasons: [], inferred: false }, fields)
}

function edge(from, to, fields = {}, mechanisms = null) {
    const id = `${from}>${to}`
    return Object.assign({ id, from, to, events: true, level: "ok", redundancy_degraded: false, immediate: true, inferred: false,
        mechanisms: mechanisms || [mechanism({ id: `${id}:m`, owner: from })] }, fields)
}

// Hub pushes to Bravo (relays by pull to Charlie) and to a partner; its push to Delta is broken (Delta relays to Echo);
// Bravo's push to Delta stops on a rule; Charlie pushes back to Bravo, which already has the event
function fleet() {
    return {
        fleet_id: 1,
        nodes: [
            { key: "server:1", kind: "managed", label: "Hub", server_id: 1, ring: "ok", host_org: { uuid: "o-1", name: "Org 1" },
                sharing_groups: [{ uuid: GROUP, name: "Partners", roaming: false }] },
            { key: "server:2", kind: "managed", label: "Bravo", server_id: 2, ring: "wont_forward", sharing_groups: [] },
            { key: "server:3", kind: "managed", label: "Charlie", server_id: 3, ring: "ok", sharing_groups: [{ uuid: OTHER_GROUP, name: "Other" }] },
            { key: "server:4", kind: "managed", label: "Delta", server_id: 4, ring: "ok" },
            { key: "server:5", kind: "managed", label: "Echo", server_id: 5, ring: "ok" },
            { key: "uuid:x", kind: "external", label: "Partner" },
            { key: "org:o", kind: "sync_org", label: "Org via user" },
        ],
        edges: [
            edge("server:1", "server:2"),
            edge("server:2", "server:3", { immediate: false }, [mechanism({ id: "pull:3", kind: "pull", owner: "server:3" })]),
            edge("server:3", "server:2"),
            edge("server:1", "server:4", { level: "broken" }),
            edge("server:2", "server:4"),
            edge("server:4", "server:5"),
            edge("server:1", "uuid:x", { level: "unknown" }),
            edge("org:o", "server:2", { inferred: true }),
        ],
        findings: {
            cutoffs: [{ id: "cutoff:1", kind: "cutoff", targets: [{ node: "server:4" }], sources: ["server:1", "server:3"], distributions: [3, 1], causes: [] }],
            sg_gaps: [
                { id: `sg_gap:${GROUP}:server:4`, kind: "sg_gap", sharing_group: { uuid: GROUP, name: "Partners" }, target: "server:4",
                    holders: [{ node: "server:1", org: { uuid: "o-9", name: "Creator" }, reasons: [] }] },
                { id: `sg_gap:${OTHER_GROUP}:server:5`, kind: "sg_gap", sharing_group: { uuid: OTHER_GROUP, name: "Other" }, target: "server:5",
                    holders: [{ node: "server:3", reasons: [] }] },
            ],
        },
    }
}

const stop = (code) => ({ level: "stop", code, message: `stopped: ${code}` })

function healthAnswer() {
    return {
        query: { source: "server:1", distribution: 3, mode: "health" },
        nodes: {
            "server:1": { status: "source", hops: 0, pulls: 0, timing: "immediate", copies: [], via: [] },
            "server:2": { status: "reached", hops: 1, pulls: 0, timing: "immediate", copies: [{ distribution: 3, published: true, certain: true }], via: ["server:1>server:2"] },
            "server:3": { status: "reached", hops: 2, pulls: 1, timing: "next_pull", copies: [{ distribution: 3, published: true, certain: true }], via: ["server:2>server:3"] },
            "server:4": { status: "unreached" },
            "server:5": { status: "unreached" },
            "uuid:x": { status: "maybe", hops: 1, pulls: 0, timing: "immediate", copies: [{ distribution: 3, certain: false }], via: ["server:1>uuid:x"] },
            "org:o": { status: "unreached" },
        },
        edges: {
            "server:1>server:2": { result: "carries", mechanisms: { "server:1>server:2:m": { result: "carries", reasons: [] } } },
            "server:2>server:3": { result: "carries", mechanisms: { "pull:3": { result: "carries", reasons: [] } } },
            "server:3>server:2": { result: "carries", mechanisms: { "server:3>server:2:m": { result: "carries", reasons: [{ level: "note", code: "already_there", message: "late" }] } } },
            "server:1>server:4": { result: "stops", mechanisms: { "server:1>server:4:m": { result: "stops", reasons: [stop("link_broken")] } } },
            "server:2>server:4": { result: "stops", mechanisms: { "server:2>server:4:m": { result: "stops", reasons: [stop("distribution")] } } },
            "server:1>uuid:x": { result: "maybe", mechanisms: { "server:1>uuid:x:m": { result: "maybe", reasons: [{ level: "maybe", code: "link_untested", message: "untested" }] } } },
        },
        off_map: [{ fleet_id: 2, name: "Lab", reached: 1, maybe: 0 }],
    }
}

function configAnswer() {
    const answer = healthAnswer()
    answer.nodes["server:4"] = { status: "reached", hops: 1, pulls: 0, timing: "immediate", via: ["server:1>server:4"] }
    answer.nodes["server:5"] = { status: "reached", hops: 2, pulls: 0, timing: "immediate", via: ["server:4>server:5"] }
    return answer
}

function analysed(compare = true) {
    const topology = fleet()
    const index = indexTopology(topology)
    return { topology, index, view: analyseFlow(topology, healthAnswer(), compare ? configAnswer() : null, index) }
}

describe("flow model: the answer", () => {
    it("tells what the event does at each node, and what current health cuts off", () => {
        const { view } = analysed()
        expect(Object.fromEntries(view.status)).toEqual({
            "server:1": "source", "server:2": "reached", "server:3": "reached", "server:4": "cut_off", "server:5": "cut_off",
            "uuid:x": "maybe", "org:o": "unreached",
        })
        expect(analysed(false).view.status.get("server:4")).toBe("unreached")
    })

    it("tells each edge's part: carried, maybe, stopped by health or by a rule, not needed, untouched", () => {
        const { view } = analysed()
        expect(Object.fromEntries(view.edgeStates)).toEqual({
            "server:1>server:2": "carries",
            "server:2>server:3": "carries",
            "server:3>server:2": "redundant",
            "server:1>server:4": "stops_health",
            "server:2>server:4": "stops_rule",
            "server:4>server:5": "would_carry",
            "server:1>uuid:x": "maybe",
            "org:o>server:2": "untouched",
        })
        expect(analysed(false).view.edgeStates.get("server:4>server:5")).toBe("untouched")
    })

    it("lists where the event stops, health first", () => {
        const { view } = analysed()
        expect(view.frontier.map((entry) => [entry.edge.id, entry.health])).toEqual([["server:1>server:4", true], ["server:2>server:4", false]])
        expect(view.frontier[0].mechanisms[0].reasons[0].code).toBe("link_broken")
    })

    it("keeps bright what the event reaches, where it stops, and what it is cut off from", () => {
        const { view, topology, index } = analysed()
        const focus = flowFocus(view, topology, index)
        expect([...focus.nodes].sort()).toEqual(["server:1", "server:2", "server:3", "server:4", "server:5", "uuid:x"])
        expect(focus.edges.has("server:3>server:2")).toBe(false)
        expect(focus.edges.has("org:o>server:2")).toBe(false)
        expect(focus.edges.has("server:4>server:5")).toBe(true)
    })

    it("traces the way to a node, to a server cut off, to one not reached, and to an edge", () => {
        const { view, index } = analysed()
        const sorted = (path) => [[...path.nodes].sort(), [...path.edges].sort()]
        expect(sorted(pathTo(view, "server:3", index))).toEqual([["server:1", "server:2", "server:3"], ["server:1>server:2", "server:2>server:3"]])
        expect(sorted(pathTo(view, "server:5", index))).toEqual([["server:1", "server:4", "server:5"], ["server:1>server:4", "server:4>server:5"]])
        const unreached = analyseFlow(fleet(), healthAnswer(), null, index)
        expect(sorted(pathTo(unreached, "server:4", index))).toEqual([["server:1", "server:2", "server:4"], ["server:1>server:2", "server:1>server:4", "server:2>server:4"]])
        expect(sorted(pathTo(view, "server:2>server:3", index))).toEqual([["server:1", "server:2", "server:3"], ["server:1>server:2", "server:2>server:3"]])
    })

    it("follows only the quickest deliveries back to the source", () => {
        const topology = fleet()
        const index = indexTopology(topology)
        const answer = healthAnswer()
        // Bravo also takes Charlie's copy (same pull count, more hops): not the way the event took
        answer.nodes["server:2"].via = ["server:1>server:2", "server:3>server:2"]
        const view = analyseFlow(topology, answer, null, index)
        expect([...pathTo(view, "server:2", index).edges]).toEqual(["server:1>server:2"])
        // A path the answer doesn't order (no hops): every sender
        answer.nodes["server:2"].hops = undefined
        expect([...pathTo(analyseFlow(topology, answer, null, index), "server:2", index).edges].sort())
            .toEqual(["server:1>server:2", "server:2>server:3", "server:3>server:2"])
    })

    it("counts servers apart from organisations, with the timing", () => {
        const { view, topology } = analysed()
        expect(flowCounts(view, topology)).toEqual({ servers: 5, reached: 2, maybe: 1, cut_off: 2, unreached: 0, immediate: 2, next_pull: 1, orgs: 1, orgsReached: 0 })
    })

    it("lists the servers by status, then fewest hops", () => {
        const { view, topology, index } = analysed()
        const groups = flowNodeList(view, topology, index)
        expect(groups.reached.map((row) => row.key)).toEqual(["server:2", "server:3"])
        expect(groups.cut_off.map((row) => row.key)).toEqual(["server:4", "server:5"])
        expect(groups.unreached.map((row) => row.key)).toEqual(["org:o"])
    })

    it("details a node and an edge for the selection", () => {
        const { view, index } = analysed()
        const cut = nodeFlowDetail(view, "server:4", index)
        expect(cut.status).toBe("cut_off")
        expect(cut.stops.map((entry) => entry.edge.id)).toEqual(["server:1>server:4", "server:2>server:4"])
        expect(cut.configured.hops).toBe(1)
        const reached = nodeFlowDetail(view, "server:3", index)
        expect([reached.hops, reached.timing, reached.via.map((e) => e.id)]).toEqual([2, "next_pull", ["server:2>server:3"]])
        const detail = edgeFlowDetail(view, healthAnswer(), "server:1>server:4", index)
        expect(detail.state).toBe("stops_health")
        expect(detail.mechanisms[0].result).toBe("stops")
    })

    it("words how a copy arrives", () => {
        expect(copyLabel({ distribution: 1, published: true }, { distribution: 2 })).toBe("This community only (downgraded on the way)")
        expect(copyLabel({ distribution: 4, sharing_group: GROUP }, { distribution: 4 }, () => "Partners")).toBe("Sharing group Partners")
        expect(copyLabel({ distribution: 3, published: false }, { distribution: 3 })).toBe("All communities, unpublished")
    })

    it("finds the sharing group gaps of the group traced from its source", () => {
        const topology = fleet()
        const query = Object.assign(emptyQuery("server:1"), { distribution: 4, sharingGroup: GROUP })
        expect(groupGaps(topology, query).map((gap) => gap.target)).toEqual(["server:4"])
        expect(groupGaps(topology, Object.assign({}, query, { source: "server:3" }))).toEqual([])
        expect(groupGaps(topology, emptyQuery("server:1"))).toEqual([])
    })
})

describe("flow model: the query", () => {
    it("asks the API with the server id, the group only for a sharing group event, cleaned tags", () => {
        const index = indexTopology(fleet())
        const query = Object.assign(emptyQuery("server:1"), { org: { uuid: "o-2", name: "Two" }, tags: [" tlp:green ", "", "x"], sharingGroup: GROUP })
        expect(apiQuery(query, index)).toEqual({ source: 1, distribution: 3, tags: ["tlp:green", "x"], mode: "health", org: "o-2" })
        expect(apiQuery(Object.assign({}, query, { distribution: 4 }), index, "config"))
            .toEqual({ source: 1, distribution: 4, tags: ["tlp:green", "x"], mode: "config", org: "o-2", sharing_group: GROUP })
    })

    it("is ready with a managed source, and a group for a sharing group event", () => {
        const index = indexTopology(fleet())
        expect(queryReady(emptyQuery("server:1"), index)).toBe(true)
        expect(queryReady(emptyQuery("uuid:x"), index)).toBe(false)
        expect(queryReady(emptyQuery(null), index)).toBe(false)
        expect(queryReady(Object.assign(emptyQuery("server:1"), { distribution: 4 }), index)).toBe(false)
        expect(sameQuery(emptyQuery("server:1"), emptyQuery("server:1"))).toBe(true)
    })

    it("starts from the selected server, else the one used last, else the one sending to the most", () => {
        const topology = fleet()
        expect(defaultSource(topology, { selected: "server:3", remembered: "server:2" })).toBe("server:3")
        expect(defaultSource(topology, { selected: "uuid:x", remembered: "server:2" })).toBe("server:2")
        expect(defaultSource(topology, {})).toBe("server:1")
    })

    it("moves a query to another server: host organisation again, its own sharing group or all communities", () => {
        const index = indexTopology(fleet())
        const query = Object.assign(emptyQuery("server:1"), { org: { uuid: "o-2" }, distribution: 4, sharingGroup: GROUP, tags: ["a"] })
        expect(withSource(query, "server:3", index)).toMatchObject({ source: "server:3", org: null, distribution: 4, sharingGroup: OTHER_GROUP, tags: ["a"] })
        expect(withSource(query, "server:2", index)).toMatchObject({ source: "server:2", distribution: 3, sharingGroup: null })
        expect(withSource(null, "server:2", index)).toMatchObject({ source: "server:2", distribution: 3 })
    })

    it("restores a kept query only when it still fits the map", () => {
        const index = indexTopology(fleet())
        expect(restoreQuery({ source: "server:9" }, index)).toBe(null)
        expect(restoreQuery("nonsense", index)).toBe(null)
        const restored = restoreQuery({ source: "server:1", org: { uuid: "o-2", name: "Two" }, distribution: 4, sharingGroup: "gone", tags: ["a", 3], mode: "config" }, index)
        expect(restored).toEqual({ source: "server:1", org: { uuid: "o-2", name: "Two" }, distribution: 4, sharingGroup: GROUP, tags: ["a"], mode: "config" })
    })

    it("opens a cut-off from each source at its widest distribution, a gap as configured with its creator", () => {
        const topology = fleet()
        const cut = findingQueries(topology.findings.cutoffs[0])
        expect(cut.map((entry) => entry.source)).toEqual(["server:1", "server:3"])
        expect(cut[0].query).toMatchObject({ source: "server:1", distribution: 3, mode: "health", org: null })
        const [gap] = findingQueries(topology.findings.sg_gaps[0])
        expect(gap.query).toEqual({ source: "server:1", org: { uuid: "o-9", name: "Creator" }, distribution: 4, sharingGroup: GROUP, tags: [], mode: "config" })
        expect(findingQueries(null)).toEqual([])
    })
})

describe("flow model: looks", () => {
    it("fills nodes by what the event does there and keeps a server's own ring state", () => {
        const topology = fleet()
        const source = flowNodeVisual(topology.nodes[0], 3, "Hub", "source")
        expect([source.fill, source.stroke, source.flowBadge.icon]).toEqual([FLOW_COLORS.source, FLOW_COLORS.sourceRing, "fa-solid fa-paper-plane"])
        const bravo = flowNodeVisual(topology.nodes[1], 3, "Bravo", "reached")
        expect([bravo.fill, bravo.stroke]).toEqual([FLOW_COLORS.reachedFill, COLORS.broken])  // won't forward stays visible
        const cut = flowNodeStyle(topology.nodes[3], 2, "Delta", "cut_off")
        expect(cut.badges.map((badge) => badge.position)).toEqual(["nw"])
        expect(flowNodeVisual(topology.nodes[4], 1, "Echo", "unreached").fill).toBe(COLORS.managedFill)
    })

    it("draws stops with a bar, red for health, grey for a rule", () => {
        const topology = fleet()
        const broken = flowEdgeStyle(topology.edges[3], "stops_health").edge
        expect([broken.strokeColor, broken.markerEnd]).toEqual([COLORS.broken, STOP_MARKER])
        expect(flowEdgeStyle(topology.edges[4], "stops_rule").edge.strokeColor).toBe(FLOW_COLORS.stopRule)
        expect(flowEdgeStyle(topology.edges[0], "carries").edge).toMatchObject({ strokeColor: FLOW_COLORS.reached, markerEnd: "arrow", dashed: false })
        expect(flowEdgeVisual(topology.edges[6], "maybe").dashed).toBe(true)
        // Not the event's way: neutral, whatever its link health
        expect(flowEdgeVisual(topology.edges[3], "untouched")).toMatchObject({ color: COLORS.grey, redundancyMarker: false, marker: "arrow" })
        expect(flowEdgeVisual(topology.edges[2], "redundant").color).toBe(COLORS.grey)
    })
})
