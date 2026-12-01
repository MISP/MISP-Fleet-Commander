<template>
    <section class="flow-selection" aria-label="In this flow">
        <div class="head">
            <span class="title">In this flow</span>
            <span class="summary" :title="summary">{{ summary }}</span>
        </div>

        <template v-if="node">
            <div class="line">
                <span :class="['pill', `p-${node.status}`]">{{ STATUS_LABEL[node.status] }}</span>
                <span v-if="node.status === 'reached' || node.status === 'maybe'" class="muted">{{ arrival }}</span>
            </div>

            <p v-if="node.status === 'source'" class="text">The event is published here.</p>

            <template v-else-if="node.status === 'reached' || node.status === 'maybe'">
                <div v-for="(copy, i) in node.copies" :key="i" class="text">
                    Arrives as: <b>{{ copyText(copy) }}</b><span v-if="copy.certain === false" class="muted"> (uncertain)</span>
                </div>
                <div v-if="deliveredBy.length" class="via">
                    <span class="muted">Delivered by:</span>
                    <button v-for="item in deliveredBy" :key="item.id" type="button" class="chip" :title="item.title" @click="$emit('select', item.id)">
                        <span class="chip-text">{{ item.text }}</span>
                    </button>
                </div>
            </template>

            <template v-else-if="node.status === 'cut_off'">
                <p class="text t-red">
                    Cut off now: with every link working it gets here{{ node.configured && node.configured.hops !== undefined ? ` in ${hopsText(node.configured.hops)}` : "" }}.
                </p>
                <template v-if="node.stops.length">
                    <button v-for="stop in node.stops" :key="stop.edge.id" type="button" class="stop" @click="$emit('select', stop.edge.id)">
                        <b>{{ label(stop.edge.from) }} <i class="fas fa-long-arrow-alt-right" aria-hidden="true"></i> here</b>
                        <small>{{ stopText(stop) }}</small>
                    </button>
                </template>
                <p v-else class="text muted">It stops earlier on the way: see "Where it stops".</p>
            </template>

            <template v-else>
                <p class="text">Not reached.</p>
                <template v-if="node.stops.length">
                    <button v-for="stop in node.stops" :key="stop.edge.id" type="button" class="stop" @click="$emit('select', stop.edge.id)">
                        <b>{{ label(stop.edge.from) }} <i class="fas fa-long-arrow-alt-right" aria-hidden="true"></i> here</b>
                        <small>{{ stopText(stop) }}</small>
                    </button>
                </template>
                <p v-else class="text muted">No server holding the event sends events here.</p>
            </template>
        </template>

        <template v-else-if="edgeDetail && edgeDetail.edge">
            <div class="line">
                <span :class="['swatch', `s-${edgeDetail.state}`]"></span>
                <span class="state">{{ EDGE_STATE_LABEL[edgeDetail.state] }}</span>
            </div>
            <div v-for="item in mechanisms" :key="item.mechanism.id" class="mech">
                <div class="mech-head">
                    <i :class="['fas', meta(item.mechanism).icon, 'lead']" aria-hidden="true"></i>
                    <b>{{ meta(item.mechanism).label }}</b>
                    <span :class="['pill', 'small', pillClass(item)]">{{ pillText(item) }}</span>
                </div>
                <ul v-if="item.reasons.length" class="reasons">
                    <li v-for="(reason, i) in item.reasons" :key="i" :class="`r-${reason.level}`">
                        <i v-if="reason.level === 'maybe'" class="fas fa-question-circle" aria-hidden="true"></i>
                        {{ reason.message }}
                    </li>
                </ul>
            </div>
        </template>
    </section>
</template>

<script>
import { indexTopology } from "../map/mapModel"
import {
    DISTRIBUTION_LABEL,
    EDGE_STATE_LABEL,
    HEALTH_STOP_CODES,
    STATUS_LABEL,
    copyLabel,
    edgeFlowDetail,
    nodeFlowDetail,
} from "../map/flowModel"
import { MECHANISM_META, nodeLabel, plural } from "./panelHelpers"

