<template>
<section class="app-panel" aria-labelledby="app-panel-title">
    <header class="app-head">
        <h5 id="app-panel-title" class="app-title">
            <i class="fas fa-server app-title-icon" aria-hidden="true"></i>App
        </h5>
        <div class="app-refresh">
            <span v-if="status && !error" class="checked-at" :title="checkedAtText">Checked {{ formatAgo(status.checked_at, now) }}</span>
            <b-button
                size="sm"
                variant="outline-secondary"
                class="refresh-button"
                :disabled="loading || running !== null"
                @click="$emit('refresh')"
            >
                <i :class="['fas fa-rotate-right', { 'fa-spin': loading }]" aria-hidden="true"></i>
                {{ loading ? "Checking…" : "Check again" }}
            </b-button>
        </div>
    </header>

    <div v-if="!status && loading" class="app-state">
        <b-spinner small variant="secondary"></b-spinner>
        <span>Checking the database, the workers, Redis and the configuration…</span>
    </div>
    <div v-else-if="!status && error" class="app-state is-error">
        <i class="fas fa-triangle-exclamation" aria-hidden="true"></i>
        <span>Could not check the app: {{ error }}</span>
        <b-button size="sm" variant="outline-secondary" @click="$emit('refresh')">Try again</b-button>
    </div>

    <template v-else-if="status">
        <div v-if="!searching" :class="['app-summary', `is-${summary.status}`]" role="status">
            <span class="summary-icon" aria-hidden="true">
                <i :class="summaryIcon"></i>
            </span>
            <div class="summary-text">
                <div class="summary-title">{{ summary.title }}</div>
                <div class="summary-subtitle">
                    {{ summary.subtitle }}<template v-if="error"> · <span class="summary-error">the last check failed: {{ error }}</span></template>
                </div>
            </div>
        </div>

        <div v-if="shown.checks.length > 0" class="app-group">
            <h6 class="group-title">Health</h6>
            <div class="group-card">
                <div
                    v-for="check in shown.checks" :key="check.key"
                    :id="`app-check-${check.key}`"
                    :class="['app-row', `is-${check.status}`]"
                >
                    <i :class="[checkIcon(check.key), 'row-icon']" aria-hidden="true"></i>
                    <div class="row-body">
                        <div class="row-heading">
                            <span class="row-title">{{ check.title }}</span>
                            <span :class="['status-pill', `is-${check.status}`]">
                                <span class="health-dot" aria-hidden="true"></span>{{ statusLabel(check.status) }}
                            </span>
                        </div>
                        <div class="row-summary">{{ check.summary }}</div>
                        <ul v-if="check.details && check.details.length > 0" class="row-details">
                            <li v-for="(detail, index) in check.details" :key="index">
                                <template v-for="(part, partIndex) in codeSegments(detail)">
                                    <code v-if="part.code" :key="partIndex">{{ part.text }}</code>
                                    <span v-else :key="partIndex">{{ part.text }}</span>
                                </template>
                            </li>
                        </ul>
                        <p v-if="check.hint" :class="['row-hint', `is-${check.status}`]">
                            <i class="fas fa-arrow-right" aria-hidden="true"></i>
                            <span>
                                <template v-for="(part, partIndex) in codeSegments(check.hint)">
                                    <code v-if="part.code" :key="partIndex">{{ part.text }}</code>
                                    <span v-else :key="partIndex">{{ part.text }}</span>
                                </template>
                            </span>
                        </p>
                        <b-button
                            v-if="fixFor(check, status)"
                            size="sm"
                            variant="primary"
                            class="fix-button"
                            :disabled="running !== null || loading"
                            @click="run(fixFor(check, status), true)"
                        >
                            <b-spinner v-if="running === fixFor(check, status).key" small class="mr-1"></b-spinner>
                            {{ running === fixFor(check, status).key ? fixFor(check, status).running : fixFor(check, status).fix }}
                        </b-button>

                        <template v-if="check.key === 'scheduler' && tasks.length > 0">
                            <button
                                type="button"
                                class="link-action tasks-toggle"
                                :aria-expanded="tasksOpen ? 'true' : 'false'"
                                aria-controls="app-scheduled-tasks"
                                @click="tasksOpen = !tasksOpen"
                            >
                                <i :class="['fas', tasksOpen ? 'fa-chevron-up' : 'fa-chevron-down']" aria-hidden="true"></i>
                                {{ tasksOpen ? "Hide the tasks" : `Show the ${tasks.length} tasks` }}
                            </button>
                            <b-collapse id="app-scheduled-tasks" v-model="tasksOpen">
                                <div class="tasks-table" role="table" aria-label="Scheduled tasks">
                                    <div class="tasks-row is-head" role="row">
                                        <span role="columnheader">Task</span>
                                        <span role="columnheader">Schedule</span>
                                        <span role="columnheader">Last run</span>
                                        <span role="columnheader" class="is-number">Took</span>
                                    </div>
                                    <div
                                        v-for="task in tasks" :key="task.name"
                                        :class="['tasks-row', `is-${taskState(task).status}`]"
                                        role="row"
                                    >
                                        <span role="cell" class="task-name">
                                            <span class="health-dot" :title="taskState(task).label" aria-hidden="true"></span>
                                            <span>
                                                {{ task.label }}
                                                <span class="sr-only">({{ taskState(task).label }})</span>
                                                <span v-if="task.state === 'failed' || task.state === 'late'" class="task-problem">
                                                    {{ taskProblem(task) }}
                                                </span>
                                            </span>
                                        </span>
                                        <span role="cell" class="task-schedule">{{ task.schedule }}</span>
                                        <span role="cell" class="task-last">{{ task.last ? formatAgo(task.last.started, now) : "Not run yet" }}</span>
                                        <span role="cell" class="is-number">{{ task.last && task.state !== 'running' ? formatDuration(task.last.duration) : task.state === 'running' ? "running" : "–" }}</span>
                                    </div>
                                </div>
                            </b-collapse>
                        </template>
                    </div>
                </div>
            </div>
        </div>

        <div v-if="shown.actions.length > 0" class="app-group">
            <h6 class="group-title">Maintenance</h6>
            <div class="group-card">
                <div
                    v-for="action in shown.actions" :key="action.key"
                    :id="`app-action-${action.key}`"
                    :class="['app-row', 'is-action', { 'is-recommended': isRecommended(action.key) }]"
                >
                    <i :class="[action.icon, 'row-icon']" aria-hidden="true"></i>
                    <div class="row-body">
                        <div class="row-title">{{ action.title }}</div>
                        <p class="row-description">
                            <template v-for="(part, partIndex) in codeSegments(action.description)">
                                <code v-if="part.code" :key="partIndex">{{ part.text }}</code>
                                <span v-else :key="partIndex">{{ part.text }}</span>
                            </template>
                        </p>
                        <div v-if="actionFacts(action.key, status, now)" class="row-facts">{{ actionFacts(action.key, status, now) }}</div>

                        <div v-if="results[action.key]" :class="['action-result', results[action.key].ok ? 'is-ok' : 'is-failed']" role="status">
                            <div class="result-message">
                                <i :class="['fas', results[action.key].ok ? 'fa-circle-check' : 'fa-circle-exclamation']" aria-hidden="true"></i>
                                <span>{{ results[action.key].message }}</span>
                                <button type="button" class="result-dismiss" aria-label="Dismiss" @click="$delete(results, action.key)">
                                    <i class="fas fa-xmark" aria-hidden="true"></i>
                                </button>
                            </div>
                            <ul v-if="results[action.key].details.length > 0" class="result-details">
                                <li v-for="(detail, index) in results[action.key].details" :key="index">{{ detail }}</li>
                            </ul>
                            <template v-if="results[action.key].output">
                                <button
                                    type="button"
                                    class="link-action"
                                    :aria-expanded="outputOpen[action.key] ? 'true' : 'false'"
                                    @click="$set(outputOpen, action.key, !outputOpen[action.key])"
                                >
                                    <i :class="['fas', outputOpen[action.key] ? 'fa-chevron-up' : 'fa-chevron-down']" aria-hidden="true"></i>
                                    {{ outputOpen[action.key] ? "Hide the output" : "Show the output" }}
                                </button>
                                <pre v-if="outputOpen[action.key]" class="result-output">{{ results[action.key].output }}</pre>
                            </template>
                        </div>
                    </div>
                    <div class="row-control">
                        <b-button
                            size="sm"
                            :variant="isRecommended(action.key) ? 'outline-primary' : 'outline-secondary'"
                            :disabled="!isAvailable(action.key) || running !== null || loading"
                            class="action-button"
                            @click="run(action)"
                        >
                            <b-spinner v-if="running === action.key" small class="mr-1"></b-spinner>
                            {{ running === action.key ? action.running : action.button }}
                        </b-button>
                        <div v-if="unavailableReason(action.key) && running !== action.key" class="control-reason">
                            {{ unavailableReason(action.key) }}
                        </div>
                    </div>
                </div>
            </div>
        </div>

        <div v-if="!searching && about.length > 0" class="app-group">
            <h6 class="group-title">About</h6>
            <dl class="about-card">
                <div v-for="entry in about" :key="entry.label" class="about-entry">
                    <dt>{{ entry.label }}</dt>
                    <dd :title="entry.type === 'time' ? formatTime(entry.value) : null">
                        {{ entry.type === "time" ? `${formatAgo(entry.value, now)}` : entry.value }}
                    </dd>
                </div>
                <div v-if="status.database && status.database.path" class="about-entry is-wide">
                    <dt>Database</dt>
                    <dd class="about-path">{{ status.database.path }}</dd>
                </div>
            </dl>
        </div>
    </template>
