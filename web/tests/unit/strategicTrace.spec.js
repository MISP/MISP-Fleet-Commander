import { describe, expect, it } from "vitest"
import { indexTopology } from "@/views/strategicView/map/mapModel"
import { FLOW_COLORS } from "@/views/strategicView/map/flowModel"
import {
    TRACE_COLORS, analyseTrace, copyNotes, copyText, findUuid, missingReasons, referenceTime, traceAnswers, traceCounts, traceFocus,
    traceLists, traceNodeVisual, traceOrigin, tracePath, traceQuery,
} from "@/views/strategicView/map/traceModel"

const EVENT = "5f0c2b7e-1a2b-4c3d-8e9f-0123456789ab"
const GROUP = "11111111-1111-4111-8111-111111111111"
const CIRCL = { uuid: "o-1", name: "CIRCL" }

function edge(from, to, fields = {}) {
    const id = `${from}>${to}`
    return Object.assign({ id, from, to, events: true, level: "ok", redundancy_degraded: false, immediate: true, inferred: false,
        mechanisms: [{ id: `${id}:m`, kind: "push", owner: from, events: true, level: "ok", reasons: [] }] }, fields)
}

// Hub pushes to Bravo (Charlie pulls from Bravo) and to Delta (broken), Delta pushes to Echo; Foxtrot is linked to
// nobody; a partner and an organisation via sync user are not asked
function fleet() {
    return {
        fleet_id: 1,
        fleets: { 1: "Main", 2: "Lab" },
        nodes: [
            { key: "server:1", kind: "managed", label: "Hub", server_id: 1, ring: "ok", host_org: CIRCL },
            { key: "server:2", kind: "managed", label: "Bravo", server_id: 2, ring: "ok", host_org: { uuid: "o-2", name: "Org 2" } },
            { key: "server:3", kind: "managed", label: "Charlie", server_id: 3, ring: "ok" },
            { key: "server:4", kind: "managed", label: "Delta", server_id: 4, ring: "ok" },
            { key: "server:5", kind: "managed", label: "Echo", server_id: 5, ring: "ok" },
            { key: "server:6", kind: "managed", label: "Foxtrot", server_id: 6, ring: "ok" },
            { key: "uuid:x", kind: "external", label: "Partner" },
            { key: "org:o", kind: "sync_org", label: "Org via user" },
        ],
        edges: [
            edge("server:1", "server:2"),
            edge("server:2", "server:3", { immediate: false }),
            edge("server:1", "server:4", { level: "broken" }),
            edge("server:4", "server:5"),
            edge("server:1", "uuid:x", { level: "unknown" }),
        ],
        findings: { cutoffs: [], sg_gaps: [] },
    }
}

function copy(fields = {}) {
    return Object.assign({ id: "42", info: "Phishing wave", published: true, distribution: 3, sharing_group: null, locked: true,
        timestamp: 1764600000, publish_timestamp: 1764600100, orgc: CIRCL, org: CIRCL,
        tags: [{ name: "tlp:green", local: false }, { name: "workflow:todo", local: true }], attribute_count: 12 }, fields)
}

function result(serverId, name, status, response, fleetId = 1) {
    return { server_id: serverId, server_name: name, server_url: `https://${name.toLowerCase()}.test/`, status, summary: "",
        response: response === undefined ? null : Object.assign({ fleet_id: fleetId }, response) }
}

