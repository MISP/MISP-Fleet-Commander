<template>
    <section :class="['boundary-summary', { loading }]" aria-label="Boundary" :aria-busy="loading ? 'true' : 'false'">
        <div class="head">
            <div class="headline">What crosses the edge of what you manage</div>
            <p class="muted-note">Servers you manage: this fleet and your other fleets. Information only: nothing here is an issue.</p>
        </div>

        <div v-if="error" class="callout c-broken" role="alert">
            <i class="fas fa-exclamation-circle" aria-hidden="true"></i>
            <div>Could not read what crosses the edge: {{ error }}</div>
        </div>
        <p v-else-if="!view" class="pad muted-note">{{ loading ? "Reading what crosses the edge…" : "Nothing to show yet." }}</p>
        <p v-else-if="view.counts.peers === 0 && !view.offMap.length" class="pad muted-note">
            Nothing crosses: every server here only talks to servers you manage.
        </p>

        <template v-else-if="view">
            <div class="counts">
                <div class="count-line"><b>{{ counts.peers }}</b> {{ counts.peers === 1 ? "outside peer" : "outside peers" }}</div>
                <div class="count-line">
                    <i class="fas fa-arrow-up c-out" aria-hidden="true"></i>
                    Receiving your data: <b>{{ counts.receiving }}</b>
                    <template v-if="counts.receiving > 0 && counts.open > 0">
                        (of which
                        <button type="button" :class="['short', { on: filter === 'open' }]" :aria-pressed="filter === 'open' ? 'true' : 'false'" @click="shortcut('open')">
                            {{ counts.open }} unfiltered
                        </button>)
                    </template>
                    <span v-else-if="counts.receiving > 0" class="muted"> (all through filters)</span>
                </div>
                <div class="count-line">
                    <i class="fas fa-arrow-down c-in" aria-hidden="true"></i>
                    Sending you data: <b>{{ counts.sending }}</b>
                </div>
                <div v-if="counts.syncOnly > 0" class="count-line">
                    <i class="fas fa-building c-org" aria-hidden="true"></i>
                    <b>{{ counts.syncOnly }}</b> {{ counts.syncOnly === 1 ? "organisation reaches" : "organisations reach" }} you only
                    <button type="button" :class="['short', { on: filter === 'sync' }]" :aria-pressed="filter === 'sync' ? 'true' : 'false'" @click="shortcut('sync')">
                        through sync users
                    </button>
                </div>
                <div class="count-line muted">Border servers: <b>{{ counts.borders }}</b> of {{ counts.servers }} {{ counts.servers === 1 ? "server" : "servers" }} of this fleet</div>
            </div>

            <div class="filter-row">
                <div class="segments" role="group" aria-label="Show">
                    <button
                        v-for="item in SEGMENTS"
                        :key="item"
                        type="button"
                        :class="['segment', { on: filter === item }]"
                        :aria-pressed="filter === item ? 'true' : 'false'"
                        @click="$emit('filter', item)"
                    >{{ FILTERS[item] }} <span class="seg-count">{{ counts.byFilter[item] }}</span></button>
                </div>
                <button
                    v-if="filter === 'open' || filter === 'sync'"
                    type="button"
                    class="active-chip"
                    :aria-label="`Remove the ${FILTERS[filter]} filter`"
                    @click="$emit('filter', 'all')"
                >{{ FILTERS[filter] }} <i class="fas fa-times" aria-hidden="true"></i></button>
            </div>

            <section v-if="view.highlights.length" class="block worth" aria-label="Worth knowing">
                <div class="block-head"><span class="block-title">Worth knowing</span><span class="count">{{ view.highlights.length }}</span></div>
                <button v-for="item in view.highlights" :key="item.id" type="button" class="note-row" @click="$emit('select', item.borders.length > 1 ? item.peer : item.edge)">
                    <i class="fas fa-info-circle lead" aria-hidden="true"></i>
                    <span class="grow">
                        <b class="note-title">{{ item.title }}</b>
                        <small class="note-detail">{{ item.detail }}</small>
                    </span>
                </button>
            </section>

            <section class="block" aria-label="Outside peers">
                <div class="block-head"><span class="block-title">Outside peers</span><span class="count">{{ peers.length }}</span></div>
                <p v-if="!peers.length" class="empty">No peer matches this filter.</p>
                <button v-for="peer in shownPeers" :key="peer.key" type="button" class="row peer" @click="$emit('select', peer.key)">
                    <i :class="['fas', KIND_ICON[peer.kind] || KIND_ICON.external, 'lead']" aria-hidden="true"></i>
                    <span class="grow">
                        <b class="name" :title="peer.label">{{ peer.label }}</b>
                        <small v-if="peer.borders.length" class="via" :title="viaText(peer, true)">{{ viaText(peer, false) }}</small>
                    </span>
                    <span class="tags">
                        <span v-if="peer.receives" class="tag t-receives">receives<small>{{ peer.open ? "unfiltered" : "filtered" }}</small></span>
                        <span v-if="peer.sends" class="tag t-sends">sends</span>
                        <span v-if="peer.viaSync" class="tag t-sync">sync user</span>
                        <span v-if="peer.broken" class="tag t-broken">broken</span>
                    </span>
                </button>
                <button v-if="peers.length > LIST_LIMIT" type="button" class="more" @click="allPeers = !allPeers">
                    {{ allPeers ? "Show fewer" : `Show all ${peers.length}` }}
                </button>
            </section>

            <section v-if="view.offMap.length" class="block" aria-label="Also through your other fleets">
                <div class="block-head"><span class="block-title">Also through your other fleets</span></div>
                <button
                    v-for="entry in view.offMap"
                    :key="`${entry.fleet_id}:${entry.node}`"
                    type="button"
                    class="row off-row"
                    :title="offText(entry)"
                    :aria-label="`Open fleet ${entry.fleet_name}: ${offText(entry)}`"
                    @click="$emit('switch-fleet', entry.fleet_id)"
                >
                    <i class="fas fa-project-diagram lead" aria-hidden="true"></i>
                    <span class="grow off-text">{{ offText(entry) }}</span>
                    <i class="fas fa-arrow-right go" aria-hidden="true"></i>
                </button>
            </section>
        </template>
    </section>
