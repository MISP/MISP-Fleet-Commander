// Wording and icons shared by the health views

export const SEVERITY_META = {
    critical: { label: "Critical", plural: "critical", icon: "fas fa-circle-exclamation" },
    warning: { label: "Warning", plural: "warnings", icon: "fas fa-triangle-exclamation" },
    info: { label: "Info", plural: "info", icon: "fas fa-circle-info" },
}

export const CATEGORY_LABELS = {
    availability: "Availability",
    version: "Version",
    workers: "Workers",
    sync: "Sync",
    sharing_groups: "Sharing groups",
    services: "Services",
    config: "Configuration",
    freshness: "Freshness",
    users: "Users",
    queries: "Saved queries",
}

// One label per rule, for grouping by issue type (finding titles vary per subject)
export const RULE_LABELS = {
    auth_failed: "Authentication failed",
    unreachable: "Server unreachable",
    slow: "Slow connection",
    stale: "Data out of date",
    fetch_error: "Data could not be fetched",
    outdated: "Outdated MISP",
    background_jobs_disabled: "Background jobs disabled",
    workers_none: "No workers",
    workers_dead: "Dead workers",
    jobs_backlog: "Job backlog",
    db_updates: "Database updates",
    zmq: "ZeroMQ not working",
    proxy: "Proxy not working",
    modules: "Modules unavailable",
    sync_link: "Broken sync links",
    pending_registrations: "Pending account requests",
    baseline_drift: "Baseline drift",
    organisation_mismatch: "Organisation mismatches",
    saved_query: "Saved queries",
    sg_gap: "Sharing group gaps",
}

// What a recheck reads again, by the issue's `recheck`: the button's tooltip, and what the row says meanwhile
export const RECHECK_META = {
    connection: { title: "Test the connection again", running: "Testing the connection…" },
    refresh: { title: "Refresh this server's data, then check again", running: "Refreshing the server's data…" },
    link: { title: "Test this sync link again", running: "Testing the sync link…" },
    saved_query: { title: "Run the saved query again on this server", running: "Running the saved query on this server…" },
    organisations: {
        title: "List the organisations again on the servers involved",
        running: "Listing the organisations of the servers involved…",
    },
    map: {
        title: "Refresh this server's data and the Strategic View's findings, then check again",
        running: "Refreshing the server's data and the map's findings…",
    },
}

export function recheckMeta(kind) {
    return RECHECK_META[kind] || RECHECK_META.refresh
}

// Issues named by their titles: `“A”`, `“A” and “B”`, `“A”, “B” and 3 more`
export function titlesText(issues, shown = 2) {
    const titles = issues.slice(0, shown).map(issue => `“${issue.title}”`)
    const more = issues.length - titles.length
    if (more > 0) {
        return `${titles.join(", ")} and ${more} more`
    }
    return titles.length > 1 ? `${titles.slice(0, -1).join(", ")} and ${titles[titles.length - 1]}` : titles.join("")
}

const TAB_ACTIONS = {
    diagnostic: { label: "Open diagnostic", icon: "fas fa-stethoscope" },
    connections: { label: "Open connections", icon: "fas fa-network-wired" },
    profile: { label: "Open user profile", icon: "fas fa-user" },
    organisations: { label: "Open organisation", icon: "fas fa-building" },
}

// What the button of an issue's suggested action says
export function actionMeta(action) {
    if (!action) {
        return null
    }
    switch (action.kind) {
        case "test_connection":
            return { label: "Test connection", icon: "fas fa-plug" }
        case "refresh":
            return { label: "Refresh now", icon: "fas fa-rotate" }
        case "edit_server":
            return { label: "Edit server", icon: "fas fa-pen" }
        case "open_tab":
            return TAB_ACTIONS[action.target] || { label: "Open server", icon: "fas fa-server" }
        case "open_misp":
            return { label: "Open in MISP", icon: "fas fa-arrow-up-right-from-square" }
        case "open_baseline":
            return { label: "Open baseline", icon: "fas fa-ruler-combined" }
        case "open_saved_query":
            return { label: "Open saved query", icon: "fas fa-bookmark" }
        case "open_map":
            return { label: "Show on map", icon: "fas fa-satellite-dish" }
        default:
            return null
    }
}

// Where "Show on map" goes: the issue's fleet on the Strategic View, its link or server selected, its finding
// highlighted, or its organisation's conflict in the Organisations lens (`issue.map`: {fleet_id, link?, node?, finding?,
// org?})
export function mapRoute(place) {
    if (!place || place.fleet_id === undefined || place.fleet_id === null) {
        return null
    }
    const query = {}
    for (const name of ["link", "node", "finding", "org"]) {
        if (place[name]) {
            query[name] = String(place[name])
        }
    }
    return { name: "strategicView", params: { fleet_id: place.fleet_id }, query }
}

export function countsText(counts) {
    return ["critical", "warning", "info"]
        .filter(severity => counts[severity] > 0)
        .map(severity => {
            const meta = SEVERITY_META[severity]
            return `${counts[severity]} ${counts[severity] === 1 ? meta.label.toLowerCase() : meta.plural}`
        })
        .join(", ")
}

// { ok, text } of an issue's fix: the plugin's answer (`{status, data: {message}, error}`), or the body of a refused
// request (`{error}` from the plugin routes, `{message}` from others)
export function fixOutcome(answer) {
    const body = answer || {}
    const errors = (Array.isArray(body.error) ? body.error : [body.error || body.message]).filter(Boolean)
    const message = body.data && typeof body.data.message === "string" ? body.data.message : ""
    const ok = body.status === "success" && errors.length === 0
    return { ok, text: [message, ...errors].filter(Boolean).join(" ") || (ok ? "Done." : "The fix could not run.") }
}
