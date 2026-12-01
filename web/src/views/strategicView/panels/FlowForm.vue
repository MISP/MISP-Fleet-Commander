<template>
    <section class="flow-form" aria-label="Trace an event">
        <div class="head">
            <div class="head-main">
                <div class="title">Trace an event</div>
                <div class="subtitle">Where an event would go, and where it stops. Nothing is sent to the servers.</div>
            </div>
            <transition name="ff-fade">
                <span v-if="loading" class="busy" role="status"><i class="fas fa-circle-notch fa-spin" aria-hidden="true"></i> tracing</span>
            </transition>
        </div>

        <div class="fields">
            <label class="ff-label" for="flow-source">Published on</label>
            <b-form-select
                id="flow-source"
                size="sm"
                :value="query.source"
                :options="sourceOptions"
                @change="setSource"
            >
                <template #first>
                    <b-form-select-option :value="null" disabled>Pick a server…</b-form-select-option>
                </template>
            </b-form-select>

            <span class="ff-label" id="flow-org-label">Created by</span>
            <div class="org" aria-labelledby="flow-org-label">
                <template v-if="!orgPicking">
                    <span class="org-name" :title="orgTitle">{{ orgText }}</span>
                    <button type="button" class="link-btn" :disabled="!source" @click="pickOrg">Change</button>
                </template>
                <template v-else>
                    <b-form-select
                        ref="orgSelect"
                        size="sm"
                        :value="orgValue"
                        :disabled="orgs.loading"
                        aria-label="Organisation creating the event"
                        @change="setOrg"
                    >
                        <b-form-select-option v-if="orgs.loading" :value="orgValue">Loading the organisations…</b-form-select-option>
                        <template v-else>
                            <b-form-select-option :value="null">{{ hostOrgName || "The host organisation" }} (host organisation)</b-form-select-option>
                            <b-form-select-option-group v-if="orgOptions.local.length" label="Local organisations">
                                <b-form-select-option v-for="org in orgOptions.local" :key="org.uuid" :value="org.uuid">{{ org.name }}</b-form-select-option>
                            </b-form-select-option-group>
                            <b-form-select-option-group v-if="orgOptions.known.length" label="Known organisations">
                                <b-form-select-option v-for="org in orgOptions.known" :key="org.uuid" :value="org.uuid">{{ org.name }}</b-form-select-option>
                            </b-form-select-option-group>
                        </template>
                    </b-form-select>
                    <button type="button" class="icon-btn" title="Keep this organisation" aria-label="Close the organisation list" @click="orgPicking = false">
                        <i class="fas fa-check" aria-hidden="true"></i>
                    </button>
                </template>
            </div>
            <div v-if="orgPicking && orgs.error" class="ff-hint ff-span">{{ orgs.error }}</div>

            <label class="ff-label" for="flow-distribution">Distribution</label>
            <b-form-select id="flow-distribution" size="sm" :value="query.distribution" @change="setDistribution">
                <b-form-select-option
                    v-for="entry in distributions"
                    :key="entry.value"
                    :value="entry.value"
                    :disabled="entry.value === 4 && groups.length === 0"
                >{{ entry.label }}{{ entry.value === 4 && groups.length === 0 && source ? " (none on this server)" : "" }}</b-form-select-option>
            </b-form-select>

            <template v-if="query.distribution === 4">
                <label class="ff-label" for="flow-group">Sharing group</label>
                <b-form-select id="flow-group" size="sm" :value="query.sharingGroup" @change="setGroup">
                    <template #first>
                        <b-form-select-option :value="null" disabled>Pick a sharing group…</b-form-select-option>
                    </template>
                    <b-form-select-option v-for="group in groups" :key="group.uuid" :value="group.uuid">
                        {{ group.name }}{{ group.roaming ? " (roaming)" : "" }}
                    </b-form-select-option>
                </b-form-select>
            </template>

            <label class="ff-label ff-top" for="flow-tags">Tags</label>
            <b-form-tags
                input-id="flow-tags"
                size="sm"
                :value="query.tags"
                :limit="maxTags"
                placeholder="Add a tag, then Enter"
                remove-on-delete
                tag-variant="light"
                tag-pills
                add-button-variant="outline-secondary"
                class="tags"
                @input="setTags"
            ></b-form-tags>

            <span class="ff-label" id="flow-mode-label">Links</span>
            <div class="modes" role="radiogroup" aria-labelledby="flow-mode-label">
                <button
                    v-for="mode in modes"
                    :key="mode.value"
                    type="button"
                    role="radio"
                    :aria-checked="query.mode === mode.value ? 'true' : 'false'"
                    :class="['mode', { active: query.mode === mode.value }]"
                    :title="mode.title"
                    @click="setMode(mode.value)"
                >{{ mode.label }}</button>
            </div>
        </div>

        <div v-if="error" class="callout c-broken" role="alert">
            <i class="fas fa-exclamation-circle" aria-hidden="true"></i>
            <div><b>Could not trace this event</b><br>{{ error }}</div>
        </div>
    </section>
