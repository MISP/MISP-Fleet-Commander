// Pure helpers shared by the side-column panels (no Vue, no store): they read the `GET /fleets/<id>/topology` shapes.

export const LEVEL_ICON = {
    ok: "fa-check-circle",
    degraded: "fa-exclamation-triangle",
    broken: "fa-times-circle",
    unknown: "fa-question-circle",
    disabled: "fa-ban",
}

export const KIND_ICON = {
    managed: "fa-server",
    other_fleet: "fa-server",
    external: "fa-globe",
    sync_org: "fa-building",
}

export const MECHANISM_META = {
    push: { icon: "fa-upload", label: "Push" },
    pull: { icon: "fa-download", label: "Pull" },
    sync_user: { icon: "fa-user-cog", label: "Sync user" },
}

const LEVEL_ORDER = { broken: 0, degraded: 1, unknown: 2, ok: 3 }

export function plural(count, singular, pluralForm) {
    return `${count} ${count === 1 ? singular : (pluralForm || singular + "s")}`
}

// An organisation comes as {uuid, name}; accept a plain string too
export function orgName(org) {
    if (!org) {
        return ""
    }
    return typeof org === "string" ? org : (org.name || org.uuid || "")
}

export function nodeUrl(node) {
    if (!node) {
        return ""
    }
    return node.url || (node.urls && node.urls[0]) || ""
}

export function stripScheme(url) {
    return (url || "").replace(/^https?:\/\//, "").replace(/\/$/, "")
}

// `index` is the result of mapModel's indexTopology()
export function nodeLabel(index, key) {
    if (index.labels && index.labels.has(key)) {
        return index.labels.get(key)
    }
    const node = index.nodes.get(key)
    return node ? node.label : key
}

// Edges around a node, worst first: { out: [...], in: [...] }
export function edgesOfNode(index, key) {
    const result = { out: [], in: [] }
    for (const edge of index.edgesOf.get(key) || []) {
        if (edge.from === key) {
            result.out.push(edge)
        }
        if (edge.to === key) {
            result.in.push(edge)
        }
    }
    const rank = (edge) => (edge.events ? 0 : 4) + (LEVEL_ORDER[edge.level] === undefined ? 2 : LEVEL_ORDER[edge.level])
    const other = (edge) => nodeLabel(index, edge.from === key ? edge.to : edge.from).toLowerCase()
    for (const list of [result.out, result.in]) {
        list.sort((a, b) => rank(a) - rank(b) || (other(a) < other(b) ? -1 : 1))
    }
    return result
}

export function rulesCount(rules) {
    if (!rules) {
        return 0
    }
    const length = (list) => (Array.isArray(list) ? list.length : 0)
    return length(rules.tags && rules.tags.OR) + length(rules.tags && rules.tags.NOT)
        + length(rules.orgs && rules.orgs.OR) + length(rules.orgs && rules.orgs.NOT)
}

export function alsoLabel(item) {
    return String(item).replace(/_/g, " ")
}

// What a mechanism does, as a sentence made of parts: [{text, bold}]
export function mechanismSentence(index, edge, mechanism) {
    const bold = (text) => ({ text, bold: true })
    const plain = (text) => ({ text, bold: false })
    const owner = nodeLabel(index, mechanism.owner || edge.from)
    if (mechanism.kind === "push") {
        return [bold(owner), plain(" pushes its events to "), bold(nodeLabel(index, edge.to))]
    }
    if (mechanism.kind === "pull") {
        return [bold(owner), plain(" pulls events from "), bold(nodeLabel(index, edge.from))]
    }
    const user = mechanism.user || {}
    const server = nodeLabel(index, mechanism.direction === "in" ? edge.to : edge.from)
    return [
        bold(orgName(user.org) || "An organisation"),
        plain(" may sync with "),
        bold(server),
        plain(user.email ? ` via user ${user.email} (inferred)` : " (inferred)"),
    ]
}

// The text of the "faint edge" callout, or null when the edge carries events
export function faintNote(edge) {
    if (edge.events) {
        return null
    }
    const mechanisms = edge.mechanisms || []
    if (mechanisms.length > 0 && mechanisms.every((mechanism) => mechanism.disabled)) {
        return "Disabled"
    }
    const also = []
    for (const mechanism of mechanisms) {
        for (const item of mechanism.also || []) {
            if (!also.includes(alsoLabel(item))) {
                also.push(alsoLabel(item))
            }
        }
    }
    return also.length ? `Carries no events: only ${also.join(", ")}` : "Carries no events"
}

// Why events still get through although one mechanism is broken
export function redundancyNote(edge) {
    if (!edge.redundancy_degraded) {
        return null
    }
    const mechanisms = edge.mechanisms || []
    const working = mechanisms.find((mechanism) => mechanism.events && ["ok", "degraded"].includes(mechanism.level))
    const broken = mechanisms.find((mechanism) => mechanism.events && mechanism.level === "broken")
    if (working && broken && MECHANISM_META[working.kind] && MECHANISM_META[broken.kind]) {
        return `Events still get through by ${MECHANISM_META[working.kind].label.toLowerCase()}, but the ${MECHANISM_META[broken.kind].label.toLowerCase()} is broken: one more failure cuts this flow.`
    }
    return "Events still get through, but one of the ways they travel is down: one more failure cuts this flow."
}

// The grey line under a finding's title; `agoText(timestamp)` formats a relative time
export function findingMeta(index, finding, agoText) {
    if (finding.kind === "cutoff") {
        const count = (finding.targets || []).length
        return `${plural(count, "server")} cut off` + (finding.since ? ` · since ${agoText(finding.since)}` : "")
    }
    const holders = (finding.holders || []).map((holder) => nodeLabel(index, holder.node))
    return "Sharing group gap" + (holders.length ? ` · ${holders.join(", ")}` : "")
}

function escapeRegExp(text) {
    return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
}

// A title cut around the server names it holds: [{ text, name }], so that a name can be kept on one line ("energy-012"
// is not broken at its hyphen). Longer names are tried first, so that "misp-1" does not cut "misp-10" in two
export function nameParts(title, names) {
    const text = String(title || "")
    const held = [...new Set((names || []).filter((name) => name && text.includes(name)))]
        .sort((a, b) => b.length - a.length)
    if (!held.length) {
        return [{ text, name: false }]
    }
    const pattern = new RegExp(held.map(escapeRegExp).join("|"), "g")
    const parts = []
    let last = 0
    for (const match of text.matchAll(pattern)) {
        if (match.index > last) {
            parts.push({ text: text.slice(last, match.index), name: false })
        }
        parts.push({ text: match[0], name: true })
        last = match.index + match[0].length
    }
    if (last < text.length) {
        parts.push({ text: text.slice(last), name: false })
    }
    return parts
}
