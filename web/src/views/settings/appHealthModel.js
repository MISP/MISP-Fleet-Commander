// What the App panel of the settings modal shows: the health of Fleet Commander itself, and its maintenance actions

// Name of the panel in the settings modal's navigation (deep link: $root.$emit(OPEN_SETTINGS_EVENT, { panel: APP_PANEL }))
export const APP_PANEL = "App"

export const STATUS_LABELS = {
    ok: "OK",
    warning: "Warning",
    critical: "Critical",
    unknown: "Unknown",
}

const STATUS_RANK = { ok: 0, unknown: 0, warning: 1, critical: 2 }

export const CHECK_ICONS = {
    schema: "fas fa-database",
    workers: "fas fa-gears",
    scheduler: "fas fa-clock-rotate-left",
    redis: "fas fa-memory",
    storage: "fas fa-hard-drive",
    security: "fas fa-shield-halved",
    live: "fas fa-tower-broadcast",
}

export function checkIcon(key) {
    return CHECK_ICONS[key] || "fas fa-circle-info"
}

// The check the browser makes on its own: whether its socket.io connection is up
export function liveUpdatesCheck(connected) {
    if (connected) {
        return {
            key: "live",
            title: "Live updates",
            status: "ok",
            summary: "This browser is connected",
            details: ["Pages update as the workers report"],
            hint: null,
        }
    }
    return {
        key: "live",
        title: "Live updates",
        status: "critical",
        summary: "This browser is not connected",
        details: [],
        hint: "Pages do not update on their own. Reload the page; if it lasts, check that the reverse proxy forwards WebSocket connections.",
    }
}

// The backend's checks followed by the browser's own
export function allChecks(status, connected) {
    const checks = status && Array.isArray(status.checks) ? status.checks : []
    return [...checks, liveUpdatesCheck(connected)]
}

export function worstStatus(statuses) {
    return statuses.reduce((worst, status) => (STATUS_RANK[status] || 0) > STATUS_RANK[worst] ? status : worst, "ok")
}

// { status, title, subtitle } for the banner at the top of the panel
export function summarize(checks) {
    const critical = checks.filter(check => check.status === "critical").length
    const warning = checks.filter(check => check.status === "warning").length
    const passed = checks.filter(check => check.status === "ok").length
    const subtitle = `${passed} of ${checks.length} checks passed`
    if (critical > 0) {
        const count = critical + warning
        return { status: "critical", title: `${count} ${count === 1 ? "problem needs" : "problems need"} attention`, subtitle }
    }
    if (warning > 0) {
        return { status: "warning", title: `${warning} ${warning === 1 ? "warning" : "warnings"} to look at`, subtitle }
    }
    return { status: "ok", title: "Everything is working", subtitle }
}

export function formatBytes(size) {
    if (size === null || size === undefined || Number.isNaN(Number(size))) {
        return "unknown"
    }
    let value = Number(size)
    const units = ["bytes", "kB", "MB", "GB", "TB"]
    let unit = 0
    while (value >= 1024 && unit < units.length - 1) {
        value /= 1024
        unit += 1
    }
    if (unit === 0) {
        return `${Math.round(value)} ${value === 1 ? "byte" : "bytes"}`
    }
    return `${value < 10 ? value.toFixed(1) : Math.round(value)} ${units[unit]}`
}

// "just now", "40 seconds ago", "12 minutes ago", "3 hours ago", "5 days ago"; times are epoch seconds
export function formatAgo(epoch, now) {
    if (!epoch) {
        return "never"
    }
    const seconds = Math.max(0, Math.round(now - epoch))
    if (seconds < 10) {
        return "just now"
    }
    if (seconds < 60) {
        return `${seconds} seconds ago`
    }
    const minutes = Math.floor(seconds / 60)
    if (minutes < 60) {
        return minutes === 1 ? "1 minute ago" : `${minutes} minutes ago`
    }
    const hours = Math.floor(minutes / 60)
    if (hours < 48) {
        return hours === 1 ? "1 hour ago" : `${hours} hours ago`
    }
    const days = Math.floor(hours / 24)
    return `${days} days ago`
}

export function formatDuration(seconds) {
    if (seconds === null || seconds === undefined) {
        return "–"
    }
    if (seconds < 1) {
        return `${Math.round(seconds * 1000)} ms`
    }
    if (seconds < 60) {
        return `${seconds < 10 ? seconds.toFixed(1) : Math.round(seconds)} s`
    }
    const minutes = Math.floor(seconds / 60)
    return `${minutes} min ${Math.round(seconds - minutes * 60)} s`
}

export const TASK_STATES = {
    ok: { label: "On schedule", status: "ok" },
    running: { label: "Running", status: "ok" },
    failed: { label: "Last run failed", status: "warning" },
    late: { label: "Late", status: "warning" },
    never: { label: "Not run yet", status: "unknown" },
}