export default {
    name: "PanelFlowSelection",
    props: {
        topology: { type: Object, required: true },
        view: { type: Object, required: true },
        result: { type: Object, default: null },
        query: { type: Object, default: null },
        selectedId: { type: String, default: null },
    },
    data() {
        return { STATUS_LABEL, EDGE_STATE_LABEL }
    },
    computed: {
        index() {
            return indexTopology(this.topology)
        },
        node() {
            return this.selectedId && this.index.nodes.has(this.selectedId) ? nodeFlowDetail(this.view, this.selectedId, this.index) : null
        },
        edgeDetail() {
            return this.selectedId && this.index.edges.has(this.selectedId) ? edgeFlowDetail(this.view, this.result, this.selectedId, this.index) : null
        },
        mechanisms() {
            return this.edgeDetail.mechanisms.filter((item) => item.mechanism.events !== false || item.result)
        },
        summary() {
            const query = this.query
            if (!query) {
                return ""
            }
            let what = DISTRIBUTION_LABEL[query.distribution] || ""
            if (query.distribution === 4 && query.sharingGroup) {
                what = this.groupName(query.sharingGroup) || "Sharing group"
            }
            return `${what} · from ${nodeLabel(this.index, query.source)}`
        },
        arrival() {
            const node = this.node
            const timing = node.timing === "immediate" ? "immediately" : node.timing === "next_pull" ? "at the next pull" : ""
            let text = node.hops === undefined ? "" : this.hopsText(node.hops)
            if (timing) {
                text += text ? ` · ${timing}` : timing
            }
            if (node.pulls) {
                text += ` (${plural(node.pulls, "pull wait")})`
            }
            return text
        },
        deliveredBy() {
            return this.node.via.map((edge) => {
                const answer = this.result && this.result.edges ? this.result.edges[edge.id] : null
                const kinds = []
                for (const mechanism of edge.mechanisms || []) {
                    const outcome = answer && answer.mechanisms ? answer.mechanisms[mechanism.id] : null
                    const meta = MECHANISM_META[mechanism.kind]
                    if (outcome && outcome.result !== "stops" && meta && !kinds.includes(meta.label)) {
                        kinds.push(meta.label)
                    }
                }
                const from = nodeLabel(this.index, edge.from)
                const text = kinds.length ? `${from} (${kinds.join(", ")})` : from
                return { id: edge.id, text, title: text }
            })
        },
    },
    methods: {
        label(key) {
            return nodeLabel(this.index, key)
        },
        hopsText(hops) {
            return plural(hops, "hop")
        },
        groupName(uuid) {
            for (const node of this.topology.nodes || []) {
                const found = (node.sharing_groups || []).find((group) => group.uuid === uuid)
                if (found) {
                    return found.name
                }
            }
            return uuid
        },
        copyText(copy) {
            return copyLabel(copy, this.query, (uuid) => this.groupName(uuid))
        },
        meta(mechanism) {
            return MECHANISM_META[mechanism.kind] || { icon: "fa-exchange-alt", label: mechanism.kind || "Link" }
        },
        stopText(stop) {
            const prefix = stop.mechanisms.length > 1
            return stop.mechanisms
                .filter((entry) => entry.reasons[0])
                .map((entry) => {
                    const mechanism = (stop.edge.mechanisms || []).find((candidate) => candidate.id === entry.id)
                    const kind = mechanism && MECHANISM_META[mechanism.kind] ? MECHANISM_META[mechanism.kind].label : ""
                    return prefix && kind ? `${kind}: ${entry.reasons[0].message}` : entry.reasons[0].message
                })
                .join(" · ")
        },
        pillClass(item) {
            if (item.result === "carries") {
                return "p-reached"
            }
            if (item.result === "maybe") {
                return "p-maybe"
            }
            if (item.result === "stops") {
                return item.reasons.some((reason) => HEALTH_STOP_CODES.has(reason.code)) ? "p-cut_off" : "p-unreached"
            }
            return "p-none"
        },
        pillText(item) {
            if (item.result === "carries") {
                return "Carries"
            }
            if (item.result === "maybe") {
                return "May carry"
            }
            if (item.result === "stops") {
                return "Stops"
            }
            return "Not used"
        },
    },
}
</script>

