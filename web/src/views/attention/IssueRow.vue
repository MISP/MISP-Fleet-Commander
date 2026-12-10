<template>
    <li
        :class="['issue-row', `sev-${issue.severity}`, { 'is-acked': issue.ack !== null, selectable, 'is-selected': selectable && selected }]"
        tabindex="0"
        data-nav-item
        :aria-label="`${severityMeta.label}: ${issue.title}, ${issue.server_name}`"
        @keydown.enter.self="$emit('open', issue)"
        @keydown.space.self="onSpace"
    >
        <label v-if="selectable" class="issue-check">
            <input
                type="checkbox"
                :checked="selected"
                :aria-label="`Select ${issue.title}, ${issue.server_name}`"
                @click="onCheck"
            >
        </label>
        <i :class="['issue-icon', severityMeta.icon]" :title="severityMeta.label" aria-hidden="true"></i>
        <div class="issue-main">
            <div class="issue-title">
                <span>{{ issue.title }}</span>
                <span v-if="showServer" class="issue-server">
                    <router-link :to="serverLink" tabindex="-1">{{ issue.server_name }}</router-link>
                    <span class="text-muted"> in {{ issue.fleet_name }}</span>
                </span>
            </div>
            <div v-if="issue.detail" class="issue-detail">{{ issue.detail }}</div>
            <div v-if="issue.impact" class="issue-impact">
                <i class="fas fa-unlink impact-icon" aria-hidden="true"></i>
                <span class="impact-text">
                    <span class="sr-only">Impact: </span>{{ issue.impact.text }}
                    <router-link v-if="showMapLink" :to="mapLink" class="map-link">Show on map</router-link>
                </span>
            </div>
            <div v-else-if="showMapLink" class="issue-map">
                <router-link :to="mapLink" class="map-link">
                    <i class="fas fa-satellite-dish" aria-hidden="true"></i>Show on map
                </router-link>
            </div>
            <div v-if="issue.fix" class="issue-fix">
                <template v-if="fixEnabled">
                    <b-button
                        size="sm"
                        variant="outline-primary"
                        class="fix-button"
                        :disabled="fixing || rechecking"
                        :aria-busy="fixing ? 'true' : null"
                        :title="`Runs the ${issue.fix.plugin_name} plugin on ${issue.server_name}, then rechecks`"
                        @click="$emit('fix', issue)"
                    >
                        <i :class="[fixing ? 'fas fa-circle-notch fa-spin' : 'fas fa-wrench', 'fa-fw']" aria-hidden="true"></i>
                        <span>{{ issue.fix.label }}</span>
                    </b-button>
                    <span v-if="fixing" class="fix-status is-running">Running on {{ issue.server_name }}…</span>
                    <span v-else-if="fixOutcome" :class="['fix-status', fixOutcome.ok ? 'is-ok' : 'is-failed']">
                        <i :class="['fas', fixOutcome.ok ? 'fa-check' : 'fa-triangle-exclamation', 'mr-1']" aria-hidden="true"></i>{{ fixOutcome.text }}
                    </span>
                </template>
                <span v-else class="fix-hint">
                    <i class="fas fa-wrench mr-1" aria-hidden="true"></i>Can be fixed from here once the
                    <router-link :to="{ name: 'home', query: { plugin: issue.fix.plugin } }" class="fix-hint-link">{{ issue.fix.plugin_name }}</router-link>
                    plugin is enabled.
                </span>
            </div>
            <div v-if="issue.ack !== null" class="issue-ack">
                <i class="fas fa-bell-slash mr-1" aria-hidden="true"></i>
                <span>{{ ackText }}</span>
                <span v-if="issue.ack.note" class="issue-ack-note">{{ issue.ack.note }}</span>
            </div>
            <div v-if="rechecking" class="issue-recheck is-running">{{ recheck.running }}</div>
            <div v-else-if="rechecked" class="issue-recheck">
                <i class="fas fa-rotate-right mr-1" aria-hidden="true"></i>
                <span>Still there when rechecked {{ recheckedWhen }}.</span>
                <span v-if="failedNames" class="issue-recheck-failed">Could not read {{ failedNames }}.</span>
            </div>
        </div>
        <div class="issue-since" :title="firstSeenTitle">
            for {{ since }}
        </div>
        <div class="issue-actions">
            <b-button
                v-if="action"
                size="sm"
                variant="outline-secondary"
                class="action-button"
                :href="actionHref"
                :target="actionHref ? '_blank' : null"
                :rel="actionHref ? 'noopener' : null"
                :title="actionRechecks ? recheck.title : null"
                :disabled="actionPending"
                :aria-busy="actionRechecks && rechecking ? 'true' : null"
                @click="onAction"
            >
                <i v-if="actionPending" class="fas fa-circle-notch fa-spin fa-fw" aria-hidden="true"></i>
                <i v-else :class="[action.icon, 'fa-fw']" aria-hidden="true"></i>
                <span>{{ action.label }}</span>
            </b-button>
            <b-button
                v-if="!actionRechecks"
                size="sm"
                variant="link"
                class="recheck-button"
                :title="recheck.title"
                :disabled="rechecking"
                :aria-busy="rechecking ? 'true' : null"
                @click="$emit('recheck', issue)"
            >
                <i :class="[rechecking ? 'fas fa-circle-notch fa-spin' : 'fas fa-rotate-right', 'fa-fw']" aria-hidden="true"></i>
                <span>Recheck</span>
            </b-button>
            <b-button
                v-if="issue.ack === null"
                size="sm"
                variant="link"
                class="ack-button"
                @click="$emit('ack', issue)"
            >Acknowledge</b-button>
            <b-button
                v-else
                size="sm"
                variant="link"
                class="ack-button"
                @click="$emit('unack', issue)"
            >Show again</b-button>
        </div>
    </li>
