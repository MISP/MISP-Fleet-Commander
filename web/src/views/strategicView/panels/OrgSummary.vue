<template>
    <section :class="['org-summary', { loading }]" aria-label="Organisations" :aria-busy="loading ? 'true' : 'false'">
        <div class="head">
            <div class="headline">Organisations your servers don't agree on</div>
            <p class="muted-note">MISP matches organisations by UUID. Compared between the servers of this fleet, from their latest listing of organisations.</p>
        </div>

        <div v-if="error" class="callout c-broken" role="alert">
            <i class="fas fa-exclamation-circle" aria-hidden="true"></i>
            <div>Could not compare the organisations: {{ error }}</div>
        </div>
        <p v-else-if="!view" class="pad muted-note">{{ loading ? "Comparing the organisations…" : "Nothing to show yet." }}</p>

        <template v-else>
            <p v-if="counts.compared < 2" class="pad text">
                Fewer than two servers of this fleet listed their organisations in the last two days: there is nothing to compare yet. A full refresh of a server lists them.
            </p>
            <p v-else-if="!view.conflicts.length" class="pad text agree">
                <i class="fas fa-check-circle" aria-hidden="true"></i>
                The {{ counts.compared }} compared servers agree on every organisation.
            </p>

            <template v-else>
                <div class="counts">
                    <div class="count-line">
                        <b>{{ counts.conflicts }}</b> {{ counts.conflicts === 1 ? "organisation doesn't" : "organisations don't" }} line up across
                        {{ plural(counts.compared, "compared server") }}
                    </div>
                    <div v-if="counts.copies" class="count-line">
                        <i class="fas fa-clone c-warn" aria-hidden="true"></i>
                        <b>{{ counts.copies }}</b> {{ counts.copies === 1 ? "server holds" : "servers hold" }} the same organisation twice
                    </div>
                    <div v-if="counts.carried" class="count-line">
                        <i class="fas fa-long-arrow-alt-right c-warn" aria-hidden="true"></i>
                        <b>{{ counts.carried }}</b> {{ counts.carried === 1 ? "flow brings" : "flows bring" }} one where its name has another UUID
                    </div>
                </div>

                <div class="filter-row">
                    <div class="segments" role="group" aria-label="Show">
                        <button
                            v-for="item in SEGMENTS"
                            :key="item"
                            type="button"
                            :class="['segment', { on: filter === item }]"
                            :aria-pressed="filter === item ? 'true' : 'false'"
                            :title="SEGMENT_TITLES[item]"
                            @click="$emit('filter', item)"
                        >{{ FILTERS[item] }} <span class="seg-count">{{ counts.byFilter[item] }}</span></button>
                    </div>
                </div>

                <section class="block" aria-label="Conflicts">
                    <div class="block-head"><span class="block-title">Conflicts</span><span class="count">{{ conflicts.length }}</span></div>
                    <p v-if="!conflicts.length" class="empty">No conflict of this kind.</p>
                    <button
                        v-for="conflict in shownConflicts"
                        :key="conflict.id"
                        type="button"
                        class="row"
                        :aria-label="`${conflict.name}: ${conflictFacts(conflict).join(', ')}`"
                        @click="$emit('pick', conflict.id)"
                    >
                        <i :class="['fas', conflict.kind === 'uuid' ? 'fa-fingerprint c-warn' : 'fa-signature', 'lead']" aria-hidden="true"></i>
                        <span class="grow">
                            <b class="name" :title="conflict.names.join(' / ')">{{ conflict.name }}</b>
                            <small class="via" :title="conflictFacts(conflict).join(' · ')">{{ conflictFacts(conflict).join(" · ") }}</small>
                        </span>
                        <span class="tags">
                            <span v-if="conflict.copies.length" class="tag t-copy" title="A server holds it twice">copy</span>
                            <span v-if="conflict.edges.length" class="tag t-synced" title="Sync brings it where its name has another UUID">synced</span>
                            <span v-if="conflict.kind === 'name'" class="tag t-name" title="One UUID under several names: sync is not affected">name only</span>
                        </span>
                        <i class="fas fa-chevron-right go" aria-hidden="true"></i>
                    </button>
                    <button v-if="conflicts.length > LIST_LIMIT" type="button" class="more" @click="allConflicts = !allConflicts">
                        {{ allConflicts ? "Show fewer" : `Show all ${conflicts.length}` }}
                    </button>
                </section>
            </template>

            <section v-if="notCompared.length" class="block" aria-label="Not compared">
                <div class="block-head"><span class="block-title">Not compared</span><span class="count count-muted">{{ notCompared.length }}</span></div>
                <p class="empty">No listing of their organisations in the last two days. A full refresh lists them.</p>
                <button v-for="key in shownNotCompared" :key="key" type="button" class="row" @click="$emit('select', key)">
                    <i class="fas fa-server lead muted" aria-hidden="true"></i>
                    <span class="grow name plain" :title="label(key)">{{ label(key) }}</span>
                    <i class="fas fa-chevron-right go" aria-hidden="true"></i>
                </button>
                <button v-if="notCompared.length > LIST_LIMIT" type="button" class="more" @click="allNotCompared = !allNotCompared">
                    {{ allNotCompared ? "Show fewer" : `Show all ${notCompared.length}` }}
                </button>
            </section>
        </template>
    </section>
