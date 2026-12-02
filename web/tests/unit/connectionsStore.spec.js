import { describe, expect, it, vi } from "vitest"
import connections from "@/store/modules/connections"

vi.mock("@/api/connections", () => ({ default: {} }))

describe("one sync link fetched", () => {
    it("replaces the link it already holds, keeping its row expanded", () => {
        const state = { all: [{ vid: "1-5", status: "old", _showDetails: true }, { vid: "1-6" }] }
        connections.mutations.setConnection(state, { vid: "1-5", status: "new" })
        expect(state.all).toEqual([{ vid: "1-5", status: "new", _showDetails: true }, { vid: "1-6" }])
    })

    it("adds a link not loaded yet, as when the Strategic View opens one link's details", () => {
        const state = { all: [] }
        connections.mutations.setConnection(state, { vid: "3-2", status: "ok" })
        expect(state.all).toEqual([{ vid: "3-2", status: "ok" }])
    })

    it("ignores an answer that is no link (the server no longer has it)", () => {
        const state = { all: [{ vid: "1-5" }] }
        connections.mutations.setConnection(state, {})
        connections.mutations.setConnection(state, null)
        expect(state.all).toEqual([{ vid: "1-5" }])
    })
})
