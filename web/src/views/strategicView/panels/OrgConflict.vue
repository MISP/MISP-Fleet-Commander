<template>
    <section class="org-conflict" :aria-label="`Organisation ${conflict.name}`">
        <button type="button" class="back" @click="$emit('pick', null)">
            <i class="fas fa-arrow-left" aria-hidden="true"></i> All organisations
            <kbd class="back-key">Esc</kbd>
        </button>

        <div class="head">
            <div class="title-line">
                <i :class="['fas', isUuid ? 'fa-fingerprint c-warn' : 'fa-signature', 'title-icon']" aria-hidden="true"></i>
                <span class="title">{{ conflict.name }}</span>
                <span :class="['kind', isUuid ? 'k-uuid' : 'k-name']">{{ isUuid ? "Other UUID" : "Other name" }}</span>
            </div>
            <div v-if="conflict.names.length > 1" class="aka">Clashes on {{ conflict.names.map(quoted).join(" and ") }}</div>
            <div class="facts">{{ conflictFacts(conflict).join(" · ") }}</div>
            <p class="explain">{{ explanation }}</p>
        </div>

        <section class="block" :aria-label="isUuid ? 'UUIDs' : 'Names'">
            <div class="block-head"><span class="block-title">{{ isUuid ? "UUIDs" : "Names" }}</span><span class="count">{{ conflict.variants.length }}</span></div>
            <div v-for="(variant, position) in conflict.variants" :key="variant.key" class="variant">
                <div class="variant-head">
                    <span class="swatch" :style="{ background: color(position) }" aria-hidden="true"></span>
                    <span v-if="isUuid" class="uuid" :title="variant.uuid">{{ variant.uuid }}</span>
                    <span v-else class="variant-name">{{ quoted(variant.names[0]) }}</span>
                    <span class="held">{{ plural(variant.servers.length, "server") }}</span>
                </div>
                <ul class="holders">
                    <li v-for="holder in shownHolders(variant)" :key="holder.node" class="holder">
                        <button type="button" class="holder-name" :title="label(holder.node)" @click="$emit('select', holder.node)">{{ label(holder.node) }}</button>
                        <span v-if="isUuid" :class="['there', { odd: !sameName(holder.name) }]">as {{ quoted(holder.name) }}</span>
                        <i v-if="copyOn(holder.node)" class="fas fa-clone copy-mark" title="Holds it twice" aria-label="Holds it twice"></i>
                        <router-link
                            v-if="route(holder.node, variant.uuid)"
                            :to="route(holder.node, variant.uuid)"
                            class="open-tab"
                            :title="`Open the organisation in ${label(holder.node)}'s Organisations tab`"
                            :aria-label="`Open the organisation in ${label(holder.node)}'s Organisations tab`"
                        ><i class="fas fa-building" aria-hidden="true"></i></router-link>
                    </li>
                </ul>
                <button v-if="variant.servers.length > HOLDER_LIMIT" type="button" class="more" @click="toggle(variant.key)">
                    {{ expanded[variant.key] ? "Show fewer" : `Show all ${variant.servers.length}` }}
                </button>
            </div>
        </section>

        <section v-if="conflict.copies.length" class="block" aria-label="Copies">
            <div class="block-head"><span class="block-title">Held twice</span><span class="count count-warn">{{ conflict.copies.length }}</span></div>
            <div v-for="copy in conflict.copies" :key="copy.node" class="line">
                <i class="fas fa-clone lead c-warn" aria-hidden="true"></i>
                <span class="grow">
                    <button type="button" class="inline-link" @click="$emit('select', copy.node)">{{ label(copy.node) }}</button>
                    holds {{ copyText(copy) }}.
                    <span class="muted">{{ copy.captured ? "Sync made the copy: an unknown UUID arrived under a name already taken." : "Not named like a copy sync makes: maybe created by hand." }}</span>
                </span>
            </div>
        </section>

        <section v-if="isUuid" class="block" aria-label="Where sync makes copies">
            <div class="block-head">
                <span class="block-title">Where sync makes copies</span>
                <span :class="['count', conflict.edges.length ? 'count-warn' : 'count-muted']">{{ flows.length }}</span>
            </div>
            <p v-if="!conflict.edges.length" class="empty">
                No flow brings one of these organisations to a server holding its name under another UUID: nothing gets copied while the servers keep exchanging data as they do.
            </p>
            <button v-for="flow in flows" :key="flow.edge" type="button" class="row" @click="$emit('select', flow.edge)">
                <i :class="['fas', 'lead', 'c-warn', flow.copy ? 'fa-long-arrow-alt-right' : 'fa-ellipsis-h']" aria-hidden="true"></i>
                <span class="grow">
                    <b class="name">{{ flow.name }}</b>
                    <small v-for="item in flow.items" :key="item.uuid" class="via wrap">
                        {{ isUuid && conflict.variants.length > 1 ? `${short(item.uuid)}: ` : "" }}{{ carry(item) }}<template v-if="item.broken"> (once its link works again)</template>
                    </small>
                </span>
                <i class="fas fa-chevron-right go" aria-hidden="true"></i>
            </button>
        </section>

        <section v-if="conflict.kept.length" class="block" aria-label="Kept out by a rule">
            <div class="block-head"><span class="block-title">Kept out by a rule</span><span class="count count-muted">{{ conflict.kept.length }}</span></div>
            <button v-for="item in conflict.kept" :key="`${item.edge}:${item.uuid}`" type="button" class="row" @click="$emit('select', item.edge)">
                <i class="fas fa-filter lead muted" aria-hidden="true"></i>
                <span class="grow">
                    <b class="name plain">{{ flowName(item, index) }}</b>
                    <small class="via wrap">{{ kept(item) }}</small>
                </span>
                <i class="fas fa-chevron-right go" aria-hidden="true"></i>
            </button>
        </section>

        <section class="block" aria-label="What to do">
            <div class="block-head"><span class="block-title">What to do</span></div>
            <p class="todo">{{ advice }}</p>
        </section>
    </section>
