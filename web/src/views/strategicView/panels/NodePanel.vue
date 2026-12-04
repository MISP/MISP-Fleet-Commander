<template>
    <div v-if="!node" class="node-panel">
        <p class="note">This server is not on the map any more.</p>
    </div>
    <section v-else class="node-panel" :aria-label="node.label">
        <div class="head">
            <span :class="['kind', `kind-${node.kind}`]"><i :class="['fas', kindIcon]" aria-hidden="true"></i></span>
            <div class="head-main">
                <div class="title">{{ node.label }}</div>
                <div class="subtitle">
                    {{ kindLabel }}<template v-if="node.kind === 'other_fleet' && node.fleet_name"> <b>{{ node.fleet_name }}</b></template>
                </div>
            </div>
        </div>

        <!-- managed server and server of another fleet -->
        <template v-if="isServer">
            <div v-if="ringReasons" :class="['callout', node.ring === 'wont_forward' ? 'c-broken' : 'c-degraded']">
                <i :class="['fas', node.ring === 'wont_forward' ? 'fa-ban' : 'fa-clock']" aria-hidden="true"></i>
                <div>
                    <b>{{ ringLabel }}</b>
                    <div v-for="(message, i) in ringReasons" :key="i">{{ message }}</div>
                </div>
            </div>
            <CutOffImpact
                v-if="impact"
                :impact="impact"
                :index="index"
                :highlighted-findings="highlightedFindings"
                title="What its pushes no longer reach"
                @highlight="$emit('highlight', $event)"
            ></CutOffImpact>

            <div v-if="node.kind === 'other_fleet'" class="block">
                <p class="summary">
                    A server of the fleet <b>{{ node.fleet_name || "another fleet" }}</b>.
                    <template v-if="edgeCount">It takes part in {{ plural(edgeCount, "flow") }} with this fleet.</template>
                    Its own links are shown on that fleet's map.
                </p>
                <button type="button" class="btn btn-sm btn-primary" @click="$emit('switch-fleet', node.fleet_id)">
                    Open {{ node.fleet_name || "that fleet" }}'s map <i class="fas fa-arrow-right" aria-hidden="true"></i>
                </button>
            </div>

            <div class="block block-flat">
                <div v-if="url" class="kv">
                    <span class="k">URL</span>
                    <a :href="url" target="_blank" rel="noopener" class="v trunc">{{ stripScheme(url) }} <sup class="fas fa-external-link-alt"></sup></a>
                </div>
                <div class="kv">
                    <span class="k">Host organisation</span>
                    <b class="v trunc">{{ hostOrg || "unknown" }}</b>
                </div>
                <div class="kv">
                    <span class="k">Snapshot</span>
                    <b class="v">{{ snapshotAge }}</b>
                    <button
                        v-if="node.kind === 'managed' && node.server_id !== undefined"
                        type="button"
                        class="icon-btn"
                        title="Refresh this server"
                        aria-label="Refresh this server"
                        @click="wsServerRefresh(node.server_id)"
                    ><i class="fas fa-redo-alt" aria-hidden="true"></i></button>
                </div>
                <div v-if="groups.length > 0" class="kv kv-top">
                    <span class="k">Sharing groups</span>
                    <span class="chips">
                        <em v-for="group in groups.slice(0, 6)" :key="group.uuid || group.name" :title="group.name">{{ group.name }}</em>
                        <em v-if="groups.length > 6" class="more">+{{ groups.length - 6 }}</em>
                    </span>
                </div>
            </div>

            <div v-if="flows.out.length || flows.in.length" class="block">
                <div v-for="section in flowSections" :key="section.title" class="sub">
                    <div class="sub-head">{{ section.title }} <span class="count">{{ section.edges.length }}</span></div>
                    <button
                        v-for="edge in section.shown"
                        :key="edge.id"
                        type="button"
                        :class="['row', { faint: !edge.events }]"
                        @click="$emit('select', edge.id)"
                    >
                        <i :class="['fas', levelIcon(edge), `lv-${edge.events ? edge.level : 'disabled'}`]" aria-hidden="true"></i>
                        <span class="row-name">{{ otherLabel(edge, section.dir) }}</span>
                        <span v-if="edge.redundancy_degraded" class="row-tag amber" title="Redundancy degraded"><i class="fas fa-code-branch"></i></span>
                        <span v-if="!edge.events" class="row-level">no events</span>
                        <span v-else-if="edge.level !== 'ok'" :class="['row-level', `l-${edge.level}`]">{{ levelLabels[edge.level] ? levelLabels[edge.level].toLowerCase() : edge.level }}</span>
                        <i class="fas fa-chevron-right go" aria-hidden="true"></i>
                    </button>
                    <button v-if="section.edges.length > limit" type="button" class="more-btn" @click="toggleAll(section.dir)">
                        {{ expanded[section.dir] ? "Show fewer" : `Show all ${section.edges.length}` }}
                    </button>
                </div>
            </div>

            <div v-if="node.kind === 'managed' && node.issues" class="block issues">
                <div class="issue-chips">
                    <template v-if="issueTotal > 0">
                        <span v-if="node.issues.critical" class="i-crit"><b>{{ node.issues.critical }}</b> critical</span>
                        <span v-if="node.issues.warning" class="i-warn"><b>{{ node.issues.warning }}</b> {{ node.issues.warning === 1 ? "warning" : "warnings" }}</span>
                        <span v-if="node.issues.info" class="i-info"><b>{{ node.issues.info }}</b> info</span>
                    </template>
                    <span v-else class="i-none"><i class="fas fa-check" aria-hidden="true"></i> No open issues</span>
                </div>
                <router-link class="link" :to="serverRoute">Server page <i class="fas fa-arrow-right" aria-hidden="true"></i></router-link>
            </div>
        </template>

        <!-- external server -->
        <template v-else-if="node.kind === 'external'">
            <div v-if="identityFromUrl" class="callout c-info">
                <i class="fas fa-fingerprint" aria-hidden="true"></i>
                <div><b>Identity from URL only</b><br>The same MISP reached by another URL shows as another node.</div>
            </div>
            <div v-else class="callout c-plain">
                <i class="fas fa-fingerprint" aria-hidden="true"></i>
                <div><b>Identity confirmed</b><br><code>{{ node.key.replace(/^uuid:/, "") }}</code></div>
            </div>

            <div class="block block-flat">
                <div v-if="orgNames.length" class="kv">
                    <span class="k">{{ orgNames.length === 1 ? "Organisation" : "Organisations" }}</span>
                    <b class="v">{{ orgNames.join(", ") }}</b>
                </div>
                <div v-if="names.length" class="kv">
                    <span class="k">{{ names.length === 1 ? "Name" : "Names" }}</span>
                    <b class="v">{{ names.join(", ") }}</b>
                </div>
                <div v-if="urls.length" class="kv kv-top">
                    <span class="k">{{ urls.length === 1 ? "URL" : "URLs" }}</span>
                    <span class="v urls">
                        <span v-for="u in urls" :key="u" class="trunc">{{ stripScheme(u) }}</span>
                    </span>
                </div>
                <div v-if="linkedFrom.length" class="kv kv-top">
                    <span class="k">Linked from</span>
                    <span class="chips">
                        <em v-for="item in linkedFrom" :key="item.key" class="click" role="button" tabindex="0"
                            @click="$emit('select', item.key)" @keydown.enter="$emit('select', item.key)">{{ item.label }}</em>
                    </span>
                </div>
            </div>
            <p class="note"><i class="fas fa-info-circle" aria-hidden="true"></i> Nothing is known of this server's own links: flows end here unless a managed server pulls from it.</p>
        </template>

        <!-- organisation reaching a server through a sync user -->
        <template v-else-if="node.kind === 'sync_org'">
            <div class="callout c-info">
                <i class="fas fa-magic" aria-hidden="true"></i>
                <div><b>Inferred</b><br>Access deduced from sync users on the fleet's servers. The map can't see what they pull or push.</div>
            </div>
            <div class="block block-flat">
                <div class="kv">
                    <span class="k">Organisation</span>
                    <b class="v">{{ orgLabel || node.label }}</b>
                </div>
                <div v-if="users.length" class="kv kv-top">
                    <span class="k">{{ users.length === 1 ? "Sync user" : "Sync users" }}</span>
                    <span class="v users">
                        <span v-for="(user, i) in users" :key="user.email + i">
                            <i class="far fa-user" aria-hidden="true"></i> {{ user.email }}
                            <small v-if="user.server_id !== undefined">on {{ serverLabel(user.server_id) }}</small>
                        </span>
                    </span>
                </div>
            </div>
            <div v-if="flows.out.length || flows.in.length" class="block">
                <div v-for="section in flowSections" :key="section.title" class="sub">
                    <div class="sub-head">{{ section.title }} <span class="count">{{ section.edges.length }}</span></div>
                    <button v-for="edge in section.shown" :key="edge.id" type="button" class="row faint" @click="$emit('select', edge.id)">
                        <i class="fas fa-question-circle lv-unknown" aria-hidden="true"></i>
                        <span class="row-name">{{ otherLabel(edge, section.dir) }}</span>
                        <i class="fas fa-chevron-right go" aria-hidden="true"></i>
                    </button>
                </div>
            </div>
        </template>

        <div class="foot">
            <button type="button" class="btn btn-sm btn-outline-secondary" @click="$emit('locate', node.key)">
                <i class="fas fa-crosshairs" aria-hidden="true"></i> Show on map
            </button>
            <router-link v-if="node.kind === 'managed'" class="btn btn-sm btn-outline-primary" :to="serverRoute">Server page</router-link>
            <button
                v-if="node.kind === 'managed' || node.kind === 'other_fleet'"
                type="button"
                class="btn btn-sm btn-outline-primary"
                title="Set up sync from this server to another one you manage"
                @click="$emit('connect', node.key)"
            >
                <i class="fas fa-plug" aria-hidden="true"></i> Connect to…
            </button>
            <button
                v-if="node.kind === 'managed' && traceable"
                type="button"
                class="btn btn-sm btn-primary trace"
                title="Where an event published on this server would go"
                @click="$emit('trace', node.key)"
            >
                <i class="fas fa-route" aria-hidden="true"></i> Trace an event
            </button>
        </div>
    </section>
