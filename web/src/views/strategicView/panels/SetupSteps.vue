<template>
    <div class="steps" aria-live="polite">
        <section v-for="row in rows" :key="row.serverId" class="server">
            <header class="server-head">
                <span class="server-name">{{ row.name }}</span>
                <span v-if="row.status === 'pending' && row.steps.length === 0" class="server-state">waiting</span>
            </header>
            <ol class="list">
                <li v-for="step in row.steps" :key="step.seq" :class="['step', `s-${step.status}`, { undone: step.undone }]">
                    <span class="mark" :title="statusLabel(step.status)">
                        <i :class="['fas', icon(step.status)]" aria-hidden="true"></i>
                        <span class="sr-only">{{ statusLabel(step.status) }}</span>
                    </span>
                    <span class="text">
                        <span class="label">{{ step.label }}</span>
                        <span v-if="step.message" class="message">{{ step.message }}</span>
                        <span v-if="step.undone" class="message">removed again by the rollback</span>
                    </span>
                </li>
                <li v-if="row.status === 'pending' && row.steps.length === 0" class="step s-waiting">
                    <span class="mark"><i class="far fa-circle" aria-hidden="true"></i></span>
                    <span class="text"><span class="label">Waiting for its turn</span></span>
                </li>
            </ol>
        </section>
    </div>
</template>

<script>
// The steps of a `sync_link` job, per server, as they happen (the job's progress events keep them current)
import { STEP_STATUS_LABEL, jobRows } from "../map/provisionModel"

const ICONS = {
    running: "fa-circle-notch fa-spin",
    ok: "fa-check-circle",
    warning: "fa-exclamation-circle",
    error: "fa-times-circle",
    skipped: "fa-minus-circle",
    kept: "fa-lock",
}

export default {
    name: "PanelSetupSteps",
    props: {
        job: { type: Object, required: true },
    },
    computed: {
        rows() {
            return jobRows(this.job)
        },
    },
    methods: {
        icon(status) {
            return ICONS[status] || "fa-circle"
        },
        statusLabel(status) {
            return STEP_STATUS_LABEL[status] || status
        },
    },
}
</script>

<style scoped>
.steps { display: flex; flex-direction: column; gap: 12px; }
.server-head { display: flex; align-items: baseline; gap: 8px; margin-bottom: 4px; }
.server-name { font-weight: 600; font-size: 0.8125rem; color: #003a5a; }
.server-state { font-size: 0.6875rem; color: #6c757d; }
.list { list-style: none; margin: 0; padding: 0 0 0 2px; border-left: 2px solid #e3e6ea; }
.step { display: flex; gap: 8px; padding: 3px 0 3px 10px; position: relative; font-size: 0.8125rem; line-height: 1.4; }
.mark { width: 14px; flex: none; text-align: center; margin-left: -18px; background: #fff; }
.mark i { font-size: .8125rem; }
.text { display: flex; flex-direction: column; min-width: 0; }
.label { color: #212529; overflow-wrap: anywhere; }
.message { font-size: 0.75rem; color: #6c757d; overflow-wrap: anywhere; }
.s-running .mark i { color: #1d71b8; }
.s-ok .mark i { color: #2c649d; }
.s-warning .mark i { color: #e09a00; }
.s-error .mark i { color: #dc3545; }
.s-error .message { color: #842029; }
.s-skipped .mark i, .s-waiting .mark i, .s-kept .mark i { color: #9d9d9c; }
.s-skipped .label, .s-waiting .label { color: #6c757d; }
.undone .label { text-decoration: line-through; text-decoration-color: #9d9d9c; }
</style>
