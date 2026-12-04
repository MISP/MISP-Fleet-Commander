import { describe, expect, it } from "vitest"
import { COLORS, indexTopology } from "@/views/strategicView/map/mapModel"
import {
    ORG_COLORS, analyseOrganisations, carrySentence, conflictFacts, conflictsMatching, flowConflicts, flowName, keptSentence, nameKey,
    oddServers, orgEdgeVisual, orgFocus, orgNodeVisual, orgSelectionFocus, organisationRoute, serverConflicts, shortUuid, shortUuids,
    variantColor, variantLabel,
} from "@/views/strategicView/map/orgModel"

const U1 = "11111111-0000-4000-8000-000000000001"
const U2 = "22222222-0000-4000-8000-000000000002"
const U3 = "33333333-0000-4000-8000-000000000003"

function edge(from, to, fields = {}) {
    return Object.assign({ id: `${from}>${to}`, from, to, events: true, level: "ok", redundancy_degraded: false, inferred: false, mechanisms: [] }, fields)
}

// Alpha pushes to Bravo and Charlie; Bravo pushes back to Alpha; Delta has no recent listing; a partner is external.
// "CIRCL" is U1 on Alpha and Charlie, U2 on Bravo, which also holds U1 as the copy "CIRCL_4821". "ACME" (U3) is
// "ACME Corp" on Charlie
function fleet() {
    return {
        fleet_id: 1,
        nodes: [
            { key: "server:1", kind: "managed", label: "Alpha" },
            { key: "server:2", kind: "managed", label: "Bravo" },
            { key: "server:3", kind: "managed", label: "Charlie" },
            { key: "server:4", kind: "managed", label: "Delta" },
            { key: "uuid:p", kind: "external", label: "Partner" },
        ],
        edges: [
            edge("server:1", "server:2"),
            edge("server:2", "server:1"),
            edge("server:1", "server:3"),
            edge("server:1", "uuid:p"),
        ],
    }
}

function answer() {
    const circl = {
        id: `uuid:${U1}`, kind: "uuid", severity: "warning", name: "CIRCL", names: ["CIRCL"],
        variants: [
            { key: U1, uuid: U1, names: ["CIRCL", "CIRCL_4821"], servers: [{ node: "server:1", name: "CIRCL" }, { node: "server:2", name: "CIRCL_4821" }, { node: "server:3", name: "CIRCL" }] },
            { key: U2, uuid: U2, names: ["CIRCL"], servers: [{ node: "server:2", name: "CIRCL" }] },
        ],
        copies: [{ node: "server:2", uuids: [U1, U2], names: ["CIRCL_4821", "CIRCL"], captured: true }],
        servers: ["server:1", "server:2", "server:3"],
        edges: [
            { edge: "server:1>server:2", source: "server:1", target: "server:2", uuid: U1, name: "CIRCL", state: "copy", there: { name: "CIRCL_4821", holder: U2 }, mechanisms: ["push:1:2"], broken: false },
            { edge: "server:2>server:1", source: "server:2", target: "server:1", uuid: U2, name: "CIRCL", state: "would_copy", there: { name: null, holder: U1 }, mechanisms: ["push:2:1"], broken: true },
            { edge: "server:9>server:1", source: "server:9", target: "server:1", uuid: U2, name: "CIRCL", state: "would_copy", there: { name: null, holder: U1 }, mechanisms: [], broken: false },
        ],
        kept: [{ edge: "server:1>server:3", source: "server:1", target: "server:3", uuid: U1, name: "CIRCL", reasons: [{ code: "org_blocked", message: "Charlie refuses the events of CIRCL (organisation blocklist)" }] }],
    }
    const acme = {
        id: `name:${U3}`, kind: "name", severity: "info", name: "ACME", names: ["ACME", "ACME Corp"],
        variants: [
            { key: "acme", uuid: U3, names: ["ACME"], servers: [{ node: "server:1", name: "ACME" }] },
            { key: "acme corp", uuid: U3, names: ["ACME Corp"], servers: [{ node: "server:3", name: "ACME Corp" }] },
        ],
        copies: [], servers: ["server:1", "server:3"], edges: [], kept: [],
    }
    return {
        compared: ["server:1", "server:2", "server:3"],
        not_compared: ["server:4"],
        conflicts: [circl, acme],
        edges: {
            "server:1>server:2": [{ conflict: circl.id, uuid: U1, state: "copy" }],
            "server:2>server:1": [{ conflict: circl.id, uuid: U2, state: "would_copy" }],
        },
    }
}