function job(status = "done", overrides = {}) {
    const results = {
        1: result(1, "Hub", "ok", { present: true, event: copy({ locked: false }), blocklisted: null, site_admin: true }),
        2: result(2, "Bravo", "ok", { present: true, event: copy(), blocklisted: null, site_admin: true }),
        3: result(3, "Charlie", "ok", { present: true, event: copy({ timestamp: 1764500000, distribution: 1 }), blocklisted: null, site_admin: true }),
        4: result(4, "Delta", "ok", { present: false, event: null, blocklisted: false, site_admin: true }),
        5: result(5, "Echo", "ok", { present: false, event: null, blocklisted: { created: "2026-11-30 10:00:00", comment: "Noise" }, site_admin: true }),
        6: result(6, "Foxtrot", "ok", { present: true, event: copy(), blocklisted: null, site_admin: true }),
        7: result(7, "Lab 1", "ok", { present: true, event: copy(), blocklisted: null, site_admin: true }, 2),
        8: result(8, "Lab 2", "error", { }, 2),
    }
    Object.assign(results, overrides)
    return { id: "job-1", kind: "event_trace", status, params: { uuid: EVENT }, results: Object.values(results) }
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
            "server:6": { status: "unreached" },
            "uuid:x": { status: "maybe", hops: 1, pulls: 0, timing: "immediate", copies: [{ distribution: 3, certain: false }], via: ["server:1>uuid:x"] },
            "org:o": { status: "unreached" },
        },
        edges: {
            "server:1>server:2": { result: "carries", mechanisms: { "server:1>server:2:m": { result: "carries", reasons: [] } } },
            "server:2>server:3": { result: "carries", mechanisms: { "server:2>server:3:m": { result: "carries", reasons: [] } } },
            "server:1>server:4": { result: "stops", mechanisms: { "server:1>server:4:m": { result: "stops", reasons: [stop("link_broken")] } } },
            "server:1>uuid:x": { result: "maybe", mechanisms: { "server:1>uuid:x:m": { result: "maybe", reasons: [] } } },
        },
        off_map: [],
    }
}

function configAnswer() {
    const answer = healthAnswer()
    answer.query.mode = "config"
    answer.nodes["server:4"] = { status: "reached", hops: 1, pulls: 0, timing: "immediate", copies: [{ distribution: 3, published: true, certain: true }], via: ["server:1>server:4"] }
    answer.nodes["server:5"] = { status: "reached", hops: 2, pulls: 0, timing: "immediate", copies: [{ distribution: 3, published: true, certain: true }], via: ["server:4>server:5"] }
    answer.edges["server:1>server:4"] = { result: "carries", mechanisms: { "server:1>server:4:m": { result: "carries", reasons: [] } } }
    answer.edges["server:4>server:5"] = { result: "carries", mechanisms: { "server:4>server:5:m": { result: "carries", reasons: [] } } }
    return answer
}

function traced({ theJob = job(), chosen = null, predicted = true } = {}) {
    const topology = fleet()
    const index = indexTopology(topology)
    const answers = traceAnswers(theJob)
    const origin = traceOrigin(answers, topology, chosen, theJob.status === "done")
    const view = analyseTrace(topology, answers, origin, predicted ? healthAnswer() : null, predicted ? configAnswer() : null, index)
    return { topology, index, answers, origin, view }
}

describe("trace model: the question", () => {
    it("finds the event UUID in whatever was pasted", () => {
        expect(findUuid(EVENT)).toBe(EVENT)
        expect(findUuid(` https://misp.test/events/view/${EVENT.toUpperCase()} `)).toBe(EVENT)
        expect(findUuid("nothing here")).toBe(null)
        expect(findUuid(null)).toBe(null)
    })
})

