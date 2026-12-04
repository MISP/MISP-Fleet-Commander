<template>
    <section :class="['flow-result', { loading }]" aria-label="Flow result" :aria-busy="loading ? 'true' : 'false'">
        <div class="head">
            <div class="headline">
                Reaches <b>{{ counts.reached }}</b> of {{ counts.servers }} {{ counts.servers === 1 ? "server" : "servers" }}
                <span v-if="counts.maybe > 0" class="plus-maybe">+ {{ counts.maybe }} maybe</span>
            </div>
            <p v-if="counts.servers === 0" class="muted-note">No other server is on the map: there is nowhere for the event to go.</p>
            <template v-else>
                <ul class="chips">
                    <li class="chip"><b>{{ counts.reached }}</b><span class="chip-label"><span class="dot d-reached"></span>Reached</span></li>
                    <li class="chip"><b>{{ counts.maybe }}</b><span class="chip-label"><span class="dot d-maybe"></span>Maybe</span></li>
                    <li v-if="showCutOff" class="chip chip-cut"><b>{{ counts.cut_off }}</b><span class="chip-label"><span class="dot d-cut"></span>Cut off now</span></li>
                    <li class="chip"><b>{{ counts.unreached }}</b><span class="chip-label"><span class="dot d-none"></span>Not reached</span></li>
                </ul>
                <div v-if="counts.immediate + counts.next_pull > 0" class="timing">
                    <i class="fas fa-bolt" aria-hidden="true"></i> {{ counts.immediate }} immediately
                    <span class="sep">·</span>
                    <i class="far fa-clock" aria-hidden="true"></i> {{ counts.next_pull }} at the next pull
                </div>
                <div v-if="counts.orgs > 0" class="timing">
                    <i class="fas fa-building" aria-hidden="true"></i>
                    {{ counts.orgsReached }} of {{ counts.orgs }} {{ counts.orgs === 1 ? "organisation" : "organisations" }} syncing through a sync user may get it
                </div>
            </template>
        </div>

        <div v-if="query && query.mode === 'health' && counts.cut_off > 0" class="callout c-broken">
            <i class="fas fa-unlink" aria-hidden="true"></i>
            <div>
                <b>{{ counts.cut_off }} more {{ counts.cut_off === 1 ? "server" : "servers" }} with every link working</b>: broken links or servers that won't forward cut them off now.
                <button type="button" class="link-btn" @click="$emit('mode', 'config')">See it as configured</button>
            </div>
        </div>
        <div v-else-if="query && query.mode === 'config'" class="callout c-info">
            <i class="fas fa-info-circle" aria-hidden="true"></i>
            <div>
                Every link counted as working: what the configuration allows.
                <button type="button" class="link-btn" @click="$emit('mode', 'health')">See links as they are now</button>
            </div>
        </div>

        <div v-if="view.offMap.length" class="off-map">
            <button
                v-for="fleet in view.offMap"
                :key="fleet.fleet_id"
                type="button"
                class="row off-row"
                :aria-label="`Open fleet ${fleet.name}`"
                @click="$emit('switch-fleet', fleet.fleet_id)"
            >
                <i class="fas fa-project-diagram lead" aria-hidden="true"></i>
                <span class="grow">+{{ fleet.reached + fleet.maybe }} in fleet <b>{{ fleet.name }}</b><template v-if="fleet.maybe > 0"> ({{ fleet.maybe }} maybe)</template></span>
                <i class="fas fa-arrow-right go" aria-hidden="true"></i>
            </button>
        </div>

        <div v-if="gaps.length" class="callout c-degraded gaps">
            <i class="fas fa-user-slash" aria-hidden="true"></i>
            <div>
                <b>"{{ gaps[0].sharing_group.name }}" lists {{ gaps.length === 1 ? "a server" : `${gaps.length} servers` }} its events don't get to</b>
                <div class="gap-targets">
                    <button
                        v-for="gap in gaps"
                        :key="gap.id || gap.target"
                        type="button"
                        class="gap-target"
                        :title="gap.title"
                        @click="$emit('select', gap.target)"
                    >{{ label(gap.target) }}</button>
                </div>
            </div>
        </div>

        <section v-if="view.frontier.length" class="block" aria-label="Where it stops">
            <div class="block-head">
                <span class="block-title">Where it stops</span>
                <span class="count">{{ view.frontier.length }}</span>
            </div>
            <button v-for="stop in shownStops" :key="stop.edge.id" type="button" class="row stop" @click="$emit('select', stop.edge.id)">
                <i :class="['fas', stop.health ? 'fa-unlink s-health' : 'fa-filter s-rule', 'lead']" aria-hidden="true"></i>
                <span class="grow">
                    <b class="ends">{{ label(stop.edge.from) }} <i class="fas fa-long-arrow-alt-right" aria-hidden="true"></i> {{ label(stop.edge.to) }}</b>
                    <small class="reason" :title="stopText(stop)">{{ stopText(stop) }}</small>
                </span>
            </button>
            <button v-if="view.frontier.length > STOP_LIMIT" type="button" class="more" @click="allStops = !allStops">
                {{ allStops ? "Show fewer" : `Show all ${view.frontier.length}` }}
            </button>
        </section>

        <section v-for="group in groups" :key="group.status" class="block" :aria-label="group.title">
            <button type="button" class="block-head toggle" :aria-expanded="isOpen(group) ? 'true' : 'false'" @click="toggle(group)">
                <i :class="['fas', 'fa-chevron-right', 'chev', { flipped: isOpen(group) }]" aria-hidden="true"></i>
                <span class="block-title">{{ group.title }}</span>
                <span class="count" :class="`count-${group.status}`">{{ group.rows.length }}</span>
            </button>
            <template v-if="isOpen(group)">
                <button v-for="row in visibleRows(group)" :key="row.key" type="button" class="row server" @click="$emit('select', row.key)">
                    <span :class="['dot', `d-${row.status}`]"></span>
                    <span class="grow name" :title="row.label">{{ row.label }}<span v-if="row.node.kind === 'sync_org'" class="tag">org</span></span>
                    <span v-if="row.hops !== undefined" class="hops">{{ row.hops }} {{ row.hops === 1 ? "hop" : "hops" }}</span>
                    <i
                        v-if="row.timing === 'immediate'"
                        class="fas fa-bolt timing-icon"
                        title="Immediately"
                        aria-label="Immediately"
                    ></i>
                    <i
                        v-else-if="row.timing === 'next_pull'"
                        class="far fa-clock timing-icon"
                        title="At the next pull"
                        aria-label="At the next pull"
                    ></i>
                </button>
                <button v-if="group.rows.length > LIST_LIMIT" type="button" class="more" @click="toggleAll(group)">
                    {{ expanded[group.status] ? "Show fewer" : `Show all ${group.rows.length}` }}
                </button>
            </template>
        </section>
    </section>
