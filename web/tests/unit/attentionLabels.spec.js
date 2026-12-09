import { describe, expect, it } from "vitest"
import { CATEGORY_LABELS, RULE_LABELS, actionMeta, mapRoute } from "@/views/attention/healthLabels"
import { CATEGORIES } from "@/store/modules/health"

describe("Needs attention labels", () => {
    it("opens an issue's place on its fleet's Strategic View", () => {
        expect(mapRoute({ fleet_id: 3, link: "12-7", finding: "cutoff:ab" })).toEqual({
            name: "strategicView", params: { fleet_id: 3 }, query: { link: "12-7", finding: "cutoff:ab" },
        })
        expect(mapRoute({ fleet_id: 3, node: "server:12" }).query).toEqual({ node: "server:12" })
        expect(mapRoute({ kind: "open_map", fleet_id: 3, finding: "sg_gap:g:server:2" }).query).toEqual({ finding: "sg_gap:g:server:2" })
        expect(mapRoute(null)).toBe(null)
        expect(mapRoute({ link: "1-2" })).toBe(null)
    })

    it("names the sharing group gaps and their action", () => {
        expect(actionMeta({ kind: "open_map", fleet_id: 1 }).label).toBe("Show on map")
        expect(RULE_LABELS.sg_gap).toBe("Sharing group gaps")
        expect(CATEGORIES.every(category => CATEGORY_LABELS[category])).toBe(true)
    })

    it("names the database update issues", () => {
        expect(RULE_LABELS.db_updates).toBe("Database updates")
    })
})
