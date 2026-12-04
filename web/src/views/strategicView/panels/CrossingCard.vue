<template>
    <article :class="['crossing', { faint }]">
        <div class="head">
            <span :class="['dir', `dir-${crossing.direction}`]" :title="crossing.direction === 'out' ? 'Leaves' : 'Comes in'">
                <i :class="['fas', crossing.direction === 'out' ? 'fa-arrow-up' : 'fa-arrow-down']" aria-hidden="true"></i>
            </span>
            <p class="sentence">
                <span v-for="(part, i) in sentence" :key="i" :class="{ strong: part.bold }">{{ part.text }}</span>
                <small v-if="crossing.inferred" class="inferred">inferred</small>
            </p>
            <LevelPill :level="crossing.level" :disabled="!!crossing.disabled"></LevelPill>
        </div>
        <p v-if="when" class="when">{{ when }}</p>

        <p v-if="!crossing.events" class="no-events">
            <i class="far fa-circle" aria-hidden="true"></i> Carries no events<template v-if="also.length">: only {{ also.join(", ") }}</template>
        </p>
        <template v-else>
            <div v-if="crossing.direction === 'out'" class="leaves">
                <div class="label">Leaves</div>
                <ul class="dist">
                    <li v-for="chip in chips" :key="chip.value" :class="['dchip', `d-${chip.state}`]" :title="chipTitle(chip)">
                        <i v-if="chip.state === 'no'" class="fas fa-times" aria-hidden="true"></i>
                        <span class="dchip-text">{{ chip.state === "own" ? ownText : chip.label }}</span>
                        <span v-if="chip.state === 'maybe'" class="q" aria-label="maybe">?</span>
                        <span v-if="chip.arrivesAs" class="arrives">
                            <i class="fas fa-long-arrow-alt-right" aria-hidden="true"></i> {{ chip.arrivesAs }}
                        </span>
                    </li>
                </ul>
                <p v-if="groupsText" class="line">{{ groupsText }}</p>
            </div>
            <div v-else class="stored">
                <p class="line">{{ stored }}</p>
                <p v-if="crossing.owner && crossing.owner.name" class="line">Owned by <b>{{ crossing.owner.name }}</b> once stored</p>
            </div>
        </template>

        <div :class="['filter', `f-${filter.state}`]">
            <i :class="['fas', filterIcon, 'f-icon']" aria-hidden="true"></i>
            <div class="f-body">
                <b class="f-title">{{ filter.title }}</b>
                <ul v-if="filter.lines.length" class="f-lines">
                    <li v-for="(line, i) in filter.lines" :key="i">{{ line }}</li>
                </ul>
                <div v-if="filter.source" class="muted small">{{ filter.source }}</div>
                <div v-for="(note, i) in filter.notes" :key="`n${i}`" class="note">{{ note }}</div>
            </div>
        </div>

        <p v-for="(note, i) in notes" :key="`c${i}`" class="note"><i class="fas fa-info-circle" aria-hidden="true"></i> {{ note.message }}</p>

        <div v-if="showEdgeLink || canTrace" class="foot">
            <button v-if="showEdgeLink" type="button" class="link-btn" @click="$emit('select', crossing.edge)">
                Link details <i class="fas fa-arrow-right" aria-hidden="true"></i>
            </button>
            <button v-if="canTrace" type="button" class="link-btn" :title="traceTitle" @click="$emit('trace', crossing.inside)">
                <i class="fas fa-route" aria-hidden="true"></i> <span class="trace-text">{{ traceTitle }}</span>
            </button>
        </div>
    </article>
</template>

<script>
import { TIMING_LABEL, activityLine, crossingSentence, distributionChips, filterSummary, groupsSummary, storedLine } from "../map/boundaryModel"
import { alsoLabel, nodeLabel } from "./panelHelpers"
import LevelPill from "./LevelPill.vue"

const FILTER_ICON = { open: "fa-door-open", filtered: "fa-filter", unclear: "fa-question-circle" }

export default {
    name: "PanelCrossingCard",
    components: { LevelPill },
    props: {
        crossing: { type: Object, required: true },
        // mapModel's indexTopology() of the topology
        index: { type: Object, required: true },
        traceable: { type: Boolean, default: false },
        // off when the card already sits under its link
        showEdgeLink: { type: Boolean, default: true },
    },
    computed: {
        faint() {
            return !this.crossing.events || Boolean(this.crossing.disabled)
        },
        sentence() {
            return crossingSentence(this.crossing, this.index)
        },
        when() {
            const timing = TIMING_LABEL[this.crossing.timing] || ""
            const parts = []
            if (timing) {
                parts.push(timing.charAt(0).toUpperCase() + timing.slice(1))
            }
            const activity = this.crossing.kind === "sync_user" ? activityLine(this.crossing.activity) : ""
            if (activity) {
                parts.push(activity)
            }
            return parts.join(" · ")
        },
        also() {
            return (this.crossing.also || []).map(alsoLabel)
        },
        chips() {
            return distributionChips(this.crossing)
        },
        borderLabel() {
            return nodeLabel(this.index, this.crossing.inside)
        },
        ownText() {
            const org = this.crossing.own_org && this.crossing.own_org.name
            return org ? `Your organisation only: events owned by ${org}` : "Your organisation only"
        },
        groupsText() {
            const groups = groupsSummary(this.crossing)
            if (!groups) {
                return ""
            }
            const maybe = groups.maybe ? ` (+${groups.maybe} maybe)` : ""
            if (groups.held === null || groups.held === undefined) {
                return `Its sharing groups could not be read${maybe}`
            }
            if (groups.count === 0) {
                return `None of its ${groups.held} sharing groups lets events out${maybe}`
            }
            const more = groups.more ? `, +${groups.more}` : ""
            return `${groups.count} of ${groups.held} sharing groups of ${this.borderLabel}: ${groups.names.join(", ")}${more}${maybe}`
        },
        stored() {
            return storedLine(this.crossing, this.index)
        },
        filter() {
            return filterSummary(this.crossing, this.index)
        },
        filterIcon() {
            return FILTER_ICON[this.filter.state] || FILTER_ICON.unclear
        },
        notes() {
            return this.crossing.notes || []
        },
        canTrace() {
            const node = this.index.nodes.get(this.crossing.inside)
            return this.traceable && this.crossing.direction === "out" && Boolean(node) && node.kind === "managed"
        },
        traceTitle() {
            return `Trace an event from ${this.borderLabel}`
        },
    },
    methods: {
        chipTitle(chip) {
            const base = { yes: "Leaves", no: "Does not leave", own: this.ownText, maybe: "May leave" }[chip.state] || ""
            return chip.arrivesAs ? `${base}: arrives as "${chip.arrivesAs}"` : base
        },
    },
}
</script>

