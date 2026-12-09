<template>
    <div :class="['mech', { faint: faint }]" :id="`mechanism-${domId}`">
        <div class="mech-head">
            <span :class="['mech-icon', `m-${mechanism.kind}`]"><i :class="['fas', meta.icon]" aria-hidden="true"></i></span>
            <span class="mech-kind">{{ meta.label }}<small v-if="mechanism.inferred">inferred</small></span>
            <span class="grow"></span>
            <LevelPill :level="mechanism.level" :disabled="!!mechanism.disabled"></LevelPill>
        </div>

        <p class="sentence">
            <span v-for="(part, i) in sentence" :key="i" :class="{ strong: part.bold }">{{ part.text }}</span>
        </p>

        <ul v-if="reasons.length > 0" class="reasons">
            <li v-for="(reason, i) in reasons" :key="i" :class="`r-${reason.level}`">
                <i :class="['fas', reasonIcon(reason.level)]" aria-hidden="true"></i>{{ reason.message }}
            </li>
        </ul>
        <p v-else-if="mechanism.level === 'ok' && mechanism.events && !mechanism.inferred" class="ok-note">
            <i class="fas fa-check" aria-hidden="true"></i> Tested without issue.
        </p>

        <p v-if="mechanism.since" class="since"><i class="far fa-clock" aria-hidden="true"></i> Broken since {{ sinceLabel }}</p>

        <div v-if="chips.length > 0" class="flags">
            <span v-for="chip in chips" :key="chip">{{ chip }}</span>
        </div>

        <div v-if="isLink" :class="['testrow', { 'with-sync': canSync }]">
            <span class="muted tested">{{ testedLabel }}</span>
            <button
                type="button"
                class="btn btn-sm btn-outline-secondary"
                :disabled="testing"
                aria-label="Test this connection"
                @click="runTest"
            >
                <i :class="['fas', testing ? 'fa-circle-notch fa-spin' : 'fa-redo-alt']" aria-hidden="true"></i> Test
            </button>
            <button
                v-if="canSync"
                type="button"
                class="btn btn-sm btn-outline-primary"
                :title="`${meta.label} now, on ${ownerLabel}`"
                @click="openSync"
            >
                <i :class="['fas', meta.icon]" aria-hidden="true"></i> {{ meta.label }} now
            </button>
            <button
                v-if="canRemove"
                type="button"
                class="btn btn-sm btn-outline-danger remove"
                :title="`Remove this ${mechanism.kind}: see what it would stop first`"
                @click="$emit('remove')"
            >
                <i class="fas fa-unlink" aria-hidden="true"></i> Remove
            </button>
            <button type="button" class="detail-btn" :aria-expanded="open ? 'true' : 'false'" @click="open = !open">
                Details <i :class="['fas', 'fa-chevron-down', { flipped: open }]" aria-hidden="true"></i>
            </button>
        </div>
        <p v-if="testError" class="test-error" role="status">
            <i class="fas fa-exclamation-circle" aria-hidden="true"></i> Could not test: {{ testError }}
        </p>

        <div v-if="open && isLink" class="details">
            <b-tabs small fill pills content-class="p-0" nav-wrapper-class="tabbar" lazy>
                <b-tab title="Connection" active no-body>
                    <p v-if="!connection" class="detail-note">{{ connectionNote }}</p>
                    <template v-else>
                        <b-table-simple striped small class="mb-0 info-table">
                            <b-tbody>
                                <b-tr><b-th>Status</b-th><b-td><connectionStatus :connection="connection"></connectionStatus></b-td></b-tr>
                                <b-tr><b-th>Local Version</b-th><b-td><ConnectionLocalVersion :connection="connection"></ConnectionLocalVersion></b-td></b-tr>
                                <b-tr><b-th>Remote Version</b-th><b-td><ConnectionRemoteVersion :connection="connection"></ConnectionRemoteVersion></b-td></b-tr>
                                <b-tr><b-th>Compatibility</b-th><b-td><ConnectionCompatibility :connection="connection"></ConnectionCompatibility></b-td></b-tr>
                                <b-tr><b-th>POST Test</b-th><b-td><ConnectionPostTest :connection="connection"></ConnectionPostTest></b-td></b-tr>
                                <b-tr><b-th>User</b-th><b-td><ConnectionUser :connection="connection"></ConnectionUser></b-td></b-tr>
                                <b-tr><b-th>User Role</b-th><b-td><ConnectionUserRole :connection="connection"></ConnectionUserRole></b-td></b-tr>
                                <b-tr><b-th>User Sync Flag</b-th><b-td><ConnectionSyncStatus :connection="connection"></ConnectionSyncStatus></b-td></b-tr>
                            </b-tbody>
                        </b-table-simple>
                        <div v-if="editUrl" class="p-2">
                            <b-button variant="primary" size="sm" block :href="editUrl" target="_blank">
                                Edit Connection in MISP <sup class="fa fa-external-link-alt"></sup>
                            </b-button>
                        </div>
                    </template>
                </b-tab>

                <b-tab title="Edit connection" no-body class="p-2">
                    <p v-if="!connection" class="detail-note">{{ connectionNote }}</p>
                    <template v-else>
                        <b-overlay :show="saveInProgress" rounded="sm">
                            <div class="form-title">General Settings</div>
                            <div class="d-flex flex-column" style="gap: 0.5em;">
                                <b-input-group size="sm" prepend="URL">
                                    <b-form-input v-model="connectionForm.url" aria-label="URL of the remote server"></b-form-input>
                                </b-input-group>
                                <b-input-group size="sm" prepend="Instance Name">
                                    <b-form-input v-model="connectionForm.name"></b-form-input>
                                </b-input-group>
                                <b-input-group size="sm" prepend="Organisation ID">
                                    <b-form-input v-model="connectionForm.remote_org_id"></b-form-input>
                                </b-input-group>
                            </div>
                            <b-form-checkbox v-model="connectionForm.internal" class="mt-2">Internal Sync.</b-form-checkbox>

                            <div class="form-title">Synchronisation Methods</div>
                            <div class="d-flex" style="gap: 0.5em;">
                                <div>
                                    <b-form-checkbox v-model="connectionForm.push">Push</b-form-checkbox>
                                    <b-form-checkbox v-model="connectionForm.push_sightings">Push Sightings</b-form-checkbox>
                                    <b-form-checkbox v-model="connectionForm.push_galaxy_clusters">Push Galaxy Clusters</b-form-checkbox>
                                    <b-form-checkbox v-model="connectionForm.push_analyst_data">Push Analyst Data</b-form-checkbox>
                                </div>
                                <div>
                                    <b-form-checkbox v-model="connectionForm.pull">Pull</b-form-checkbox>
                                    <b-form-checkbox v-model="connectionForm.pull_galaxy_clusters">Pull Galaxy Clusters</b-form-checkbox>
                                    <b-form-checkbox v-model="connectionForm.pull_analyst_data">Pull Analyst Data</b-form-checkbox>
                                    <b-form-checkbox v-model="connectionForm.caching_enabled">Caching Enabled</b-form-checkbox>
                                </div>
                            </div>

                            <div class="form-title">Misc Settings</div>
                            <div class="d-flex flex-column">
                                <b-form-checkbox v-model="connectionForm.unpublish_event">Unpublish event when pushing to remote server</b-form-checkbox>
                                <b-form-checkbox v-model="connectionForm.publish_without_email">Publish Without Email</b-form-checkbox>
                                <b-form-checkbox v-model="connectionForm.self_signed">Allow self signed certificates (unsecure)</b-form-checkbox>
                                <b-form-checkbox v-model="connectionForm.skip_proxy">Skip proxy (if applicable)</b-form-checkbox>
                                <b-form-checkbox v-model="connectionForm.remove_missing_tags">Remove Missing Attribute Tags (not recommended)</b-form-checkbox>
                            </div>
                        </b-overlay>
                        <b-button
                            variant="primary" size="sm" block class="mt-2"
                            :disabled="!connectionFormHasModification || saveInProgress"
                            :title="connectionFormHasModification ? 'Save changes' : 'No modification'"
                            @click="submitConnectionForm"
                        >
                            <b-spinner small v-if="saveInProgress"></b-spinner>
                            <span v-else><i class="fa fa-save"></i> Save changes</span>
                        </b-button>
                    </template>
                </b-tab>

                <b-tab no-body>
                    <template #title>
                        Rules <b-badge :variant="rulesTotal > 0 ? 'primary' : 'secondary'">{{ rulesTotal }}</b-badge>
                    </template>
                    <p v-if="!connection" class="detail-note">{{ connectionNote }}</p>
                    <ConnectionRules v-else :connection="connection"></ConnectionRules>
                </b-tab>
            </b-tabs>
        </div>

        <div v-if="!isLink" class="testrow">
            <span class="muted">Not testable: deduced from sync users</span>
            <button type="button" class="detail-btn" :aria-expanded="open ? 'true' : 'false'" @click="open = !open">
                Details <i :class="['fas', 'fa-chevron-down', { flipped: open }]" aria-hidden="true"></i>
            </button>
        </div>
        <div v-if="open && !isLink" class="details">
            <table class="info-simple">
                <tr v-if="mechanism.user"><th>User</th><td>{{ mechanism.user.email }}</td></tr>
                <tr v-if="mechanism.matched_by"><th>Matched by</th><td>{{ matchedBy }}</td></tr>
                <tr v-if="activity"><th>Last 24 h</th><td>{{ activity }}</td></tr>
            </table>
        </div>

        <SyncNowModal v-if="syncRequest" :request="syncRequest" @close="syncRequest = null"></SyncNowModal>
    </div>
