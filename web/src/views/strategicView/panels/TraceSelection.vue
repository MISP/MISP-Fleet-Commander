<template>
    <section class="trace-selection" aria-label="In this trace">
        <div class="head">
            <span class="title">In this trace</span>
        </div>

        <div class="line">
            <span :class="['pill', `p-${tone}`]">{{ stateLabel }}</span>
        </div>

        <!-- Holds it -->
        <template v-if="answer && answer.state === 'present'">
            <div class="label">Its copy</div>
            <p class="text"><b>{{ copyText(copy) }}</b></p>
            <ul v-if="copy" class="facts">
                <li v-if="isTime(copy.timestamp)" :title="fullDate(copy.timestamp)">Version of <b>{{ shortDate(copy.timestamp) }}</b></li>
                <li v-if="isTime(copy.publish_timestamp)" :title="fullDate(copy.publish_timestamp)">Published <b>{{ shortDate(copy.publish_timestamp) }}</b></li>
                <li v-if="copy.orgc && copy.orgc.name">Created by <b>{{ copy.orgc.name }}</b></li>
                <li v-if="copy.org && copy.org.name">Owned by <b>{{ copy.org.name }}</b></li>
                <li v-if="Number.isFinite(copy.attribute_count)"><b>{{ copy.attribute_count }}</b> {{ copy.attribute_count === 1 ? "attribute" : "attributes" }}</li>
                <li v-if="copy.id !== undefined && copy.id !== null">
                    Event ID <b>{{ copy.id }}</b>
                    <a
                        v-if="eventUrl"
                        class="open-link"
                        :href="eventUrl"
                        target="_blank"
                        rel="noopener"
                        aria-label="Open the event on the server (new tab)"
                    >Open on the server <i class="fas fa-arrow-up-right-from-square" aria-hidden="true"></i></a>
                </li>
            </ul>
            <ul v-if="notes.length" class="notes">
                <li v-for="(note, i) in notes" :key="i">{{ note }}</li>
            </ul>
        </template>

        <!-- Expected -->
        <template v-if="configured && state !== 'origin' && state !== 'entry'">
            <p v-if="configured.status === 'reached' || configured.status === 'maybe'" class="text">
                The configuration {{ configured.status === "maybe" ? "may get" : "gets" }} it here <b>{{ timing }}</b><template v-if="Number.isFinite(configured.hops)">, in {{ plural(configured.hops, "hop") }}</template>.
                <span v-for="label in expectedLabels" :key="label" class="expect">Expected: <b>{{ label }}</b></span>
            </p>
            <p v-else-if="configured.status === 'unreached'" class="text muted">The configuration doesn't get it here.</p>
        </template>

        <!-- Missing -->
        <template v-if="state === 'missing'">
            <div class="label">Why it may be missing</div>
            <ul class="reasons">
                <li v-for="(reason, i) in shownReasons" :key="`${reason.code}${i}`" :class="{ definite: reason.definite }">
                    <span class="reason-text"><i v-if="reason.definite" class="fas fa-circle-exclamation mark" aria-label="Certain" title="Certain"></i>{{ reason.text }}</span>
                    <small v-if="reason.detail" class="reason-detail">{{ reason.detail }}</small>
                    <span v-if="reason.edges && reason.edges.length" class="shows">
                        <button
                            v-for="edgeId in reason.edges"
                            :key="edgeId"
                            type="button"
                            class="link-btn"
                            :aria-label="`Show ${edgeLabel(edgeId)} on the map`"
                            @click="$emit('select', edgeId)"
                        >Show {{ reason.edges.length > 1 ? edgeLabel(edgeId) : "" }}</button>
                    </span>
                </li>
            </ul>
            <button v-if="reasons.length > REASON_LIMIT" type="button" class="link-btn" @click="allReasons = !allReasons">
                {{ allReasons ? "Show fewer" : `${reasons.length - REASON_LIMIT} more` }}
            </button>
        </template>

        <!-- Absent -->
        <p v-if="answer && answer.blocklisted && state !== 'missing'" class="text">
            On its event blocklist<template v-if="answer.blocklisted.created"> since <b>{{ answer.blocklisted.created }}</b></template>.
            <span v-if="answer.blocklisted.comment" class="muted comment">{{ answer.blocklisted.comment }}</span>
        </p>

        <p v-if="state === 'failed'" class="text t-red">{{ (answer && answer.summary) || "Couldn't be asked." }}</p>
        <p v-else-if="state === 'asking'" class="text muted">Being asked…</p>
        <p v-else-if="state === 'unsure'" class="text muted">Its key isn't a site admin's: it may not see the event, so it can't be told whether it holds it.</p>
        <p v-else-if="state === 'not_asked'" class="text muted">Added after this trace: it wasn't asked.</p>
    </section>
</template>

<script>
import moment from "moment"
import { indexTopology } from "../map/mapModel"
import { copyLabel } from "../map/flowModel"
import { TRACE_STATE_LABEL, copyNotes, copyText, missingReasons } from "../map/traceModel"
import { nodeLabel, plural } from "./panelHelpers"

const REASON_LIMIT = 3
const TONES = { origin: "there", entry: "there", there: "there", older: "older", unexplained: "unexplained", missing: "missing" }