describe("trace model: the answers", () => {
    it("reads each server's answer", () => {
        const answers = traceAnswers(job("running", { 6: result(6, "Foxtrot", "pending") }))
        expect(answers.get(1)).toMatchObject({ serverId: 1, name: "Hub", state: "present", siteAdmin: true, fleetId: 1, blocklisted: null })
        expect(answers.get(1).copy.locked).toBe(false)
        expect(answers.get(5)).toMatchObject({ state: "absent", copy: null, blocklisted: { comment: "Noise" } })
        expect(answers.get(4).blocklisted).toBe(null)
        expect(answers.get(6)).toMatchObject({ state: "pending", copy: null, fleetId: null })
        expect(answers.get(8)).toMatchObject({ state: "failed", fleetId: 2 })
    })

    it("takes the only original as the origin, and asks the event from there as it is", () => {
        const { origin, answers } = traced()
        expect(origin).toMatchObject({ serverId: 1, how: "original", originals: [1], creator: CIRCL, waiting: false })
        expect(traceQuery(answers.get(1))).toEqual({ source: 1, distribution: 3, tags: ["tlp:green", "workflow:todo"], mode: "config", org: "o-1" })
        expect(traceQuery(answers.get(1), "health").mode).toBe("health")
    })

    it("asks a sharing-group event with its group, and nothing for a copy it can't read", () => {
        const group = { uuid: GROUP, name: "Partners" }
        expect(traceQuery({ serverId: 2, copy: copy({ distribution: 4, sharing_group: group, tags: [] }) })).toEqual({
            source: 2, distribution: 4, sharing_group: GROUP, tags: [], mode: "config", org: "o-1",
        })
        expect(traceQuery({ serverId: 2, copy: copy({ distribution: 4, sharing_group: null }) })).toBe(null)
        expect(traceQuery({ serverId: 2, copy: null })).toBe(null)
        expect(traceQuery(null)).toBe(null)
    })

    it("narrows several originals to the creator's server, else lets the viewer pick", () => {
        const twoOriginals = job("done", { 2: result(2, "Bravo", "ok", { present: true, event: copy({ locked: false }), site_admin: true }) })
        expect(traced({ theJob: twoOriginals }).origin).toMatchObject({ serverId: 1, how: "creator" })
        const notTheCreators = job("done", {
            1: result(1, "Hub", "ok", { present: true, event: copy({ locked: false, orgc: { uuid: "o-9", name: "Elsewhere" } }), site_admin: true }),
            2: result(2, "Bravo", "ok", { present: true, event: copy({ locked: false, orgc: { uuid: "o-9", name: "Elsewhere" } }), site_admin: true }),
        })
        expect(traced({ theJob: notTheCreators }).origin).toMatchObject({ serverId: null, how: null, candidates: [1, 2] })
        expect(traced({ theJob: notTheCreators, chosen: 2 }).origin).toMatchObject({ serverId: 2, how: "chosen" })
    })

    it("counts one MISP added twice once, and its twin as the origin", () => {
        const topology = fleet()
        topology.nodes[0].instance_uuid = "i-1"
        topology.nodes.push({ key: "server:9", kind: "managed", label: "Hub (LAN)", server_id: 9, ring: "ok", host_org: CIRCL, instance_uuid: "i-1" })
        const theJob = job("done", { 9: result(9, "Hub (LAN)", "ok", { present: true, event: copy({ locked: false }), site_admin: true }) })
        const answers = traceAnswers(theJob)
        const origin = traceOrigin(answers, topology, null, true)
        expect(origin).toMatchObject({ serverId: 1, how: "original", originals: [1, 9] })
        const view = analyseTrace(topology, answers, origin, healthAnswer(), configAnswer(), indexTopology(topology))
        expect(view.status.get("server:9")).toBe("origin")
        expect([...view.twins]).toEqual(["server:9"])
        expect(copyNotes(view, "server:9")).toEqual(["The same MISP as the server it is traced from, added to the fleets twice under another URL"])
        // Picking the twin traces from it; the first server is then its twin
        const picked = traceOrigin(answers, topology, 9, true)
        expect(analyseTrace(topology, answers, picked, null, null, indexTopology(topology)).status.get("server:1")).toBe("origin")
    })

    it("lets the viewer pick where it entered when every copy came by sync", () => {
        const synced = job("done", { 1: result(1, "Hub", "ok", { present: true, event: copy(), site_admin: true }) })
        const { origin, view } = traced({ theJob: synced, predicted: false })
        expect(origin).toMatchObject({ serverId: null, candidates: [1, 2, 3, 6, 7] })
        expect(view.status.get("server:1")).toBe("there")
        const picked = traced({ theJob: synced, chosen: 1 })
        expect(picked.origin.how).toBe("chosen")
        expect(picked.view.status.get("server:1")).toBe("entry")
        // A choice that doesn't hold the event is ignored
        expect(traced({ theJob: synced, chosen: 4 }).origin.serverId).toBe(null)
    })

    it("traces from the only server holding a synced copy without asking, once every answer is in", () => {
        const absent = { present: false, event: null, blocklisted: false, site_admin: true }
        const only = {
            1: result(1, "Hub", "ok", absent), 2: result(2, "Bravo", "ok", { present: true, event: copy(), site_admin: true }),
            3: result(3, "Charlie", "ok", absent), 6: result(6, "Foxtrot", "ok", absent), 7: result(7, "Lab 1", "ok", absent, 2),
        }
        const done = traced({ theJob: job("done", only), predicted: false })
        expect(done.origin).toMatchObject({ serverId: 2, how: "entered", candidates: [] })
        expect(done.view.status.get("server:2")).toBe("entry")
        // Still running: another server may hold it
        expect(traced({ theJob: job("running", only), predicted: false }).origin).toMatchObject({ serverId: null, candidates: [2] })
    })

    it("compares the copies with the origin's version, else the newest one", () => {
        const { answers, view } = traced()
        expect(view.reference).toBe(1764600000)
        expect(referenceTime(answers, null)).toBe(1764600000)
        expect(referenceTime(new Map([[3, { copy: copy({ timestamp: 5 }) }]]), null)).toBe(5)
        expect(referenceTime(new Map(), null)).toBe(null)
    })
})