</template>

<script>
import { mapState } from "vuex"
import connectionStatus from "@/views/servers/elements/connectionStates/connectionStatus.vue"
import ConnectionLocalVersion from "@/views/servers/elements/connectionStates/connectionLocalVersion.vue"
import ConnectionRemoteVersion from "@/views/servers/elements/connectionStates/connectionRemoteVersion.vue"
import ConnectionSyncStatus from "@/views/servers/elements/connectionStates/connectionSyncStatus.vue"
import ConnectionUser from "@/views/servers/elements/connectionStates/connectionUser.vue"
import ConnectionUserRole from "@/views/servers/elements/connectionStates/connectionUserRole.vue"
import ConnectionCompatibility from "@/views/servers/elements/connectionStates/connectionCompatibility.vue"
import ConnectionPostTest from "@/views/servers/elements/connectionStates/connectionPostTest.vue"
import moment from "moment"
import { agoLabel, linkTestMixin } from "@/helpers/linkHealth"
import LevelPill from "./LevelPill.vue"
import { activityLine } from "../map/boundaryModel"
import { MECHANISM_META, alsoLabel, mechanismSentence, nodeLabel, rulesCount } from "./panelHelpers"
import { removable, syncable } from "../map/provisionModel"
import SyncNowModal from "@/components/sync/SyncNowModal.vue"