</template>

<script>
import { KIND_LABEL, LEVEL_LABEL, RING_LABEL, indexTopology, serverImpact } from "../map/mapModel"
import { KIND_ICON, LEVEL_ICON, edgesOfNode, nodeLabel, nodeUrl, orgName, plural, stripScheme } from "./panelHelpers"
import CutOffImpact from "./CutOffImpact.vue"
import { agoLabel } from "@/helpers/linkHealth"
import { websocketMixin } from "@/helpers/websocketMixin"

const FLOW_LIMIT = 5

export default {
    name: "PanelNodePanel",
    components: { CutOffImpact },
    mixins: [websocketMixin],
    props: {
        topology: {
            type: Object,
            required: true,
        },
        nodeKey: {
            type: String,
            default: null,
        },
        // Offers to trace an event from this server (not when it is the source of the flow shown)
        traceable: {
            type: Boolean,
            default: true,
        },
        // The findings the map highlights now
        highlightedFindings: {
            type: Array,
            default: null,
        },
    },
    data() {
        return {
            limit: FLOW_LIMIT,
            expanded: { out: false, in: false },
            levelLabels: LEVEL_LABEL,
        }
    },
    computed: {
        index() {
            return indexTopology(this.topology)
        },
        node() {
            return this.index.nodes.get(this.nodeKey) || null
        },
        isServer() {
            return !!this.node && (this.node.kind === "managed" || this.node.kind === "other_fleet")
        },
        kindIcon() {
            return KIND_ICON[this.node.kind] || "fa-server"
        },
        kindLabel() {
            return KIND_LABEL[this.node.kind] || this.node.kind
        },
        url() {
            return nodeUrl(this.node)
        },
        hostOrg() {
            return orgName(this.node.host_org)
        },
        ringLabel() {
            return RING_LABEL[this.node.ring] || this.node.ring
        },
        // Messages of the ring callout; null while the ring is OK
        ringReasons() {
            if (!this.node.ring || this.node.ring === "ok") {
                return null
            }
            return (this.node.ring_reasons || []).map((reason) => (typeof reason === "string" ? reason : reason.message)).filter(Boolean)
        },
        // The cut-offs behind this server not forwarding (its pushes don't go out)
        impact() {
            return this.node.ring === "wont_forward" ? serverImpact(this.topology, this.node.key, this.index) : null
        },
        snapshotAge() {
            return typeof this.node.snapshot_at === "number" ? agoLabel(this.node.snapshot_at, Date.now()) : "no snapshot yet"
        },
        groups() {
            return this.node.sharing_groups || []
        },
        flows() {
            return edgesOfNode(this.index, this.node.key)
        },
        edgeCount() {
            return this.flows.out.length + this.flows.in.length
        },
        flowSections() {
            const make = (dir, title, edges) => ({
                dir, title, edges,
                shown: this.expanded[dir] ? edges : edges.slice(0, this.limit),
            })
            return [make("out", this.node.kind === "sync_org" ? "Sends to" : "Sends to", this.flows.out),
                make("in", "Receives from", this.flows.in)].filter((section) => section.edges.length > 0)
        },
        issueTotal() {
            const issues = this.node.issues || {}
            return (issues.critical || 0) + (issues.warning || 0) + (issues.info || 0)
        },
        serverRoute() {
            return { name: "servers.view", params: { server_id: this.node.server_id } }
        },
        identityFromUrl() {
            return this.node.key.startsWith("url:")
        },
        orgNames() {
            return (this.node.orgs || []).map(orgName).filter(Boolean)
        },
        names() {
            return this.node.names || []
        },
        urls() {
            return this.node.urls || []
        },
        linkedFrom() {
            return (this.node.linked_from || []).map((id) => {
                const key = `server:${id}`
                return { key, label: nodeLabel(this.index, key) }
            })
        },
        orgLabel() {
            return orgName(this.node.org)
        },
        users() {
            return this.node.users || []
        },
    },
    watch: {
        nodeKey() {
            this.expanded = { out: false, in: false }
        },
    },
    methods: {
        plural,
        stripScheme,
        toggleAll(dir) {
            this.$set(this.expanded, dir, !this.expanded[dir])
        },
        levelIcon(edge) {
            return LEVEL_ICON[edge.events ? edge.level : "disabled"] || LEVEL_ICON.unknown
        },
        otherLabel(edge, dir) {
            return nodeLabel(this.index, dir === "out" ? edge.to : edge.from)
        },
        serverLabel(serverId) {
            return nodeLabel(this.index, `server:${serverId}`)
        },
    },
}
</script>