</section>
</template>

<script>
import api from "@/api/appHealth"
import {
    actionFacts, allChecks, checkIcon, codeSegments, confirmation, filterApp, fixFor, formatAgo, formatDuration,
    STATUS_LABELS, summarize, taskState,
} from "./appHealthModel"

export default {
    name: "AppPanel",
    props: {
        status: { type: Object, default: null },
        loading: { type: Boolean, default: false },
        error: { type: String, default: null },
        // This browser's socket.io connection
        connected: { type: Boolean, default: false },
        query: { type: String, default: "" },
    },
    data() {
        return {
            now: Date.now() / 1000,
            clock: null,
            tasksOpen: false,
            running: null,
            // Outcome of the last run of each action, by action
            results: {},
            outputOpen: {},
        }
    },
    computed: {
        searching() {
            return this.query.trim() !== ""
        },
        checks() {
            return allChecks(this.status, this.connected)
        },
        shown() {
            return filterApp(this.checks, this.query)
        },
        summary() {
            return summarize(this.checks)
        },
        summaryIcon() {
            return {
                ok: "fas fa-circle-check",
                warning: "fas fa-triangle-exclamation",
                critical: "fas fa-circle-exclamation",
            }[this.summary.status]
        },
        tasks() {
            return (this.status && this.status.tasks) || []
        },
        about() {
            return (this.status && this.status.about) || []
        },
        checkedAtText() {
            return this.status ? this.formatTime(this.status.checked_at) : ""
        },
    },
    methods: {
        actionFacts,
        checkIcon,
        codeSegments,
        fixFor,
        formatAgo,
        formatDuration,
        taskState,
        statusLabel(status) {
            return STATUS_LABELS[status] || status
        },
        formatTime(epoch) {
            return epoch ? new Date(epoch * 1000).toLocaleString() : ""
        },
        taskProblem(task) {
            if (task.state === "failed") {
                return (task.last && task.last.error) || "The last run failed"
            }
            if (task.state === "late" && task.next_due) {
                return `Due ${formatAgo(task.next_due, this.now)}`
            }
            return ""
        },
        actionState(key) {
            return (this.status && this.status.actions && this.status.actions[key]) || null
        },
        isAvailable(key) {
            const action = this.actionState(key)
            return !!(action && action.available)
        },
        isRecommended(key) {
            return key === "update_schema" && this.isAvailable(key)
        },
        unavailableReason(key) {
            const action = this.actionState(key)
            return action && !action.available ? action.reason : null
        },
        // `reveal`: started from the check it fixes, the outcome shows on the action's row: scroll it into view
        async run(action, reveal = false) {
            if (this.running !== null || !this.isAvailable(action.key)) {
                return
            }
            const question = action.confirm ? confirmation(action.key, this.status) : null
            if (question) {
                const confirmed = await this.$bvModal.msgBoxConfirm(question.text, {
                    title: question.title,
                    okTitle: question.ok,
                    okVariant: "primary",
                    cancelTitle: "Cancel",
                    cancelVariant: "outline-secondary",
                    centered: true,
                    size: "sm",
                    footerClass: "p-2",
                })
                if (!confirmed) {
                    return
                }
            }
            this.running = action.key
            this.$delete(this.results, action.key)
            this.$delete(this.outputOpen, action.key)
            try {
                const outcome = await api.runAction(action.key)
                this.$set(this.results, action.key, outcome)
                if (outcome.status) {
                    this.$emit("updated", outcome.status)
                }
            } catch (error) {
                this.$set(this.results, action.key, {
                    ok: false,
                    message: typeof error === "string" ? error : "The server did not answer",
                    details: [],
                    output: null,
                })
            } finally {
                this.running = null
            }
            if (reveal) {
                this.$nextTick(() => {
                    const row = this.$el.querySelector(`#app-action-${action.key}`)
                    if (row) {
                        row.scrollIntoView({ block: "nearest", behavior: "smooth" })
                    }
                })
            }
        },
        tick() {
            this.now = Date.now() / 1000
        },
    },
    mounted() {
        this.clock = setInterval(this.tick, 10000)
    },
    beforeDestroy() {
        clearInterval(this.clock)
    },
}
</script>

