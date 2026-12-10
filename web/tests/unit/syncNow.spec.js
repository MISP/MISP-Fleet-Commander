import { describe, expect, it } from "vitest"
import { SYNC_TECHNIQUES, eventUuid, syncBody, syncOutcome, syncRoute, syncVerb } from "@/helpers/syncNow"

const EVENT = "5f0c2b7e-1a2b-4c3d-8e9f-0123456789ab"

function job(status, result) {
    return { id: "j1", status, results: result ? [result] : [] }
}

describe("pull / push now", () => {
    it("offers MISP's techniques per direction, never an incremental pull", () => {
        expect(SYNC_TECHNIQUES.pull.map(choice => choice.value)).toEqual(["full", "update", "event"])
        expect(SYNC_TECHNIQUES.push.map(choice => choice.value)).toEqual(["full", "incremental", "event"])
        expect(SYNC_TECHNIQUES.pull[1].help("lab-a", "lab-b")).toBe("Fetches again the events lab-a already holds when they changed on lab-b. No new event comes in.")
    })

    it("says where the events go", () => {
        expect(syncVerb("pull")).toBe("Pull")
        expect(syncVerb("push")).toBe("Push")
        expect(syncRoute("pull", "lab-a", "lab-b")).toEqual({ from: "lab-b", to: "lab-a" })
        expect(syncRoute("push", "lab-a", "lab-b")).toEqual({ from: "lab-a", to: "lab-b" })
    })

    it("builds the request, one event only with its UUID", () => {
        expect(syncBody("pull", "update", "")).toEqual({ direction: "pull", technique: "update" })
        expect(syncBody("push", "event", `https://misp.test/events/view/${EVENT.toUpperCase()}`))
            .toEqual({ direction: "push", technique: "event", event: EVENT })
        expect(syncBody("push", "event", "42")).toBeNull()
        expect(syncBody("pull", "event", "")).toBeNull()
        expect(eventUuid(null)).toBeNull()
    })

    it("reads the outcome from the job's only result", () => {
        expect(syncOutcome(null)).toEqual({ state: "running", text: "" })
        expect(syncOutcome(job("queued", { status: "pending" }))).toEqual({ state: "running", text: "" })
        expect(syncOutcome(job("running", { status: "ok", summary: "early" }))).toEqual({ state: "running", text: "" })
        expect(syncOutcome(job("done", { status: "ok", summary: "Pull completed. 3 events pulled" })))
            .toEqual({ state: "ok", text: "Pull completed. 3 events pulled" })
        expect(syncOutcome(job("failed", { status: "error", summary: "MISP refused the pull: Pull setting not enabled for this server." })))
            .toEqual({ state: "error", text: "MISP refused the pull: Pull setting not enabled for this server." })
        expect(syncOutcome(job("cancelled", { status: "cancelled", summary: "Cancelled before it started" })))
            .toEqual({ state: "other", text: "Cancelled before it started" })
        expect(syncOutcome(job("failed", { status: "error" }))).toEqual({ state: "error", text: "Failed" })
    })
})