</template>

<script>
import { indexTopology } from "../map/mapModel"
import { carrySentence, conflictFacts, flowName, keptSentence, nameKey, organisationRoute, uuidLabel, variantColor } from "../map/orgModel"
import { nodeLabel, plural } from "./panelHelpers"

const HOLDER_LIMIT = 6

export default {
    name: "PanelOrgConflict",
    props: {
        topology: { type: Object, required: true },
        conflict: { type: Object, required: true },
    },
    data() {
        return { HOLDER_LIMIT, expanded: {} }
    },
    computed: {
        index() {
            return indexTopology(this.topology)
        },
        isUuid() {
            return this.conflict.kind === "uuid"
        },
        explanation() {
            if (!this.isUuid) {
                return "One organisation (one UUID) goes by several names. Sync matches organisations by UUID and keeps each server's name: nothing is copied, the name just differs."
            }
            return "Several organisations (UUIDs) go by this name. MISP matches organisations by UUID: when one of them arrives where the name belongs to another, MISP creates a second organisation for it, renamed, and files the data it brings under that copy."
        },
        advice() {
            if (!this.isUuid) {
                return "Rename it on the servers using another name if the difference matters to you; each server's Organisations tab has it."
            }
            return "Give the organisation one UUID everywhere: on the servers holding another one, change it in their Organisations tab to the UUID the others use. Where a copy already exists, merge it into the original in MISP."
        },
        copies() {
            return new Set(this.conflict.copies.map((copy) => copy.node))
        },
        // One row per flow, with each organisation it carries across
        flows() {
            const rows = new Map()
            for (const item of this.conflict.edges) {
                let row = rows.get(item.edge)
                if (!row) {
                    row = { edge: item.edge, name: flowName(item, this.index), items: [], copy: false }
                    rows.set(item.edge, row)
                }
                row.items.push(item)
                row.copy = row.copy || item.state === "copy"
            }
            return [...rows.values()].sort((a, b) => Number(b.copy) - Number(a.copy) || a.name.localeCompare(b.name))
        },
    },
    methods: {
        conflictFacts,
        flowName,
        plural,
        label(key) {
            return nodeLabel(this.index, key)
        },
        color(position) {
            return variantColor(position)
        },
        quoted(name) {
            return `“${name || ""}”`
        },
        short(uuid) {
            return uuidLabel(this.conflict, uuid)
        },
        sameName(name) {
            return nameKey(name) === nameKey(this.conflict.name)
        },
        copyOn(key) {
            return this.copies.has(key)
        },
        route(key, uuid) {
            return organisationRoute(key, uuid)
        },
        carry(item) {
            return carrySentence(item)
        },
        kept(item) {
            return `${this.isUuid && this.conflict.variants.length > 1 ? `${this.short(item.uuid)}: ` : ""}${keptSentence(item)}`
        },
        shownHolders(variant) {
            return this.expanded[variant.key] ? variant.servers : variant.servers.slice(0, HOLDER_LIMIT)
        },
        toggle(key) {
            this.$set(this.expanded, key, !this.expanded[key])
        },
        // "“CIRCL” (22222222…) and “CIRCL_4821” (11111111…)"
        copyText(copy) {
            return copy.uuids.map((uuid, i) => `${this.quoted(copy.names[i])} (${this.short(uuid)})`).join(" and ")
        },
    },
}
</script>

