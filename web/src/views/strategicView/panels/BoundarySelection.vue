<template>
    <section class="boundary-selection" aria-label="At the boundary">
        <div class="head">
            <span class="title">At the boundary</span>
        </div>

        <template v-if="outsideNode">
            <template v-if="leaving.length || entering.length">
                <div v-if="leaving.length" class="part">
                    <div class="sub">What leaves to {{ label(selectedId) }}</div>
                    <CrossingCard
                        v-for="crossing in shown(leaving, 'out')"
                        :key="crossing.mechanism"
                        :crossing="crossing"
                        :index="index"
                        :traceable="true"
                        @select="$emit('select', $event)"
                        @trace="$emit('trace', $event)"
                    ></CrossingCard>
                    <button v-if="leaving.length > CARD_LIMIT" type="button" class="more" @click="toggleAll('out')">
                        {{ expanded.out ? "Show fewer" : `Show all ${leaving.length}` }}
                    </button>
                </div>
                <div v-if="entering.length" class="part">
                    <div class="sub">What comes from {{ label(selectedId) }}</div>
                    <CrossingCard
                        v-for="crossing in shown(entering, 'in')"
                        :key="crossing.mechanism"
                        :crossing="crossing"
                        :index="index"
                        @select="$emit('select', $event)"
                    ></CrossingCard>
                    <button v-if="entering.length > CARD_LIMIT" type="button" class="more" @click="toggleAll('in')">
                        {{ expanded.in ? "Show fewer" : `Show all ${entering.length}` }}
                    </button>
                </div>
            </template>
            <p v-else class="text muted">Nothing crosses with it.</p>
        </template>

        <template v-else-if="insideNode">
            <p v-if="configNote" class="config-note"><i class="fas fa-clock lead" aria-hidden="true"></i>{{ configNote }}</p>
            <template v-if="groups.length">
                <p class="text">Crosses the edge with <b>{{ plural(groups.length, "peer") }}</b></p>
                <div v-for="group in shownGroups" :key="group.peer" class="part">
                    <button type="button" class="peer" :title="group.label" @click="$emit('select', group.peer)">
                        <i :class="['fas', peerIcon(group.peer), 'lead']" aria-hidden="true"></i>
                        <span class="peer-name">{{ group.label }}</span>
                        <i class="fas fa-arrow-right go" aria-hidden="true"></i>
                    </button>
                    <CrossingCard
                        v-for="crossing in group.out.concat(group.in)"
                        :key="crossing.mechanism"
                        :crossing="crossing"
                        :index="index"
                        :traceable="true"
                        @select="$emit('select', $event)"
                        @trace="$emit('trace', $event)"
                    ></CrossingCard>
                </div>
                <button v-if="groups.length > GROUP_LIMIT" type="button" class="more" @click="toggleAll('groups')">
                    {{ expanded.groups ? "Show fewer" : `Show all ${groups.length}` }}
                </button>

                <div v-if="guards" class="part">
                    <div class="sub">Guards</div>
                    <ul class="guards">
                        <li><i class="fas fa-ban lead" aria-hidden="true"></i>{{ guards.orgs }}</li>
                        <li><i class="fas fa-tag lead" aria-hidden="true"></i>{{ guards.tags }}</li>
                        <li><i class="fas fa-user-cog lead" aria-hidden="true"></i>{{ guards.users }}</li>
                    </ul>
                </div>
            </template>
            <template v-else>
                <p v-if="!linksUnknown" class="text muted">No direct crossing: its events can still leave through other servers.</p>
                <button v-if="insideNode.kind === 'managed'" type="button" class="btn btn-sm btn-primary trace-btn" @click="$emit('trace', selectedId)">
                    <i class="fas fa-route" aria-hidden="true"></i> Trace an event from here
                </button>
            </template>
        </template>

        <template v-else-if="edge">
            <template v-if="edgeCrossings.length">
                <CrossingCard
                    v-for="crossing in edgeCrossings"
                    :key="crossing.mechanism"
                    :crossing="crossing"
                    :index="index"
                    :traceable="true"
                    :show-edge-link="false"
                    @select="$emit('select', $event)"
                    @trace="$emit('trace', $event)"
                ></CrossingCard>
            </template>
            <p v-else class="text muted">Between servers you manage: nothing crosses here.</p>
        </template>
    </section>
</template>

<script>
import { indexTopology } from "../map/mapModel"
import { OUTSIDE_KINDS, borderGroups } from "../map/boundaryModel"
import CrossingCard from "./CrossingCard.vue"
import { KIND_ICON, nodeLabel, plural } from "./panelHelpers"

const CARD_LIMIT = 6
const GROUP_LIMIT = 6