</template>

<script>
import moment from "moment"
import { SEVERITY_META, actionMeta, recheckMeta, mapRoute } from "./healthLabels"

// Suggested actions that read again what the issue depends on: their button runs the recheck
const RECHECKING_ACTIONS = ["test_connection", "refresh"]

export default {
    name: "IssueRow",
    props: {
        issue: { type: Object, required: true },
        now: { type: Number, required: true },
        showServer: { type: Boolean, default: false },
        pending: { type: String, default: null },
        // A checkbox to select the row, for acting on many issues at once
        selectable: { type: Boolean, default: false },
        selected: { type: Boolean, default: false },
        // A recheck of this issue is running
        rechecking: { type: Boolean, default: false },
        // { at, failed } of the last recheck, when it found the issue still there
        rechecked: { type: Object, default: null },
        // The issue's fix (`issue.fix`, a plugin's quick action) can run: the user enabled its plugin
        fixEnabled: { type: Boolean, default: false },
        // The fix is running
        fixing: { type: Boolean, default: false },
        // { ok, text } of the last fix, until the recheck clears the issue
        fixOutcome: { type: Object, default: null },
    },
    computed: {
        severityMeta() {
            return SEVERITY_META[this.issue.severity]
        },
        action() {
            return actionMeta(this.issue.action)
        },
        actionRechecks() {
            return !!this.issue.action && RECHECKING_ACTIONS.includes(this.issue.action.kind)
        },
        // A refresh or connection test of the whole server (from its group) is running too
        actionPending() {
            return this.actionRechecks && (this.rechecking || this.pending !== null)
        },
        recheck() {
            return recheckMeta(this.issue.recheck)
        },
        recheckedWhen() {
            const at = this.rechecked.at
            return moment.unix(at).from(moment.unix(Math.max(this.now, at)))
        },
        failedNames() {
            const failed = (this.rechecked && this.rechecked.failed) || []
            return failed.map(server => server.server_name).join(", ")
        },
        actionHref() {
            const action = this.issue.action
            if (action && action.kind === "open_misp" && this.issue.server_url) {
                return `${this.issue.server_url.replace(/\/+$/, "")}${action.path || ""}`
            }
            return null
        },
        serverLink() {
            return { name: "servers.view", params: { server_id: this.issue.server_id } }
        },
        mapLink() {
            return mapRoute(this.issue.map)
        },
        // Not when the main button already goes there
        showMapLink() {
            return this.mapLink !== null && !(this.issue.action && this.issue.action.kind === "open_map")
        },
        since() {
            if (!this.issue.first_seen) {
                return "now"
            }
            // `now` ticks, so that the relative time stays current
            return moment.unix(this.issue.first_seen).from(moment.unix(Math.max(this.now, this.issue.first_seen)), true)
        },
        firstSeenTitle() {
            return this.issue.first_seen ? `First seen ${moment.unix(this.issue.first_seen).format("LLL")}` : ""
        },
        ackText() {
            const ack = this.issue.ack
            if (ack.until) {
                return `Acknowledged until ${moment.unix(ack.until).calendar()}.`
            }
            return "Acknowledged until it clears."
        },
    },
    methods: {
        // `select` carries the new state and the shift key, for selecting a range of rows
        onCheck(event) {
            this.$emit("select", { issue: this.issue, checked: event.target.checked, shift: event.shiftKey })
        },
        onSpace(event) {
            if (!this.selectable) {
                return
            }
            event.preventDefault()
            this.$emit("select", { issue: this.issue, checked: !this.selected, shift: event.shiftKey })
        },
        onAction() {
            if (this.actionRechecks) {
                this.$emit("recheck", this.issue)
            } else if (!this.actionHref) {
                this.$emit("action", this.issue)
            }
        },
    },
}
</script>

