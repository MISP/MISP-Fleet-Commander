import common from "./common"

// A fleet's data-flow map: its servers and the edges data flows along, and where its nodes sit on the map
function request(promise) {
    return new Promise((resolve, reject) => {
        promise
            .then((response) => resolve(response.data))
            .catch((error) => common.handleError(error, reject))
    })
}

export default {
    topology(fleetID) {
        return request(common.getClient().get(`/fleets/${fleetID}/topology`))
    },
    layout(fleetID) {
        return request(common.getClient().get(`/fleets/${fleetID}/layout`))
    },
    // Where an event published on a server would go: `{source: <server id>, org?, distribution, sharing_group?, tags,
    // mode: "health" | "config"}` → `{query, nodes, edges, off_map}`
    flow(fleetID, query) {
        return request(common.getClient().post(`/fleets/${fleetID}/flow`, query))
    },
    // Look a real event up on every server of the viewer, as a job of kind `event_trace` → `{job_id, job}`
    trace(fleetID, uuid) {
        return request(common.getClient().post(`/fleets/${fleetID}/trace`, { uuid }))
    },
    // The viewer's latest traces, newest first (the jobs API) → `{jobs, total, …}`
    recentTraces(limit = 5) {
        return request(common.getClient().get("/jobs", { params: { kind: "event_trace", limit } }))
    },
    // What crosses the edge of the servers the viewer manages → `{crossings, borders, off_map}`
    boundary(fleetID) {
        return request(common.getClient().get(`/fleets/${fleetID}/boundary`))
    },
    // The organisations the fleet's servers don't agree on, and the flows carrying them → `{compared, not_compared,
    // conflicts, edges}`
    organisations(fleetID) {
        return request(common.getClient().get(`/fleets/${fleetID}/organisations`))
    },
    // Sync links set up from the map. Which nodes can be joined → `{nodes: {key: {ok, reason}}}`
    syncEnds(fleetID) {
        return request(common.getClient().get(`/fleets/${fleetID}/sync-links/ends`))
    },
    // What a link drawn from `source` to `target` would write and carry (nothing is written): `{source, target,
    // mechanism, both, paused, email?, role_id?, url?, name?, extras?, options?, self_signed?, internal?}` → the plan
    syncPlan(fleetID, body) {
        return request(common.getClient().post(`/fleets/${fleetID}/sync-links/plan`, body))
    },
    // Set the link up (the same request, planned again by the server) → `{job_id, job}` (kind `sync_link`)
    syncCreate(fleetID, body) {
        return request(common.getClient().post(`/fleets/${fleetID}/sync-links`, body))
    },
    // What removing the entry behind a push or pull mechanism would stop and change → the removal plan
    syncRemovePlan(fleetID, mechanism) {
        return request(common.getClient().post(`/fleets/${fleetID}/sync-links/remove-plan`, { mechanism }))
    },
    // `mode`: "delete" (the entry, and its sync user disabled when planned) or "turn_off" (that mechanism only)
    syncRemove(fleetID, mechanism, mode = "delete") {
        return request(common.getClient().post(`/fleets/${fleetID}/sync-links/remove`, { mechanism, mode }))
    },
    // What undoing a setup would delete and stop, and the undo itself → `{job_id, job}`
    syncUndoPlan(fleetID, jobID) {
        return request(common.getClient().post(`/fleets/${fleetID}/sync-links/undo-plan`, { job_id: jobID }))
    },
    syncUndo(fleetID, jobID) {
        return request(common.getClient().post(`/fleets/${fleetID}/sync-links/undo`, { job_id: jobID }))
    },
    // `positions`: node key → {x, y}; `replace` drops every other saved position (Re-arrange)
    saveLayout(fleetID, positions, replace = false) {
        return request(common.getClient().put(`/fleets/${fleetID}/layout`, { positions, replace }))
    },
}