<style scoped>
.node-panel { font-size: 0.875rem; color: #212529; }
.head { display: flex; align-items: flex-start; gap: 12px; padding: 12px 16px; }
.head-main { flex: 1; min-width: 0; }
.title { font-weight: 600; font-size: 1rem; line-height: 1.3; color: #003a5a; overflow-wrap: anywhere; }
.subtitle { font-size: 0.75rem; color: #6c757d; margin-top: 2px; }
.kind { flex: 0 0 32px; width: 32px; height: 32px; border-radius: 50%; display: grid; place-items: center; background: #fff; border: 2.4px solid #29235c; color: #29235c; font-size: 0.8125rem; }
.kind-other_fleet { border-color: #1d71b8; color: #1d71b8; background: #eaf3fb; border-radius: 8px; }
.kind-external { border: 1.5px solid #9d9d9c; color: #616263; background: #e4e6e7; }
.kind-sync_org { border: 1.8px dashed #2c649d; color: #2c649d; }

.block { padding: 12px 16px; border-top: 1px solid var(--health-rule, #e3e6ea); }
.block-flat { padding-top: 8px; padding-bottom: 8px; }
.summary { margin: 0 0 12px; font-size: 0.8125rem; color: #495057; line-height: 1.45; }
.note { margin: 0; padding: 8px 16px 12px; font-size: 0.75rem; color: #6c757d; }

.callout { display: flex; gap: 12px; margin: 4px 16px 12px; padding: 8px 12px; border-radius: 4px; border-left: 3px solid; font-size: 0.8125rem; line-height: 1.45; }
.callout > i { margin-top: 3px; width: 14px; text-align: center; }
.callout code { font-size: 0.6875rem; word-break: break-all; color: inherit; }
.c-broken { background: var(--health-critical-tint, #fbe9eb); border-color: #dc3545; color: #6b1d25; }
.c-broken > i { color: #dc3545; }
.c-degraded { background: var(--health-warning-tint, #fff6e0); border-color: #e09a00; color: #5c4000; }
.c-degraded > i { color: #e09a00; }
.c-info { background: #eef5fb; border-color: #30a1db; color: #1d3f5c; }
.c-info > i { color: #1d71b8; }
.c-plain { background: #f4f6f8; border-color: #9d9d9c; color: #495057; }
.c-plain > i { color: #616263; }

.kv { display: flex; align-items: center; gap: 8px; padding: 4px 0; min-height: 28px; }
.kv-top { align-items: flex-start; }
.k { flex: 0 0 120px; color: #6c757d; font-size: 0.8125rem; }
.v { flex: 1; min-width: 0; font-weight: 500; }
a.v { color: #1d71b8; text-decoration: none; }
a.v:hover { text-decoration: underline; }
.kv sup { font-size: .6rem; }
.trunc { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.urls { display: flex; flex-direction: column; font-weight: 400; }
.users { display: flex; flex-direction: column; gap: 2px; font-weight: 400; }
.users span { overflow-wrap: anywhere; }
.users small { color: #6c757d; margin-left: 6px; }
.icon-btn { border: 1px solid #ced4da; background: #fff; color: #495057; width: 26px; height: 26px; border-radius: 4px; padding: 0; font-size: .6875rem; cursor: pointer; flex: 0 0 auto; transition: background-color 150ms; }
.icon-btn:hover { background: #f1f3f5; }
.chips { display: flex; flex-wrap: wrap; gap: 4px; flex: 1; }
.chips em { font-style: normal; font-size: 0.75rem; padding: 1px 8px; background: #eef1f5; border-radius: 10px; color: #364156; line-height: 1.6; max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.chips em.more { background: transparent; color: #6c757d; padding-left: 2px; }
.chips em.click { cursor: pointer; background: var(--health-selected-bg, #e8f1f9); color: #2c649d; }
.chips em.click:hover { background: #d5e6f4; }

.sub + .sub { margin-top: 12px; }
.sub-head { font-size: 0.6875rem; text-transform: uppercase; letter-spacing: .05em; font-weight: 600; color: #6c757d; margin-bottom: 4px; display: flex; align-items: center; gap: 8px; }
.count { font-size: 0.6875rem; font-weight: 600; background: #eef1f5; color: #495057; border-radius: 9px; padding: 0 6px; min-width: 18px; text-align: center; letter-spacing: 0; }
.row { display: flex; align-items: center; gap: 8px; height: 28px; padding: 0 8px; margin: 0 -8px; width: calc(100% + 16px); border: 0; background: transparent; border-radius: 4px; text-align: left; cursor: pointer; font-family: inherit; font-size: 0.8125rem; color: #212529; transition: background-color 150ms; }
.row:hover { background: var(--health-focus-bg, #f4f8fc); }
.row:focus-visible, .more-btn:focus-visible, .icon-btn:focus-visible { outline: 2px solid #30a1db; outline-offset: 1px; }
.row.faint { color: #6c757d; }
.row-name { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.row-tag.amber { color: #e09a00; font-size: .7rem; }
.row-level { font-size: 0.6875rem; color: #6c757d; }
.row-level.l-broken { color: var(--health-critical-ink, #842029); font-weight: 600; }
.row-level.l-degraded { color: #8a5a00; font-weight: 600; }
.lv-ok { color: #2c649d; opacity: .7; }
.lv-degraded { color: #e09a00; }
.lv-broken { color: #dc3545; }
.lv-unknown, .lv-disabled { color: #9d9d9c; }
.go { color: #ced4da; font-size: .625rem; transition: transform 150ms, color 150ms; }
.row:hover .go { color: #1d71b8; transform: translateX(2px); }
.more-btn { border: 0; background: transparent; color: #1d71b8; font-size: 0.75rem; padding: 4px 0; cursor: pointer; font-family: inherit; }
.more-btn:hover { text-decoration: underline; }

.issues { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.issue-chips { display: flex; gap: 8px; flex-wrap: wrap; font-size: 0.8125rem; }
.issue-chips span { padding: 1px 8px; border-radius: 10px; }
.i-crit { background: var(--health-critical-tint, #fbe9eb); color: var(--health-critical-ink, #842029); }
.i-warn { background: var(--health-warning-tint, #fff6e0); color: var(--health-warning-ink, #8a5a00); }
.i-info { background: var(--health-info-tint, #e8f4fb); color: var(--health-info-ink, #1d5a80); }
.i-none { color: var(--health-ok-ink, #2c7a4b); padding-left: 0 !important; }
.link { color: #1d71b8; font-size: 0.8125rem; white-space: nowrap; }
.link i { font-size: .65rem; }

.foot { display: flex; flex-wrap: wrap; gap: 8px; padding: 8px 16px; border-top: 1px solid var(--health-rule, #e3e6ea); }
.foot .btn { white-space: nowrap; }
.foot .trace { margin-left: auto; }
</style>