<style scoped>
.issue-row {
    display: grid;
    /* Fixed side columns, so that times and actions line up from one row to the next */
    grid-template-columns: 1.5rem minmax(0, 1fr) 6.5rem 22rem;
    grid-template-areas: "icon main since actions";
    column-gap: 0.75rem;
    align-items: start;
    padding: 0.6rem 0.75rem 0.6rem 1rem;
    border-top: 1px solid var(--health-rule);
    outline: none;
}

.issue-row.selectable {
    grid-template-columns: 1.25rem 1.5rem minmax(0, 1fr) 6.5rem 22rem;
    grid-template-areas: "check icon main since actions";
    padding-left: 0.75rem;
}

.issue-row.is-selected {
    background-color: var(--health-selected-bg);
}

.issue-row:focus-visible {
    box-shadow: inset 0 0 0 2px var(--var-color-lapislazuli);
    background-color: var(--health-focus-bg);
}

.issue-row.is-selected:focus-visible {
    background-color: var(--health-selected-bg);
}

/* The whole cell is the target: easier to hit, and shift-click selects a range */
.issue-check {
    grid-area: check;
    display: flex;
    justify-content: center;
    align-self: stretch;
    margin: -0.6rem 0;
    padding-top: 0.85rem;
    cursor: pointer;
}

.issue-check input {
    width: 1rem;
    height: 1rem;
    margin: 0;
    cursor: pointer;
    accent-color: var(--var-color-lapislazuli);
}

.issue-icon {
    grid-area: icon;
    font-size: 1.05rem;
    margin-top: 0.15rem;
    text-align: center;
}

.sev-critical .issue-icon { color: var(--health-critical-ink); }
.sev-warning .issue-icon { color: var(--health-warning-ink); }
.sev-info .issue-icon { color: var(--health-info-ink); }

.issue-main {
    grid-area: main;
    min-width: 0;
}

.issue-title {
    font-weight: 600;
    color: var(--var-color-yankeesblue);
    overflow-wrap: anywhere;
}

.issue-server {
    font-weight: 400;
    margin-left: 0.4rem;
}

.issue-detail {
    color: #5a6270;
    font-size: 0.875rem;
    margin-top: 0.1rem;
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
    overflow-wrap: anywhere;
}

/* What a broken link cuts off on the fleet's map: the consequence, so it reads before the acknowledgement */
.issue-impact {
    display: flex;
    align-items: baseline;
    gap: 0.4rem;
    font-size: 0.8125rem;
    color: #3d4451;
    margin-top: 0.25rem;
}

.impact-icon {
    flex: 0 0 auto;
    color: var(--health-critical-ink);
    font-size: 0.75rem;
}

.impact-text {
    min-width: 0;
    overflow-wrap: break-word;
}

.issue-map {
    font-size: 0.8125rem;
    margin-top: 0.2rem;
}