const MATCHED_BY = {
    server_id: "the link the sync user is tied to",
    org: "the link's remote organisation",
    none: "its organisation only (no link)",
}

export default {
    name: "PanelMechanismBlock",
    mixins: [linkTestMixin],
    components: {
        LevelPill,
        SyncNowModal,
        connectionStatus,
        ConnectionLocalVersion,
        ConnectionRemoteVersion,
        ConnectionSyncStatus,
        ConnectionUser,
        ConnectionUserRole,
        ConnectionCompatibility,
        ConnectionPostTest,
        // The rules editor (a JSON editor) is heavy: loaded when the Rules tab is first opened
        ConnectionRules: () => import("@/views/strategicView/panels/ConnectionRules.vue"),
    },
    props: {
        // the edge the mechanism sits on, and mapModel's indexTopology() of the topology (for labels)
        edge: { type: Object, required: true },
        mechanism: { type: Object, required: true },
        index: { type: Object, required: true },
        // open the details and scroll this block into view (a `?link=` deep link)
        focused: { type: Boolean, default: false },
    },
    data() {
        return {
            open: this.focused,
            connectionForm: {},
            saveInProgress: false,
            // The link's connection details, fetched when its details open: "loading", "missing" or "" (asked)
            connectionFetch: "",
            // What the pull / push now dialog runs (SyncNowModal's `request`); null when closed
            syncRequest: null,
        }
    },
    computed: {
        ...mapState({
            connections: state => state.connections.all,
        }),
        isLink() {
            return this.mechanism.kind !== "sync_user" && this.mechanism.link_id !== undefined
        },
        // A push or pull of an entry on a server we manage (a link to an external server included: our entry)
        canRemove() {
            return removable(this.mechanism, this.index)
        },
        // Pull / push now: this direction is on in an entry of a server we manage
        canSync() {
            return syncable(this.mechanism, this.index)
        },
        ownerLabel() {
            return nodeLabel(this.index, this.mechanism.owner)
        },
        domId() {
            return String(this.mechanism.id).replace(/[^A-Za-z0-9_-]/g, "_")
        },
        meta() {
            return MECHANISM_META[this.mechanism.kind] || { icon: "fa-exchange-alt", label: this.mechanism.kind }
        },
        faint() {
            return !this.mechanism.events || !!this.mechanism.disabled
        },
        sentence() {
            return mechanismSentence(this.index, this.edge, this.mechanism)
        },
        reasons() {
            return (this.mechanism.reasons || []).filter((reason) => reason.level !== "ok")
        },
        sinceLabel() {
            return `${agoLabel(this.mechanism.since, this.now).replace(/ ago$/, "")} (${moment.unix(this.mechanism.since).format("YYYY-MM-DD")})`
        },
        chips() {
            const m = this.mechanism
            const chips = []
            if (m.internal) { chips.push("internal") }
            if (m.unpublish_event) { chips.push("unpublish on push") }
            if (m.disabled) { chips.push("disabled") }
            for (const item of m.also || []) { chips.push(alsoLabel(item)) }
            if (this.rulesTotal > 0) { chips.push(`${this.rulesTotal} ${this.rulesTotal === 1 ? "rule" : "rules"}`) }
            return chips
        },
        rulesTotal() {
            return rulesCount(this.mechanism.rules)
        },
        ownerServerId() {
            return this.mechanism.owner ? this.mechanism.owner.split(":")[1] : null
        },
        testedLabel() {
            return this.mechanism.tested_at ? `tested ${agoLabel(this.mechanism.tested_at, this.now)}` : "never tested"
        },
        testState() {
            return this.isLink ? this.linkTestState(this.ownerServerId, this.mechanism.link_id) : { testing: false, error: null }
        },
        testing() {
            return this.testState.testing
        },
        testError() {
            return this.testState.error
        },
        connectionNote() {
            return this.connectionFetch === "missing" ? "Not found" : "Connection details are loading…"
        },
        connection() {
            return this.connections.find((connection) => connection.vid == this.mechanism.vid) || null
        },
        remoteRecord() {
            return (this.connection && this.connection.destination && this.connection.destination.Server) || null
        },
        connectionFormHasModification() {
            return JSON.stringify(this.connectionForm) != JSON.stringify(this.remoteRecord)
        },
        editUrl() {
            const source = this.connection && this.connection.source
            return source && source.url ? `${source.url}/servers/edit/${this.mechanism.link_id}` : null
        },
        activity() {
            const activity = this.mechanism.activity
            if (!activity) {
                return ""
            }
            const parts = [activityLine(activity)]
            if (activity.last_api_access) {
                parts.push(`last API access ${agoLabel(activity.last_api_access, this.now)}`)
            }
            return parts.join(" · ")
        },
        matchedBy() {
            return MATCHED_BY[this.mechanism.matched_by] || this.mechanism.matched_by
        },
    },
    watch: {
        remoteRecord: {
            immediate: true,
            handler(record) {
                this.connectionForm = record ? JSON.parse(JSON.stringify(record)) : {}
            },
        },
        focused(value) {
            if (value) {
                this.open = true
                this.scrollIntoView()
            }
        },
        open: {
            immediate: true,
            handler(value) {
                if (value && !this.connection) {
                    this.fetchConnection()
                }
            },
        },
        // The map changed (a refresh, a test, an edit elsewhere): open details are brought up to date
        mechanism(next, previous) {
            if (this.open && previous && next.vid === previous.vid) {
                this.fetchConnection()
            }
        },
    },
    mounted() {
        if (this.focused) {
            this.scrollIntoView()
        }
    },
    methods: {
        // Only this link's details: the whole fleet's would take seconds on a large fleet
        fetchConnection() {
            if (!this.isLink || !this.ownerServerId || this.connectionFetch === "loading") {
                return
            }
            this.connectionFetch = "loading"
            const vid = this.mechanism.vid
            this.$store.dispatch("connections/getConnection", {
                source: { id: this.ownerServerId },
                destination: { Server: { id: this.mechanism.link_id } },
            }).then(() => {
                this.connectionFetch = this.mechanism.vid === vid && !this.connection ? "missing" : ""
            }).catch(() => {
                this.connectionFetch = "missing"
            })
        },
        reasonIcon(level) {
            if (level === "broken" || level === "critical") {
                return "fa-times-circle"
            }
            if (level === "degraded" || level === "warning") {
                return "fa-exclamation-triangle"
            }
            return level === "unknown" ? "fa-question-circle" : "fa-info-circle"
        },
        scrollIntoView() {
            this.$nextTick(() => {
                if (this.$el && this.$el.scrollIntoView) {
                    this.$el.scrollIntoView({ block: "nearest", behavior: "smooth" })
                }
            })
        },
        runTest() {
            this.testLink(this.ownerServerId, this.mechanism.link_id)
        },
        openSync() {
            const m = this.mechanism
            // The entry's other end: where a push goes, where a pull comes from
            const remoteKey = m.owner === this.edge.from ? this.edge.to : this.edge.from
            this.syncRequest = {
                serverId: Number(this.ownerServerId),
                serverName: this.ownerLabel,
                linkId: Number(m.link_id),
                linkName: m.link_name || nodeLabel(this.index, remoteKey),
                remoteName: nodeLabel(this.index, remoteKey),
                direction: m.kind,
            }
        },
        submitConnectionForm() {
            const payload = {
                server_id: this.ownerServerId,
                remote_server_id: this.mechanism.link_id,
                payload: this.connectionForm,
            }
            this.saveInProgress = true
            this.$store.dispatch("connections/editRemoteConnection", payload)
                .catch(error => {
                    this.$bvToast.toast(error.message !== undefined ? error.message : error, {
                        title: "Could not save changes",
                        variant: "danger",
                    })
                })
                .finally(() => {
                    this.saveInProgress = false
                })
        },
    },
}
</script>