</template>

<script>
import { indexTopology } from "../map/mapModel"
import { FILTERS, conflictFacts, conflictsMatching } from "../map/orgModel"
import { compareLabels } from "../map/flowModel"
import { nodeLabel, plural } from "./panelHelpers"

const LIST_LIMIT = 8
const SEGMENTS = ["all", "uuid", "name"]
const SEGMENT_TITLES = {
    all: "Every conflict",
    uuid: "One name under several UUIDs: sync makes copies",
    name: "One UUID under several names: sync is not affected",
}

export default {
    name: "PanelOrgSummary",
    props: {
        topology: { type: Object, required: true },
        view: { type: Object, default: null },
        filter: { type: String, default: "all" },
        loading: { type: Boolean, default: false },
        error: { type: String, default: "" },
    },
    data() {
        return { FILTERS, SEGMENTS, SEGMENT_TITLES, LIST_LIMIT, allConflicts: false, allNotCompared: false }
    },
    computed: {
        index() {
            return indexTopology(this.topology)
        },
        counts() {
            return this.view.counts
        },
        conflicts() {
            return conflictsMatching(this.view, this.filter)
        },
        shownConflicts() {
            return this.allConflicts ? this.conflicts : this.conflicts.slice(0, LIST_LIMIT)
        },
        notCompared() {
            return [...this.view.notCompared].sort((a, b) => compareLabels(this.label(a), this.label(b)))
        },
        shownNotCompared() {
            return this.allNotCompared ? this.notCompared : this.notCompared.slice(0, LIST_LIMIT)
        },
    },
    methods: {
        conflictFacts,
        plural,
        label(key) {
            return nodeLabel(this.index, key)
        },
    },
}
</script>