</template>

<script>
import { indexTopology } from "../map/mapModel"
import { FILTERS, peersMatching } from "../map/boundaryModel"
import { KIND_ICON, nodeLabel, plural } from "./panelHelpers"

const LIST_LIMIT = 8
const BORDER_LIMIT = 2
const SEGMENTS = ["all", "out", "in"]

export default {
    name: "PanelBoundarySummary",
    props: {
        topology: { type: Object, required: true },
        view: { type: Object, default: null },
        filter: { type: String, default: "all" },
        loading: { type: Boolean, default: false },
        error: { type: String, default: "" },
    },
    data() {
        return { FILTERS, KIND_ICON, SEGMENTS, LIST_LIMIT, allPeers: false }
    },
    computed: {
        index() {
            return indexTopology(this.topology)
        },
        counts() {
            return this.view.counts
        },
        peers() {
            return peersMatching(this.view, this.filter)
        },
        shownPeers() {
            return this.allPeers ? this.peers : this.peers.slice(0, LIST_LIMIT)
        },
    },
    methods: {
        // Clicking the active shortcut goes back to the full list
        shortcut(value) {
            this.$emit("filter", this.filter === value ? "all" : value)
        },
        viaText(peer, all) {
            const names = peer.borders.map((key) => nodeLabel(this.index, key))
            if (all || names.length <= BORDER_LIMIT) {
                return `via ${names.join(", ")}`
            }
            return `via ${names.slice(0, BORDER_LIMIT).join(", ")} +${names.length - BORDER_LIMIT}`
        },
        offText(entry) {
            // The server is not on this map: its label is only known when the topology still lists it
            const server = this.index.nodes.has(entry.node) ? nodeLabel(this.index, entry.node) : entry.label || "A server"
            return `${server} · ${entry.fleet_name}: ${entry.out} out, ${entry.in} in, ${plural(entry.peers, "peer")}`
        },
    },
}
</script>

