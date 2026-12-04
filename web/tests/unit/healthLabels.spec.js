import { describe, expect, it } from "vitest"
import { RECHECK_META, recheckMeta, titlesText } from "@/views/attention/healthLabels"

describe("recheck wording", () => {
    it("says what each kind of recheck reads again, a refresh when the kind is unknown", () => {
        expect(Object.keys(RECHECK_META).sort()).toEqual(["connection", "link", "map", "organisations", "refresh", "saved_query"])
        expect(recheckMeta("connection").title).toBe("Test the connection again")
        expect(recheckMeta("saved_query").running).toBe("Running the saved query on this server…")
        expect(recheckMeta(undefined)).toBe(RECHECK_META.refresh)
        expect(recheckMeta("reboot")).toBe(RECHECK_META.refresh)
    })

    it("names a few issues by title, then counts the rest", () => {
        const issues = ["Unreachable", "Slow", "Old", "Older"].map(title => ({ title }))
        expect(titlesText(issues.slice(0, 1))).toBe("“Unreachable”")
        expect(titlesText(issues.slice(0, 2))).toBe("“Unreachable” and “Slow”")
        expect(titlesText(issues.slice(0, 3))).toBe("“Unreachable”, “Slow” and 1 more")
        expect(titlesText(issues, 3)).toBe("“Unreachable”, “Slow”, “Old” and 1 more")
        expect(titlesText([])).toBe("")
    })
})