.map-link {
    color: var(--var-color-lapislazuli);
    font-weight: 500;
    white-space: nowrap;
}

.impact-text .map-link {
    margin-left: 0.35rem;
}

.issue-map .map-link i {
    font-size: 0.75rem;
    margin-right: 0.35rem;
}

.map-link:hover,
.map-link:focus {
    color: var(--var-color-yankeesblue);
}

/* A fix the user can run here: under the detail, where the eye already is, rather than in the crowded actions */
.issue-fix {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.25rem 0.6rem;
    margin-top: 0.35rem;
    font-size: 0.8125rem;
}

.fix-button {
    padding: 0.1rem 0.5rem;
    font-size: 0.8125rem;
    font-weight: 500;
}

.fix-button i {
    margin-right: 0.3rem;
}

.fix-status {
    color: #5a6270;
    overflow-wrap: anywhere;
}

.fix-status.is-running {
    color: var(--var-color-lapislazuli);
}

.fix-status.is-ok {
    color: #1e7e34;
}

.fix-status.is-failed {
    color: var(--health-critical-ink);
}

.fix-hint {
    color: #6c757d;
}

.fix-hint-link {
    color: var(--var-color-lapislazuli);
    font-weight: 500;
}

.fix-hint-link:hover,
.fix-hint-link:focus {
    color: var(--var-color-yankeesblue);
}

.issue-ack {
    font-size: 0.8125rem;
    color: #5a6270;
    margin-top: 0.2rem;
}

.issue-ack-note {
    font-style: italic;
    margin-left: 0.3rem;
}

.issue-since {
    grid-area: since;
    font-size: 0.8125rem;
    color: #6c757d;
    text-align: right;
    white-space: nowrap;
    padding-top: 0.2rem;
    font-variant-numeric: tabular-nums;
}

.issue-actions {
    grid-area: actions;
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: 0.25rem;
    white-space: nowrap;
}

/* Every state is set here: a white background alone would win over Bootstrap's hover, which turns the text white */
.action-button {
    background-color: #fff;
    color: #495057;
    border-color: #adb5bd;
}

.action-button:hover,
.action-button:focus,
.action-button:not(:disabled):not(.disabled):active {
    background-color: #eef3f8;
    color: var(--var-color-yankeesblue);
    border-color: var(--var-color-lapislazuli);
}

.action-button:focus,
.action-button:not(:disabled):not(.disabled):active:focus {
    box-shadow: 0 0 0 0.2rem rgba(41, 120, 160, 0.25);
}

.action-button i {
    margin-right: 0.3rem;
}

.ack-button,
.recheck-button {
    color: #5a6270;
    padding-left: 0.4rem;
    padding-right: 0.4rem;
}

.ack-button:hover,
.ack-button:focus,
.recheck-button:hover,
.recheck-button:focus {
    color: var(--var-color-yankeesblue);
}

.recheck-button i {
    margin-right: 0.2rem;
}

/* Bootstrap fades a disabled link to near nothing: a running recheck stays readable */
.recheck-button:disabled {
    opacity: 1;
    color: var(--var-color-lapislazuli);
}

.issue-recheck {
    font-size: 0.8125rem;
    color: #5a6270;
    margin-top: 0.2rem;
}

.issue-recheck.is-running {
    color: var(--var-color-lapislazuli);
}

.issue-recheck-failed {
    margin-left: 0.3rem;
    color: var(--health-warning-ink);
}

.is-acked .issue-title,
.is-acked .issue-icon {
    opacity: 0.55;
}

@media (max-width: 991.98px) {
    .issue-row {
        grid-template-columns: 1.5rem minmax(0, 1fr);
        grid-template-areas:
            "icon main"
            ". since"
            ". actions";
        row-gap: 0.35rem;
    }

    .issue-row.selectable {
        grid-template-columns: 1.25rem 1.5rem minmax(0, 1fr);
        grid-template-areas:
            "check icon main"
            ". . since"
            ". . actions";
    }

    .issue-since {
        padding-top: 0;
        text-align: left;
    }

    .issue-actions {
        flex-wrap: wrap;
        justify-content: flex-start;
    }
}
</style>
