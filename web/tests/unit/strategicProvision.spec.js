import { describe, expect, it } from "vitest"
import {
    connectionCheck, createdEntry, defaultForm, edgeOfMechanism, endCheck, gainSentence, isProposalEdge, jobRows, listNames, lossSentence,
    outsideSentence, pickerChoices, planRequest, proposalEdges, proposalView, removable, removalView, setupMechanism, setupPhase, stillLines,
    syncable,
} from "@/views/strategicView/map/provisionModel"

const ENDS = {
    nodes: {
        "server:1": { ok: true, reason: null },
        "server:2": { ok: true, reason: null },
        "server:3": { ok: false, reason: "MFC's key isn't a site admin there" },
        "uuid:x": { ok: false, reason: "A server you don't manage" },
    },
}
const LABELS = new Map([["server:1", "misp-a"], ["server:2", "misp-b"], ["server:3", "misp-c"], ["server:4", "misp-d"]])

function job(status, rows, params = { action: "create", mechanism: "push" }) {
    return {
        id: "j1", status, params,
        results: rows.map(([serverId, name, rowStatus, summary, steps]) => ({
            server_id: serverId, server_name: name, status: rowStatus, summary, response: { steps },
        })),
    }
}

describe("the connect gesture", () => {
    it("joins two servers that can be ends", () => {
        expect(connectionCheck(ENDS, "server:1", "server:2")).toEqual({ ok: true, reason: null })
    })
    it("says why a target can't be joined", () => {
        expect(connectionCheck(ENDS, "server:1", "server:3")).toEqual({ ok: false, reason: "MFC's key isn't a site admin there" })
        expect(connectionCheck(ENDS, "server:1", "uuid:x").reason).toBe("A server you don't manage")
        expect(connectionCheck(ENDS, "server:1", "server:1").reason).toBe("The same server")
        expect(connectionCheck(ENDS, "server:1", "server:9").ok).toBe(false)
    })
    it("waits for the answer", () => {
        expect(connectionCheck(null, "server:1", "server:2")).toEqual({ ok: false, reason: "Checking which servers can be joined…" })
        expect(endCheck(null, "server:1").ok).toBe(false)
    })
    it("offers the managed servers of the map, sorted, with why not", () => {
        const topology = {
            nodes: [
                { key: "server:2", kind: "managed", label: "misp-b", url: "https://b" },
                { key: "server:3", kind: "other_fleet", label: "misp-c", url: "https://c", fleet_name: "Fleet B" },
                { key: "uuid:x", kind: "external", label: "Partner" },
                { key: "server:1", kind: "managed", label: "misp-a", url: "https://a" },
            ],
        }
        const choices = pickerChoices(topology, ENDS, LABELS)
        expect(choices.map((choice) => choice.key)).toEqual(["server:1", "server:2", "server:3"])
        expect(choices[2]).toMatchObject({ ok: false, fleet: "Fleet B", reason: "MFC's key isn't a site admin there" })
    })
})

describe("the plan request", () => {
    it("leaves empty fields to the server", () => {
        const form = Object.assign(defaultForm("server:1", "server:2"), { email: "  ", url: " https://b.example " })
        expect(planRequest(form)).toEqual({
            source: 1, target: 2, mechanism: "push", both: false, paused: false, internal: false, extras: {}, options: {},
            url: "https://b.example",
        })
    })
    it("carries the choices made", () => {
        const form = Object.assign(defaultForm("server:1", "server:2"), {
            mechanism: "pull", both: true, roleId: 7, selfSigned: false, extras: { sightings: false }, name: "B",
        })
        expect(planRequest(form)).toMatchObject({ mechanism: "pull", both: true, role_id: 7, self_signed: false, extras: { sightings: false }, name: "B" })
    })
})

describe("the preview on the map", () => {
    it("draws the link in the flow's direction, both ways when asked", () => {
        const form = Object.assign(defaultForm("server:1", "server:2"), { both: true })
        expect(proposalEdges(form, "pending").map((edge) => [edge.from, edge.to, edge.state])).toEqual([
            ["server:1", "server:2", "pending"], ["server:2", "server:1", "pending"],
        ])
        expect(isProposalEdge(proposalEdges(form, "proposed")[0].id)).toBe(true)
        expect(proposalEdges(defaultForm("server:1", null), "proposed")).toEqual([])
    })
    it("lights the servers the link would newly reach", () => {
        const plan = { reach: { gains: [{ node: "server:2", status: "reached" }, { node: "server:4", status: "maybe" }], outside: [{ node: "uuid:x", status: "reached" }] } }
        const view = proposalView(defaultForm("server:1", "server:2"), plan, "proposed")
        expect(view.kind).toBe("provision")
        expect([...view.nodeStates]).toEqual([["server:2", "reached"], ["server:4", "maybe"], ["uuid:x", "reached"]])
        expect([...view.focus.nodes].sort()).toEqual(["server:1", "server:2", "server:4", "uuid:x"])
        expect([...view.focus.edges]).toEqual(["proposal:server:1>server:2"])
    })
    it("marks what a removal would cut off", () => {
        const plan = { holder: "server:1", remote: "server:2", impact: { stops: [{ node: "server:2", status: "unreached" }], outside: [] } }
        const view = removalView(plan, "server:1>server:2")
        expect([...view.nodeStates]).toEqual([["server:2", "cut_off"]])
        expect([...view.focus.edges]).toEqual(["server:1>server:2"])
    })
})