describe("trace model: the trace", () => {
    it("lays what is there over what the configuration predicts", () => {
        const { view } = traced()
        expect(Object.fromEntries(view.status)).toEqual({
            "server:1": "origin",
            "server:2": "there",
            "server:3": "older",
            "server:4": "missing",
            "server:5": "missing",
            "server:6": "unexplained",
            "uuid:x": "expected_maybe",
            "org:o": "outside",
        })
        expect([...view.blocked]).toEqual(["server:5"])
        expect(view.predicted).toBe(true)
        // Edges as Flow draws them: carried, stopped by health, would carry with every link working
        expect(view.edgeStates.get("server:1>server:2")).toBe("carries")
        expect(view.edgeStates.get("server:1>server:4")).toBe("stops_health")
        expect(view.edgeStates.get("server:4>server:5")).toBe("would_carry")
    })

    it("shows where it is before the origin is known, and what is still being asked", () => {
        const running = job("running", { 1: result(1, "Hub", "pending"), 4: result(4, "Delta", "pending") })
        const { view, origin } = traced({ theJob: running, predicted: false })
        expect(origin).toMatchObject({ serverId: null, waiting: true })
        expect(view.status.get("server:1")).toBe("asking")
        expect(view.status.get("server:2")).toBe("there")
        expect(view.status.get("server:5")).toBe("absent")
        expect(view.status.get("server:6")).toBe("there")
        expect(view.predicted).toBe(false)
        expect(view.edgeStates.size).toBe(0)
    })

    it("can't tell for a key that isn't a site admin's, or a server that failed or wasn't asked", () => {
        const theJob = job("done", { 4: result(4, "Delta", "ok", { present: false, site_admin: false }) })
        delete theJob.results.find((entry) => entry.server_id === 6)
        theJob.results = theJob.results.filter((entry) => entry.server_id !== 6)
        const { view } = traced({ theJob })
        expect(view.status.get("server:4")).toBe("unsure")
        expect(view.status.get("server:6")).toBe("not_asked")
        const failed = traced({ theJob: job("done", { 2: result(2, "Bravo", "error", {}) }) }).view
        expect(failed.status.get("server:2")).toBe("failed")
    })

    it("counts the servers asked that this map doesn't show, per fleet", () => {
        const { view } = traced()
        expect(view.offMap).toEqual([expect.objectContaining({ fleetId: 2, name: "Lab", holders: 1, failed: 1, pending: 0, origin: false })])
        expect(view.offMap[0].servers.map((answer) => answer.name)).toEqual(["Lab 1", "Lab 2"])
    })

    it("explains a missing copy, definite reasons first", () => {
        const { view, index } = traced()
        const echo = missingReasons(view, "server:5", index)
        expect(echo.map((reason) => reason.code)).toEqual(["blocklist", "cut_off", "push_once", "changed"])
        expect(echo[0]).toMatchObject({ definite: true, text: "It is on this server's event blocklist since 2026-11-30 10:00:00", detail: "Noise" })
        expect(echo[1]).toMatchObject({ detail: "stopped: link_broken", edges: ["server:1>server:4"] })
        expect(missingReasons(view, "server:4", index).map((reason) => reason.code)).toEqual(["cut_off", "push_once", "changed"])
    })

    it("says when the original isn't published, and when the way waits for a pull", () => {
        const unpublished = job("done", { 1: result(1, "Hub", "ok", { present: true, event: copy({ locked: false, published: false }), site_admin: true }) })
        const { view, index } = traced({ theJob: unpublished })
        // As if Charlie should hold it but doesn't (its way waits for one pull)
        view.status.set("server:3", "missing")
        const reasons = missingReasons(view, "server:3", index)
        expect(reasons.map((reason) => reason.code)).toEqual(["unpublished", "pull", "push_once", "changed"])
        expect(reasons[1].text).toBe("It waits for a pull on its way")
    })

    it("notes what differs in a copy", () => {
        const { view } = traced()
        expect(copyNotes(view, "server:3")).toEqual(["Arrived as This community only; the map expects All communities"])
        expect(copyNotes(view, "server:2")).toEqual([])
        expect(copyNotes(view, "server:4")).toEqual([])
        const odd = job("done", {
            2: result(2, "Bravo", "ok", { present: true, event: copy({ published: false, timestamp: 1764700000 }), site_admin: true }),
            6: result(6, "Foxtrot", "ok", { present: true, event: null, site_admin: true }),
        })
        const notes = traced({ theJob: odd }).view
        expect(copyNotes(notes, "server:2")).toEqual(["Stored unpublished: it goes no further from here", "Newer than the original: edited here"])
        expect(copyNotes(notes, "server:6")).toEqual(["Its details aren't listed by the server (a protected event?)"])
        expect(copyText(copy())).toBe("Synced copy · published · All communities")
        expect(copyText(copy({ locked: false, published: false, distribution: 4, sharing_group: { uuid: GROUP, name: "Partners" } })))
            .toBe("Original · not published · sharing group Partners")
        expect(copyText(null)).toBe("Details not listed")
    })

    it("counts and lists the servers by what needs attention", () => {
        const { view, answers, topology, index } = traced()
        const counts = traceCounts(view, answers)
        expect(counts).toMatchObject({ asked: 8, answered: 8, holders: 5, failed: 1, pending: 0 })
        expect(counts.states).toMatchObject({ origin: 1, there: 1, older: 1, missing: 2, unexplained: 1, absent: 0, expected_maybe: 1, outside: 1 })
        const lists = traceLists(view, topology, index)
        expect(lists.missing.map((row) => [row.label, row.blocked])).toEqual([["Delta", false], ["Echo", true]])
        expect(lists.older.map((row) => row.label)).toEqual(["Charlie"])
        expect(lists.unexplained.map((row) => row.label)).toEqual(["Foxtrot"])
        expect(lists.there.map((row) => row.label)).toEqual(["Bravo"])
    })

    it("keeps bright what has something to say, and finds the way to a node", () => {
        const { view, topology, index } = traced()
        const focus = traceFocus(view, topology, index)
        expect([...focus.nodes].sort()).toEqual(["server:1", "server:2", "server:3", "server:4", "server:5", "server:6", "uuid:x"])
        expect(focus.edges.has("server:1>server:4")).toBe(true)
        expect([...tracePath(view, "server:3", index).edges].sort()).toEqual(["server:1>server:2", "server:2>server:3"])
        const bare = traced({ predicted: false })
        expect([...tracePath(bare.view, "server:2", bare.index).nodes]).toEqual(["server:2"])
    })
})

