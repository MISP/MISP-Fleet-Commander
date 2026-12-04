<template>
    <section class="trace-form" aria-label="Trace a real event">
        <div class="head">
            <div class="head-main">
                <div class="title">Trace a real event</div>
                <div class="subtitle">Asks every server you manage whether it holds the event, then compares with where it should be.</div>
            </div>
            <transition name="tf-fade">
                <span v-if="running || starting" class="busy" role="status"><i class="fas fa-circle-notch fa-spin" aria-hidden="true"></i> asking</span>
            </transition>
        </div>

        <form class="ask" @submit.prevent="submit">
            <label class="tf-label" for="trace-uuid">Event</label>
            <div class="ask-row">
                <b-form-input
                    id="trace-uuid"
                    v-model="text"
                    size="sm"
                    autocomplete="off"
                    spellcheck="false"
                    placeholder="Event UUID, or a link to the event"
                    :state="invalid ? false : null"
                    aria-describedby="trace-uuid-hint"
                    @input="touched = false"
                ></b-form-input>
                <b-button type="submit" size="sm" variant="primary" class="text-nowrap" :disabled="starting || running || !text.trim()">
                    <i class="fas fa-satellite-dish mr-1" aria-hidden="true"></i>Trace
                </b-button>
            </div>
            <div id="trace-uuid-hint" :class="['tf-hint', { bad: invalid }]">
                <template v-if="invalid">No event UUID in this text.</template>
                <template v-else-if="uuid && uuid !== text.trim().toLowerCase()">Traces {{ uuid }}</template>
                <template v-else>One lookup per server, in the background: it shows on the Jobs page too.</template>
            </div>
        </form>

        <div v-if="job" class="status">
            <template v-if="running">
                <div class="progress-line">
                    <span>Asked {{ done }} of {{ total }} server{{ total === 1 ? "" : "s" }}…</span>
                    <button type="button" class="link-btn" :disabled="cancelling" @click="$emit('cancel')">{{ cancelling ? "Cancelling…" : "Cancel" }}</button>
                </div>
                <div class="bar" role="progressbar" :aria-valuenow="done" aria-valuemin="0" :aria-valuemax="total">
                    <span :style="{ width: `${total ? Math.round(100 * done / total) : 0}%` }"></span>
                </div>
            </template>
            <div v-else class="progress-line">
                <span :title="askedTitle">{{ askedText }}</span>
                <span class="actions">
                    <button type="button" class="link-btn" :disabled="starting" @click="$emit('trace', job.params.uuid)">Ask again</button>
                    <router-link class="link-btn" :to="{ name: 'jobs.view', params: { job_id: job.id } }">Jobs page</router-link>
                </span>
            </div>
        </div>

        <div v-if="recentOthers.length" class="recent">
            <span class="tf-label">Recent</span>
            <div class="chips">
                <button
                    v-for="entry in recentOthers"
                    :key="entry.id"
                    type="button"
                    class="chip"
                    :title="`${entry.uuid} · ${absolute(entry.created)}`"
                    @click="$emit('open', entry.id)"
                >
                    <span class="chip-id">{{ entry.uuid.slice(0, 8) }}</span>
                    <span class="chip-when">{{ relative(entry.created) }}</span>
                </button>
            </div>
        </div>

        <div v-if="error" class="callout c-broken" role="alert">
            <i class="fas fa-exclamation-circle" aria-hidden="true"></i>
            <div><b>Could not trace this event</b><br>{{ error }}</div>
        </div>
    </section>
</template>

<script>
import moment from "moment"
import topologyApi from "@/api/topology"
import { findUuid, jobFinished } from "../map/traceModel"

// The column rebuilds the form each time it comes back from a selection: the list is asked again only after a while,
// or when a trace starts
const RECENT_FRESH_MS = 30000
const recentCache = { at: 0, list: [] }

