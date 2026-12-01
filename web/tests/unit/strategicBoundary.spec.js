import { describe, expect, it } from "vitest"
import { COLORS, indexTopology } from "@/views/strategicView/map/mapModel"
import {
    BOUNDARY_COLORS, activityLine, analyseBoundary, borderGroups, boundaryEdgeVisual, boundaryFocus, boundaryNodeVisual, crossingSentence,
    distributionChips, edgeState, filterSummary, groupsSummary, peersMatching, ruleLines, selectionFocus, storedLine,
} from "@/views/strategicView/map/boundaryModel"
import { GATE_MARKER, boundaryEdgeStyle, boundaryNodeStyle } from "@/views/strategicView/map/pivotickAdapter"

function edge(from, to, fields = {}) {
    const id = `${from}>${to}`
    return Object.assign({ id, from, to, events: true, level: "ok", redundancy_degraded: false, immediate: true, inferred: false, mechanisms: [] }, fields)
}

const OPEN = { state: "open", by: "push_rules", link: { id: "5", name: "To partner" }, rules: null, blocks_all: false, notes: [] }

function out(fields) {
    return Object.assign({
        kind: "push", direction: "out", events: true, also: [], disabled: false, inferred: false, level: "ok", timing: "on_publish",
        distributions: { 0: "no", 1: "no", 2: "yes", 3: "yes" }, arrives_as: { 2: 1 },
        sharing_groups: { held: 4, cross: [{ uuid: "g1", name: "Partners" }], maybe: [] }, published: true, filter: OPEN, notes: [],
    }, fields)
}

function incoming(fields) {
    return Object.assign({
        kind: "pull", direction: "in", events: true, also: [], disabled: false, inferred: false, level: "ok", timing: "our_pull",
        stored_downgrade: "yes", publishes: true, filter: Object.assign({}, OPEN, { by: "pull_rules" }), notes: [],
    }, fields)
}

// Hub pushes to Partner unfiltered and pulls from it; Bravo pushes to Vendor through filters; an organisation pulls
// from Bravo with a sync user of Bravo's host organisation; Hub ↔ Bravo is inside; Charlie crosses nothing; Hub's push
// to Old is disabled
function fleet() {
    return {
        fleet_id: 1,
        nodes: [
            { key: "server:1", kind: "managed", label: "Hub" },
            { key: "server:2", kind: "managed", label: "Bravo" },
            { key: "server:3", kind: "managed", label: "Charlie" },
            { key: "uuid:p", kind: "external", label: "Partner" },
            { key: "uuid:v", kind: "external", label: "Vendor" },
            { key: "uuid:o", kind: "external", label: "Old" },
            { key: "org:s", kind: "sync_org", label: "Sibling" },
        ],
        edges: [
            edge("server:1", "server:2"),
            edge("server:2", "server:3"),
            edge("server:1", "uuid:p"),
            edge("uuid:p", "server:1"),
            edge("server:2", "uuid:v"),
            edge("server:2", "org:s", { inferred: true, level: "unknown" }),
            edge("server:1", "uuid:o", { events: false }),
        ],
    }
}

function answer() {
    return {
        fleet_id: 1,
        crossings: [
            out({ mechanism: "push:1:5", edge: "server:1>uuid:p", inside: "server:1", outside: "uuid:p" }),
            incoming({ mechanism: "pull:1:5", edge: "uuid:p>server:1", inside: "server:1", outside: "uuid:p" }),
            out({ mechanism: "push:2:6", edge: "server:2>uuid:v", inside: "server:2", outside: "uuid:v",
                filter: { state: "filtered", by: "push_rules", link: { id: "6", name: "Vendor" }, blocks_all: false, notes: [],
                    rules: { tags: { OR: ["tlp:white"], NOT: [] }, orgs: { OR: [], NOT: [{ uuid: "o-9", name: "Org 9" }] } } } }),
            out({ mechanism: "user:2:40:out", edge: "server:2>org:s", kind: "sync_user", inside: "server:2", outside: "org:s", inferred: true,
                level: "unknown", timing: "their_pull", distributions: { 0: "own", 1: "yes", 2: "yes", 3: "yes" }, arrives_as: { 1: 0, 2: 1 },
                own_org: { uuid: "o-2", name: "Org 2" }, own_org_is_host: true, user: { id: 40, email: "sync@sibling.test" },
                activity: { requests_24h: null, last_api_access: 1700000000 },
                filter: { state: "open", by: null, link: null, rules: null, blocks_all: false, notes: [] } }),
            out({ mechanism: "push:1:7", edge: "server:1>uuid:o", inside: "server:1", outside: "uuid:o", events: false, disabled: true }),
            // Not on the map any more: dropped
            out({ mechanism: "push:9:9", edge: "server:9>uuid:z", inside: "server:9", outside: "uuid:z" }),
        ],
        borders: { "server:1": { org_blocklist: 2, org_blocklist_enabled: true, block_tags: ["tlp:red"], sync_users: 0 } },
        off_map: [],
    }
}