</template>

<script>
import organisationsApi from "@/api/organisations"
import { indexTopology } from "../map/mapModel"
import { DISTRIBUTIONS, MAX_TAGS, compareLabels, withSource } from "../map/flowModel"
import { orgName } from "./panelHelpers"

export default {
    name: "PanelFlowForm",
    props: {
        topology: { type: Object, required: true },
        // {source, org, distribution, sharingGroup, tags, mode} (flowModel's emptyQuery)
        query: { type: Object, required: true },
        loading: { type: Boolean, default: false },
        error: { type: String, default: "" },
    },
    data() {
        return {
            distributions: DISTRIBUTIONS,
            maxTags: MAX_TAGS,
            modes: [
                { value: "health", label: "As they are now", title: "Broken links and servers that won't forward stop the event" },
                { value: "config", label: "As configured", title: "Every link counted as working: what the configuration allows" },
            ],
            orgPicking: false,
            orgs: { server: null, loading: false, error: "", list: [] },
        }
    },
    computed: {
        index() {
            return indexTopology(this.topology)
        },
        source() {
            const node = this.query.source ? this.index.nodes.get(this.query.source) : null
            return node && node.kind === "managed" ? node : null
        },
        sourceOptions() {
            return this.topology.nodes
                .filter((node) => node.kind === "managed")
                .map((node) => ({ value: node.key, text: this.index.labels.get(node.key) || node.label }))
                .sort((a, b) => compareLabels(a.text, b.text))
        },
        groups() {
            return this.source ? this.source.sharing_groups || [] : []
        },
        hostOrgName() {
            return this.source ? orgName(this.source.host_org) : ""
        },
        orgValue() {
            return this.query.org && this.query.org.uuid ? this.query.org.uuid : null
        },
        orgText() {
            if (this.query.org && this.query.org.uuid) {
                return this.query.org.name || this.query.org.uuid
            }
            if (!this.source) {
                return "—"
            }
            return this.hostOrgName ? `${this.hostOrgName} (host organisation)` : "The host organisation"
        },
        orgTitle() {
            return this.query.org && this.query.org.uuid ? this.query.org.uuid : "The organisation running the server"
        },
        orgOptions() {
            const host = this.source && this.source.host_org ? this.source.host_org.uuid : null
            const list = this.orgs.list.filter((org) => org.uuid && org.uuid !== host)
            const byName = (a, b) => compareLabels(a.name, b.name)
            const options = {
                local: list.filter((org) => org.local).sort(byName),
                known: list.filter((org) => !org.local).sort(byName),
            }
            // The organisation of the query stays pickable even when the list doesn't hold it (from a finding)
            if (this.orgValue && !list.some((org) => org.uuid === this.orgValue) && this.orgValue !== host) {
                options.known.unshift({ uuid: this.orgValue, name: this.query.org.name || this.orgValue })
            }
            return options
        },
    },
    methods: {
        emit(changes) {
            this.$emit("change", Object.assign({}, this.query, changes))
        },
        setSource(key) {
            this.orgPicking = false
            this.$emit("change", withSource(this.query, key, this.index))
        },
        setOrg(uuid) {
            if (!uuid) {
                this.emit({ org: null })
                return
            }
            const org = this.orgs.list.find((entry) => entry.uuid === uuid) || (this.query.org && this.query.org.uuid === uuid ? this.query.org : null)
            this.emit({ org: { uuid, name: org ? org.name || "" : "" } })
        },
        setDistribution(value) {
            const changes = { distribution: value }
            if (value === 4) {
                changes.sharingGroup = this.groups.some((group) => group.uuid === this.query.sharingGroup)
                    ? this.query.sharingGroup
                    : (this.groups[0] ? this.groups[0].uuid : null)
            } else {
                changes.sharingGroup = null
            }
            this.emit(changes)
        },
        setGroup(uuid) {
            this.emit({ sharingGroup: uuid })
        },
        setTags(tags) {
            this.emit({ tags: tags.map((tag) => String(tag).trim()).filter(Boolean) })
        },
        setMode(mode) {
            if (mode !== this.query.mode) {
                this.emit({ mode })
            }
        },
        // The organisations of the source, listed once per server (the backend keeps them a few minutes)
        async pickOrg() {
            if (!this.source) {
                return
            }
            this.orgPicking = true
            const serverID = this.source.server_id
            if (this.orgs.server === serverID && !this.orgs.error) {
                this.focusOrg()
                return
            }
            this.orgs = { server: serverID, loading: true, error: "", list: [] }
            try {
                const answer = await organisationsApi.index(serverID)
                if (this.orgs.server === serverID) {
                    this.orgs = { server: serverID, loading: false, error: "", list: (answer && answer.organisations) || [] }
                }
            } catch (error) {
                if (this.orgs.server === serverID) {
                    this.orgs = {
                        server: serverID,
                        loading: false,
                        error: `The organisations of this server could not be listed: ${(error && error.message) || "the server did not answer"}.`,
                        list: [],
                    }
                }
            }
            this.focusOrg()
        },
        focusOrg() {
            this.$nextTick(() => {
                const select = this.$refs.orgSelect
                if (select && select.$el) {
                    select.$el.focus()
                }
            })
        },
    },
    watch: {
        "query.source"() {
            this.orgPicking = false
        },
    },
}
</script>