<style scoped>
.org-conflict { font-size: 0.875rem; color: #212529; }
.back { display: flex; align-items: center; gap: 8px; width: 100%; padding: 8px 16px; border: 0; border-bottom: 1px solid #e3e6ea; background: #fff; color: #1d71b8; font-family: inherit; font-size: 0.8125rem; font-weight: 600; text-align: left; cursor: pointer; transition: background-color 150ms; }
.back:hover { background: #f4f8fc; }
.back:focus-visible { outline: 2px solid #30a1db; outline-offset: -2px; }
.back-key { margin-left: auto; padding: 0 4px; border: 1px solid #dee2e6; border-radius: 3px; background: #f8f9fa; color: #6c757d; font-size: 0.625rem; font-family: inherit; box-shadow: none; }

.head { padding: 12px 16px; }
.title-line { display: flex; align-items: center; gap: 8px; }
.title-icon { font-size: .875rem; color: #2c649d; }
.title-icon.c-warn { color: #b57d00; }
.title { flex: 1; min-width: 0; font-size: 1rem; font-weight: 600; color: #003a5a; overflow-wrap: anywhere; }
.kind { flex: 0 0 auto; font-size: 0.6875rem; font-weight: 600; border-radius: 9px; padding: 0 8px; line-height: 18px; }
.k-uuid { background: #fdf0d5; color: #7a5200; }
.k-name { background: #eef0f2; color: #495057; }
.aka { margin-top: 2px; font-size: 0.75rem; color: #495057; }
.facts { margin-top: 4px; font-size: 0.75rem; color: #6c757d; font-variant-numeric: tabular-nums; }
.explain { margin: 8px 0 0; font-size: 0.8125rem; line-height: 1.45; color: #343a40; }
.muted { color: #6c757d; }
.c-warn { color: #b57d00; }

.block { border-top: 8px solid #f4f5f7; }
.block-head { display: flex; align-items: center; gap: 8px; padding: 8px 16px; }
.block-title { font-size: 0.6875rem; text-transform: uppercase; letter-spacing: .05em; font-weight: 600; color: #6c757d; }
.count { font-size: 0.6875rem; font-weight: 600; background: #1d71b8; color: #fff; border-radius: 9px; padding: 0 6px; min-width: 18px; text-align: center; }
.count-warn { background: #b57d00; }
.count-muted { background: #9d9d9c; }
.empty { margin: 0; padding: 4px 16px 12px; font-size: 0.75rem; color: #6c757d; line-height: 1.4; }

.variant { padding: 4px 16px 8px; }
.variant + .variant { border-top: 1px solid #e3e6ea; padding-top: 8px; }
.variant-head { display: flex; align-items: center; gap: 8px; min-width: 0; }
.swatch { flex: 0 0 12px; width: 12px; height: 12px; border-radius: 50%; box-shadow: 0 0 0 2px #fff, 0 0 0 3px #ced4da; }
.uuid { flex: 1; min-width: 0; font-family: SFMono-Regular, Menlo, Monaco, Consolas, monospace; font-size: 0.75rem; color: #29235c; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.variant-name { flex: 1; min-width: 0; font-weight: 600; color: #29235c; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.held { flex: 0 0 auto; font-size: 0.75rem; color: #6c757d; font-variant-numeric: tabular-nums; }
.holders { list-style: none; margin: 4px 0 0; padding: 0 0 0 20px; }
.holder { display: flex; align-items: center; gap: 6px; min-width: 0; padding: 2px 0; font-size: 0.8125rem; }
.holder-name { flex: 0 1 auto; min-width: 0; border: 0; background: transparent; padding: 0; color: #1d71b8; font: inherit; text-align: left; cursor: pointer; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.holder-name:hover { text-decoration: underline; }
.holder-name:focus-visible { outline: 2px solid #30a1db; outline-offset: 1px; }
.there { flex: 0 1 auto; min-width: 0; font-size: 0.75rem; color: #6c757d; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.there.odd { color: #7a5200; font-weight: 600; }
.copy-mark { flex: 0 0 auto; font-size: .6875rem; color: #b57d00; }
.open-tab { flex: 0 0 auto; margin-left: auto; padding: 1px 5px; border-radius: 3px; color: #868e96; font-size: .8125rem; transition: color 150ms, background-color 150ms; }
.open-tab:hover { color: #1d71b8; background: #e8f1f9; }
.open-tab:focus-visible { outline: 2px solid #30a1db; outline-offset: 1px; }

.line { display: flex; align-items: flex-start; gap: 8px; padding: 6px 16px; border-top: 1px solid #e3e6ea; font-size: 0.8125rem; line-height: 1.45; }
.line:first-of-type { border-top: 0; }
.inline-link { border: 0; background: transparent; padding: 0; color: #1d71b8; font: inherit; font-weight: 600; cursor: pointer; }
.inline-link:hover { text-decoration: underline; }
.inline-link:focus-visible { outline: 2px solid #30a1db; outline-offset: 1px; }

/* `row` is also Bootstrap's grid row: its negative margins and wrapping are undone */
.row { display: flex; flex-wrap: nowrap; align-items: center; gap: 8px; width: 100%; margin: 0; padding: 8px 16px; border: 0; border-top: 1px solid var(--health-rule, #e3e6ea); background: transparent; text-align: left; cursor: pointer; font-family: inherit; font-size: 0.8125rem; color: #212529; transition: background-color 150ms; }
.row:hover { background: var(--health-focus-bg, #f4f8fc); }
.row:focus-visible { outline: 2px solid #30a1db; outline-offset: -2px; }
.grow { flex: 1; min-width: 0; }
.lead { flex: 0 0 16px; width: 16px; margin-top: 2px; text-align: center; font-size: .75rem; color: #2c649d; align-self: flex-start; }
.lead.c-warn { color: #b57d00; }
.lead.muted { color: #9d9d9c; }
.go { color: #ced4da; font-size: .625rem; transition: transform 150ms, color 150ms; }
.row:hover .go { color: #1d71b8; transform: translateX(2px); }
.name { display: block; font-weight: 600; color: #003a5a; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.name.plain { font-weight: 600; color: #343a40; }
.via { display: block; margin-top: 2px; font-size: 0.75rem; color: #6c757d; }
.via.wrap { line-height: 1.35; }
.todo { margin: 0; padding: 0 16px 16px; font-size: 0.8125rem; line-height: 1.45; color: #343a40; }

.more { display: block; width: 100%; border: 0; background: transparent; padding: 2px 0 0 20px; text-align: left; font-size: 0.75rem; font-weight: 600; color: #1d71b8; cursor: pointer; font-family: inherit; }
.more:hover { text-decoration: underline; }
.more:focus-visible { outline: 2px solid #30a1db; outline-offset: 1px; }
</style>