export function taskState(task) {
    return TASK_STATES[task.state] || { label: task.state, status: "unknown" }
}

// The maintenance actions, in the order the panel lists them
export const ACTIONS = [
    {
        key: "update_schema",
        title: "Update the database schema",
        description: "Applies the database changes this version of Fleet Commander brings, like `flask db upgrade`. A backup is saved first.",
        icon: "fas fa-circle-up",
        button: "Update",
        running: "Updating…",
        confirm: true,
        // Offered on the check it fixes, as well
        fixes: "schema",
        fix: "Update the schema now",
    },
    {
        key: "backup",
        title: "Back up the database",
        description: "Saves a consistent copy of the database in a backups folder next to it, even while it is in use. The copy holds the encrypted MISP authkeys, not the key that opens them.",
        icon: "fas fa-box-archive",
        button: "Back up",
        running: "Backing up…",
        confirm: false,
    },
    {
        key: "compact",
        title: "Compact the database",
        description: "Gives the space left by deleted data (expired metrics, purged jobs and history) back to the disk: the database file never shrinks on its own.",
        icon: "fas fa-compress",
        button: "Compact",
        running: "Compacting…",
        confirm: true,
    },
    {
        key: "integrity_check",
        title: "Check the database for damage",
        description: "Reads the whole database and reports damaged pages and indexes, for example after a disk problem or a crash. Changes nothing.",
        icon: "fas fa-stethoscope",
        button: "Check",
        running: "Checking…",
        confirm: false,
    },
]

// The action that fixes a failing check, when it can run
export function fixFor(check, status) {
    if (!check || check.status === "ok") {
        return null
    }
    const action = ACTIONS.find(candidate => candidate.fixes === check.key)
    const state = action && status && status.actions ? status.actions[action.key] : null
    return state && state.available ? action : null
}

// One line of figures under an action, from the status
export function actionFacts(key, status, now) {
    const action = status && status.actions ? status.actions[key] : null
    const database = (status && status.database) || {}
    if (!action) {
        return ""
    }
    if (key === "update_schema") {
        return action.pending > 0 ? `${action.pending} ${action.pending === 1 ? "update" : "updates"} to apply` : ""
    }
    if (key === "backup") {
        if (!action.latest) {
            return "No backup yet"
        }
        return `Last backup ${formatAgo(action.latest.created, now)} · ${action.count} ${action.count === 1 ? "backup" : "backups"}, ${formatBytes(action.total_size)}`
    }
    if (key === "compact") {
        const total = formatBytes((database.size || 0) + (database.wal_size || 0))
        return action.unused > 0 ? `${formatBytes(action.unused)} unused in ${total}` : `Database ${total}`
    }
    if (key === "integrity_check") {
        return database.size ? `Database ${formatBytes((database.size || 0) + (database.wal_size || 0))}` : ""
    }
    return ""
}

// What the confirmation asks before running an action, or null to run it at once
export function confirmation(key, status) {
    const action = status && status.actions ? status.actions[key] : {}
    const database = (status && status.database) || {}
    if (key === "update_schema") {
        const count = (action && action.pending) || 0
        return {
            title: "Update the database schema?",
            text: `${count === 1 ? "One update is" : `${count} updates are`} applied, after a backup of the database. Pages and workers that use the changed tables can fail until it is over, usually within seconds.`,
            ok: "Update",
        }
    }
    if (key === "compact") {
        return {
            title: "Compact the database?",
            text: `The database file is rewritten to give back ${formatBytes(action && action.unused)}. Pages and workers wait for the database meanwhile: from seconds to a few minutes for ${formatBytes(database.size)}.`,
            ok: "Compact",
        }
    }
    return null
}

// Texts quote commands between backticks: [{ text, code }] to show them as code
export function codeSegments(text) {
    return String(text || "").split("`").map((part, index) => ({ text: part, code: index % 2 === 1 })).filter(part => part.text !== "")
}

// Every word of the query is in the item's title, summary or description
export function matchesAppQuery(item, query) {
    const words = (query || "").toLowerCase().split(/\s+/).filter(Boolean)
    if (words.length === 0) {
        return true
    }
    const haystack = [item.title, item.summary, item.description, APP_PANEL].filter(Boolean).join(" ").toLowerCase()
    return words.every(word => haystack.includes(word))
}

// { checks, actions, count } matching the query (everything without a query)
export function filterApp(checks, query) {
    const matchingChecks = checks.filter(check => matchesAppQuery(check, query))
    const matchingActions = ACTIONS.filter(action => matchesAppQuery(action, query))
    return { checks: matchingChecks, actions: matchingActions, count: matchingChecks.length + matchingActions.length }
}