export default {
    name: "PanelTraceForm",
    props: {
        // The trace shown (a job of kind `event_trace`, kept current by the jobs store), or null
        job: { type: Object, default: null },
        starting: { type: Boolean, default: false },
        cancelling: { type: Boolean, default: false },
        error: { type: String, default: "" },
    },
    data() {
        return {
            text: this.job && this.job.params ? this.job.params.uuid || "" : "",
            touched: false,
            recent: [],
        }
    },
    computed: {
        uuid() {
            return findUuid(this.text)
        },
        invalid() {
            return this.touched && Boolean(this.text.trim()) && !this.uuid
        },
        running() {
            return Boolean(this.job) && !jobFinished(this.job)
        },
        total() {
            return this.job ? this.job.total || (this.job.results || []).length : 0
        },
        done() {
            if (!this.job) {
                return 0
            }
            const results = this.job.results || []
            return results.length ? results.filter((result) => result.status !== "pending").length : this.job.done || 0
        },
        askedText() {
            const when = this.job.finished || this.job.created
            const count = `${this.total} server${this.total === 1 ? "" : "s"}`
            return this.job.status === "cancelled" ? `Cancelled after ${this.done} of ${count}` : `Asked ${count} ${this.relative(when)}`
        },
        askedTitle() {
            return this.absolute(this.job.finished || this.job.created)
        },
        // The latest trace of each other event (reopening one doesn't start a new job)
        recentOthers() {
            const seen = new Set([this.job && this.job.params ? this.job.params.uuid : null])
            const others = []
            for (const entry of this.recent) {
                if (!seen.has(entry.uuid)) {
                    seen.add(entry.uuid)
                    others.push(entry)
                }
            }
            return others.slice(0, 5)
        },
    },
    methods: {
        submit() {
            this.touched = true
            if (this.uuid) {
                this.text = this.uuid
                this.$emit("trace", this.uuid)
            }
        },
        relative(time) {
            return time ? moment.unix(time).fromNow() : ""
        },
        absolute(time) {
            return time ? moment.unix(time).format("LLL") : ""
        },
        async loadRecent(force = false) {
            if (!force && Date.now() - recentCache.at < RECENT_FRESH_MS) {
                this.recent = recentCache.list
                return
            }
            try {
                const answer = await topologyApi.recentTraces(20)
                recentCache.list = ((answer && answer.jobs) || [])
                    .map((job) => ({ id: job.id, uuid: (job.params && job.params.uuid) || "", created: job.created }))
                    .filter((entry) => entry.uuid)
                recentCache.at = Date.now()
                this.recent = recentCache.list
            } catch (error) {
                this.recent = []  // A convenience: nothing to show
            }
        },
    },
    watch: {
        "job.id"(id, previous) {
            if (this.job && this.job.params && this.job.params.uuid) {
                this.text = this.job.params.uuid
            }
            if (id && previous) {
                this.loadRecent(true)
            }
        },
    },
    mounted() {
        this.loadRecent()
    },
}
</script>

<style scoped>
.trace-form { font-size: 0.875rem; color: #212529; border-bottom: 8px solid #f4f5f7; }
.head { display: flex; align-items: flex-start; gap: 12px; padding: 12px 16px 8px; }
.head-main { flex: 1; min-width: 0; }
.title { font-weight: 600; font-size: 1rem; line-height: 1.3; color: #003a5a; }
.subtitle { font-size: 0.75rem; color: #6c757d; margin-top: 2px; }
.busy { flex: 0 0 auto; display: inline-flex; align-items: center; gap: 5px; padding: 1px 8px; border-radius: 10px; background: #e8f1f8; color: #1d71b8; font-size: 0.7rem; font-weight: 600; }

.ask { padding: 4px 16px 10px; margin: 0; }
.tf-label { display: block; margin: 0 0 4px; font-size: 0.75rem; font-weight: 600; color: #495057; }
.ask-row { display: flex; gap: 8px; }
.ask-row .form-control { flex: 1; min-width: 0; font-family: SFMono-Regular, Menlo, Monaco, Consolas, monospace; font-size: 0.75rem; }
.tf-hint { margin-top: 4px; font-size: 0.6875rem; color: #6c757d; line-height: 1.35; overflow-wrap: anywhere; }
.tf-hint.bad { color: #b52a37; }

.status { padding: 0 16px 12px; }
.progress-line { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; font-size: 0.75rem; color: #495057; }
.actions { display: inline-flex; gap: 12px; flex: 0 0 auto; }
.bar { height: 4px; margin-top: 6px; border-radius: 2px; background: #e9ecef; overflow: hidden; }
.bar span { display: block; height: 100%; background: #1d71b8; transition: width 250ms ease-out; }

.link-btn { border: 0; background: transparent; padding: 0; color: #1d71b8; font-size: 0.75rem; font-weight: 600; cursor: pointer; text-decoration: none; }
.link-btn:hover:not(:disabled) { text-decoration: underline; }
.link-btn:disabled { color: #adb5bd; cursor: default; }
.link-btn:focus-visible, .chip:focus-visible { outline: 2px solid #30a1db; outline-offset: 1px; }

.recent { padding: 0 16px 12px; }
.chips { display: flex; flex-wrap: wrap; gap: 6px; }
.chip { display: inline-flex; align-items: baseline; gap: 6px; border: 1px solid #d7e2ee; border-radius: 12px; background: #f6f9fc; padding: 1px 9px; font-size: 0.6875rem; color: #003a5a; cursor: pointer; transition: background 150ms, border-color 150ms; }
.chip:hover { background: #e8f1f8; border-color: #b9d0e6; }
.chip-id { font-family: SFMono-Regular, Menlo, Monaco, Consolas, monospace; font-weight: 600; }
.chip-when { color: #6c757d; }

.callout { display: flex; gap: 10px; margin: 0 16px 14px; padding: 8px 10px; border-radius: 6px; font-size: 0.8125rem; line-height: 1.4; }
.callout i { margin-top: 3px; }
.c-broken { background: #fbe9eb; color: #8c1c27; }

.tf-fade-enter-active, .tf-fade-leave-active { transition: opacity 150ms; }
.tf-fade-enter, .tf-fade-leave-to { opacity: 0; }
</style>
