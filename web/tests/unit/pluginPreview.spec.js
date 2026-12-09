import { describe, expect, it } from "vitest"
import {
    defaultSelection, groups, isPicked, nothingText, plural, previewKey, selectionPayload, targetIds, withPick,
} from "@/helpers/pluginPreview"

const PREVIEW = {
    servers: [
        {
            server_id: 1, name: "lab-a",
            change: [
                { key: "12", label: "alice@example.org (#12)", detail: "ORG · User · active" },
                { key: "14", label: "alice@example.org (#14)", detail: "ORG · Sync user", optional: true, flag: "sync account" },
            ],
            unchanged: [], impossible: [],
        },
        { server_id: 2, name: "lab-b", change: [], unchanged: [{ key: "3", label: "alice (#3)" }], impossible: [] },
        { server_id: 3, name: "lab-c", change: [], unchanged: [], impossible: [], error: "Connection Error" },
        {
            server_id: 4, name: "lab-d",
            change: [{ key: "sync-only", label: "sync (#9)", optional: true, flag: "sync account" }],
            unchanged: [], impossible: [{ key: "1", label: "admin (#1)" }],
        },
    ],
}

describe("plugin preview", () => {
    it("picks every change but the optional ones", () => {
        expect(defaultSelection(PREVIEW)).toEqual({ 1: ["12"], 2: [], 3: [], 4: [] })
        expect(defaultSelection(null)).toEqual({})
    })

    it("runs only where a change is picked, never on a server that could not be previewed", () => {
        const selection = defaultSelection(PREVIEW)
        expect(targetIds(PREVIEW, selection)).toEqual([1])
        const withSync = withPick(selection, 4, "sync-only", true)
        expect(targetIds(PREVIEW, withSync)).toEqual([1, 4])
        expect(targetIds(PREVIEW, withPick(withSync, 1, "12", false))).toEqual([4])
        expect(targetIds(PREVIEW, { 3: ["x"] })).toEqual([])
    })

    it("ticks and unticks without touching the other picks", () => {
        let selection = defaultSelection(PREVIEW)
        selection = withPick(selection, 1, "14", true)
        expect(selection[1]).toEqual(["12", "14"])
        expect(isPicked(selection, 1, "14")).toBe(true)
        selection = withPick(selection, 1, "12", false)
        expect(selection[1]).toEqual(["14"])
        expect(withPick(selection, 1, "14", true)[1]).toEqual(["14"])
        expect(isPicked({}, 9, "x")).toBe(false)
    })

    it("sends the picks of the targeted servers only", () => {
        const selection = withPick(defaultSelection(PREVIEW), 3, "x", true)
        expect(selectionPayload(PREVIEW, selection)).toEqual({ 1: ["12"] })
    })

    it("sorts the servers into changing, nothing to change and not previewed", () => {
        const { changing, nothing, failed } = groups(PREVIEW)
        expect(changing.map(entry => entry.name)).toEqual(["lab-a", "lab-d"])
        expect(nothing.map(entry => entry.name)).toEqual(["lab-b"])
        expect(failed.map(entry => entry.name)).toEqual(["lab-c"])
        expect(nothingText(PREVIEW.servers[1])).toBe("1 already as asked")
        expect(nothingText({ unchanged: [], impossible: [{}, {}] })).toBe("2 not possible here")
        expect(nothingText({ unchanged: [], impossible: [] })).toBe("nothing found")
    })

    it("keys a preview by form and servers, whatever their order", () => {
        expect(previewKey({ b: 1, a: ["x"] }, [3, 1])).toBe(previewKey({ a: ["x"], b: 1 }, [1, 3]))
        expect(previewKey({ a: ["x"] }, [1])).not.toBe(previewKey({ a: ["y"] }, [1]))
        expect(previewKey({ a: 1 }, [1])).not.toBe(previewKey({ a: 1 }, [1, 2]))
    })

    it("counts in words", () => {
        expect(plural(1, "server")).toBe("1 server")
        expect(plural(3, "server")).toBe("3 servers")
        expect(plural(2, "change")).toBe("2 changes")
    })
})
