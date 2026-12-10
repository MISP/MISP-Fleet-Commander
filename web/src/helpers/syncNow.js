// Pull or push now on one sync link: a job of kind `sync_now`, run on the server holding the connection (the
// holder). The remote is the server the connection points at

const UUID_PATTERN = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i
const FINAL = new Set(["done", "partial", "failed", "cancelled"])

// The techniques offered, as MISP runs them. `help` names both ends: (holder, remote) => text
export const SYNC_TECHNIQUES = {
    pull: [
        {
            value: "full",
            label: "New and changed events",
            help: (holder, remote) => `Lists every event ${remote} shares with ${holder} and fetches the new or changed ones, then proposals, sightings and analyst data.`,
        },
        {
            value: "update",
            label: "Updates to events already here",
            help: (holder, remote) => `Fetches again the events ${holder} already holds when they changed on ${remote}. No new event comes in.`,
        },
        {
            value: "event",
            label: "One event",
            help: (holder, remote) => `One event of ${remote}, by its UUID.`,
        },
    ],
    push: [
        {
            value: "full",
            label: "New and changed events",
            help: (holder, remote) => `Compares every event ${holder} may push with what ${remote} holds and sends the ones it lacks or holds in an older version, then sightings and analyst data.`,
        },
        {
            value: "incremental",
            label: "Events created since the last push",
            help: (holder) => `Only events created on ${holder} after the last one this connection pushed. Changes to older events wait for a full push.`,
        },
        {
            value: "event",
            label: "One event",
            help: (holder) => `One event ${holder} holds, by its UUID. It goes only if it is published and the connection may share it.`,
        },
    ],
}

export function syncVerb(direction) {
    return direction === "push" ? "Push" : "Pull"
}

// Where the events go: pull brings them from the remote into the holder, push sends them the other way
export function syncRoute(direction, holder, remote) {
    return direction === "push" ? { from: holder, to: remote } : { from: remote, to: holder }
}

// The event UUID in what was typed or pasted (a UUID, an event's URL…), lowercased; null when there is none
export function eventUuid(text) {
    const found = typeof text === "string" ? text.match(UUID_PATTERN) : null
    return found ? found[0].toLowerCase() : null
}

// The route's body, or null while the form is incomplete (one event without its UUID)
export function syncBody(direction, technique, eventText) {
    if (technique !== "event") {
        return { direction, technique }
    }
    const event = eventUuid(eventText)
    return event ? { direction, technique, event } : null
}

// How the job stands: {state: "running" | "ok" | "error" | "other", text}. `text` is the server's outcome once over
export function syncOutcome(job) {
    if (!job) {
        return { state: "running", text: "" }
    }
    const result = (job.results || [])[0] || {}
    if (!FINAL.has(job.status) || result.status === "pending" || result.status === undefined) {
        return { state: "running", text: "" }
    }
    if (result.status === "ok") {
        return { state: "ok", text: result.summary || "Done" }
    }
    if (result.status === "error") {
        return { state: "error", text: result.summary || "Failed" }
    }
    return { state: "other", text: result.summary || job.status }
}