function view(picked = null) {
    const topology = fleet()
    return analyseOrganisations(topology, answer(), indexTopology(topology), picked)
}

describe("analyseOrganisations", () => {
    it("keeps what is on the map and counts it", () => {
        const v = view()
        expect(v.kind).toBe("organisations")
        // A flow off the map is dropped
        expect(v.byId.get(`uuid:${U1}`).edges.map((item) => item.edge)).toEqual(["server:1>server:2", "server:2>server:1"])
        expect(v.counts).toEqual({ conflicts: 2, copies: 1, carried: 2, compared: 3, notCompared: 1, byFilter: { all: 2, uuid: 1, name: 1 } })
        expect(v.byUuid.get(U2).id).toBe(`uuid:${U1}`)
        expect(v.byUuid.get(U3).id).toBe(`name:${U3}`)
    })

    it("marks the servers away from most in the overview", () => {
        const v = view()
        // CIRCL: most hold U1, so Bravo (U2, and a copy) stands out; ACME: one server each way, both stand out
        expect(Object.fromEntries(v.nodeStates)).toEqual({
            "server:1": "renamed", "server:2": "copy", "server:3": "renamed", "server:4": "not_compared", "uuid:p": "outside",
        })
        expect([...v.byId.get(`uuid:${U1}`).odd]).toEqual(["server:2"])
        expect([...v.odd].sort()).toEqual(["server:1", "server:2", "server:3"])
        expect(Object.fromEntries(v.edgeStates)).toEqual({
            "server:1>server:2": "copy", "server:2>server:1": "would_copy", "server:1>server:3": "quiet", "server:1>uuid:p": "quiet",
        })
    })

    it("tells a server only renaming an organisation apart", () => {
        const data = answer()
        data.conflicts = [data.conflicts[1]]
        data.edges = {}
        const topology = fleet()
        const v = analyseOrganisations(topology, data, indexTopology(topology))
        expect(v.nodeStates.get("server:1")).toBe("renamed")
        expect(v.nodeStates.get("server:2")).toBe("agrees")
    })

    it("fills each server of a picked conflict with the variant it holds under the conflict's name", () => {
        const v = view(`uuid:${U1}`)
        expect(v.picked.id).toBe(`uuid:${U1}`)
        // Bravo holds both: drawn with the one it calls CIRCL (U2), ringed as a copy
        expect(Object.fromEntries(v.variantOf)).toEqual({ "server:1": 0, "server:2": 1, "server:3": 0 })
        expect(v.nodeStates.get("server:2")).toBe("copy")
        expect(v.nodeStates.get("server:1")).toBe("variant")
        expect(v.nodeStates.get("server:4")).toBe("not_compared")
    })

    it("draws only the picked conflict's flows", () => {
        const v = view(`name:${U3}`)
        expect(v.edgeStates.get("server:1>server:2")).toBe("quiet")
        expect(v.nodeStates.get("server:2")).toBe("absent")
    })

    it("survives an empty answer", () => {
        const topology = fleet()
        const v = analyseOrganisations(topology, null, indexTopology(topology))
        expect(v.conflicts).toEqual([])
        expect(v.nodeStates.get("server:1")).toBe("agrees")
        expect(orgFocus(v)).toBeNull()
    })
})

