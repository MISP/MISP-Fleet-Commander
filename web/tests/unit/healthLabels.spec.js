import { describe, expect, it } from "vitest"
import { RECHECK_META, fixOutcome, recheckMeta, titlesText } from "@/views/attention/healthLabels"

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

describe("fix outcome", () => {
    it("reads a plugin's answer: a success with errors did not fix the issue", () => {
        expect(fixOutcome({ status: "success", data: { message: "Restarted 2 dead workers: default." } }))
            .toEqual({ ok: true, text: "Restarted 2 dead workers: default." })
        expect(fixOutcome({ status: "success", data: { message: "Restarted 1 of 2 dead workers." }, error: ["Still dead after 20 s: prio (1)"] }))
            .toEqual({ ok: false, text: "Restarted 1 of 2 dead workers. Still dead after 20 s: prio (1)" })
        expect(fixOutcome({ status: "fail", data: {}, error: ["Could not read the workers: Server unreachable"] }))
            .toEqual({ ok: false, text: "Could not read the workers: Server unreachable" })
    })

    it("reads a refused request, and never says nothing", () => {
        expect(fixOutcome({ status: "fail", data: {}, error: ["Plugin `Restart Dead Workers` is not enabled: enable it on the Plugins page first"] }).ok).toBe(false)
        expect(fixOutcome({ message: "Unknown job" })).toEqual({ ok: false, text: "Unknown job" })
        expect(fixOutcome(undefined)).toEqual({ ok: false, text: "The fix could not run." })
        expect(fixOutcome({ status: "success", data: {} })).toEqual({ ok: true, text: "Done." })
    })
})
