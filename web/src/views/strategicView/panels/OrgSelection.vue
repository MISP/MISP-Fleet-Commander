<template>
    <section class="org-selection" aria-label="Organisations">
        <div class="head">
            <span class="title">Organisations</span>
            <span v-if="view.picked" class="scope">{{ view.picked.name }}</span>
        </div>

        <template v-if="node">
            <p v-if="state === 'outside'" class="text muted">Not compared: only the servers of this fleet are compared with each other.</p>
            <p v-else-if="state === 'not_compared'" class="text muted">
                Not compared: no listing of its organisations in the last two days. A full refresh of the server lists them.
            </p>
            <p v-else-if="!entries.length" class="text muted">
                {{ view.picked ? "Doesn't hold this organisation." : "Agrees with the other servers on every organisation." }}
            </p>
            <div v-for="entry in shownEntries" :key="entry.conflict.id" class="entry">
                <button v-if="!view.picked" type="button" class="entry-name" @click="$emit('pick', entry.conflict.id)">
                    <i :class="['fas', entry.conflict.kind === 'uuid' ? 'fa-fingerprint c-warn' : 'fa-signature', 'lead']" aria-hidden="true"></i>
                    <span class="grow">{{ entry.conflict.name }}</span>
                    <i class="fas fa-chevron-right go" aria-hidden="true"></i>
                </button>
                <ul class="facts">
                    <li v-for="held in entry.held" :key="`${held.variant.key}`" class="held-row">
                        <span class="swatch" :style="{ background: color(held.position) }" aria-hidden="true"></span>
                        <span v-if="entry.conflict.kind === 'uuid'">Holds <code :title="held.variant.uuid">{{ short(entry.conflict, held.variant.uuid) }}</code> as {{ quoted(held.name) }}</span>
                        <span v-else>Names it {{ quoted(held.name) }}</span>
                        <router-link
                            v-if="route(held.variant.uuid)"
                            :to="route(held.variant.uuid)"
                            class="open-tab"
                            title="Open the organisation in the server's Organisations tab"
                            aria-label="Open the organisation in the server's Organisations tab"
                        ><i class="fas fa-building" aria-hidden="true"></i></router-link>
                    </li>
                    <li v-if="entry.copy" class="warn"><i class="fas fa-clone" aria-hidden="true"></i> Holds it twice</li>
                    <li v-for="item in entry.incoming" :key="`in:${item.edge}:${item.uuid}`" class="warn">
                        <i class="fas fa-long-arrow-alt-right" aria-hidden="true"></i>
                        From <button type="button" class="inline-link" @click="$emit('select', item.source)">{{ label(item.source) }}</button>:
                        {{ lower(carry(item)) }}<template v-if="item.broken"> (once its link works again)</template>
                    </li>
                    <li v-for="item in entry.outgoing" :key="`out:${item.edge}:${item.uuid}`" class="warn">
                        <i class="fas fa-long-arrow-alt-right" aria-hidden="true"></i>
                        To <button type="button" class="inline-link" @click="$emit('select', item.target)">{{ label(item.target) }}</button>:
                        {{ lower(carry(item)) }}<template v-if="item.broken"> (once its link works again)</template>
                    </li>
                </ul>
            </div>
            <button v-if="entries.length > ENTRY_LIMIT" type="button" class="more" @click="all = !all">
                {{ all ? "Show fewer" : `Show all ${entries.length}` }}
            </button>
        </template>

        <template v-else-if="edgeId">
            <p v-if="!carried.length" class="text muted">
                {{ view.picked ? "Doesn't bring this organisation where its name has another UUID." : "Brings no organisation where its name has another UUID." }}
            </p>
            <div v-for="entry in carried" :key="`${entry.conflict.id}:${entry.item.uuid}`" class="entry">
                <button v-if="!view.picked" type="button" class="entry-name" @click="$emit('pick', entry.conflict.id)">
                    <i class="fas fa-fingerprint c-warn lead" aria-hidden="true"></i>
                    <span class="grow">{{ entry.conflict.name }}</span>
                    <i class="fas fa-chevron-right go" aria-hidden="true"></i>
                </button>
                <ul class="facts">
                    <li class="warn">
                        <i class="fas fa-long-arrow-alt-right" aria-hidden="true"></i>
                        <code :title="entry.item.uuid">{{ short(entry.conflict, entry.item.uuid) }}</code>: {{ lower(carry(entry.item)) }} on {{ label(entry.item.target) }}
                        <template v-if="entry.item.broken"> (once the link works again)</template>
                    </li>
                </ul>
            </div>
            <div v-for="item in keptHere" :key="`kept:${item.uuid}`" class="entry">
                <ul class="facts">
                    <li class="muted"><i class="fas fa-filter" aria-hidden="true"></i> {{ item.name }} <code :title="item.uuid">{{ short(item.conflict, item.uuid) }}</code> kept out: {{ kept(item) }}</li>
                </ul>
            </div>
        </template>
    </section>
</template>

<script>
import { indexTopology } from "../map/mapModel"
import { carrySentence, flowConflicts, keptSentence, organisationRoute, serverConflicts, uuidLabel, variantColor } from "../map/orgModel"
import { nodeLabel } from "./panelHelpers"

const ENTRY_LIMIT = 5