function view() {
    const topology = fleet()
    const index = indexTopology(topology)
    return { topology, index, view: analyseBoundary(topology, answer(), index) }
}

describe("analyseBoundary", () => {
    it("keeps the crossings on the map and gives every edge and node its state", () => {
        const { view: v } = view()
        expect(v.kind).toBe("boundary")
        expect(v.crossings.map((c) => c.mechanism)).not.toContain("push:9:9")
        expect(v.edgeStates.get("server:1>server:2")).toEqual({ state: "inside" })
        expect(v.edgeStates.get("server:1>uuid:p")).toMatchObject({ state: "out_open", uncertain: false })
        expect(v.edgeStates.get("uuid:p>server:1")).toMatchObject({ state: "in" })
        expect(v.edgeStates.get("server:2>uuid:v")).toMatchObject({ state: "out_filtered" })
        expect(v.edgeStates.get("server:2>org:s")).toMatchObject({ state: "out_open", uncertain: true })
        expect(v.edgeStates.get("server:1>uuid:o")).toMatchObject({ state: "faint" })
        expect(v.nodeStates.get("uuid:p")).toBe("receives")
        expect(v.nodeStates.get("uuid:o")).toBe("quiet")
        expect(v.nodeStates.get("server:1")).toBe("border")
        expect(v.nodeStates.get("server:3")).toBe("inside")
    })

    it("lists the peers receiving your data unfiltered first, then filtered, then those only sending", () => {
        const { view: v } = view()
        expect(v.peers.map((peer) => [peer.label, peer.rank])).toEqual([["Partner", 0], ["Sibling", 0], ["Vendor", 1], ["Old", 3]])
        const partner = v.peers[0]
        expect(partner.receives && partner.sends && partner.open).toBe(true)
        expect(partner.borders).toEqual(["server:1"])
        expect(v.peers[1].viaSync && v.peers[1].inferred).toBe(true)
    })

    it("counts peers, not mechanisms", () => {
        const { view: v } = view()
        expect(v.counts).toMatchObject({ peers: 4, receiving: 3, sending: 1, open: 2, viaSync: 1, syncOnly: 1, servers: 3, borders: 2 })
        // Leaving / Entering count what moves events: Old's disabled link stays under "All"
        expect(v.counts.byFilter).toEqual({ all: 4, out: 3, in: 1, open: 2, sync: 1 })
        expect(peersMatching(v, "out").map((peer) => peer.label)).toEqual(["Partner", "Sibling", "Vendor"])
        expect(peersMatching(v, "in").map((peer) => peer.label)).toEqual(["Partner"])
        expect(peersMatching(v, "open").map((peer) => peer.label)).toEqual(["Partner", "Sibling"])
    })

    it("points out the crossings that let the narrowest distributions out", () => {
        const topology = fleet()
        const index = indexTopology(topology)
        const data = answer()
        data.crossings[0] = out({ mechanism: "push:1:5", edge: "server:1>uuid:p", inside: "server:1", outside: "uuid:p",
            distributions: { 0: "yes", 1: "yes", 2: "yes", 3: "yes" }, arrives_as: {} })
        const v = analyseBoundary(topology, data, index)
        expect(v.highlights.map((h) => [h.kind, h.title])).toEqual([
            ["internal_push", '"Your organisation only" and "This community only" events leave to Partner'],
            ["host_org_user", '"Your organisation only" events of Org 2 leave to Sibling'],
        ])
        expect(v.highlights[0].detail).toBe("Hub pushes over an internal link to its own host organisation.")
    })

    it("names every server in one item when several do the same to one peer", () => {
        const topology = fleet()
        topology.edges.push(edge("server:2", "uuid:p"))
        const index = indexTopology(topology)
        const data = answer()
        const internal = { distributions: { 0: "yes", 1: "yes", 2: "yes", 3: "yes" }, arrives_as: {} }
        data.crossings[0] = out(Object.assign({ mechanism: "push:1:5", edge: "server:1>uuid:p", inside: "server:1", outside: "uuid:p" }, internal))
        data.crossings.push(out(Object.assign({ mechanism: "push:2:5", edge: "server:2>uuid:p", inside: "server:2", outside: "uuid:p" }, internal)))
        const [item] = analyseBoundary(topology, data, index).highlights
        expect(item.borders).toEqual(["server:1", "server:2"])
        expect(item.detail).toBe("Bravo and Hub push over an internal link to their own host organisation.")
    })

    it("treats an edge whose every crossing is broken as broken, keeping whether it was open", () => {
        expect(edgeState([out({ level: "broken" })])).toEqual({ state: "broken", direction: "out", uncertain: false, open: true })
        // What can leave: an unfiltered push still says so while broken, if another crossing of the edge works
        expect(edgeState([out({ level: "broken" }), out({ level: "ok", filter: { state: "filtered" } })])).toMatchObject({ state: "out_open" })
        expect(edgeState([out({ level: "ok", filter: { state: "unclear" } })])).toMatchObject({ state: "out_filtered" })
    })
})