<style scoped>
.org-summary { font-size: 0.875rem; color: #212529; transition: opacity 150ms; }
.org-summary.loading { opacity: .55; pointer-events: none; }
.head { padding: 12px 16px; }
.headline { font-size: 1rem; font-weight: 600; color: #003a5a; line-height: 1.3; }
.muted-note { margin: 4px 0 0; font-size: 0.75rem; color: #6c757d; line-height: 1.4; }
.pad { padding: 0 16px 12px; }
.text { margin: 0; font-size: 0.8125rem; line-height: 1.45; }
.agree i { color: #2c649d; margin-right: 4px; }
.muted { color: #6c757d; }

.counts { padding: 0 16px 8px; }
.count-line { margin-top: 4px; font-size: 0.8125rem; line-height: 1.4; }
.count-line b { color: #29235c; font-weight: 600; font-variant-numeric: tabular-nums; }
.count-line i { width: 14px; text-align: center; margin-right: 4px; font-size: .75rem; }
.c-warn { color: #b57d00; }

.filter-row { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; padding: 4px 16px 12px; }
.segments { display: inline-flex; border: 1px solid #c3d8ec; border-radius: 6px; overflow: hidden; }
.segment { border: 0; border-left: 1px solid #c3d8ec; background: #fff; padding: 2px 12px; font-family: inherit; font-size: 0.75rem; color: #1d71b8; cursor: pointer; transition: background-color 150ms; }
.segment:first-child { border-left: 0; }
.segment:hover { background: #e8f1f9; }
.segment:focus-visible { outline: 2px solid #30a1db; outline-offset: -2px; }
.segment.on { background: #1d71b8; color: #fff; font-weight: 600; }
.seg-count { margin-left: 2px; font-size: 0.6875rem; opacity: .75; font-variant-numeric: tabular-nums; }

.callout { display: flex; gap: 12px; margin: 0 16px 12px; padding: 8px 12px; border-radius: 4px; border-left: 3px solid; font-size: 0.8125rem; line-height: 1.45; }
.callout > i { margin-top: 3px; width: 14px; text-align: center; }
.c-broken { background: #fdecee; border-color: #dc3545; color: #6b1b24; }
.c-broken > i { color: #dc3545; }

.block { border-top: 8px solid #f4f5f7; }
.block-head { display: flex; align-items: center; gap: 8px; padding: 8px 16px; }
.block-title { font-size: 0.6875rem; text-transform: uppercase; letter-spacing: .05em; font-weight: 600; color: #6c757d; }
.count { font-size: 0.6875rem; font-weight: 600; background: #1d71b8; color: #fff; border-radius: 9px; padding: 0 6px; min-width: 18px; text-align: center; }
.count-muted { background: #9d9d9c; }
.empty { margin: 0; padding: 4px 16px 12px; font-size: 0.75rem; color: #6c757d; }

/* `row` is also Bootstrap's grid row: its negative margins and wrapping are undone */
.row { display: flex; flex-wrap: nowrap; align-items: center; gap: 8px; width: 100%; margin: 0; padding: 8px 16px; border: 0; border-top: 1px solid var(--health-rule, #e3e6ea); background: transparent; text-align: left; cursor: pointer; font-family: inherit; font-size: 0.8125rem; color: #212529; transition: background-color 150ms; }
.row:hover { background: var(--health-focus-bg, #f4f8fc); }
.row:focus-visible { outline: 2px solid #30a1db; outline-offset: -2px; }
.grow { flex: 1; min-width: 0; }
.lead { flex: 0 0 16px; width: 16px; text-align: center; font-size: .75rem; color: #2c649d; }
.lead.c-warn { color: #b57d00; }
.go { color: #ced4da; font-size: .625rem; transition: transform 150ms, color 150ms; }
.row:hover .go { color: #1d71b8; transform: translateX(2px); }

.name { display: block; font-weight: 600; color: #003a5a; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.name.plain { font-weight: 400; color: #212529; }
.via { display: block; margin-top: 2px; font-size: 0.75rem; color: #6c757d; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tags { flex: 0 1 auto; display: flex; flex-wrap: wrap; justify-content: flex-end; align-items: center; gap: 3px; max-width: 150px; }
.tag { display: inline-flex; align-items: baseline; font-size: 0.6875rem; font-weight: 600; border-radius: 9px; padding: 0 8px; line-height: 18px; white-space: nowrap; }
.t-copy { background: #fdf0d5; color: #7a5200; }
.t-synced { background: #fff; color: #7a5200; box-shadow: inset 0 0 0 1px #e09a00; }
.t-name { background: #eef0f2; color: #495057; }

.more { display: block; width: 100%; border: 0; border-top: 1px solid var(--health-rule, #e3e6ea); background: transparent; padding: 4px 16px; text-align: left; font-size: 0.75rem; font-weight: 600; color: #1d71b8; cursor: pointer; font-family: inherit; }
.more:hover { text-decoration: underline; background: var(--health-focus-bg, #f4f8fc); }
.more:focus-visible { outline: 2px solid #30a1db; outline-offset: -2px; }
</style>
