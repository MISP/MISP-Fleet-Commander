<template>
    <div class="impact" role="group" :aria-label="title">
        <i class="fas fa-unlink" aria-hidden="true"></i>
        <div class="body">
            <b>{{ title }}</b>
            <p class="sentence">{{ sentence }}</p>
            <button
                type="button"
                :class="['toggle', { on: highlighted }]"
                :aria-pressed="highlighted ? 'true' : 'false'"
                @click="$emit('highlight', highlighted ? null : impact.findings)"
            >
                <i :class="['fas', highlighted ? 'fa-eye-slash' : 'fa-eye']" aria-hidden="true"></i>
                {{ highlighted ? "Clear highlight" : "Highlight on map" }}
            </button>
        </div>
    </div>
</template>

<script>
import { impactSentence } from "../map/mapModel"

// What a broken link, or a server that won't forward, cuts off: the cut-offs it is behind, in Needs attention's words
export default {
    name: "PanelCutOffImpact",
    props: {
        // From mapModel's edgeImpact() / serverImpact()
        impact: {
            type: Object,
            required: true,
        },
        index: {
            type: Object,
            required: true,
        },
        // The findings the map highlights now
        highlightedFindings: {
            type: Array,
            default: null,
        },
        title: {
            type: String,
            default: "What it cuts off",
        },
    },
    computed: {
        sentence() {
            return `${impactSentence(this.impact, this.index)}.`
        },
        highlighted() {
            const shown = this.highlightedFindings
            return Array.isArray(shown) && shown.length === this.impact.findings.length
                && this.impact.findings.every((id) => shown.includes(id))
        },
    },
}
</script>

<style scoped>
.impact { display: flex; gap: 12px; margin: 0 16px 12px; padding: 8px 12px; border-radius: 4px; border-left: 3px solid #dc3545; background: var(--health-critical-tint, #fbe9eb); color: #6b1d25; font-size: 0.8125rem; line-height: 1.45; }
.impact > i { margin-top: 3px; width: 14px; text-align: center; color: #dc3545; }
.body { min-width: 0; flex: 1; }
.sentence { margin: 0; overflow-wrap: break-word; }
.toggle { display: inline-flex; align-items: center; gap: 6px; margin-top: 6px; padding: 2px 8px; border: 1px solid rgba(181, 42, 55, .35); border-radius: 4px; background: #fff; color: #8f2230; font-size: 0.75rem; font-weight: 500; font-family: inherit; cursor: pointer; transition: background-color 150ms, border-color 150ms; }
.toggle:hover { background: #fff5f6; border-color: #b52a37; }
.toggle:focus-visible { outline: 2px solid #30a1db; outline-offset: 1px; }
.toggle.on { background: #b52a37; border-color: #b52a37; color: #fff; }
</style>
