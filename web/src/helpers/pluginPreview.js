// A plugin's preview: what its action would do on each server, before it runs (`POST /plugins/preview/<id>`).
// Answer: `{servers: [{server_id, name, change: [item], unchanged: [item], impossible: [item], error?}]}`, where an
// item is `{key, label, detail, optional?, flag?, action?}`. Changes are picked by default, except the optional ones
// (a sync account, say), which the user ticks one by one. The run targets the servers with a change picked, and
// carries the picks as `preview_selection`.

export function plural(count, noun, nouns) {
    return `${count} ${count === 1 ? noun : (nouns || `${noun}s`)}`
}

// Server id → the keys of the changes picked on it
export function defaultSelection(preview) {
    const selection = {}
    for (const entry of (preview && preview.servers) || []) {
        selection[entry.server_id] = (entry.change || []).filter(item => !item.optional).map(item => item.key)
    }
    return selection
}

export function isPicked(selection, serverId, key) {
    return ((selection && selection[serverId]) || []).includes(key)
}

// A new selection with `key` picked (or not) on `serverId`
export function withPick(selection, serverId, key, picked) {
    const keys = ((selection && selection[serverId]) || []).filter(other => other !== key)
    if (picked) {
        keys.push(key)
    }
    return { ...(selection || {}), [serverId]: keys }
}

// The servers the run targets, in the preview's order
export function targetIds(preview, selection) {
    return ((preview && preview.servers) || [])
        .filter(entry => !entry.error && ((selection && selection[entry.server_id]) || []).length > 0)
        .map(entry => entry.server_id)
}

// The selection as the job carries it: only the targeted servers
export function selectionPayload(preview, selection) {
    const payload = {}
    for (const serverId of targetIds(preview, selection)) {
        payload[serverId] = [...selection[serverId]]
    }
    return payload
}

// Servers with changes, servers with nothing to change, servers that could not be previewed
export function groups(preview) {
    const changing = [], nothing = [], failed = []
    for (const entry of (preview && preview.servers) || []) {
        if (entry.error) {
            failed.push(entry)
        } else if ((entry.change || []).length > 0) {
            changing.push(entry)
        } else {
            nothing.push(entry)
        }
    }
    return { changing, nothing, failed }
}

// What a server with nothing to change shows, in a few words
export function nothingText(entry) {
    const unchanged = (entry.unchanged || []).length
    const impossible = (entry.impossible || []).length
    const parts = []
    if (unchanged) {
        parts.push(`${unchanged} already as asked`)
    }
    if (impossible) {
        parts.push(`${impossible} not possible here`)
    }
    return parts.length ? parts.join(" · ") : "nothing found"
}

// Same form and servers ⇔ same key, whatever the order the form's fields were set in
export function previewKey(formData, serverIds) {
    const sorted = {}
    for (const name of Object.keys(formData || {}).sort()) {
        sorted[name] = formData[name]
    }
    return JSON.stringify({ form: sorted, servers: [...(serverIds || [])].sort((a, b) => a - b) })
}
