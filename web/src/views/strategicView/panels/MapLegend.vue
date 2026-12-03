<template>
    <section :class="['legend', { open }]" aria-label="Legend">
        <button type="button" class="toggle" :aria-expanded="open ? 'true' : 'false'" @click="open = !open">
            <i class="fas fa-list-ul" aria-hidden="true"></i>
            <span>Legend</span>
            <i :class="['fas', 'fa-chevron-down', 'chev', { flipped: open }]" aria-hidden="true"></i>
        </button>
        <div v-if="open" class="body">
            <div v-for="group in groups" :key="group.title" class="group">
                <div class="group-head">{{ group.title }}</div>
                <div v-for="row in group.rows" :key="row.label" class="row">
                    <svg class="swatch" width="34" height="16" viewBox="0 0 34 16" v-html="row.svg"></svg>
                    <span>{{ row.label }}</span>
                </div>
            </div>
            <div class="note">{{ note }}</div>
        </div>
    </section>
</template>

<script>
import { COLORS } from "../map/mapModel"
import { FLOW_COLORS as F } from "../map/flowModel"
import { BOUNDARY_COLORS as B } from "../map/boundaryModel"
import { TRACE_COLORS as T } from "../map/traceModel"
import { ORG_COLORS as O } from "../map/orgModel"

const C = COLORS

// A flow swatch: a line with an arrow head, optionally dashed, optionally with the redundancy dot at the sender
function flow(color, width, opacity, dashed, dot) {
    const start = dot ? 9 : 2
    return (dot ? `<circle cx="5" cy="8" r="3.4" fill="${C.degraded}" stroke="#fff" stroke-width="1"/>` : "")
        + `<line x1="${start}" y1="8" x2="26" y2="8" stroke="${color}" stroke-width="${width}" opacity="${opacity}"`
        + `${dashed ? ' stroke-dasharray="5 4"' : ""} stroke-linecap="round"/>`
        + `<path d="M24,3.8 L32,8 L24,12.2 L26,8 Z" fill="${color}" opacity="${opacity}"/>`
}

function badge(color) {
    return `<circle cx="17" cy="8" r="6" fill="#fff" stroke="${color}" stroke-width="3.2"/>`
        + `<circle cx="24" cy="3" r="4.2" fill="${color}" stroke="#fff"/>`
}

// Static: the swatches only depend on the palette
const GROUPS = [
    {
        title: "Servers",
        rows: [
            { label: "Managed server", svg: `<circle cx="17" cy="8" r="6" fill="${C.managedFill}" stroke="${C.indigo}" stroke-width="2.4"/>` },
            { label: "Other fleet", svg: `<path d="M17,1.5 L22.6,4.75 L22.6,11.25 L17,14.5 L11.4,11.25 L11.4,4.75 Z" fill="${C.otherFleetFill}" stroke="${C.blue}" stroke-width="2.2" stroke-linejoin="round"/>` },
            { label: "External server", svg: `<circle cx="17" cy="8" r="4" fill="${C.externalFill}" stroke="${C.grey}" stroke-width="1.5"/>` },
            { label: "Org via sync user", svg: `<rect x="12.8" y="3.8" width="8.4" height="8.4" fill="#fff" stroke="${C.steel}" stroke-width="1.8"/>` },
            { label: "Won't forward", svg: badge(C.broken) },
            { label: "Config may be outdated", svg: badge(C.degraded) },
        ],
    },
    {
        title: "Flows",
        rows: [
            { label: "Data gets through", svg: flow(C.steel, 1.6, 0.55, false, false) },
            { label: "Degraded", svg: flow(C.degraded, 2.4, 1, false, false) },
            { label: "Broken", svg: flow(C.broken, 3, 1, false, false) },
            { label: "Untested or inferred", svg: flow(C.grey, 1.5, 0.9, true, false) },
            { label: "No events or disabled", svg: flow(C.grey, 1, 0.35, false, false) },
            { label: "Redundancy degraded", svg: flow(C.steel, 1.6, 0.55, false, true) },
        ],
    },
]

