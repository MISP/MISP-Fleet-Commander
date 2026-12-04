import { describe, expect, it } from "vitest"
import { nameParts } from "@/views/strategicView/panels/panelHelpers"

describe("finding titles keep server names whole", () => {
    it("cuts a title around the names it holds", () => {
        const title = "energy-012 and energy-013 are cut off from finance-hub"
        expect(nameParts(title, ["energy-012", "energy-013", "finance-hub", "unrelated"])).toEqual([
            { text: "energy-012", name: true },
            { text: " and ", name: false },
            { text: "energy-013", name: true },
            { text: " are cut off from ", name: false },
            { text: "finance-hub", name: true },
        ])
    })

    it("prefers the longer of two names that start alike", () => {
        expect(nameParts("misp-10 is cut off from misp-1", ["misp-1", "misp-10"])).toEqual([
            { text: "misp-10", name: true },
            { text: " is cut off from ", name: false },
            { text: "misp-1", name: true },
        ])
    })

    it("reads names as text, not as patterns", () => {
        expect(nameParts("\"Partners\" lists misp (test).local, but its events don't get there", ["misp (test).local", "a.b"]))
            .toEqual([
                { text: "\"Partners\" lists ", name: false },
                { text: "misp (test).local", name: true },
                { text: ", but its events don't get there", name: false },
            ])
    })

    it("gives back the title alone when it names no server", () => {
        expect(nameParts("Nothing here", ["misp-1", "", null])).toEqual([{ text: "Nothing here", name: false }])
        expect(nameParts(undefined, ["misp-1"])).toEqual([{ text: "", name: false }])
    })

    it("joins back to the title", () => {
        const title = "A, B, C and 4 others are cut off from hub-1"
        expect(nameParts(title, ["A", "B", "C", "hub-1"]).map((part) => part.text).join("")).toBe(title)
    })
})
