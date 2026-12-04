<template>
    <b-modal
        :visible="removal.open"
        :title="title"
        size="md"
        scrollable
        no-close-on-backdrop
        header-class="rm-head"
        body-class="rm-body"
        @hidden="$emit('close')"
    >
        <p v-if="removal.loading" class="rm-state" role="status"><i class="fas fa-circle-notch fa-spin mr-1" aria-hidden="true"></i> Working out what it would stop…</p>
        <div v-else-if="removal.error && !plan" class="rm-callout rm-broken" role="alert"><i class="fas fa-times-circle" aria-hidden="true"></i><div>{{ removal.error }}</div></div>
        <template v-else-if="plan">
            <section class="rm-section">
                <h3 class="rm-title"><span class="rm-num">1</span> What stops</h3>
                <p v-if="loss" class="rm-lead stop">{{ loss }}</p>
                <p v-else class="rm-lead">Nothing stops: every server it reaches gets these events another way.</p>
                <ul v-if="stops.length > 1" class="rm-list">
                    <li v-for="entry in stops" :key="entry.node"><b>{{ name(entry.node) }}</b> <span class="muted">from {{ entry.sources.map(name).join(', ') }}</span></li>
                </ul>
                <p v-if="outside.length" class="rm-line">Servers you don't manage stop receiving them too: {{ outside.map((entry) => name(entry.node)).join(', ') }}.</p>
                <div v-if="still.length" class="rm-line">
                    <span class="muted">Still reached another way:</span>
                    <ul class="rm-list"><li v-for="line in still" :key="line">{{ line }}</li></ul>
                </div>
                <p v-if="plan.broken_now" class="rm-line muted"><i class="fas fa-info-circle" aria-hidden="true"></i> Its test fails today: this is what it is configured to carry, nothing goes through it now.</p>
                <p class="rm-line muted small">The map shows the servers it would cut off while this is open.</p>
            </section>

            <section v-if="plan.others && plan.others.length" class="rm-section">
                <h3 class="rm-title"><span class="rm-num">2</span> Also stops</h3>
                <p class="rm-line">The entry also carries {{ plan.others.map((other) => other.kind).join(' and ') }}: deleting it stops {{ plan.others.length === 1 ? 'that' : 'those' }} too.</p>
                <div v-if="plan.soft" class="rm-soft">
                    <div><b>{{ plan.soft.label }}</b></div>
                    <div class="muted small">{{ softLoss || 'Nothing stops then.' }}</div>
                </div>
            </section>

            <section class="rm-section">
                <h3 class="rm-title"><span class="rm-num">{{ lostNumber }}</span> Lost for good</h3>
                <ul v-if="plan.kind === 'undo'" class="rm-list">
                    <li>the entry {{ entryName }} and its settings, filter rules included</li>
                    <li>the sync user the setup created, and its API key</li>
                </ul>
                <ul v-else class="rm-list">
                    <li>the entry "{{ plan.entry.name }}" ({{ plan.entry.url }})<span v-if="plan.entry.settings.length">: {{ plan.entry.settings.join(', ') }}</span></li>
                    <li v-for="rules in plan.entry.rules" :key="rules">{{ rules }}</li>
                    <li v-if="!plan.entry.rules.length" class="muted">no filter rules</li>
                </ul>
            </section>

            <section class="rm-section">
                <h3 class="rm-title"><span class="rm-num">{{ lostNumber + 1 }}</span> What changes</h3>
                <div v-for="change in plan.changes" :key="change.server" class="rm-change">
                    <div class="rm-server">{{ change.name }}</div>
                    <ul class="rm-list"><li v-for="(line, i) in change.lines" :key="i">{{ line }}</li></ul>
                </div>
            </section>

            <section class="rm-section">
                <h3 class="rm-title"><span class="rm-num">{{ lostNumber + 2 }}</span> What stays</h3>
                <ul class="rm-list"><li v-for="line in plan.stays" :key="line">{{ line }}</li></ul>
            </section>
            <div v-if="removal.error" class="rm-callout rm-broken" role="alert"><i class="fas fa-times-circle" aria-hidden="true"></i><div>{{ removal.error }}</div></div>
        </template>

        <template #modal-footer>
            <b-button size="sm" variant="outline-secondary" :disabled="removal.running" @click="$emit('close')">Cancel</b-button>
            <b-button v-if="plan && plan.soft" size="sm" variant="outline-primary" :disabled="removal.running" @click="$emit('confirm', 'turn_off')">
                {{ plan.soft.label }}
            </b-button>
            <b-button size="sm" variant="danger" :disabled="!plan || removal.running" @click="$emit('confirm', 'delete')">
                <b-spinner v-if="removal.running" small class="mr-1"></b-spinner>{{ plan ? plan.confirm : 'Delete' }}
            </b-button>
        </template>
    </b-modal>
