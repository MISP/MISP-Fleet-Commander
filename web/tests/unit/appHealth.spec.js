import { describe, expect, it } from "vitest"
import {
    ACTIONS, actionFacts, allChecks, codeSegments, confirmation, filterApp, fixFor, formatAgo, formatBytes, formatDuration,
    liveUpdatesCheck, summarize, taskState, worstStatus,
} from "@/views/settings/appHealthModel"

const check = (key, status, extra = {}) => ({ key, title: key, status, summary: `${key} summary`, details: [], hint: null, ...extra })

const status = {
    checked_at: 1000,
    checks: [check("schema", "ok", { title: "Database schema", summary: "Up to date" }), check("workers", "ok", { title: "Workers" })],
    database: { size: 400 * 1024 ** 2, wal_size: 4 * 1024 ** 2, unused: 38 * 1024 ** 2, free: 20 * 1024 ** 3 },
    actions: {
        update_schema: { available: true, pending: 2, reason: null },
        backup: { available: true, latest: { name: "database-20261203-101500.db", created: 1000 - 7200 }, count: 3, total_size: 1.2 * 1024 ** 3 },
        compact: { available: true, unused: 38 * 1024 ** 2, reason: null },
        integrity_check: { available: true, reason: null },
    },
}

describe("checks", () => {
    it("adds this browser's live updates after the backend's checks", () => {
        const checks = allChecks(status, true)
        expect(checks.map(c => c.key)).toEqual(["schema", "workers", "live"])
        expect(checks[2].status).toBe("ok")
        expect(liveUpdatesCheck(false).status).toBe("critical")
        expect(allChecks(null, true).map(c => c.key)).toEqual(["live"])
    })

    it("keeps the worst status, unknown counting as nothing to do", () => {
        expect(worstStatus(["ok", "unknown"])).toBe("ok")
        expect(worstStatus(["ok", "warning", "unknown"])).toBe("warning")
        expect(worstStatus(["warning", "critical", "ok"])).toBe("critical")
    })

    it("sums the checks up", () => {
        expect(summarize([check("a", "ok"), check("b", "unknown")])).toEqual({
            status: "ok", title: "Everything is working", subtitle: "1 of 2 checks passed",
        })
        expect(summarize([check("a", "ok"), check("b", "warning")]).title).toBe("1 warning to look at")
        expect(summarize([check("a", "warning"), check("b", "warning")]).title).toBe("2 warnings to look at")
        // Warnings count as problems once something is critical
        const critical = summarize([check("a", "critical"), check("b", "warning"), check("c", "ok")])
        expect(critical).toEqual({ status: "critical", title: "2 problems need attention", subtitle: "1 of 3 checks passed" })
        expect(summarize([check("a", "critical")]).title).toBe("1 problem needs attention")
    })
})

describe("formatting", () => {
    it("formats sizes", () => {
        expect(formatBytes(0)).toBe("0 bytes")
        expect(formatBytes(1)).toBe("1 byte")
        expect(formatBytes(1536)).toBe("1.5 kB")
        expect(formatBytes(404 * 1024 ** 2)).toBe("404 MB")
        expect(formatBytes(1.2 * 1024 ** 3)).toBe("1.2 GB")
        expect(formatBytes(null)).toBe("unknown")
    })

    it("formats how long ago", () => {
        expect(formatAgo(995, 1000)).toBe("just now")
        expect(formatAgo(960, 1000)).toBe("40 seconds ago")
        expect(formatAgo(1000 - 60, 1000)).toBe("1 minute ago")
        expect(formatAgo(1000 - 12 * 60, 1000)).toBe("12 minutes ago")
        expect(formatAgo(1000 - 3 * 3600, 1000)).toBe("3 hours ago")
        expect(formatAgo(1000 - 5 * 86400, 1000)).toBe("5 days ago")
        expect(formatAgo(null, 1000)).toBe("never")
    })

    it("formats durations", () => {
        expect(formatDuration(0.0123)).toBe("12 ms")
        expect(formatDuration(1.25)).toBe("1.3 s")
        expect(formatDuration(42)).toBe("42 s")
        expect(formatDuration(125)).toBe("2 min 5 s")
        expect(formatDuration(null)).toBe("–")
    })

    it("splits commands quoted between backticks", () => {
        expect(codeSegments("Run `flask db upgrade` now")).toEqual([
            { text: "Run ", code: false }, { text: "flask db upgrade", code: true }, { text: " now", code: false },
        ])
        expect(codeSegments("No command")).toEqual([{ text: "No command", code: false }])
    })

    it("names the task states", () => {
        expect(taskState({ state: "late" })).toEqual({ label: "Late", status: "warning" })
        expect(taskState({ state: "never" }).status).toBe("unknown")
    })
})

describe("actions", () => {
    it("lists every action the backend knows, once", () => {
        expect(ACTIONS.map(a => a.key)).toEqual(Object.keys(status.actions))
    })

    it("tells the figures that matter for each action", () => {
        expect(actionFacts("update_schema", status, 1000)).toBe("2 updates to apply")
        expect(actionFacts("backup", status, 1000)).toBe("Last backup 2 hours ago · 3 backups, 1.2 GB")
        expect(actionFacts("compact", status, 1000)).toBe("38 MB unused in 404 MB")
        const nothingUnused = { ...status, actions: { ...status.actions, compact: { available: false, unused: 0 } } }
        expect(actionFacts("compact", nothingUnused, 1000)).toBe("Database 404 MB")
        expect(actionFacts("integrity_check", status, 1000)).toBe("Database 404 MB")
        const noBackup = { ...status, actions: { ...status.actions, backup: { available: true, latest: null, count: 0, total_size: 0 } } }
        expect(actionFacts("backup", noBackup, 1000)).toBe("No backup yet")
        expect(actionFacts("backup", null, 1000)).toBe("")
    })

    it("offers the action that fixes a failing check, when it can run", () => {
        const behind = check("schema", "critical")
        expect(fixFor(behind, status).key).toBe("update_schema")
        expect(fixFor(check("schema", "ok"), status)).toBeNull()
        expect(fixFor(check("workers", "critical"), status)).toBeNull()
        const blocked = { ...status, actions: { ...status.actions, update_schema: { available: false, reason: "newer" } } }
        expect(fixFor(behind, blocked)).toBeNull()
    })

    it("asks before the actions that lock the database", () => {
        expect(confirmation("update_schema", status).text).toMatch(/^2 updates are applied, after a backup/)
        expect(confirmation("compact", status).text).toMatch(/give back 38 MB/)
        expect(confirmation("backup", status)).toBeNull()
        expect(confirmation("integrity_check", status)).toBeNull()
        for (const action of ACTIONS) {
            expect(!!confirmation(action.key, status)).toBe(action.confirm)
        }
    })
})

describe("search", () => {
    it("matches the checks and the actions by their words", () => {
        const checks = allChecks(status, true)
        expect(filterApp(checks, "").count).toBe(checks.length + ACTIONS.length)
        const database = filterApp(checks, "database")
        expect(database.checks.map(c => c.key)).toEqual(["schema"])
        expect(database.actions.map(a => a.key)).toEqual(["update_schema", "backup", "compact", "integrity_check"])
        expect(filterApp(checks, "backup").actions.map(a => a.key)).toEqual(["update_schema", "backup"])
        expect(filterApp(checks, "retention").count).toBe(0)
        // The panel's name finds all of it
        expect(filterApp(checks, "app").count).toBe(checks.length + ACTIONS.length)
    })
})