export default {
    name: "PanelTraceSelection",
    props: {
        topology: { type: Object, required: true },
        view: { type: Object, required: true },
        selectedId: { type: String, default: null },
    },
    data() {
        return { REASON_LIMIT, allReasons: false }
    },
    computed: {
        index() {
            return indexTopology(this.topology)
        },
        state() {
            return this.view.status.get(this.selectedId) || null
        },
        stateLabel() {
            return TRACE_STATE_LABEL[this.state] || ""
        },
        tone() {
            return TONES[this.state] || "quiet"
        },
        answer() {
            return this.view.byKey.get(this.selectedId) || null
        },
        copy() {
            return this.answer ? this.answer.copy : null
        },
        notes() {
            return copyNotes(this.view, this.selectedId)
        },
        configured() {
            const nodes = this.view.compare && this.view.compare.nodes
            return nodes ? nodes[this.selectedId] || null : null
        },
        // The copies the configuration delivers, once each (copies differing only by owner or certainty read alike)
        expectedLabels() {
            const labels = ((this.configured && this.configured.copies) || []).map((entry) => copyLabel(entry, null, this.groupName))
            return [...new Set(labels)]
        },
        timing() {
            return this.configured.timing === "immediate" ? "immediately" : this.configured.timing === "next_pull" ? "at the next pull" : ""
        },
        reasons() {
            return this.state === "missing" ? missingReasons(this.view, this.selectedId, this.index) : []
        },
        shownReasons() {
            return this.allReasons ? this.reasons : this.reasons.slice(0, REASON_LIMIT)
        },
        eventUrl() {
            const base = this.answer && this.answer.url
            if (!base || !this.copy || this.copy.id === undefined || this.copy.id === null) {
                return ""
            }
            return `${base.replace(/\/+$/, "")}/events/view/${encodeURIComponent(this.copy.id)}`
        },
    },
    watch: {
        selectedId() {
            this.allReasons = false
        },
    },
    methods: {
        plural,
        copyText,
        copyLabel,
        isTime(value) {
            return Number.isFinite(value) && value > 0
        },
        shortDate(value) {
            return moment.unix(value).format("ll")
        },
        fullDate(value) {
            return moment.unix(value).format("LLL")
        },
        groupName(group) {
            return (group && (group.name || group.uuid)) || group
        },
        edgeLabel(edgeId) {
            const edge = this.index.edges.get(edgeId)
            return edge ? `${nodeLabel(this.index, edge.from)} to ${nodeLabel(this.index, edge.to)}` : edgeId
        },
    },
}
</script>

<style scoped>
/* No height cap (unlike Flow's block): the copy and why it is missing are the point here, and the column scrolls */
.trace-selection { background: #f2f7fb; border-bottom: 1px solid #dbe7f3; padding: 8px 16px 12px; font-size: 0.8125rem; color: #212529; }
.head { display: flex; align-items: baseline; gap: 8px; margin-bottom: 4px; }
.title { font-size: 0.6875rem; text-transform: uppercase; letter-spacing: .05em; font-weight: 600; color: #1d71b8; }
.line { display: flex; align-items: center; gap: 8px; margin: 4px 0; min-width: 0; }
.label { margin-top: 8px; font-size: 0.6875rem; text-transform: uppercase; letter-spacing: .05em; font-weight: 600; color: #6c757d; }
.muted { color: #6c757d; font-size: 0.75rem; }
.text { margin: 4px 0 0; line-height: 1.4; }
.text b { color: #003a5a; font-weight: 600; }
.t-red { color: #b02a37; }
.comment { display: block; margin-top: 2px; }
.expect { display: block; margin-top: 2px; font-size: 0.75rem; color: #6c757d; }

.pill { flex: 0 0 auto; max-width: 100%; display: inline-block; font-size: 0.6875rem; font-weight: 600; border-radius: 9px; padding: 0 8px; line-height: 18px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.p-there { background: #d4e8f7; color: #144f80; }
.p-older { background: #fcefd2; color: #8a5a00; }
.p-unexplained { background: #e3e1f0; color: #29235c; }
.p-missing { background: #fbe3e6; color: #a5202e; }
.p-quiet { background: #e9ecef; color: #495057; }

.facts, .notes, .reasons { list-style: none; margin: 4px 0 0; padding: 0; }
/* The copy's facts run on as a few short lines: "Version of … · Published … · Created by …" */
.facts { display: flex; flex-wrap: wrap; gap: 0 12px; }
.facts li { margin-top: 2px; font-size: 0.75rem; line-height: 1.4; color: #6c757d; white-space: nowrap; }
.facts li:last-child { flex-basis: 100%; }
.facts b { color: #003a5a; font-weight: 600; }
.open-link { margin-left: 6px; font-weight: 600; color: #1d71b8; }
.open-link:hover { text-decoration: underline; }
.open-link:focus-visible { outline: 2px solid #30a1db; outline-offset: 1px; border-radius: 2px; }
.open-link i { font-size: .625rem; }
.notes li { position: relative; margin-top: 2px; padding-left: 12px; font-size: 0.75rem; line-height: 1.4; color: #6c757d; }
.notes li::before { content: "\2022"; position: absolute; left: 3px; }

.reasons li { margin-top: 4px; font-size: 0.75rem; line-height: 1.4; color: #6c757d; }
.reasons li.definite .reason-text { color: #212529; font-weight: 600; }
.reason-text { display: block; }
.mark { margin-right: 4px; color: #dc3545; }
.reason-detail { display: block; font-size: 0.6875rem; color: #6c757d; line-height: 1.35; font-weight: 400; }
.shows { display: flex; flex-wrap: wrap; gap: 2px 8px; }

.link-btn { display: inline; border: 0; background: transparent; padding: 0; color: #1d71b8; font: inherit; font-size: 0.75rem; font-weight: 600; cursor: pointer; }
.link-btn:hover { text-decoration: underline; }
.link-btn:focus-visible { outline: 2px solid #30a1db; outline-offset: 1px; border-radius: 2px; }
</style>
