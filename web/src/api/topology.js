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
    // `positions`: node key → {x, y}; `replace` drops every other saved position (Re-arrange)
    saveLayout(fleetID, positions, replace = false) {
        return request(common.getClient().put(`/fleets/${fleetID}/layout`, { positions, replace }))
    },
}