</template>

<script>
import { indexTopology } from "../map/mapModel"
import { flowCounts, flowNodeList, groupGaps } from "../map/flowModel"
import { MECHANISM_META, nodeLabel } from "./panelHelpers"

const STOP_LIMIT = 6
const LIST_LIMIT = 8

export default {
    name: "PanelFlowResult",
    props: {
        topology: { type: Object, required: true },
        view: { type: Object, required: true },
        query: { type: Object, default: null },
        loading: { type: Boolean, default: false },
    },
    data() {
        return {
            STOP_LIMIT,
            LIST_LIMIT,
            allStops: false,
            // group status -> true/false once the user opened or closed it
            opened: {},
            expanded: {},
        }
    },
    computed: {
        index() {
            return indexTopology(this.topology)
        },
        counts() {
            return flowCounts(this.view, this.topology)
        },
        showCutOff() {
            return this.counts.cut_off > 0
        },
        gaps() {
            return groupGaps(this.topology, this.query)
        },
        shownStops() {
            return this.allStops ? this.view.frontier : this.view.frontier.slice(0, STOP_LIMIT)
        },
        groups() {
            const lists = flowNodeList(this.view, this.topology, this.index)
            const titles = { reached: "Reached", maybe: "May be reached", cut_off: "Cut off now", unreached: "Not reached" }
            return ["reached", "maybe", "cut_off", "unreached"]
                .map((status) => ({ status, title: titles[status], rows: lists[status] }))
                .filter((group) => group.rows.length > 0)
        },
    },
    methods: {
        label(key) {
            return nodeLabel(this.index, key)
        },
        isOpen(group) {
            if (group.status in this.opened) {
                return this.opened[group.status]
            }
            return group.status !== "unreached" || group.rows.length <= LIST_LIMIT
        },
        toggle(group) {
            this.$set(this.opened, group.status, !this.isOpen(group))
        },
        toggleAll(group) {
            this.$set(this.expanded, group.status, !this.expanded[group.status])
        },
        visibleRows(group) {
            return this.expanded[group.status] ? group.rows : group.rows.slice(0, LIST_LIMIT)
        },
        stopText(stop) {
            const prefix = stop.mechanisms.length > 1
            const parts = []
            for (const entry of stop.mechanisms) {
                const edgeMechanism = (stop.edge.mechanisms || []).find((mechanism) => mechanism.id === entry.id)
                const kind = edgeMechanism && MECHANISM_META[edgeMechanism.kind] ? MECHANISM_META[edgeMechanism.kind].label : ""
                const reason = entry.reasons[0]
                if (reason) {
                    parts.push(prefix && kind ? `${kind}: ${reason.message}` : reason.message)
                }
            }
            return parts.join(" · ")
        },
    },
}
</script>