describe("focus", () => {
    it("keeps the crossings the filter keeps, with their ends", () => {
        const { view: v } = view()
        const focus = boundaryFocus(v, "in")
        expect([...focus.edges]).toEqual(["uuid:p>server:1"])
        expect([...focus.nodes].sort()).toEqual(["server:1", "uuid:p"])
        expect(boundaryFocus(v).edges.size).toBe(5)
    })

    it("brings a selection's crossings forward, and leaves a server with none to the usual neighbourhood", () => {
        const { view: v, index } = view()
        expect([...selectionFocus(v, "server:2", index).edges].sort()).toEqual(["server:2>org:s", "server:2>uuid:v"])
        expect(selectionFocus(v, "server:3", index)).toBeNull()
        expect([...selectionFocus(v, "server:1>server:2", index).nodes]).toEqual(["server:1", "server:2"])
    })
})

describe("words", () => {
    it("says who sends to whom", () => {
        const { view: v, index } = view()
        const text = (c) => crossingSentence(c, index).map((part) => part.text).join("")
        expect(v.crossings.map(text)).toEqual([
            "Hub pushes to Partner", "Hub pulls from Partner", "Bravo pushes to Vendor", "Sibling pulls from Bravo as sync@sibling.test", "Hub pushes to Old",
        ])
    })

    it("lists the distributions widest first, with how they arrive", () => {
        expect(distributionChips(out({}))).toEqual([
            { value: 3, label: "All communities", state: "yes", arrivesAs: null },
            { value: 2, label: "Connected communities", state: "yes", arrivesAs: "This community only" },
            { value: 1, label: "This community only", state: "no", arrivesAs: null },
            { value: 0, label: "Your organisation only", state: "no", arrivesAs: null },
        ])
        const nothing = out({ filter: { state: "filtered", blocks_all: true } })
        expect(distributionChips(nothing).map((chip) => chip.state)).toEqual(["no", "no", "no", "no"])
    })

    it("puts filters in words", () => {
        const { view: v, index } = view()
        const vendor = v.crossings.find((c) => c.mechanism === "push:2:6")
        expect(filterSummary(vendor, index)).toMatchObject({
            state: "filtered", title: "Filtered", source: 'Push rules of "Vendor" on Bravo',
            lines: ['Only events tagged "tlp:white"', "No events created by Org 9"],
        })
        expect(filterSummary(v.crossings[0], index).title).toBe("No filter: every event its distribution lets out")
        expect(filterSummary(v.crossings[1], index).title).toBe("No pull rule: everything Partner lets Hub see")
        const sibling = v.crossings.find((c) => c.kind === "sync_user")
        expect(filterSummary(sibling, index).title).toBe("No filter: the sync user is tied to no link")
        const blocked = out({ inside: "server:2", outside: "org:s", kind: "sync_user", filter: { state: "filtered", by: "tied_link", link: { name: "Sib" }, blocks_all: true,
            rules: { tags: { OR: [], NOT: [] }, orgs: { OR: [{ uuid: "o-1", name: "Org 1" }], NOT: [] } }, notes: [{ code: "lists_nothing", message: "Nothing is listed" }] } })
        expect(filterSummary(blocked, index)).toMatchObject({ title: "Nothing is listed for Sibling", notes: ["Nothing is listed"] })
        expect(ruleLines(null)).toEqual([])
    })

    it("sums up sharing groups, storage and activity", () => {
        expect(groupsSummary(out({ sharing_groups: { held: 9, cross: [1, 2, 3, 4, 5].map((n) => ({ name: `Group ${n}` })), maybe: [{}] } }))).toEqual({
            count: 5, maybe: 1, held: 9, names: ["Group 1", "Group 2", "Group 3"], more: 2,
        })
        const { index } = view()
        expect(storedLine(incoming({ inside: "server:1" }), index)).toBe('Stored one level down ("Connected communities" → "This community only"); published, so Hub forwards them')
        expect(storedLine(incoming({ inside: "server:1", kind: "sync_user", stored_downgrade: "no", publishes: false }), index)).toBe("Unpublished: they go no further")
        expect(activityLine({ requests_24h: null })).toBe("Requests not measured (Usage monitoring off)")
        expect(activityLine({ requests_24h: 1 })).toBe("1 request in 24 h")
    })

    it("groups a border server's crossings by peer", () => {
        const { view: v, index } = view()
        expect(borderGroups(v, "server:1", index).map((group) => [group.label, group.out.length, group.in.length])).toEqual([["Old", 1, 0], ["Partner", 1, 1]])
    })
})