<style scoped>
.boundary-summary { font-size: 0.875rem; color: #212529; transition: opacity 150ms; }
.boundary-summary.loading { opacity: .55; pointer-events: none; }
.head { padding: 12px 16px; }
.headline { font-size: 1rem; font-weight: 600; color: #003a5a; line-height: 1.3; }
.muted-note { margin: 4px 0 0; font-size: 0.75rem; color: #6c757d; line-height: 1.4; }
.pad { padding: 0 16px 12px; }
.muted { color: #6c757d; }

.counts { padding: 0 16px 8px; }
.count-line { margin-top: 4px; font-size: 0.8125rem; line-height: 1.4; }
.count-line b { color: #29235c; font-weight: 600; font-variant-numeric: tabular-nums; }
.count-line i { width: 14px; text-align: center; margin-right: 4px; font-size: .75rem; }
.c-out { color: #29235c; }
.c-in { color: #30a1db; }
.c-org { color: #2c649d; }
.short { display: inline; border: 0; border-radius: 3px; background: transparent; padding: 0 2px; color: #1d71b8; font: inherit; font-weight: 600; cursor: pointer; text-decoration: underline dotted; text-underline-offset: 2px; transition: background-color 150ms; }
.short:hover { background: #e8f1f9; }
.short:focus-visible { outline: 2px solid #30a1db; outline-offset: 1px; }
.short.on { background: #29235c; color: #fff; text-decoration: none; }

.filter-row { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; padding: 4px 16px 12px; }
.segments { display: inline-flex; border: 1px solid #c3d8ec; border-radius: 6px; overflow: hidden; }
.segment { border: 0; border-left: 1px solid #c3d8ec; background: #fff; padding: 2px 12px; font-family: inherit; font-size: 0.75rem; color: #1d71b8; cursor: pointer; transition: background-color 150ms; }
.segment:first-child { border-left: 0; }
.segment:hover { background: #e8f1f9; }
.segment:focus-visible { outline: 2px solid #30a1db; outline-offset: -2px; }
.segment.on { background: #1d71b8; color: #fff; font-weight: 600; }
.seg-count { margin-left: 2px; font-size: 0.6875rem; opacity: .75; font-variant-numeric: tabular-nums; }
.active-chip { display: inline-flex; align-items: center; gap: 4px; border: 1px solid #29235c; border-radius: 10px; background: #e4e2f0; color: #29235c; padding: 0 8px; line-height: 18px; font-family: inherit; font-size: 0.75rem; font-weight: 600; cursor: pointer; transition: background-color 150ms; }
.active-chip:hover { background: #d3d0e6; }
.active-chip:focus-visible { outline: 2px solid #30a1db; outline-offset: 1px; }
.active-chip i { font-size: .625rem; }

.callout { display: flex; gap: 12px; margin: 0 16px 12px; padding: 8px 12px; border-radius: 4px; border-left: 3px solid; font-size: 0.8125rem; line-height: 1.45; }
.callout > i { margin-top: 3px; width: 14px; text-align: center; }
.c-broken { background: #fdecee; border-color: #dc3545; color: #6b1b24; }
.c-broken > i { color: #dc3545; }

.block { border-top: 8px solid #f4f5f7; }
.block-head { display: flex; align-items: center; gap: 8px; padding: 8px 16px; }
.block-title { font-size: 0.6875rem; text-transform: uppercase; letter-spacing: .05em; font-weight: 600; color: #6c757d; }
.count { font-size: 0.6875rem; font-weight: 600; background: #1d71b8; color: #fff; border-radius: 9px; padding: 0 6px; min-width: 18px; text-align: center; }
.empty { margin: 0; padding: 4px 16px 12px; font-size: 0.75rem; color: #6c757d; }

.worth .note-row { display: flex; align-items: flex-start; gap: 8px; width: 100%; padding: 8px 16px; border: 0; border-top: 1px solid #dbe7f3; background: #f2f7fb; text-align: left; cursor: pointer; font-family: inherit; font-size: 0.8125rem; color: #1d3f5c; transition: background-color 150ms; }
.worth .note-row:hover { background: #e6f0f8; }
.worth .note-row:focus-visible { outline: 2px solid #30a1db; outline-offset: -2px; }
.worth .lead { margin-top: 2px; color: #1d71b8; }
.note-title { display: block; font-weight: 600; color: #003a5a; line-height: 1.35; }
.note-detail { display: block; margin-top: 2px; font-size: 0.75rem; color: #495057; line-height: 1.35; }

/* `row` is also Bootstrap's grid row: its negative margins and wrapping are undone */
.row { display: flex; flex-wrap: nowrap; align-items: center; gap: 8px; width: 100%; margin: 0; padding: 8px 16px; border: 0; border-top: 1px solid var(--health-rule, #e3e6ea); background: transparent; text-align: left; cursor: pointer; font-family: inherit; font-size: 0.8125rem; color: #212529; transition: background-color 150ms; }
.row:hover { background: var(--health-focus-bg, #f4f8fc); }
.row:focus-visible { outline: 2px solid #30a1db; outline-offset: -2px; }
.grow { flex: 1; min-width: 0; }
.lead { flex: 0 0 16px; width: 16px; text-align: center; font-size: .75rem; color: #2c649d; }
.go { color: #ced4da; font-size: .625rem; transition: transform 150ms, color 150ms; }
.row:hover .go { color: #1d71b8; transform: translateX(2px); }

.name { display: block; font-weight: 600; color: #003a5a; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.via { display: block; margin-top: 2px; font-size: 0.75rem; color: #6c757d; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tags { flex: 0 1 auto; display: flex; flex-wrap: wrap; justify-content: flex-end; align-items: center; gap: 3px; max-width: 172px; }
.tag { display: inline-flex; align-items: baseline; gap: 4px; font-size: 0.6875rem; font-weight: 600; border-radius: 9px; padding: 0 8px; line-height: 18px; white-space: nowrap; }
.tag small { font-size: 0.625rem; font-weight: 400; }
.t-receives { background: #e4e2f0; color: #29235c; }
.t-sends { background: #d9eefa; color: #144f80; }
.t-sync { background: #fff; color: #2c649d; box-shadow: inset 0 0 0 1px #2c649d; }
.t-broken { background: #fbe3e6; color: #a5202e; }

.off-text { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.more { display: block; width: 100%; border: 0; border-top: 1px solid var(--health-rule, #e3e6ea); background: transparent; padding: 4px 16px; text-align: left; font-size: 0.75rem; font-weight: 600; color: #1d71b8; cursor: pointer; font-family: inherit; }
.more:hover { text-decoration: underline; background: var(--health-focus-bg, #f4f8fc); }
.more:focus-visible { outline: 2px solid #30a1db; outline-offset: -2px; }
</style>