function node(fill, ring, width, opacity, extra) {
    return `<circle cx="17" cy="8" r="6" fill="${fill}" stroke="${ring}" stroke-width="${width}" opacity="${opacity}"/>${extra || ""}`
}

// A flow ending in a bar across the line instead of an arrow head
function stop(color, width) {
    return `<line x1="2" y1="8" x2="27" y2="8" stroke="${color}" stroke-width="${width}" stroke-linecap="round"/>`
        + `<line x1="29" y1="3" x2="29" y2="13" stroke="${color}" stroke-width="2.6" stroke-linecap="round"/>`
}

const FLOW_GROUPS = [
    {
        title: "Servers in this flow",
        rows: [
            { label: "Published here", svg: node(F.source, F.sourceRing, 2.6, 1) },
            { label: "Reached", svg: node(F.reachedFill, F.reached, 2.4, 1) },
            { label: "May be reached", svg: node("#fff", F.maybe, 2.2, 1, `<circle cx="24" cy="3" r="4.2" fill="${F.maybe}" stroke="#fff"/><text x="24" y="5.2" text-anchor="middle" font-size="6" font-weight="700" fill="#fff">?</text>`) },
            { label: "Cut off now", svg: node(F.cutOffFill, F.cutOff, 2.4, 1) },
            { label: "Not reached", svg: node("#fff", C.indigo, 2.2, 0.45) },
        ],
    },
    {
        title: "Edges in this flow",
        rows: [
            { label: "Carries the event", svg: flow(F.reached, 2.4, 1, false, false) },
            { label: "May carry it", svg: flow(F.maybe, 2, 1, true, false) },
            { label: "Stopped by link health", svg: stop(F.cutOff, 2.6) },
            { label: "Stopped by a rule", svg: stop(F.stopRule, 1.8) },
            { label: "Would carry with links working", svg: flow(F.cutOff, 1.6, 0.55, true, false) },
            { label: "Not the event's way", svg: flow(C.grey, 1, 0.4, false, false) },
        ],
    },
]

// A node with the trace's corner badge: a small disc holding a white glyph drawn in SVG
const GLYPHS = {
    check: `<path d="M21.9,3.1 L23.4,4.6 L26.2,1.6" fill="none" stroke="#fff" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"/>`,
    cross: `<path d="M22.4,1.4 L25.6,4.6 M25.6,1.4 L22.4,4.6" stroke="#fff" stroke-width="1.3" stroke-linecap="round"/>`,
    clock: `<circle cx="24" cy="3" r="2.3" fill="none" stroke="#fff" stroke-width="0.9"/><path d="M24,1.8 L24,3 L25,3.6" fill="none" stroke="#fff" stroke-width="0.9" stroke-linecap="round"/>`,
    route: `<path d="M22,4.8 C23.6,4.8 22.4,1.2 26,1.2" fill="none" stroke="#fff" stroke-width="1.2" stroke-linecap="round"/>`,
    ban: `<circle cx="24" cy="3" r="2.3" fill="none" stroke="#fff" stroke-width="1"/><path d="M22.4,4.6 L25.6,1.4" stroke="#fff" stroke-width="1"/>`,
    plane: `<path d="M21.8,3.2 L26.4,1.2 L24.6,5 L24,3.6 Z" fill="#fff"/>`,
}

function marked(fill, ring, width, opacity, color, glyph) {
    return node(fill, ring, width, opacity, `<circle cx="24" cy="3" r="4.2" fill="${color}" stroke="#fff"/>${GLYPHS[glyph]}`)
}