<style scoped>
.flow-result { font-size: 0.875rem; color: #212529; transition: opacity 150ms; }
.flow-result.loading { opacity: .55; pointer-events: none; }
.head { padding: 12px 16px; }
.headline { font-size: 1rem; font-weight: 400; color: #003a5a; line-height: 1.3; }
.headline b { font-weight: 700; }
.plus-maybe { font-size: 0.8125rem; color: #1d71b8; margin-left: 4px; }
.muted-note { margin: 4px 0 0; font-size: 0.75rem; color: #6c757d; }
.chips { list-style: none; margin: 10px 0 0; padding: 0; display: grid; grid-auto-flow: column; grid-auto-columns: minmax(0, 1fr); border: 1px solid var(--health-rule, #e3e6ea); border-radius: 6px; overflow: hidden; }
.chip { display: flex; flex-direction: column; align-items: center; gap: 2px; padding: 6px 4px; min-width: 0; border-left: 1px solid var(--health-rule, #e3e6ea); }
.chip:first-child { border-left: 0; }
.chip b { font-size: 1.125rem; font-weight: 600; line-height: 1.2; color: #29235c; font-variant-numeric: tabular-nums; }
.chip-cut { background: #fdf3f4; }
.chip-cut b { color: #b52a37; }
.chip-label { display: inline-flex; align-items: center; gap: 4px; max-width: 100%; font-size: 0.6875rem; color: #6c757d; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.timing { margin-top: 8px; font-size: 0.75rem; color: #6c757d; }
.timing i { margin-right: 2px; color: #2c649d; }
.sep { margin: 0 4px; }

.dot { flex: 0 0 auto; display: inline-block; width: 8px; height: 8px; border-radius: 50%; box-sizing: border-box; }
.d-reached { background: #1d71b8; }
.d-maybe { background: #fff; border: 2px solid #30a1db; }
.d-cut_off, .d-cut { background: #dc3545; }
.d-unreached, .d-none { background: #adb5bd; }

.callout { display: flex; gap: 12px; margin: 0 16px 12px; padding: 8px 12px; border-radius: 4px; border-left: 3px solid; font-size: 0.8125rem; line-height: 1.45; }
.callout > i { margin-top: 3px; width: 14px; text-align: center; }
.c-broken { background: #fdecee; border-color: #dc3545; color: #6b1b24; }
.c-broken > i { color: #dc3545; }
.c-degraded { background: var(--health-warning-tint, #fff6e0); border-color: #e09a00; color: #5c4000; }
.c-degraded > i { color: #e09a00; }
.c-info { background: #eef5fb; border-color: #30a1db; color: #1d3f5c; }
.c-info > i { color: #1d71b8; }
.link-btn { display: inline; border: 0; background: transparent; padding: 0; margin-left: 4px; color: #1d71b8; font: inherit; font-weight: 600; cursor: pointer; }
.link-btn:hover { text-decoration: underline; }
.link-btn:focus-visible { outline: 2px solid #30a1db; outline-offset: 1px; border-radius: 2px; }
.gap-targets { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 6px; }
.gap-target { max-width: 160px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; border: 1px solid #ecd28f; border-radius: 10px; background: #fff; color: #8a5a00; padding: 0 8px; font-size: 0.75rem; font-weight: 600; cursor: pointer; transition: background 150ms; }
.gap-target:hover { background: #fff3d6; }
.gap-target:focus-visible { outline: 2px solid #30a1db; outline-offset: 1px; }

.off-map { border-top: 1px solid var(--health-rule, #e3e6ea); }
.block { border-top: 8px solid #f4f5f7; }
.off-map + .block, .callout + .block { border-top-width: 8px; }
.block-head { display: flex; align-items: center; gap: 8px; width: 100%; padding: 8px 16px; border: 0; background: transparent; text-align: left; font-family: inherit; }
.block-title { font-size: 0.6875rem; text-transform: uppercase; letter-spacing: .05em; font-weight: 600; color: #6c757d; }
.toggle { cursor: pointer; transition: background-color 150ms; }
.toggle:hover { background: var(--health-focus-bg, #f4f8fc); }
.toggle:focus-visible { outline: 2px solid #30a1db; outline-offset: -2px; }
.chev { font-size: .625rem; color: #6c757d; transition: transform 150ms; }
.chev.flipped { transform: rotate(90deg); }
.count { font-size: 0.6875rem; font-weight: 600; background: #1d71b8; color: #fff; border-radius: 9px; padding: 0 6px; min-width: 18px; text-align: center; }
.count-unreached { background: #eef1f5; color: #495057; }
.count-cut_off { background: #dc3545; }
.count-maybe { background: #30a1db; }

/* `row` is also Bootstrap's grid row: its negative margins and wrapping are undone */
.row { display: flex; flex-wrap: nowrap; align-items: center; gap: 8px; width: 100%; margin: 0; padding: 8px 16px; border: 0; border-top: 1px solid var(--health-rule, #e3e6ea); background: transparent; text-align: left; cursor: pointer; font-family: inherit; font-size: 0.8125rem; color: #212529; transition: background-color 150ms; }
.row:hover { background: var(--health-focus-bg, #f4f8fc); }
.row:focus-visible { outline: 2px solid #30a1db; outline-offset: -2px; }
.grow { flex: 1; min-width: 0; }
.lead { flex: 0 0 16px; width: 16px; text-align: center; font-size: .75rem; color: #2c649d; }
.go { color: #ced4da; font-size: .625rem; transition: transform 150ms, color 150ms; }
.row:hover .go { color: #1d71b8; transform: translateX(2px); }
.off-row { border-top: 0; }
.off-row b { color: #003a5a; font-weight: 600; }

.stop { align-items: flex-start; }
.stop .lead { margin-top: 2px; }
.s-health { color: #dc3545; }
.s-rule { color: #616263; }
.ends { display: block; font-weight: 600; color: #003a5a; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ends i { font-size: .75rem; color: #6c757d; margin: 0 2px; }
.reason { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; margin-top: 2px; font-size: 0.75rem; color: #6c757d; line-height: 1.35; }

.server { padding-top: 4px; padding-bottom: 4px; min-height: 30px; }
.name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tag { margin-left: 6px; font-size: 0.625rem; text-transform: uppercase; letter-spacing: .04em; color: #6c757d; background: #eef1f5; border-radius: 3px; padding: 0 4px; }
.hops { flex: 0 0 auto; font-size: 0.6875rem; color: #6c757d; }
.timing-icon { flex: 0 0 auto; width: 14px; text-align: center; font-size: .6875rem; color: #2c649d; }

.more { display: block; width: 100%; border: 0; border-top: 1px solid var(--health-rule, #e3e6ea); background: transparent; padding: 4px 16px; text-align: left; font-size: 0.75rem; font-weight: 600; color: #1d71b8; cursor: pointer; font-family: inherit; }
.more:hover { text-decoration: underline; background: var(--health-focus-bg, #f4f8fc); }
.more:focus-visible { outline: 2px solid #30a1db; outline-offset: -2px; }
</style>