<style scoped>
.app-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 0.5rem 1rem;
    margin-bottom: 0.9rem;
}

.app-title {
    display: flex;
    align-items: center;
    gap: 0.55rem;
    margin: 0;
    color: var(--var-color-yankeesblue);
    font-size: 1.15rem;
    font-weight: 600;
}

.app-title-icon {
    color: var(--var-color-lapislazuli);
    font-size: 0.95rem;
}

.app-refresh {
    display: flex;
    align-items: center;
    gap: 0.75rem;
}

.checked-at {
    color: #7a838b;
    font-size: 0.8rem;
    font-variant-numeric: tabular-nums;
}

.refresh-button i {
    margin-right: 0.3rem;
    font-size: 0.78rem;
}

.app-state {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 0.75rem;
    min-height: 14rem;
    color: #6c757d;
    text-align: center;
}

.app-state > i {
    color: var(--health-critical);
    font-size: 1.4rem;
}

/* Summary ------------------------------------------------------------------------------------------------------ */

.app-summary {
    display: flex;
    align-items: center;
    gap: 0.9rem;
    margin-bottom: 1.4rem;
    padding: 0.85rem 1.1rem;
    border: 1px solid var(--health-rule);
    border-radius: 0.5rem;
    background: #fff;
}

.app-summary.is-ok {
    border-color: #cfe8d8;
    background: #f3faf5;
}