export default {
    name: "PanelOrgSelection",
    props: {
        topology: { type: Object, required: true },
        view: { type: Object, required: true },
        selectedId: { type: String, required: true },
    },
    data() {
        return { ENTRY_LIMIT, all: false }
    },
    computed: {
        index() {
            return indexTopology(this.topology)
        },
        node() {
            return this.index.nodes.get(this.selectedId) || null
        },
        edgeId() {
            return this.index.edges.has(this.selectedId) ? this.selectedId : null
        },
        state() {
            return this.view.nodeStates.get(this.selectedId) || "outside"
        },
        entries() {
            return this.node ? serverConflicts(this.view, this.selectedId) : []
        },
        shownEntries() {
            return this.all ? this.entries : this.entries.slice(0, ENTRY_LIMIT)
        },
        carried() {
            return this.edgeId ? flowConflicts(this.view, this.edgeId) : []
        },
        keptHere() {
            const list = this.view.picked ? [this.view.picked] : this.view.conflicts
            return list.flatMap((conflict) => conflict.kept.filter((item) => item.edge === this.edgeId).map((item) => Object.assign({ conflict }, item)))
        },
    },
    methods: {
        label(key) {
            return nodeLabel(this.index, key)
        },
        color(position) {
            return variantColor(position)
        },
        short(conflict, uuid) {
            return uuidLabel(conflict, uuid)
        },
        quoted(name) {
            return `“${name || ""}”`
        },
        lower(text) {
            return text ? text.charAt(0).toLowerCase() + text.slice(1) : ""
        },
        carry(item) {
            return carrySentence(item)
        },
        kept(item) {
            return keptSentence(item)
        },
        route(uuid) {
            return organisationRoute(this.selectedId, uuid)
        },
    },
}
</script>

<style scoped>
.org-selection { font-size: 0.875rem; color: #212529; border-bottom: 8px solid #f4f5f7; }
.head { display: flex; align-items: baseline; gap: 8px; padding: 12px 16px 4px; }
.title { font-size: 0.6875rem; text-transform: uppercase; letter-spacing: .05em; font-weight: 600; color: #6c757d; }
.scope { min-width: 0; font-size: 0.75rem; font-weight: 600; color: #29235c; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.text { margin: 0; padding: 4px 16px 12px; font-size: 0.8125rem; line-height: 1.45; }
.muted { color: #6c757d; }
.c-warn { color: #b57d00; }

.entry { padding: 4px 16px 8px; }
.entry + .entry { border-top: 1px solid #e3e6ea; padding-top: 8px; }
.entry-name { display: flex; align-items: center; gap: 8px; width: 100%; padding: 2px 0; border: 0; background: transparent; font-family: inherit; font-size: 0.8125rem; font-weight: 600; color: #003a5a; text-align: left; cursor: pointer; }
.entry-name:hover .grow { text-decoration: underline; }
.entry-name:focus-visible { outline: 2px solid #30a1db; outline-offset: 1px; }
.grow { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.lead { flex: 0 0 16px; width: 16px; text-align: center; font-size: .75rem; color: #2c649d; }
.lead.c-warn { color: #b57d00; }
.go { color: #ced4da; font-size: .625rem; transition: transform 150ms, color 150ms; }
.entry-name:hover .go { color: #1d71b8; transform: translateX(2px); }

.facts { list-style: none; margin: 2px 0 0; padding: 0 0 0 24px; }
.facts li { position: relative; padding: 2px 0 2px 18px; font-size: 0.8125rem; line-height: 1.4; color: #343a40; }
.facts li > i { position: absolute; left: 0; top: 5px; width: 14px; text-align: center; }
.facts li.held-row { display: flex; align-items: center; gap: 4px; padding-left: 0; }
.facts li.warn { color: #7a5200; }
.facts li.warn > i { color: #b57d00; font-size: .75rem; }
.facts li.muted > i { color: #9d9d9c; font-size: .75rem; }
.facts code { font-size: 0.75rem; color: #29235c; background: transparent; padding: 0; }
.swatch { flex: 0 0 10px; width: 10px; height: 10px; border-radius: 50%; margin: 0 4px 0 2px; box-shadow: 0 0 0 2px #fff, 0 0 0 3px #ced4da; }
.open-tab { margin-left: auto; padding: 1px 5px; border-radius: 3px; color: #868e96; font-size: .8125rem; transition: color 150ms, background-color 150ms; }
.open-tab:hover { color: #1d71b8; background: #e8f1f9; }
.open-tab:focus-visible { outline: 2px solid #30a1db; outline-offset: 1px; }
.inline-link { border: 0; background: transparent; padding: 0; color: #1d71b8; font: inherit; font-weight: 600; cursor: pointer; }
.inline-link:hover { text-decoration: underline; }
.inline-link:focus-visible { outline: 2px solid #30a1db; outline-offset: 1px; }

.more { display: block; width: 100%; border: 0; border-top: 1px solid #e3e6ea; background: transparent; padding: 4px 16px; text-align: left; font-size: 0.75rem; font-weight: 600; color: #1d71b8; cursor: pointer; font-family: inherit; }
.more:hover { text-decoration: underline; }
.more:focus-visible { outline: 2px solid #30a1db; outline-offset: -2px; }
</style>