<style scoped>
.mech { padding: 12px 16px; border-top: 1px solid var(--health-rule, #e3e6ea); }
.mech-head { display: flex; align-items: center; gap: 8px; }
.grow { flex: 1; }
.mech-icon { width: 24px; height: 24px; border-radius: 50%; display: grid; place-items: center; font-size: .6875rem; background: var(--health-selected-bg, #e8f1f9); color: #2c649d; }
.mech-icon.m-sync_user { background: #eef0f1; color: #616263; }
.mech-kind { font-weight: 600; font-size: 0.8125rem; }
.mech-kind small { font-weight: 400; color: #6c757d; margin-left: 4px; }
.strong { font-weight: 700; }
.sentence { margin: 8px 0 0; font-size: 0.8125rem; color: #343a40; line-height: 1.45; }
.mech.faint .sentence { color: #6c757d; }
.reasons { list-style: none; margin: 8px 0 0; padding: 0; font-size: 0.8125rem; }
.reasons li { display: flex; gap: 8px; padding: 2px 0; line-height: 1.4; }
.reasons i { margin-top: 3px; width: 12px; text-align: center; font-size: .75rem; }
.r-broken i, .r-critical i { color: #dc3545; }
.r-degraded i, .r-warning i { color: #e09a00; }
.r-unknown i, .r-info i { color: #9d9d9c; }
.ok-note { margin: 8px 0 0; font-size: 0.75rem; color: #6c757d; }
.ok-note i { color: #2c649d; margin-right: 4px; }
.since { margin: 8px 0 0; font-size: 0.75rem; color: var(--health-critical-ink, #842029); }
.since i { margin-right: 4px; }
.flags { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 8px; }
.flags span { font-size: 0.6875rem; padding: 0 8px; border-radius: 10px; background: #eef1f5; color: #495057; line-height: 1.7; }
.testrow { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 8px; margin-top: 12px; }
.testrow .btn { padding: 0 8px; font-size: 0.75rem; line-height: 1.7; white-space: nowrap; }
.tested { white-space: nowrap; }
/* Four controls don't fit the panel's width beside the test time: it takes a line of its own */
.testrow.with-sync .tested { flex-basis: 100%; }
.testrow .remove { border-color: transparent; }
.testrow .remove:hover, .testrow .remove:focus { border-color: #dc3545; }
.muted { color: #6c757d; font-size: 0.75rem; }
.test-error { margin: 8px 0 0; font-size: 0.75rem; color: var(--health-critical-ink, #842029); }
.detail-btn { margin-left: auto; border: 0; background: transparent; color: #1d71b8; font-size: 0.75rem; display: inline-flex; gap: 4px; align-items: center; cursor: pointer; padding: 2px 0; font-family: inherit; }
.detail-btn:hover { text-decoration: underline; }
.detail-btn i { font-size: .625rem; transition: transform 150ms; }
.detail-btn i.flipped { transform: rotate(180deg); }
.details { margin-top: 12px; border: 1px solid var(--health-rule, #e3e6ea); border-radius: 4px; overflow: hidden; }
.details >>> .tabbar { padding: 4px 8px; background: #f4f6f8; border-bottom: 1px solid var(--health-rule, #e3e6ea); }
.details >>> .nav-link { font-size: 0.75rem; padding: 2px 4px; }
.details >>> .info-table { font-size: 0.75rem; }
.detail-note { margin: 0; padding: 12px; font-size: 0.75rem; color: #6c757d; }
.form-title { text-align: center; font-weight: 600; margin: 8px 0; font-size: 0.875rem; }
.info-simple { width: 100%; font-size: 0.75rem; border-collapse: collapse; }
.info-simple th, .info-simple td { padding: 4px 12px; vertical-align: top; }
.info-simple th { width: 110px; font-weight: 500; color: #6c757d; }
</style>