describe("looks", () => {
    it("draws leaving edges indigo, thick when unfiltered, with a gate when filtered; entering sky; inside neutral", () => {
        expect(boundaryEdgeVisual(edge("a", "b"), { state: "out_open" })).toMatchObject({ color: BOUNDARY_COLORS.out, width: 3, gate: false, dashed: false })
        expect(boundaryEdgeVisual(edge("a", "b"), { state: "out_filtered", uncertain: true })).toMatchObject({ color: BOUNDARY_COLORS.out, gate: true, dashed: true })
        expect(boundaryEdgeVisual(edge("a", "b"), { state: "in" })).toMatchObject({ color: BOUNDARY_COLORS.in })
        expect(boundaryEdgeVisual(edge("a", "b"), { state: "broken", direction: "out", open: false })).toMatchObject({ color: COLORS.broken, gate: true })
        expect(boundaryEdgeVisual(edge("a", "b", { level: "broken" }), { state: "inside" })).toMatchObject({ color: COLORS.grey, faint: true })
        expect(boundaryEdgeStyle(edge("a", "b"), { state: "out_filtered" }).edge.markerStart).toBe(GATE_MARKER)
        expect(boundaryEdgeStyle(edge("a", "b", { redundancy_degraded: true }), { state: "out_open" }).edge.markerStart).toBeNull()
    })

    it("fills the peers receiving your data and rings those only sending", () => {
        const node = { key: "uuid:p", kind: "external", label: "Partner" }
        expect(boundaryNodeVisual(node, 2, "Partner", "receives")).toMatchObject({ fill: BOUNDARY_COLORS.outFill, stroke: BOUNDARY_COLORS.out })
        expect(boundaryNodeVisual(node, 2, "Partner", "sends")).toMatchObject({ fill: COLORS.managedFill, stroke: BOUNDARY_COLORS.in })
        expect(boundaryNodeStyle(node, 2, "Partner", "quiet").color).toBe(COLORS.externalFill)
    })
})