</template>

<script>
// Removing a sync link, or undoing a setup: what it would stop first, then what it changes, loses and keeps
import { lossSentence, stillLines } from "../map/provisionModel"

export default {
    name: "PanelRemoveLinkModal",
    props: {
        // connectMixin's `removal`: {open, plan, loading, error, running}
        removal: { type: Object, required: true },
        index: { type: Object, required: true },
    },
    computed: {
        plan() {
            return this.removal.plan
        },
        title() {
            if (this.plan && this.plan.kind === "undo") {
                const title = this.plan.setup && this.plan.setup.title ? this.plan.setup.title.replace(/^Set up sync: /, "") : ""
                return title ? `Undo the setup of "${title}"` : "Undo this setup"
            }
            if (this.plan && this.plan.entry) {
                return `Remove the sync link "${this.plan.entry.name}" on ${this.plan.holder_name}`
            }
            return "Remove a sync link"
        },
        impact() {
            return (this.plan && this.plan.impact) || {}
        },
        stops() {
            return this.impact.stops || []
        },
        outside() {
            return this.impact.outside || []
        },
        loss() {
            return lossSentence(this.impact, this.index.labels)
        },
        still() {
            return stillLines(this.impact, this.index.labels)
        },
        softLoss() {
            return this.plan && this.plan.soft ? lossSentence(this.plan.soft.impact, this.index.labels) : null
        },
        lostNumber() {
            return this.plan && this.plan.others && this.plan.others.length ? 3 : 2
        },
        entryName() {
            const objects = (this.plan && this.plan.setup && this.plan.setup.objects) || []
            const entry = objects.find((item) => item.object === "entry")
            if (!entry) {
                return ""
            }
            return entry.label ? `${entry.label} (#${entry.id})` : `#${entry.id}`
        },
    },
    methods: {
        name(key) {
            return (this.index.labels && this.index.labels.get(key)) || (this.index.nodes.get(key) || {}).label || key
        },
    },
}
</script>

<style scoped>
.rm-state { margin: 0; color: #6c757d; font-size: 0.875rem; }
.rm-section { padding: 10px 0; border-top: 1px solid #e3e6ea; font-size: 0.875rem; }
.rm-section:first-child { border-top: 0; padding-top: 0; }
.rm-title { display: flex; align-items: center; gap: 8px; margin: 0 0 6px; font-size: 0.75rem; font-weight: 600; letter-spacing: .02em; text-transform: uppercase; color: #495057; }
.rm-num { width: 18px; height: 18px; border-radius: 50%; display: grid; place-items: center; background: #eef1f5; color: #495057; font-size: 0.6875rem; }
.rm-lead { margin: 0 0 4px; font-size: 0.9375rem; line-height: 1.4; }
.rm-lead.stop { color: #842029; font-weight: 600; }
.rm-line { margin: 4px 0 0; line-height: 1.45; }
.rm-list { margin: 4px 0 0; padding-left: 18px; line-height: 1.45; }
.rm-list li { overflow-wrap: anywhere; }
.rm-soft { margin-top: 8px; padding: 8px 10px; border-radius: 4px; background: #eef5fb; border-left: 3px solid #30a1db; }
.rm-change { margin-top: 4px; }
.rm-server { font-weight: 600; color: #003a5a; }
.rm-callout { display: flex; gap: 10px; margin-top: 8px; padding: 8px 12px; border-radius: 4px; border-left: 3px solid; font-size: 0.8125rem; }
.rm-broken { background: #fdf0f1; border-color: #dc3545; color: #842029; }
.muted { color: #6c757d; }
.small { font-size: 0.75rem; }
</style>
