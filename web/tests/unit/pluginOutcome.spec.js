import { describe, expect, it } from "vitest"
import { actionOutcome } from "@/helpers/pluginOutcome"

describe("plugin action outcome", () => {
    it("lists what was done, what failed and what was left as is", () => {
        const outcome = actionOutcome({
            status: "fail",
            data: {
                message: "Offboarded 2 accounts, 1 left as is. 1 error",
                data: {
                    successes: ["a@x.org (#3): disabled, 2 API keys revoked, sessions ended"],
                    errors: ["a@x.org (#4) - not disabled: HTTP 403"],
                    skipped: ["s@x.org (#9): sync account, not picked"],
                },
            },
            error: ["a@x.org (#4) - not disabled: HTTP 403"],
        })
        expect(outcome.ok).toBe(false)
        expect(outcome.message).toBe("Offboarded 2 accounts, 1 left as is. 1 error")
        expect(outcome.lines).toEqual([
            { kind: "done", text: "a@x.org (#3): disabled, 2 API keys revoked, sessions ended" },
            { kind: "failed", text: "a@x.org (#4) - not disabled: HTTP 403" },
            { kind: "skipped", text: "s@x.org (#9): sync account, not picked" },
        ])
    })

    it("reads answers without details", () => {
        expect(actionOutcome({ status: "success", data: {} })).toEqual({ ok: true, message: "Done", lines: [] })
        expect(actionOutcome({ status: "fail", data: {}, error: ["Unknown plugin"] })).toEqual({
            ok: false, message: "Unknown plugin", lines: [{ kind: "failed", text: "Unknown plugin" }],
        })
        expect(actionOutcome({ status: "success", data: { message: "Done here", data: ["a list"] } }).lines).toEqual([])
        expect(actionOutcome(null)).toBe(null)
    })
})