describe("trace model: looks", () => {
    const node = { key: "server:2", kind: "managed", label: "Bravo", ring: "ok" }

    it("fills each state in its own colour, with its badge", () => {
        expect(traceNodeVisual(node, 2, "Bravo", "there")).toMatchObject({ fill: TRACE_COLORS.thereFill, stroke: TRACE_COLORS.there })
        expect(traceNodeVisual(node, 2, "Bravo", "there").flowBadge.icon).toBe("fa-solid fa-check")
        expect(traceNodeVisual(node, 2, "Bravo", "older")).toMatchObject({ fill: TRACE_COLORS.olderFill, stroke: TRACE_COLORS.older })
        expect(traceNodeVisual(node, 2, "Bravo", "missing").flowBadge.icon).toBe("fa-solid fa-xmark")
        expect(traceNodeVisual(node, 2, "Bravo", "missing", true).flowBadge).toMatchObject({ icon: "fa-solid fa-ban", title: "On its event blocklist" })
        expect(traceNodeVisual(node, 2, "Bravo", "absent", true).flowBadge.color).toBe(TRACE_COLORS.quiet)
        expect(traceNodeVisual(node, 2, "Bravo", "absent").flowBadge).toBe(null)
        expect(traceNodeVisual(node, 2, "Bravo", "origin")).toMatchObject({ fill: FLOW_COLORS.source })
        expect(traceNodeVisual(node, 2, "Bravo", "asking").flowBadge.icon).toBe("fa-solid fa-hourglass-half")
    })

    it("keeps the server's own ring when it has one", () => {
        const outdated = Object.assign({}, node, { ring: "config_outdated" })
        const visual = traceNodeVisual(outdated, 2, "Bravo", "missing")
        expect(visual.fill).toBe(TRACE_COLORS.missingFill)
        expect(visual.stroke).not.toBe(TRACE_COLORS.missing)
    })
})