.app-summary.is-warning {
    border-color: #f3dfa6;
    background: var(--health-warning-tint);
}

.app-summary.is-critical {
    border-color: #f1c4c9;
    background: var(--health-critical-tint);
}

.summary-icon {
    display: inline-flex;
    flex: 0 0 auto;
    align-items: center;
    justify-content: center;
    width: 2.25rem;
    height: 2.25rem;
    border-radius: 50%;
    background: #fff;
    font-size: 1.15rem;
}

.is-ok .summary-icon {
    color: var(--health-ok);
}

.is-warning .summary-icon {
    color: var(--health-warning-ink);
}

.is-critical .summary-icon {
    color: var(--health-critical);
}

.summary-title {
    color: var(--var-color-yankeesblue);
    font-size: 1rem;
    font-weight: 600;
    line-height: 1.3;
}

.summary-subtitle {
    margin-top: 0.1rem;
    color: #5b636b;
    font-size: 0.82rem;
}

.summary-error {
    color: var(--health-critical-ink);
}

/* Groups and rows ---------------------------------------------------------------------------------------------- */

.app-group + .app-group {
    margin-top: 1.4rem;
}

.group-title {
    margin: 0 0 0.45rem 0.15rem;
    color: #6c757d;
    font-size: 0.72rem;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
}

.group-card {
    border: 1px solid var(--health-rule);
    border-radius: 0.5rem;
    background: #fff;
    box-shadow: 0 1px 2px rgba(33, 45, 64, 0.04);
    overflow: hidden;
}

.app-row {
    position: relative;
    display: flex;
    gap: 0.9rem;
    padding: 0.85rem 1.1rem 0.85rem 1.25rem;
    border-top: 1px solid var(--health-rule);
}

.app-row:first-child {
    border-top: none;
}

.app-row::before {
    content: "";
    position: absolute;
    top: 0;
    bottom: 0;
    left: 0;
    width: 3px;
    background: transparent;
}