describe("telling variants apart", () => {
    it("shortens UUIDs to their first 8 characters, and their end when two begin alike", () => {
        const labels = shortUuids([U1, U2, "11111111-0000-4000-8000-0000000000ab", U1, null])
        expect(labels.get(U2)).toBe("22222222…")
        expect(labels.get(U1)).toBe("11111111…0001")
        expect(labels.get("11111111-0000-4000-8000-0000000000ab")).toBe("11111111…00ab")
        const close = shortUuids(["aaaaaaaa-0000-4000-8000-000000010001", "aaaaaaaa-0000-4000-8000-000000020001"])
        expect([...close.values()]).toEqual(["aaaaaaaa…10001", "aaaaaaaa…20001"])
    })

    it("labels a conflict's variants with its own short UUIDs", () => {
        const data = answer()
        data.conflicts[0].variants[1].uuid = "11111111-0000-4000-8000-000000000009"
        const topology = fleet()
        const circl = analyseOrganisations(topology, data, indexTopology(topology)).conflicts[0]
        expect(circl.variants.map((variant) => variantLabel(circl, variant))).toEqual(["11111111…0001", "11111111…0009"])
    })

    it("finds no majority when the most held variants tie", () => {
        const conflict = { variants: [{ servers: [{ node: "a" }] }, { servers: [{ node: "b" }] }], copies: [] }
        expect([...oddServers(conflict)]).toEqual(["a", "b"])
        conflict.variants[0].servers.push({ node: "c" })
        expect([...oddServers(conflict)]).toEqual(["b"])
    })
})

describe("emphasis", () => {
    it("brings the servers away from most forward, or the picked conflict with what keeps it out", () => {
        const all = orgFocus(view())
        expect([...all.nodes].sort()).toEqual(["server:1", "server:2", "server:3"])
        expect([...all.edges].sort()).toEqual(["server:1>server:2", "server:2>server:1"])
        // CIRCL alone: Bravo, and the ends of the flows carrying it
        expect([...orgFocus(view(), "uuid").nodes].sort()).toEqual(["server:1", "server:2"])
        expect([...orgFocus(view(), "name").edges]).toEqual([])
        expect([...orgFocus(view(`uuid:${U1}`)).edges].sort()).toEqual(["server:1>server:2", "server:1>server:3", "server:2>server:1"])
        expect(conflictsMatching(view(), "uuid").map((conflict) => conflict.name)).toEqual(["CIRCL"])
    })

    it("brings a selected server's carrying flows forward", () => {
        const v = view()
        const index = indexTopology(fleet())
        const focus = orgSelectionFocus(v, "server:2", index)
        expect([...focus.edges].sort()).toEqual(["server:1>server:2", "server:2>server:1"])
        expect(orgSelectionFocus(v, "server:4", index)).toBeNull()
        expect([...orgSelectionFocus(v, "server:1>server:3", index).nodes].sort()).toEqual(["server:1", "server:3"])
    })
})