const TRACE_GROUPS = [
    {
        title: "Servers in this trace",
        rows: [
            { label: "Created here", svg: marked(F.source, F.sourceRing, 2.6, 1, F.source, "plane") },
            { label: "Holds it", svg: marked(T.thereFill, T.there, 2.4, 1, T.there, "check") },
            { label: "Holds an older version", svg: marked(T.olderFill, T.older, 2.4, 1, T.older, "clock") },
            { label: "By a way the map can't see", svg: marked(T.unexplainedFill, T.unexplained, 2.4, 1, T.unexplained, "route") },
            { label: "Should hold it, doesn't", svg: marked(T.missingFill, T.missing, 2.4, 1, T.missing, "cross") },
            { label: "On its event blocklist", svg: marked("#fff", C.indigo, 2.2, 1, T.quiet, "ban") },
            { label: "Doesn't hold it", svg: node("#fff", C.indigo, 2.2, 0.45) },
            { label: "Should get it, not asked", svg: node("#fff", T.there, 2, 1) },
        ],
    },
    {
        title: "Edges, from where it was created",
        rows: [
            { label: "Carries the event", svg: flow(F.reached, 2.4, 1, false, false) },
            { label: "May carry it", svg: flow(F.maybe, 2, 1, true, false) },
            { label: "Stopped by link health", svg: stop(F.cutOff, 2.6) },
            { label: "Stopped by a rule", svg: stop(F.stopRule, 1.8) },
            { label: "Would carry with links working", svg: flow(F.cutOff, 1.6, 0.55, true, false) },
        ],
    },
]

// A leaving edge with its filters drawn as a small hollow diamond at the sender
function gated(color, width) {
    return `<path d="M5,4.6 L8.4,8 L5,11.4 L1.6,8 Z" fill="#fff" stroke="${color}" stroke-width="1.4"/>`
        + `<line x1="9.5" y1="8" x2="26" y2="8" stroke="${color}" stroke-width="${width}" stroke-linecap="round"/>`
        + `<path d="M24,3.8 L32,8 L24,12.2 L26,8 Z" fill="${color}"/>`
}

const BOUNDARY_GROUPS = [
    {
        title: "Servers",
        rows: [
            { label: "Managed server", svg: node(C.managedFill, C.indigo, 2.4, 1) },
            { label: "Other fleet", svg: GROUPS[0].rows[1].svg },
            { label: "Receives your data", svg: node(B.outFill, B.out, 2.4, 1) },
            { label: "Sends you data", svg: node("#fff", B.in, 2.4, 1) },
            { label: "Org via sync user", svg: GROUPS[0].rows[3].svg },
        ],
    },
    {
        title: "Edges",
        rows: [
            { label: "Leaves, unfiltered", svg: flow(B.out, 3, 0.95, false, false) },
            { label: "Leaves through filters", svg: gated(B.out, 1.8) },
            { label: "Comes in", svg: flow(B.in, 2, 0.95, false, false) },
            { label: "Inferred or untested", svg: flow(B.out, 1.8, 0.95, true, false) },
            { label: "Broken", svg: flow(C.broken, 2.4, 1, false, false) },
            { label: "Inside what you manage", svg: flow(B.inside, 1, 0.4, false, false) },
        ],
    },
]

// Organisations: a corner badge holding two small overlapping squares (a copy) or a question mark (not compared)
const COPY_GLYPH = `<circle cx="24" cy="3" r="4.2" fill="${O.conflict}" stroke="#fff"/>`
    + `<rect x="21.6" y="0.9" width="2.9" height="2.9" fill="none" stroke="#fff" stroke-width="0.8"/>`
    + `<rect x="23.4" y="2.4" width="2.9" height="2.9" fill="${O.conflict}" stroke="#fff" stroke-width="0.8"/>`
const UNKNOWN_GLYPH = `<circle cx="24" cy="3" r="4.2" fill="${C.grey}" stroke="#fff"/>`
    + `<text x="24" y="5.2" text-anchor="middle" font-size="6" font-weight="700" fill="#fff">?</text>`

