<template>
    <b-modal
        :visible="Boolean(request)"
        :title="title"
        size="md"
        no-close-on-backdrop
        header-class="sn-head"
        body-class="sn-body"
        footer-class="sn-foot"
        @hidden="$emit('close')"
    >
        <template v-if="request">
            <div class="sn-route" :aria-label="`Events go from ${route.from} to ${route.to}`">
                <div class="sn-end">
                    <small>From</small>
                    <b :title="route.from">{{ route.from }}</b>
                </div>
                <i :class="['fas', 'fa-long-arrow-alt-right', 'sn-arrow']" aria-hidden="true"></i>
                <div class="sn-end">
                    <small>To</small>
                    <b :title="route.to">{{ route.to }}</b>
                </div>
            </div>
            <p class="sn-where">
                Runs on <b>{{ request.serverName }}</b>, through its connection “{{ request.linkName }}” (#{{ request.linkId }}).
                The connection's filter rules apply.
            </p>

            <fieldset v-if="!jobId" class="sn-choices" :disabled="starting">
                <legend class="sn-legend">What to {{ verb.toLowerCase() }}</legend>
                <label
                    v-for="choice in techniques"
                    :key="choice.value"
                    :class="['sn-choice', { 'is-selected': technique === choice.value }]"
                >
                    <input v-model="technique" type="radio" :name="`sync-now-technique-${uid}`" :value="choice.value">
                    <span class="sn-choice-text">
                        <b>{{ choice.label }}</b>
                        <small>{{ choice.help(request.serverName, remoteName) }}</small>
                    </span>
                </label>
                <div v-if="technique === 'event'" class="sn-event">
                    <label :for="`sync-now-event-${uid}`">Event UUID</label>
                    <b-form-input
                        :id="`sync-now-event-${uid}`"
                        v-model="eventText"
                        size="sm"
                        autocomplete="off"
                        spellcheck="false"
                        placeholder="5f0c2b7e-1a2b-… or the event's URL"
                        :state="eventText === '' ? null : Boolean(body)"
                        @keydown.enter.prevent="start"
                    ></b-form-input>
                    <small v-if="eventText !== '' && !body" class="sn-invalid">No event UUID in this text.</small>
                    <small v-else-if="body && body.event && body.event !== eventText.trim()" class="sn-hint">
                        Event <code>{{ body.event }}</code>
                    </small>
                </div>
            </fieldset>

            <div v-else :class="['sn-run', `is-${outcome.state}`]" role="status" aria-live="polite">
                <div class="sn-run-head">
                    <i :class="['fas', runIcon]" aria-hidden="true"></i>
                    <b>{{ runTitle }}</b>
                    <span v-if="elapsed" class="sn-elapsed"><i class="far fa-clock" aria-hidden="true"></i> {{ elapsed }}</span>
                </div>
                <p v-if="outcome.state === 'running'" class="sn-run-text">
                    {{ techniqueLabel }}. When {{ request.serverName }} runs it as a background job, MFC follows that job
                    for up to 5 minutes.
                </p>
                <p v-else class="sn-run-text">{{ outcome.text }}</p>
            </div>

            <div v-if="error" class="sn-callout" role="alert">
                <i class="fas fa-times-circle" aria-hidden="true"></i>
                <div>{{ error }}</div>
            </div>
        </template>

        <template #modal-footer>
            <template v-if="!jobId">
                <b-button size="sm" variant="outline-secondary" :disabled="starting" @click="$emit('close')">Cancel</b-button>
                <b-button size="sm" variant="primary" :disabled="!body || starting" @click="start">
                    <b-spinner v-if="starting" small class="mr-1"></b-spinner>
                    <i v-else :class="['fas', directionIcon, 'mr-1']" aria-hidden="true"></i>{{ verb }} now
                </b-button>
            </template>
            <template v-else>
                <router-link :to="{ name: 'jobs.view', params: { job_id: jobId } }" class="sn-job-link">
                    Open the job <i class="fas fa-angle-right" aria-hidden="true"></i>
                </router-link>
                <b-button
                    size="sm"
                    :variant="outcome.state === 'running' ? 'outline-secondary' : 'primary'"
                    :title="outcome.state === 'running' ? 'It keeps running: the jobs list tells when it ends' : ''"
                    @click="$emit('close')"
                >Close</b-button>
            </template>
        </template>
    </b-modal>
</template>

<script>
// Pull or push now on one sync link: the technique, then the job's outcome. Used by the Strategic View's link panel
// and the server page's Synchronization tab
import connectionsApi from "@/api/connections"
import { formatDuration } from "@/helpers/jobs"
import { SYNC_TECHNIQUES, syncBody, syncOutcome, syncRoute, syncVerb } from "@/helpers/syncNow"

let uidCounter = 0

export default {
    name: "SyncNowModal",
    props: {
        // {serverId, serverName, linkId, linkName, remoteName?, direction: "pull" | "push"}; null when closed. The
        // server holds the connection named `linkName` in its MISP; `remoteName` is the server it points at, as MFC
        // names it (the connection's name when MFC doesn't know it)
        request: { type: Object, default: null },
    },
    data() {
        uidCounter += 1
        return {
            uid: uidCounter,
            technique: "full",
            eventText: "",
            starting: false,
            error: "",
            jobId: null,
            now: Date.now(),
            ticker: null,
        }
    },
    computed: {
        direction() {
            return this.request ? this.request.direction : "pull"
        },
        verb() {
            return syncVerb(this.direction)
        },
        directionIcon() {
            return this.direction === "push" ? "fa-upload" : "fa-download"
        },
        title() {
            return this.request ? `${this.verb} now` : ""
        },
        remoteName() {
            return this.request ? this.request.remoteName || this.request.linkName : ""
        },
        route() {
            return this.request ? syncRoute(this.direction, this.request.serverName, this.remoteName) : { from: "", to: "" }
        },
        techniques() {
            return SYNC_TECHNIQUES[this.direction] || []
        },
        techniqueLabel() {
            const choice = this.techniques.find((item) => item.value === this.technique)
            return choice ? choice.label : ""
        },
        body() {
            return syncBody(this.direction, this.technique, this.eventText)
        },
        job() {
            return this.jobId ? this.$store.getters["jobs/job"](this.jobId) : null
        },
        outcome() {
            return syncOutcome(this.job)
        },
        runIcon() {
            return {
                running: "fa-circle-notch fa-spin",
                ok: "fa-check-circle",
                error: "fa-times-circle",
            }[this.outcome.state] || "fa-minus-circle"
        },
        runTitle() {
            if (this.outcome.state === "running") {
                return `${this.direction === "push" ? "Pushing" : "Pulling"}…`
            }
            if (this.outcome.state === "ok") {
                return `${this.verb} done`
            }
            return this.outcome.state === "error" ? `${this.verb} failed` : `${this.verb} not run`
        },
        elapsed() {
            const job = this.job
            if (!job) {
                return ""
            }
            const start = job.started || job.created
            const end = job.finished || this.now / 1000
            return start ? formatDuration(Math.max(0, end - start)) : ""
        },
    },
    watch: {
        request: {
            immediate: true,
            handler(request, previous) {
                if (request && request !== previous) {
                    this.reset()
                }
            },
        },
        "outcome.state"(state, previous) {
            if (previous === "running" && state !== "running") {
                this.stopTicker()
                this.$emit("finished", this.job)
            }
        },
    },
    beforeDestroy() {
        this.stopTicker()
    },
    methods: {
        reset() {
            this.technique = "full"
            this.eventText = ""
            this.starting = false
            this.error = ""
            this.jobId = null
            this.stopTicker()
        },
        stopTicker() {
            clearInterval(this.ticker)
            this.ticker = null
        },
        start() {
            const body = this.body
            if (!body || this.starting || this.jobId) {
                return
            }
            this.starting = true
            this.error = ""
            connectionsApi.syncNow(this.request.serverId, this.request.linkId, body).then((answer) => {
                this.$store.commit("jobs/setJob", answer.job)
                this.$store.commit("jobs/track", answer.job_id)
                this.jobId = answer.job_id
                this.now = Date.now()
                this.ticker = setInterval(() => { this.now = Date.now() }, 1000)
                // It may have progressed, or ended, before this answer arrived
                this.$store.dispatch("jobs/fetch", answer.job_id).catch(() => {})
            }).catch((error) => {
                this.error = typeof error === "string" ? error : `Could not start the ${this.verb.toLowerCase()}`
            }).finally(() => {
                this.starting = false
            })
        },
    },
}
</script>

<style scoped>
.sn-route { display: grid; grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr); align-items: center; gap: 12px; padding: 10px 12px; border-radius: 6px; background: var(--health-focus-bg, #f2f7fb); }
.sn-end { min-width: 0; }
.sn-end small { display: block; font-size: 0.6875rem; letter-spacing: .02em; text-transform: uppercase; color: #6c757d; }
.sn-end b { display: block; font-size: 0.9375rem; font-weight: 600; color: #003a5a; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.sn-arrow { color: #2c649d; font-size: 1.125rem; }
.sn-where { margin: 8px 0 0; font-size: 0.8125rem; line-height: 1.45; color: #495057; overflow-wrap: anywhere; }

.sn-choices { margin: 16px 0 0; padding: 0; border: 0; min-width: 0; }
.sn-legend { margin: 0 0 8px; font-size: 0.75rem; font-weight: 600; letter-spacing: .02em; text-transform: uppercase; color: #495057; }
.sn-choice { display: flex; gap: 10px; align-items: flex-start; margin: 0 0 6px; padding: 8px 12px; border: 1px solid var(--health-rule, #e4e7ec); border-radius: 6px; cursor: pointer; transition: border-color 150ms, background-color 150ms; }
.sn-choice:hover { border-color: #9fc3e0; }
.sn-choice.is-selected { border-color: #30a1db; background: var(--health-selected-bg, #e8f1f8); }
.sn-choice:focus-within { outline: 2px solid #30a1db; outline-offset: 1px; }
.sn-choice input { margin-top: 3px; accent-color: #1d71b8; }
.sn-choice-text { min-width: 0; }
.sn-choice-text b { display: block; font-size: 0.875rem; font-weight: 600; color: #212529; }
.sn-choice-text small { display: block; margin-top: 2px; font-size: 0.75rem; line-height: 1.4; color: #6c757d; }
.sn-choices[disabled] .sn-choice { cursor: default; opacity: .7; }
.sn-event { margin: 10px 0 0 34px; }
.sn-event label { display: block; margin-bottom: 4px; font-size: 0.75rem; font-weight: 600; color: #495057; }
.sn-event small { display: block; margin-top: 4px; font-size: 0.75rem; }
.sn-invalid { color: var(--health-critical-ink, #b52a37); }
.sn-hint { color: #6c757d; }
.sn-hint code { color: #495057; font-size: 0.75rem; }

.sn-run { margin-top: 16px; padding: 12px; border-radius: 6px; border-left: 3px solid #30a1db; background: #f4f8fb; }
.sn-run.is-ok { border-color: var(--health-ok, #3aa564); background: #eef8f1; }
.sn-run.is-error { border-color: var(--health-critical, #dc3545); background: var(--health-critical-tint, #fdf0f1); }
.sn-run.is-other { border-color: #9d9d9c; background: #f4f6f8; }
.sn-run-head { display: flex; align-items: center; gap: 8px; font-size: 0.9375rem; }
.sn-run-head > i { width: 16px; text-align: center; color: #1d71b8; }
.sn-run.is-ok .sn-run-head > i { color: var(--health-ok-ink, #2a7a49); }
.sn-run.is-error .sn-run-head > i { color: var(--health-critical-ink, #b52a37); }
.sn-run.is-other .sn-run-head > i { color: #616263; }
.sn-elapsed { margin-left: auto; font-size: 0.75rem; color: #6c757d; font-variant-numeric: tabular-nums; }
.sn-run-text { margin: 6px 0 0 24px; font-size: 0.8125rem; line-height: 1.45; color: #343a40; overflow-wrap: anywhere; }

.sn-callout { display: flex; gap: 10px; margin-top: 12px; padding: 8px 12px; border-radius: 4px; border-left: 3px solid var(--health-critical, #dc3545); background: var(--health-critical-tint, #fdf0f1); color: #842029; font-size: 0.8125rem; }
.sn-callout > i { margin-top: 3px; }

.sn-job-link { margin-right: auto; font-size: 0.8125rem; }
</style>