.app-row.is-warning::before {
    background: var(--health-warning);
}

.app-row.is-critical::before {
    background: var(--health-critical);
}

.app-row.is-recommended {
    background: var(--health-focus-bg);
}

.app-row.is-recommended::before {
    background: var(--var-color-lapislazuli);
}

.row-icon {
    flex: 0 0 1.2rem;
    width: 1.2rem;
    margin-top: 0.18rem;
    color: #8a939b;
    text-align: center;
}

/* Shrinks beside the icon rather than wrapping below it */
.row-body {
    flex: 1 1 0;
    min-width: 0;
}

.row-heading {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.75rem;
}

.row-title {
    color: var(--var-color-yankeesblue);
    font-weight: 600;
    line-height: 1.3;
}

.row-summary {
    margin-top: 0.2rem;
    color: #364156;
    font-size: 0.88rem;
    line-height: 1.4;
}

.row-details {
    margin: 0.25rem 0 0;
    padding: 0;
    color: #6c757d;
    font-size: 0.8rem;
    line-height: 1.45;
    list-style: none;
    overflow-wrap: anywhere;
}

.row-description {
    max-width: 64ch;
    margin: 0.25rem 0 0;
    color: #5b636b;
    font-size: 0.84rem;
    line-height: 1.45;
}

.row-facts {
    margin-top: 0.35rem;
    color: #7a838b;
    font-size: 0.78rem;
    font-variant-numeric: tabular-nums;
}

.row-hint {
    display: flex;
    align-items: baseline;
    gap: 0.45rem;
    margin: 0.45rem 0 0;
    color: #495057;
    font-size: 0.8rem;
    line-height: 1.45;
}

.row-hint i {
    flex: 0 0 auto;
    font-size: 0.7rem;
}

.row-hint.is-warning i {
    color: var(--health-warning-ink);
}

.row-hint.is-critical i {
    color: var(--health-critical);
}

.fix-button {
    margin-top: 0.6rem;
}

.app-row code {
    padding: 0.05rem 0.3rem;
    border-radius: 0.2rem;
    background: #f1f3f6;
    color: #364156;
    font-size: 0.85em;
}

.status-pill {
    display: inline-flex;
    flex: 0 0 auto;
    align-items: center;
    gap: 0.35rem;
    padding: 0.1rem 0.55rem;
    border-radius: 999px;
    background: #f1f3f6;
    color: #5b636b;
    font-size: 0.72rem;
    font-weight: 600;
    letter-spacing: 0.02em;
}

.health-dot {
    display: inline-block;
    flex: 0 0 auto;
    width: 0.5rem;
    height: 0.5rem;
    border-radius: 50%;
    background: #adb5bd;
}

.status-pill.is-ok {
    background: #e8f5ed;
    color: var(--health-ok-ink);
}

.status-pill.is-warning {
    background: var(--health-warning-tint);
    color: var(--health-warning-ink);
}

.status-pill.is-critical {
    background: var(--health-critical-tint);
    color: var(--health-critical-ink);
}

/* Each dot takes the status of its own pill or task row, not of the row around it */
.status-pill.is-ok > .health-dot,
.tasks-row.is-ok .task-name > .health-dot {
    background: var(--health-ok);
}

.status-pill.is-warning > .health-dot,
.tasks-row.is-warning .task-name > .health-dot {
    background: var(--health-warning);
}

.status-pill.is-critical > .health-dot {
    background: var(--health-critical);
}

/* Scheduled tasks ---------------------------------------------------------------------------------------------- */

.link-action {
    display: inline-flex;
    align-items: baseline;
    gap: 0.35rem;
    margin-top: 0.45rem;
    padding: 0;
    border: none;
    background: none;
    color: var(--var-color-lapislazuli);
    font-size: 0.78rem;
    font-weight: 500;
    cursor: pointer;
}

.link-action:hover,
.link-action:focus-visible {
    color: #1d5a7a;
    text-decoration: underline;
}

.link-action i {
    font-size: 0.68rem;
}

.tasks-table {
    margin-top: 0.6rem;
    border: 1px solid var(--health-rule);
    border-radius: 0.4rem;
    font-size: 0.8rem;
}

.tasks-row {
    display: grid;
    grid-template-columns: minmax(0, 2.2fr) minmax(0, 1.3fr) minmax(0, 1.1fr) 4.5rem;
    gap: 0.75rem;
    align-items: baseline;
    padding: 0.4rem 0.7rem;
    border-top: 1px solid var(--health-rule);
    color: #364156;
}