// One disc per variant colour, side by side
function variants() {
    return O.variants.map((color, i) => `<circle cx="${5 + i * 8}" cy="8" r="3.4" fill="${color}" stroke="${color}"/>`).join("")
}

const ORG_GROUPS = [
    {
        title: "Servers",
        rows: [
            { label: "Holds a copy", svg: node("#fff", O.conflict, 3.2, 1, COPY_GLYPH) },
            { label: "Another UUID than most", svg: node("#fff", O.conflict, 3, 1) },
            { label: "Agrees with most", svg: node(C.managedFill, C.indigo, 2.4, 1) },
            { label: "Not compared", svg: node(O.notComparedFill, C.grey, 1.8, 1, UNKNOWN_GLYPH) },
            { label: "Picked: its UUIDs or names", svg: variants() },
        ],
    },
    {
        title: "Flows",
        rows: [
            { label: "Its events land in a copy", svg: flow(O.conflict, 3, 1, false, false) },
            { label: "The first event makes a copy", svg: flow(O.conflict, 2.2, 0.95, true, false) },
            { label: "Nothing conflicting crosses", svg: flow(C.grey, 1, 0.4, false, false) },
        ],
    },
]

export default {
    name: "PanelMapLegend",
    props: {
        lens: {
            type: String,
            default: "map",
        },
    },
    data() {
        return {
            open: false,
        }
    },
    computed: {
        groups() {
            if (this.lens === "flow") {
                return FLOW_GROUPS
            }
            if (this.lens === "trace") {
                return TRACE_GROUPS
            }
            if (this.lens === "organisations") {
                return ORG_GROUPS
            }
            return this.lens === "boundary" ? BOUNDARY_GROUPS : GROUPS
        },
        note() {
            if (this.lens === "flow") {
                return "Bar = the event stops before this server."
            }
            if (this.lens === "trace") {
                return "Fill = what the server holds; edges = what the configuration predicts."
            }
            if (this.lens === "organisations") {
                return "Compared between the servers of this fleet. MISP matches organisations by UUID."
            }
            return this.lens === "boundary" ? "Diamond = filters at the sender." : "Arrow = direction of data flow."
        },
    },
}
</script>

<style scoped>
.legend { width: 132px; background: #fff; border: 1px solid #dfe1e2; border-radius: 6px; box-shadow: 0 1px 3px rgba(33, 45, 64, .12); font-size: 0.875rem; transition: width 180ms ease-out; overflow: hidden; }
.legend.open { width: 236px; }
.toggle { display: flex; align-items: center; gap: 8px; width: 100%; border: 0; background: transparent; padding: 8px 12px; font-size: 0.8125rem; font-weight: 600; color: #003a5a; cursor: pointer; text-align: left; font-family: inherit; }
.toggle:hover { background: var(--health-focus-bg, #f4f8fc); }
.toggle:focus-visible { outline: 2px solid #30a1db; outline-offset: -2px; }
.chev { margin-left: auto; font-size: .625rem; color: #6c757d; transition: transform 150ms; }
.chev.flipped { transform: rotate(180deg); }
.body { padding: 8px 12px 12px; border-top: 1px solid var(--health-rule, #e3e6ea); max-height: min(60vh, 420px); overflow-y: auto; }
.group + .group { margin-top: 8px; }
.group-head { font-size: 0.6875rem; text-transform: uppercase; letter-spacing: .05em; font-weight: 600; color: #6c757d; margin-bottom: 2px; }
/* `row` is also Bootstrap's grid row: its negative margins and wrapping are undone */
.row { display: flex; flex-wrap: nowrap; align-items: center; gap: 8px; height: 22px; margin: 0; font-size: 0.75rem; color: #343a40; }
.swatch { flex: 0 0 auto; overflow: visible; }
.note { margin-top: 8px; font-size: 0.6875rem; color: #6c757d; }
</style>