<style scoped>
.flow-selection { background: #f2f7fb; border-bottom: 1px solid #dbe7f3; padding: 8px 16px 12px; font-size: 0.8125rem; color: #212529; max-height: 260px; overflow-y: auto; }
.head { display: flex; align-items: baseline; gap: 8px; margin-bottom: 4px; }
.title { flex: 0 0 auto; font-size: 0.6875rem; text-transform: uppercase; letter-spacing: .05em; font-weight: 600; color: #1d71b8; }
.summary { flex: 1; min-width: 0; text-align: right; font-size: 0.6875rem; color: #6c757d; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.line { display: flex; align-items: center; gap: 8px; margin: 4px 0; min-width: 0; }
.muted { color: #6c757d; font-size: 0.75rem; }
.text { margin: 4px 0 0; line-height: 1.4; }
.text b { color: #003a5a; font-weight: 600; }
.t-red { color: #b02a37; }

.pill { flex: 0 0 auto; display: inline-block; font-size: 0.6875rem; font-weight: 600; border-radius: 9px; padding: 0 8px; line-height: 18px; }
.pill.small { margin-left: auto; }
.p-source { background: #1d71b8; color: #fff; }
.p-reached { background: #d4e8f7; color: #144f80; }
.p-maybe { background: #fff; color: #1d71b8; box-shadow: inset 0 0 0 1px #30a1db; }
.p-cut_off { background: #fbe3e6; color: #a5202e; }
.p-unreached { background: #e9ecef; color: #495057; }
.p-none { background: transparent; color: #6c757d; font-weight: 400; font-style: italic; }

.via { display: flex; flex-wrap: wrap; align-items: center; gap: 4px; margin-top: 4px; }
.chip { max-width: 100%; border: 1px solid #c3d8ec; background: #fff; border-radius: 10px; padding: 0 8px; line-height: 18px; font-size: 0.75rem; color: #1d71b8; cursor: pointer; font-family: inherit; transition: background-color 150ms; }
.chip:hover { background: #e8f1f9; }
.chip:focus-visible { outline: 2px solid #30a1db; outline-offset: 1px; }
.chip-text { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.stop { display: block; width: 100%; margin-top: 4px; padding: 4px 8px; border: 0; border-radius: 4px; background: rgba(255, 255, 255, .7); text-align: left; cursor: pointer; font-family: inherit; transition: background-color 150ms; }
.stop:hover { background: #fff; }
.stop:focus-visible { outline: 2px solid #30a1db; outline-offset: 1px; }
.stop b { display: block; font-size: 0.75rem; font-weight: 600; color: #003a5a; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.stop b i { color: #6c757d; font-size: .6875rem; }
.stop small { display: block; font-size: 0.6875rem; color: #6c757d; line-height: 1.35; display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }

.swatch { flex: 0 0 auto; width: 20px; height: 0; border-top: 3px solid #1d71b8; border-radius: 2px; }
.s-maybe { border-top: 2px dashed #30a1db; }
.s-stops_health { border-top-color: #dc3545; }
.s-stops_rule { border-top-color: #616263; }
.s-would_carry { border-top: 2px dashed rgba(220, 53, 69, .55); }
.s-redundant, .s-untouched { border-top: 2px solid #ced4da; }
.state { font-weight: 600; color: #003a5a; line-height: 1.3; }

.mech { margin-top: 8px; }
.mech-head { display: flex; align-items: center; gap: 8px; }
.mech-head b { color: #003a5a; font-weight: 600; }
.lead { width: 14px; text-align: center; font-size: .75rem; color: #2c649d; }
.reasons { list-style: none; margin: 2px 0 0 22px; padding: 0; }
.reasons li { font-size: 0.75rem; line-height: 1.4; margin-top: 2px; }
.r-stop { color: #212529; }
.r-maybe { color: #6c757d; }
.r-maybe i { margin-right: 2px; }
.r-note { color: #6c757d; font-style: italic; }
</style>