.tasks-row.is-head {
    border-top: none;
    background: #f8f9fb;
    color: #6c757d;
    font-size: 0.7rem;
    font-weight: 700;
    letter-spacing: 0.05em;
    text-transform: uppercase;
}

.task-name {
    display: flex;
    align-items: baseline;
    gap: 0.5rem;
    min-width: 0;
}

.task-name > .health-dot {
    transform: translateY(-0.05rem);
}

.task-problem {
    display: block;
    color: var(--health-warning-ink);
    font-size: 0.75rem;
    overflow-wrap: anywhere;
}

.task-schedule,
.task-last {
    color: #5b636b;
}

.is-number {
    text-align: right;
    font-variant-numeric: tabular-nums;
}

/* Actions ------------------------------------------------------------------------------------------------------ */

.row-control {
    display: flex;
    flex: 0 0 11rem;
    flex-direction: column;
    align-items: flex-end;
    gap: 0.35rem;
    padding-top: 0.05rem;
}

.action-button {
    min-width: 6.5rem;
}

.control-reason {
    max-width: 11rem;
    color: #7a838b;
    font-size: 0.75rem;
    line-height: 1.35;
    text-align: right;
}

.action-result {
    margin-top: 0.6rem;
    padding: 0.55rem 0.7rem;
    border-radius: 0.4rem;
    font-size: 0.82rem;
}

.action-result.is-ok {
    background: #f3faf5;
}

.action-result.is-failed {
    background: var(--health-critical-tint);
}

.result-message {
    display: flex;
    align-items: baseline;
    gap: 0.45rem;
    font-weight: 600;
}

.is-ok .result-message {
    color: var(--health-ok-ink);
}

.is-failed .result-message {
    color: var(--health-critical-ink);
}

.result-message > span {
    flex: 1 1 auto;
}

.result-dismiss {
    padding: 0 0.2rem;
    border: none;
    background: none;
    color: #8a939b;
    font-size: 0.8rem;
    cursor: pointer;
}

.result-dismiss:hover,
.result-dismiss:focus-visible {
    color: #364156;
}

.result-details {
    margin: 0.25rem 0 0 1.35rem;
    padding: 0;
    color: #495057;
    list-style: none;
    overflow-wrap: anywhere;
}

.action-result .link-action {
    margin-left: 1.35rem;
}

.result-output {
    max-height: 14rem;
    margin: 0.45rem 0 0;
    padding: 0.55rem 0.7rem;
    border-radius: 0.3rem;
    background: #212d40;
    color: #e4e7ec;
    font-size: 0.74rem;
    white-space: pre-wrap;
    overflow: auto;
}

/* About -------------------------------------------------------------------------------------------------------- */

.about-card {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(12.5rem, 1fr));
    gap: 0.75rem 1.5rem;
    margin: 0;
    padding: 0.9rem 1.1rem;
    border: 1px solid var(--health-rule);
    border-radius: 0.5rem;
    background: #fff;
}

.about-entry {
    min-width: 0;
}

.about-entry.is-wide {
    grid-column: 1 / -1;
}

.about-entry dt {
    color: #7a838b;
    font-size: 0.72rem;
    font-weight: 600;
    letter-spacing: 0.03em;
}

.about-entry dd {
    margin: 0.1rem 0 0;
    color: #364156;
    font-size: 0.86rem;
    font-variant-numeric: tabular-nums;
    overflow-wrap: anywhere;
}

.about-path {
    font-family: SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    font-size: 0.78rem !important;
}

@media (max-width: 767.98px) {
    .app-row.is-action {
        flex-wrap: wrap;
    }

    .row-control {
        flex: 1 1 100%;
        align-items: flex-start;
        padding-left: 2.1rem;
    }

    .control-reason {
        max-width: none;
        text-align: left;
    }

    .tasks-row {
        grid-template-columns: minmax(0, 1fr) auto;
    }

    .tasks-row .task-schedule,
    .tasks-row.is-head span:nth-child(2),
    .tasks-row.is-head span:nth-child(4),
    .tasks-row .is-number {
        display: none;
    }

    .app-summary {
        padding: 0.75rem 0.85rem;
    }
}
</style>
