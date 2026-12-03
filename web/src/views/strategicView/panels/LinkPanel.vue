<template>
    <div v-if="!edge" class="link-panel">
        <p class="note">This link is not on the map any more.</p>
    </div>
    <section v-else class="link-panel" :aria-label="`Link ${fromLabel} to ${toLabel}`">
        <div class="head">
            <div class="ends">
                <button type="button" class="end" @click="$emit('select', edge.from)">
                    <b>{{ fromLabel }}</b>
                    <small>{{ fromUrl }}</small>
                </button>
                <i :class="['fas', 'fa-arrow-down', 'arrow', `arrow-${arrowLevel}`]" aria-hidden="true"></i>
                <button type="button" class="end" @click="$emit('select', edge.to)">
                    <b>{{ toLabel }}</b>
                    <small>{{ toUrl }}</small>
                </button>
            </div>
            <div class="meta">
                <LevelPill :level="edge.level" :disabled="allDisabled"></LevelPill>
                <span class="muted">{{ plural(edge.mechanisms.length, "mechanism") }} · {{ edge.immediate ? "immediate" : "at next pull" }}</span>
            </div>
        </div>

        <CutOffImpact
            v-if="impact"
            :impact="impact"
            :index="index"
            :highlighted-findings="highlightedFindings"
            @highlight="$emit('highlight', $event)"
        ></CutOffImpact>
        <div v-if="redundancy" class="callout c-degraded">
            <i class="fas fa-code-branch" aria-hidden="true"></i>
            <div><b>Redundancy degraded</b><br>{{ redundancy }}</div>
        </div>
        <div v-if="faint" class="callout c-plain">
            <i class="fas fa-info-circle" aria-hidden="true"></i>
            <div>{{ faint }}</div>
        </div>
        <div v-if="edge.inferred" class="callout c-info">
            <i class="fas fa-magic" aria-hidden="true"></i>
            <div><b>Inferred</b><br>Deduced from sync users: no link of the fleet explains it, so it is shown as uncertain.</div>
        </div>

        <MechanismBlock
            v-for="mechanism in edge.mechanisms"
            :key="mechanism.id"
            :edge="edge"
            :mechanism="mechanism"
            :index="index"
            :focused="focusMechanism === mechanism.id"
            @remove="$emit('remove', { mechanism: mechanism.id, edgeId: edge.id })"
        ></MechanismBlock>

        <div class="foot">
            <button type="button" class="btn btn-sm btn-outline-secondary" @click="$emit('locate', edge.id)">
                <i class="fas fa-crosshairs" aria-hidden="true"></i> Show on map
            </button>
        </div>
    </section>
</template>

<script>
import { edgeImpact, indexTopology } from "../map/mapModel"
import CutOffImpact from "./CutOffImpact.vue"
import LevelPill from "./LevelPill.vue"
import MechanismBlock from "./MechanismBlock.vue"
import { faintNote, nodeLabel, nodeUrl, plural, redundancyNote, stripScheme } from "./panelHelpers"

export default {
    name: "PanelLinkPanel",
    components: { CutOffImpact, LevelPill, MechanismBlock },
    props: {
        topology: {
            type: Object,
            required: true,
        },
        edgeId: {
            type: String,
            default: null,
        },
        // a mechanism id: its block opens and scrolls into view
        focusMechanism: {
            type: String,
            default: null,
        },
        // The findings the map highlights now
        highlightedFindings: {
            type: Array,
            default: null,
        },
    },
    computed: {
        index() {
            return indexTopology(this.topology)
        },
        edge() {
            return this.index.edges.get(this.edgeId) || null
        },
        fromLabel() {
            return nodeLabel(this.index, this.edge.from)
        },
        toLabel() {
            return nodeLabel(this.index, this.edge.to)
        },
        fromUrl() {
            return stripScheme(nodeUrl(this.index.nodes.get(this.edge.from)))
        },
        toUrl() {
            return stripScheme(nodeUrl(this.index.nodes.get(this.edge.to)))
        },
        allDisabled() {
            return this.edge.mechanisms.length > 0 && this.edge.mechanisms.every((mechanism) => mechanism.disabled)
        },
        arrowLevel() {
            return this.edge.events || !this.allDisabled ? this.edge.level : "disabled"
        },
        redundancy() {
            return redundancyNote(this.edge)
        },
        faint() {
            return faintNote(this.edge)
        },
        // The cut-offs this edge's broken mechanisms are behind
        impact() {
            return edgeImpact(this.topology, this.edge.id, this.index)
        },
    },
    methods: {
        plural,
    },
}
</script>

<style scoped>
.link-panel { font-size: 0.875rem; color: #212529; }
.head { padding: 12px 16px; }
.ends { display: flex; flex-direction: column; align-items: stretch; }
.end { display: block; border: 0; background: transparent; padding: 2px 8px; margin: 0 -8px; border-radius: 4px; text-align: left; cursor: pointer; min-width: 0; font-family: inherit; transition: background-color 150ms; }
.end:hover { background: rgba(48, 161, 219, .1); }
.end:focus-visible { outline: 2px solid #30a1db; outline-offset: 1px; }
.end b { display: block; font-size: 0.9375rem; color: #003a5a; font-weight: 600; line-height: 1.3; overflow-wrap: anywhere; }
.end small { display: block; font-size: 0.6875rem; color: #6c757d; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.arrow { margin: 2px 0 2px 8px; font-size: .75rem; width: 12px; color: #2c649d; opacity: .6; }
.arrow-degraded { color: #e09a00; opacity: 1; }
.arrow-broken { color: #dc3545; opacity: 1; }
.arrow-unknown, .arrow-disabled { color: #9d9d9c; opacity: 1; }
.meta { display: flex; align-items: center; gap: 8px; margin-top: 8px; flex-wrap: wrap; }
.muted { color: #6c757d; font-size: 0.75rem; }
.note { margin: 0; padding: 12px 16px; font-size: 0.75rem; color: #6c757d; }

.callout { display: flex; gap: 12px; margin: 0 16px 12px; padding: 8px 12px; border-radius: 4px; border-left: 3px solid; font-size: 0.8125rem; line-height: 1.45; }
.callout > i { margin-top: 3px; width: 14px; text-align: center; }
.c-degraded { background: var(--health-warning-tint, #fff6e0); border-color: #e09a00; color: #5c4000; }
.c-degraded > i { color: #e09a00; }
.c-info { background: #eef5fb; border-color: #30a1db; color: #1d3f5c; }
.c-info > i { color: #1d71b8; }
.c-plain { background: #f4f6f8; border-color: #9d9d9c; color: #495057; }
.c-plain > i { color: #616263; }

.foot { display: flex; gap: 8px; padding: 8px 16px; border-top: 1px solid var(--health-rule, #e3e6ea); }
</style>