<style scoped>
.flow-form { font-size: 0.875rem; color: #212529; border-bottom: 8px solid #f4f5f7; }
.head { display: flex; align-items: flex-start; gap: 12px; padding: 12px 16px 8px; }
.head-main { flex: 1; min-width: 0; }
.title { font-weight: 600; font-size: 1rem; line-height: 1.3; color: #003a5a; }
.subtitle { font-size: 0.75rem; color: #6c757d; margin-top: 2px; }
.busy { flex: 0 0 auto; display: inline-flex; align-items: center; gap: 5px; padding: 1px 8px; border-radius: 10px; background: #e8f1f8; color: #1d71b8; font-size: 0.7rem; font-weight: 600; }

.fields { display: grid; grid-template-columns: 96px minmax(0, 1fr); align-items: center; gap: 8px 10px; padding: 4px 16px 14px; }
.ff-label { margin: 0; font-size: 0.75rem; font-weight: 600; color: #495057; }
.ff-top { align-self: start; padding-top: 6px; }
.ff-span { grid-column: 2; }
.ff-hint { font-size: 0.6875rem; color: #8a5a00; line-height: 1.35; }

.org { display: flex; align-items: center; gap: 8px; min-width: 0; min-height: 31px; }
.org-name { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 0.8125rem; color: #003a5a; }
.org .custom-select { flex: 1; min-width: 0; }
.link-btn { flex: 0 0 auto; border: 0; background: transparent; padding: 0; color: #1d71b8; font-size: 0.75rem; font-weight: 600; cursor: pointer; }
.link-btn:hover:not(:disabled) { text-decoration: underline; }
.link-btn:disabled { color: #adb5bd; cursor: default; }
.link-btn:focus-visible, .icon-btn:focus-visible, .mode:focus-visible { outline: 2px solid #30a1db; outline-offset: 1px; }
.icon-btn { flex: 0 0 28px; width: 28px; height: 28px; border: 1px solid #ced4da; border-radius: 4px; background: #fff; color: #1d71b8; font-size: 0.75rem; transition: background 150ms; }
.icon-btn:hover { background: #e8f1f8; }

.tags { padding: 2px 4px; font-size: 0.8125rem; }
.tags >>> .b-form-tag { font-size: 0.75rem; font-weight: 500; background: #eef3f8; color: #003a5a; border: 1px solid #d7e2ee; }
.tags >>> .b-form-tags-input { font-size: 0.8125rem; }
.tags >>> .b-form-tags-button { font-size: 0.6875rem; padding: 0 6px; }

.modes { display: flex; gap: 2px; padding: 2px; border-radius: 6px; background: #f1f3f5; }
.mode { flex: 1 1 0; min-width: 0; border: 0; background: transparent; padding: 4px 6px; border-radius: 4px; font-size: 0.75rem; font-weight: 600; color: #616263; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; transition: background 150ms, color 150ms; }
.mode:hover:not(.active) { background: #e6eaee; color: #29235c; }
.mode.active { background: #fff; color: #1d71b8; box-shadow: 0 1px 2px rgba(33, 45, 64, 0.12); }

.callout { display: flex; gap: 10px; margin: 0 16px 14px; padding: 8px 10px; border-radius: 6px; font-size: 0.8125rem; line-height: 1.4; }
.callout i { margin-top: 3px; }
.c-broken { background: #fbe9eb; color: #8c1c27; }

.ff-fade-enter-active, .ff-fade-leave-active { transition: opacity 150ms; }
.ff-fade-enter, .ff-fade-leave-to { opacity: 0; }
</style>