describe("what the column says", () => {
    it("sums a conflict up", () => {
        const v = view()
        expect(conflictFacts(v.byId.get(`uuid:${U1}`))).toEqual(["2 UUIDs", "3 servers", "1 copy", "2 flows carry it"])
        expect(conflictFacts(v.byId.get(`name:${U3}`))).toEqual(["2 names", "2 servers"])
    })

    it("names variants and flows", () => {
        const v = view()
        const circl = v.byId.get(`uuid:${U1}`)
        expect(variantLabel(circl, circl.variants[0])).toBe("11111111…")
        expect(variantLabel(v.byId.get(`name:${U3}`), v.byId.get(`name:${U3}`).variants[1])).toBe("“ACME Corp”")
        const index = indexTopology(fleet())
        expect(flowName(circl.edges[0], index)).toBe("Alpha → Bravo")
        expect(carrySentence(circl.edges[0])).toBe("Its events land in the copy “CIRCL_4821”")
        expect(carrySentence(circl.edges[1])).toBe("The first of its events to get there makes a copy")
        expect(keptSentence(circl.kept[0])).toBe("Charlie refuses the events of CIRCL (organisation blocklist)")
        expect(keptSentence({ reasons: [] })).toBe("Its rules keep these events out")
    })

    it("lists what a server and a flow take part in", () => {
        const v = view()
        const [circl, acme] = serverConflicts(v, "server:2").concat(serverConflicts(v, "server:3"))
        expect(circl.copy).toBe(true)
        expect(circl.held.map((entry) => [entry.position, entry.name])).toEqual([[0, "CIRCL_4821"], [1, "CIRCL"]])
        expect(circl.incoming.map((item) => item.edge)).toEqual(["server:1>server:2"])
        expect(circl.outgoing.map((item) => item.edge)).toEqual(["server:2>server:1"])
        expect(acme.conflict.id).toBe(`uuid:${U1}`)
        expect(flowConflicts(v, "server:1>server:2").map((entry) => entry.item.uuid)).toEqual([U1])
        expect(flowConflicts(view(`name:${U3}`), "server:1>server:2")).toEqual([])
    })

    it("links to the server's Organisations tab", () => {
        expect(organisationRoute("server:12", U1)).toEqual({ name: "servers.view", params: { server_id: "12" }, query: { tab: "organisations", org: U1 } })
        expect(organisationRoute("uuid:p", U1)).toBeNull()
    })

    it("compares names as the backend does", () => {
        expect(nameKey("  ACME\t Corp ")).toBe("acme corp")
        expect(shortUuid(U1)).toBe("11111111…")
    })
})

describe("looks", () => {
    const managed = { key: "server:1", kind: "managed", label: "Alpha", ring: "wont_forward" }

    it("rings servers by what they hold, never by their health", () => {
        expect(orgNodeVisual(managed, 2, "Alpha", "agrees").stroke).toBe(COLORS.indigo)
        expect(orgNodeVisual(managed, 2, "Alpha", "agrees").badge).toBeNull()
        const copy = orgNodeVisual(managed, 2, "Alpha", "copy")
        expect(copy.stroke).toBe(ORG_COLORS.conflict)
        expect(copy.badge.icon).toBe("fa-solid fa-clone")
        expect(orgNodeVisual(managed, 2, "Alpha", "conflict").stroke).toBe(ORG_COLORS.conflict)
        expect(orgNodeVisual(managed, 2, "Alpha", "not_compared").badge.icon).toBe("fa-solid fa-question")
    })

    it("fills a picked conflict's servers with their variant", () => {
        expect(orgNodeVisual(managed, 2, "Alpha", "variant", 1).fill).toBe(ORG_COLORS.variants[1])
        const copy = orgNodeVisual(managed, 2, "Alpha", "copy", 0)
        expect(copy.fill).toBe(ORG_COLORS.variants[0])
        expect(copy.stroke).toBe(ORG_COLORS.conflict)
        expect(variantColor(7)).toBe(ORG_COLORS.other)
    })

    it("leaves servers it doesn't compare as they are", () => {
        const external = { key: "uuid:p", kind: "external", label: "Partner" }
        expect(orgNodeVisual(external, 1, "Partner", "outside", 0).fill).toBe(COLORS.externalFill)
    })

    it("draws carrying flows amber, dashed when the copy is still to come", () => {
        const flow = edge("server:1", "server:2")
        expect(orgEdgeVisual(flow, "copy")).toMatchObject({ color: ORG_COLORS.conflict, dashed: false, width: 3 })
        expect(orgEdgeVisual(flow, "would_copy")).toMatchObject({ color: ORG_COLORS.conflict, dashed: true })
        expect(orgEdgeVisual(edge("server:1", "server:2", { level: "broken" }), "quiet")).toMatchObject({ color: COLORS.grey, faint: true })
    })
})