<style scoped>
.crossing { padding: 8px; border: 1px solid var(--health-rule, #e3e6ea); border-radius: 6px; background: #fff; font-size: 0.8125rem; color: #212529; }
.crossing + .crossing { margin-top: 8px; }
.crossing.faint { background: #fafbfc; }
.head { display: flex; align-items: flex-start; gap: 8px; min-width: 0; }
.dir { flex: 0 0 auto; display: inline-flex; align-items: center; justify-content: center; width: 20px; height: 20px; border-radius: 50%; font-size: .625rem; }
.dir-out { background: #e4e2f0; color: #29235c; }
.dir-in { background: #d9eefa; color: #1d71b8; }
.sentence { flex: 1; min-width: 0; margin: 0; line-height: 1.4; overflow-wrap: anywhere; }
.strong { font-weight: 600; color: #003a5a; }
.inferred { margin-left: 6px; font-size: 0.625rem; text-transform: uppercase; letter-spacing: .04em; color: #6c757d; background: #eef1f5; border-radius: 3px; padding: 0 4px; }
.when { margin: 2px 0 0 28px; font-size: 0.75rem; color: #6c757d; }
.no-events { margin: 8px 0 0; font-size: 0.75rem; color: #6c757d; font-style: italic; }
.no-events i { margin-right: 4px; }

.label { font-size: 0.6875rem; text-transform: uppercase; letter-spacing: .05em; font-weight: 600; color: #6c757d; margin: 8px 0 4px; }
.dist { list-style: none; margin: 0; padding: 0; display: flex; flex-wrap: wrap; gap: 4px; }
.dchip { display: inline-flex; align-items: center; gap: 4px; max-width: 100%; border-radius: 10px; padding: 0 8px; line-height: 18px; font-size: 0.75rem; }
.dchip-text { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.d-yes { background: #e4e2f0; color: #29235c; font-weight: 600; }
.d-no { background: #f4f5f7; color: #9d9d9c; }
.d-no .dchip-text { text-decoration: line-through; }
.d-no i { font-size: .625rem; }
.d-own { background: #e8f0f8; color: #2c649d; font-weight: 600; box-shadow: inset 0 0 0 1px #c3d8ec; }
.d-maybe { background: #fff; color: #29235c; border: 1px dashed #8d87b8; line-height: 16px; }
.q { font-weight: 700; }
.arrives { flex: 0 0 auto; font-weight: 400; font-size: 0.6875rem; color: #616263; }
.arrives i { font-size: .625rem; }
.line { margin: 4px 0 0; line-height: 1.4; }
.line b { color: #003a5a; font-weight: 600; }
.muted { color: #6c757d; }
.small { font-size: 0.6875rem; line-height: 1.35; }
.stored .line { margin-top: 8px; }
.stored .line + .line { margin-top: 2px; }

.filter { display: flex; gap: 8px; margin-top: 8px; padding: 4px 8px; border-radius: 4px; background: #f2f7fb; }
.f-open { background: #eef0f8; }
.f-icon { flex: 0 0 14px; width: 14px; margin-top: 3px; text-align: center; font-size: .75rem; color: #2c649d; }
.f-open .f-icon { color: #29235c; }
.f-unclear .f-icon { color: #8a5a00; }
.f-body { flex: 1; min-width: 0; }
.f-title { display: block; font-weight: 600; color: #003a5a; line-height: 1.4; overflow-wrap: anywhere; }
.f-lines { margin: 2px 0 0; padding-left: 16px; font-size: 0.75rem; line-height: 1.4; }
.note { margin: 4px 0 0; font-size: 0.6875rem; color: #6c757d; line-height: 1.35; }
.note i { margin-right: 2px; }
.f-body .note { margin-top: 2px; }

.foot { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 12px; margin-top: 8px; padding-top: 4px; border-top: 1px solid var(--health-rule, #e3e6ea); }
.link-btn { display: inline-flex; align-items: center; gap: 4px; max-width: 100%; border: 0; background: transparent; padding: 0; color: #1d71b8; font: inherit; font-size: 0.75rem; font-weight: 600; cursor: pointer; transition: color 150ms; }
.link-btn:hover { text-decoration: underline; color: #144f80; }
.link-btn:focus-visible { outline: 2px solid #30a1db; outline-offset: 2px; border-radius: 2px; }
.link-btn i { font-size: .625rem; }
.trace-text { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
</style>