describe("the words", () => {
    it("lists names", () => {
        expect(listNames(["a"])).toBe("a")
        expect(listNames(["a", "b", "c"])).toBe("a, b and c")
        expect(listNames(["a", "b", "c", "d", "e"])).toBe("a, b, c and 2 more")
    })
    it("says who newly receives what", () => {
        const reach = { gains: [{ node: "server:2", sources: ["server:1"] }, { node: "server:4", sources: ["server:1", "server:3"] }], outside: [] }
        expect(gainSentence(reach, LABELS)).toBe("misp-b and misp-d newly receive events from misp-a and misp-c")
        const three = { gains: reach.gains.concat([{ node: "server:3", sources: ["server:1"] }]) }
        expect(gainSentence(three, LABELS)).toBe("misp-b and 2 more newly receive events from misp-a and misp-c")
        expect(gainSentence({ gains: [{ node: "server:2", sources: ["server:1"] }] }, LABELS)).toBe("misp-b newly receives events from misp-a")
        expect(gainSentence({ gains: [] }, LABELS)).toBeNull()
        expect(outsideSentence({ outside: [{ node: "uuid:x" }] }, new Map([["uuid:x", "Partner"]])))
            .toBe("It opens a new way out of what you manage: Partner becomes reachable")
    })
    it("says what stops and what is still reached", () => {
        const impact = { stops: [{ node: "server:2", sources: ["server:1"] }], still: [{ node: "server:4", through: ["server:3"] }] }
        expect(lossSentence(impact, LABELS)).toBe("misp-b stops receiving events from misp-a")
        expect(stillLines(impact, LABELS)).toEqual(["misp-d, through misp-c"])
        expect(lossSentence({ stops: [] }, LABELS)).toBeNull()
    })
})

describe("the setup job", () => {
    const check = { seq: 1, step: "check", status: "ok" }
    it("lists each server's steps in order", () => {
        const rows = jobRows(job("running", [[2, "misp-b", "pending", "", [{ seq: 3, step: "user", status: "running" }, { seq: 1, step: "check", status: "ok" }]]]))
        expect(rows[0].steps.map((step) => step.step)).toEqual(["check", "user"])
    })
    it("is done", () => {
        const done = job("done", [[2, "misp-b", "ok", "", [check]], [1, "misp-a", "ok", "", [{ seq: 5, step: "entry", status: "ok", created: true, id: 12 }]]])
        expect(setupPhase(done)).toBe("done")
        expect(createdEntry(done)).toEqual({ serverId: 1, id: 12 })
        expect(setupMechanism(done)).toBe("push:1:12")
        expect(setupMechanism(Object.assign({}, done, { params: { mechanism: "pull" } }))).toBe("pull:1:12")
    })
    it("tells a failed test from a rollback and a stop", () => {
        const entry = { seq: 5, step: "entry", status: "ok", created: true, id: 12 }
        expect(setupPhase(job("partial", [[1, "misp-a", "error", "", [entry, { seq: 6, step: "test", status: "error" }]]]))).toBe("test_failed")
        expect(setupPhase(job("failed", [[2, "misp-b", "error", "", [{ seq: 4, step: "rollback", status: "ok" }]]]))).toBe("rolled_back")
        expect(setupPhase(job("failed", [[2, "misp-b", "error", "", [{ seq: 1, step: "check", status: "error" }]]]))).toBe("stopped")
        expect(setupPhase(job("queued", []))).toBe("queued")
        expect(setupPhase(null)).toBeNull()
    })
    it("forgets an entry the rollback removed", () => {
        const undone = job("failed", [[1, "misp-a", "error", "", [{ seq: 5, step: "entry", status: "ok", created: true, id: 12, undone: true }]]])
        expect(createdEntry(undone)).toBeNull()
    })
    it("finds the edge holding a mechanism", () => {
        const topology = { edges: [{ id: "server:1>server:2", mechanisms: [{ id: "push:1:12" }] }] }
        expect(edgeOfMechanism(topology, "push:1:12").id).toBe("server:1>server:2")
        expect(edgeOfMechanism(topology, "push:1:13")).toBeNull()
    })
})

describe("removing", () => {
    const index = { nodes: new Map([["server:1", { kind: "managed" }], ["uuid:x", { kind: "external" }], ["server:3", { kind: "other_fleet" }]]) }
    it("offers to remove the push and pull of our entries only", () => {
        expect(removable({ kind: "push", link_id: "3", owner: "server:1" }, index)).toBe(true)
        expect(removable({ kind: "pull", link_id: "3", owner: "server:3" }, index)).toBe(true)
        expect(removable({ kind: "sync_user", owner: "server:1", inferred: true }, index)).toBe(false)
        expect(removable({ kind: "push", owner: "server:1" }, index)).toBe(false)
        expect(removable({ kind: "push", link_id: "3", owner: "uuid:x" }, index)).toBe(false)
    })
    it("offers to pull or push now where that direction is on in our entry", () => {
        expect(syncable({ kind: "push", link_id: "3", owner: "server:1", events: true }, index)).toBe(true)
        expect(syncable({ kind: "pull", link_id: "3", owner: "server:3", events: true }, index)).toBe(true)
        // A push that only carries sightings, an unused entry, an external server's entry, a sync user
        expect(syncable({ kind: "push", link_id: "3", owner: "server:1", events: false }, index)).toBe(false)
        expect(syncable({ kind: "push", link_id: "3", owner: "server:1", events: true, disabled: true }, index)).toBe(false)
        expect(syncable({ kind: "pull", link_id: "3", owner: "uuid:x", events: true }, index)).toBe(false)
        expect(syncable({ kind: "sync_user", owner: "server:1", events: true }, index)).toBe(false)
    })
})
