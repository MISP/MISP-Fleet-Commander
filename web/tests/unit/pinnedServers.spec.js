import { beforeEach, describe, expect, it, vi } from "vitest"
import api from "@/api/servers"
import servers from "@/store/modules/servers"
import { pinnedFirst, pinnedSortCompare } from "@/helpers/pinnedServers"

vi.mock("@/api/servers", () => ({ default: { pin: vi.fn() } }))

const SERVERS = [
    { id: 1, name: "delta", pinned: false },
    { id: 2, name: "alpha", pinned: true },
    { id: 3, name: "charlie", pinned: false },
    { id: 4, name: "bravo", pinned: true },
]

// What b-table does with a `sort-compare`: its answer, or its own comparison when null, reversed when descending
function tableSort(items, key, sortDesc) {
    const own = (a, b) => (a[key] < b[key] ? -1 : a[key] > b[key] ? 1 : 0)
    return items.slice().sort((a, b) => {
        let result = pinnedSortCompare(a, b, key, sortDesc)
        if (result === null || result === undefined || result === false) {
            result = own(a, b)
        }
        return (result || 0) * (sortDesc ? -1 : 1)
    })
}

const names = list => list.map(server => server.name)

describe("pinned servers stay at the top of the fleet's table", () => {
    it("moves pinned servers first and keeps the list's order inside each group", () => {
        expect(names(pinnedFirst(SERVERS))).toEqual(["alpha", "bravo", "delta", "charlie"])
        expect(names(pinnedFirst([{ name: "x" }, { name: "y", pinned: true }]))).toEqual(["y", "x"])
    })

    it("keeps pinned servers first when sorted ascending", () => {
        expect(names(tableSort(SERVERS, "name", false))).toEqual(["alpha", "bravo", "charlie", "delta"])
    })

    it("keeps pinned servers first when sorted descending", () => {
        expect(names(tableSort(SERVERS, "name", true))).toEqual(["bravo", "alpha", "delta", "charlie"])
    })

    it("leaves rows of the same group to the table's own comparison", () => {
        expect(pinnedSortCompare(SERVERS[0], SERVERS[2], "name", false)).toBeNull()
        expect(pinnedSortCompare(SERVERS[1], SERVERS[3], "name", true)).toBeNull()
    })
})

describe("servers store: pinning", () => {
    let state

    beforeEach(() => {
        state = {}
        servers.mutations.resetState(state)
        servers.mutations.setServers(state, [{ id: 7, url: "https://misp.test", pinned: false }])
        api.pin.mockReset()
    })

    function run(payload) {
        const commit = (type, data) => servers.mutations[type](state, data)
        return servers.actions.setPinned({ commit, state }, payload)
    }

    it("shows the pin at once and keeps what the backend saved", async () => {
        let answer
        api.pin.mockReturnValue(new Promise(resolve => { answer = resolve }))
        const done = run({ server_id: 7, pinned: true })
        expect(state.servers[7].pinned).toBe(true)
        answer({ id: 7, pinned: true })
        await done
        expect(api.pin).toHaveBeenCalledWith(7, true)
        expect(state.servers[7].pinned).toBe(true)
    })

    it("puts the pin back when the backend refuses it", async () => {
        api.pin.mockRejectedValue(new Error("Network Error"))
        await expect(run({ server_id: 7, pinned: true })).rejects.toThrow("Network Error")
        expect(state.servers[7].pinned).toBe(false)
    })
})