export default {
    name: "PanelBoundarySelection",
    components: { CrossingCard },
    props: {
        topology: { type: Object, required: true },
        view: { type: Object, required: true },
        selectedId: { type: String, default: null },
    },
    data() {
        return { CARD_LIMIT, GROUP_LIMIT, expanded: {} }
    },
    computed: {
        index() {
            return indexTopology(this.topology)
        },
        node() {
            return this.selectedId ? this.index.nodes.get(this.selectedId) || null : null
        },
        outsideNode() {
            return this.node && OUTSIDE_KINDS.has(this.node.kind) ? this.node : null
        },
        insideNode() {
            return this.node && !OUTSIDE_KINDS.has(this.node.kind) ? this.node : null
        },
        edge() {
            return !this.node && this.selectedId ? this.index.edges.get(this.selectedId) || null : null
        },
        mine() {
            return (this.node && this.view.byNode.get(this.selectedId)) || []
        },
        leaving() {
            return this.mine.filter((crossing) => crossing.outside === this.selectedId && crossing.direction === "out")
        },
        entering() {
            return this.mine.filter((crossing) => crossing.outside === this.selectedId && crossing.direction === "in")
        },
        edgeCrossings() {
            return this.edge ? this.view.byEdge.get(this.selectedId) || [] : []
        },
        groups() {
            return this.insideNode ? borderGroups(this.view, this.selectedId, this.index) : []
        },
        shownGroups() {
            return this.expanded.groups ? this.groups : this.groups.slice(0, GROUP_LIMIT)
        },
        // The stored data can't tell what this server exchanges with outside servers: never refreshed, or its links /
        // sync users could not be read
        linksUnknown() {
            const node = this.insideNode
            if (!node) {
                return false
            }
            const codes = (node.ring_reasons || []).map((reason) => reason.code)
            return node.snapshot_at === null || node.snapshot_at === undefined
                || codes.includes("unreadable:connectedServers") || codes.includes("unreadable:syncUsers")
        },
        configNote() {
            if (this.linksUnknown) {
                return "Its sync links or sync users could not be read: what it exchanges with servers outside is unknown."
            }
            if (this.insideNode && this.insideNode.ring === "config_outdated") {
                return "From its last stored configuration, which may be outdated."
            }
            return ""
        },
        guards() {
            const border = this.view.borders[this.selectedId]
            if (!border) {
                return null
            }
            let orgs = "Organisation blocklist could not be read"
            if (border.org_blocklist_enabled === false) {
                orgs = "Organisation blocklist: off"
            } else if (border.org_blocklist !== null && border.org_blocklist !== undefined) {
                orgs = `Organisation blocklist: ${plural(border.org_blocklist, "organisation")} refused`
            }
            let tags = "Event block rule could not be read"
            if (Array.isArray(border.block_tags)) {
                tags = border.block_tags.length
                    ? `Event block rule: refuses events tagged ${border.block_tags.map((tag) => `"${tag}"`).join(", ")}`
                    : "Event block rule: none"
            }
            const users = border.sync_users || 0
            return { orgs, tags, users: `${plural(users, "sync user")} used from outside` }
        },
    },
    watch: {
        // a new selection starts collapsed
        selectedId() {
            this.expanded = {}
        },
    },
    methods: {
        label(key) {
            return nodeLabel(this.index, key)
        },
        plural,
        peerIcon(key) {
            const node = this.index.nodes.get(key)
            return (node && KIND_ICON[node.kind]) || KIND_ICON.external
        },
        shown(list, key) {
            return this.expanded[key] ? list : list.slice(0, CARD_LIMIT)
        },
        toggleAll(key) {
            this.$set(this.expanded, key, !this.expanded[key])
        },
    },
}
</script>

<style scoped>
.boundary-selection { background: #f2f7fb; border-bottom: 1px solid #dbe7f3; padding: 8px 16px 12px; font-size: 0.8125rem; color: #212529; }
.head { display: flex; align-items: baseline; gap: 8px; margin-bottom: 4px; }
.title { flex: 0 0 auto; font-size: 0.6875rem; text-transform: uppercase; letter-spacing: .05em; font-weight: 600; color: #1d71b8; }
.sub { margin: 8px 0 4px; font-size: 0.75rem; font-weight: 600; color: #003a5a; overflow-wrap: anywhere; }
.text { margin: 4px 0 0; line-height: 1.4; }
.config-note { display: flex; gap: 6px; margin: 4px 0 8px; padding: 4px 8px; border-radius: 4px; background: #fdf5e2; color: #7a5600; font-size: 0.75rem; line-height: 1.4; }
.config-note .lead { margin-top: 3px; color: #e09a00; }
.text b { color: #003a5a; font-weight: 600; }
.muted { color: #6c757d; font-size: 0.75rem; }
.part { margin-top: 8px; }
.part > .sub:first-child { margin-top: 0; }

.peer { display: flex; align-items: center; gap: 8px; width: 100%; margin-bottom: 4px; padding: 4px 8px; border: 0; border-radius: 4px; background: rgba(255, 255, 255, .7); text-align: left; cursor: pointer; font-family: inherit; font-size: 0.8125rem; transition: background-color 150ms; }
.peer:hover { background: #fff; }
.peer:focus-visible { outline: 2px solid #30a1db; outline-offset: 1px; }
.peer-name { flex: 1; min-width: 0; font-weight: 600; color: #003a5a; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.lead { flex: 0 0 16px; width: 16px; text-align: center; font-size: .75rem; color: #2c649d; }
.go { color: #ced4da; font-size: .625rem; transition: transform 150ms, color 150ms; }
.peer:hover .go { color: #1d71b8; transform: translateX(2px); }

.guards { list-style: none; margin: 0; padding: 0; }
.guards li { display: flex; align-items: baseline; gap: 4px; margin-top: 2px; font-size: 0.75rem; line-height: 1.4; }
.guards .lead { margin-right: 4px; }

.trace-btn { margin-top: 8px; }
.more { display: block; width: 100%; margin-top: 4px; border: 0; background: transparent; padding: 4px 0; text-align: left; font-size: 0.75rem; font-weight: 600; color: #1d71b8; cursor: pointer; font-family: inherit; }
.more:hover { text-decoration: underline; }
.more:focus-visible { outline: 2px solid #30a1db; outline-offset: 1px; border-radius: 2px; }
</style>
