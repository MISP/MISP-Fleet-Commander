// Pinned servers stay at the top of the fleet's table, whatever it is sorted on

export function isPinned(server) {
    return Boolean(server && server.pinned)
}

// The servers with the pinned ones first, each group in its given order
export function pinnedFirst(servers) {
    return servers.filter(isPinned).concat(servers.filter(server => !isPinned(server)))
}

// A `sort-compare` for b-table: a pinned row comes before an unpinned one in both directions. b-table reverses what
// this returns when sorting descending, so the answer is reversed first. Rows that are both pinned or both not are
// left to b-table's own comparison (null)
export function pinnedSortCompare(a, b, key, sortDesc) {
    const aPinned = isPinned(a)
    if (aPinned === isPinned(b)) {
        return null
    }
    const pinnedFirstOrder = aPinned ? -1 : 1
    return sortDesc ? -pinnedFirstOrder : pinnedFirstOrder
}
