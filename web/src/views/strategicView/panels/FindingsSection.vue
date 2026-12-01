<template>
    <section class="findings" aria-label="Findings">
        <div class="head">
            <div class="head-main">
                <div class="title">Findings</div>
                <div class="subtitle">Where a normal event would not reach</div>
            </div>
            <span class="count" :class="{ 'count-none': findings.length === 0 }">{{ findings.length }}</span>
        </div>

        <p v-if="findings.length === 0" class="empty">
            <i class="fas fa-check-circle" aria-hidden="true"></i>
            Nothing is cut off: every server gets what its configuration says it should.
        </p>

        <div v-else class="list">
            <button
                v-for="finding in findings"
                :key="finding.id"
                type="button"
                :class="['finding', { active: finding.id === activeId }]"
                :aria-pressed="finding.id === activeId ? 'true' : 'false'"
                @click="toggle(finding)"
            >
                <span :class="['finding-icon', finding.kind === 'cutoff' ? 'f-cut' : 'f-sg']">
                    <i :class="['fas', finding.kind === 'cutoff' ? 'fa-unlink' : 'fa-user-slash']" aria-hidden="true"></i>
                </span>
                <span class="finding-body">
                    <b>{{ finding.title }}</b>
                    <small>{{ meta(finding) }}</small>
                </span>
                <span class="on-map"><i class="fas fa-eye" aria-hidden="true"></i> On map</span>
                <i class="fas fa-chevron-right go" aria-hidden="true"></i>
            </button>
            <div v-if="activeId" class="foot">
                <span class="foot-on">Highlighted on the map</span>
                <button type="button" class="clear" @click="$emit('focus', null)">Clear highlight</button>
            </div>
        </div>
    </section>
</template>

<script>
import { allFindings, indexTopology } from "../map/mapModel"
import { findingMeta } from "./panelHelpers"
import { agoLabel } from "@/helpers/linkHealth"

export default {
    name: "PanelFindingsSection",
    props: {
        topology: {
            type: Object,
            required: true,
        },
        activeId: {
            type: String,
            default: null,
        },
    },
    computed: {
        findings() {
            return allFindings(this.topology)
        },
        index() {
            return indexTopology(this.topology)
        },
    },
    methods: {
        meta(finding) {
            return findingMeta(this.index, finding, (since) => agoLabel(since, Date.now()).replace(/ ago$/, ""))
        },
        toggle(finding) {
            this.$emit("focus", finding.id === this.activeId ? null : finding.id)
        },
    },
}
</script>

<style scoped>
.findings { font-size: 0.875rem; color: #212529; border-bottom: 8px solid #f4f5f7; }
.head { display: flex; align-items: flex-start; gap: 12px; padding: 12px 16px; }
.head-main { flex: 1; min-width: 0; }
.title { font-weight: 600; font-size: 1rem; line-height: 1.3; color: #003a5a; }
.subtitle { font-size: 0.75rem; color: #6c757d; margin-top: 2px; }
.count { font-size: 0.6875rem; font-weight: 600; background: #1d71b8; color: #fff; border-radius: 9px; padding: 0 6px; min-width: 18px; text-align: center; }
.count-none { background: #eef1f5; color: #495057; }
.empty { margin: 0; padding: 4px 16px 16px; font-size: 0.8125rem; color: #6c757d; }
.empty i { color: #2c649d; margin-right: 4px; }
.list { display: flex; flex-direction: column; border-top: 1px solid var(--health-rule, #e3e6ea); }
.finding { display: flex; align-items: center; gap: 12px; width: 100%; padding: 8px 16px; border: 0; border-bottom: 1px solid var(--health-rule, #e3e6ea); background: transparent; text-align: left; cursor: pointer; font-family: inherit; transition: background-color 150ms; }
.finding:hover { background: var(--health-focus-bg, #f4f8fc); }
.finding:focus-visible { outline: 2px solid #30a1db; outline-offset: -2px; }
.finding.active { background: var(--health-selected-bg, #e8f1f9); box-shadow: inset 3px 0 0 #1d71b8; }
.finding-icon { flex: 0 0 28px; width: 28px; height: 28px; border-radius: 6px; display: grid; place-items: center; font-size: .75rem; }
.f-cut { background: #fbe9eb; color: #dc3545; }
.f-sg { background: #fff3d6; color: #8a5a00; }
.finding-body { flex: 1; min-width: 0; }
.finding-body b { display: block; font-size: 0.8125rem; font-weight: 500; line-height: 1.35; color: #212529; }
.finding-body small { display: block; font-size: 0.6875rem; color: #6c757d; margin-top: 2px; }
.go { color: #ced4da; font-size: .625rem; transition: transform 150ms, color 150ms; }
.finding:hover .go { color: #1d71b8; transform: translateX(2px); }
.on-map { display: none; align-items: center; gap: 4px; font-size: .6875rem; font-weight: 600; color: #1d71b8; white-space: nowrap; }
.finding.active .on-map { display: inline-flex; }
.finding.active .go { display: none; }
.foot { display: flex; align-items: center; gap: 8px; min-height: 32px; padding: 4px 16px; font-size: .6875rem; color: #2c649d; }
.clear { margin-left: auto; border: 0; background: transparent; color: #1d71b8; padding: 0; font-size: .6875rem; cursor: pointer; }
.clear:hover { text-decoration: underline; }
</style>
