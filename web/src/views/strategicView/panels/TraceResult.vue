<template>
    <section :class="['trace-result', { running }]" aria-label="Trace result" :aria-busy="running ? 'true' : 'false'">
        <!-- The progress is the form's (above); nothing answered yet: a quiet line -->
        <p v-if="running && progress.done === 0" class="muted-note waiting-note">
            <i class="fas fa-circle-notch fa-spin" aria-hidden="true"></i> Waiting for the first answers…
        </p>

        <!-- The event -->
        <section v-if="view && eventCopy" class="block event" aria-label="The event">
            <div class="event-title" :title="eventTitle">{{ eventTitle }}</div>
            <div class="event-meta">
                <span v-if="eventCopy.orgc && eventCopy.orgc.name" class="meta-item" title="Creator organisation">
                    <i class="fas fa-building" aria-hidden="true"></i> {{ eventCopy.orgc.name }}
                </span>
                <span class="meta-item" title="Distribution">
                    <i class="fas fa-share-nodes" aria-hidden="true"></i> {{ eventDistribution }}
                </span>
                <span v-if="eventTime" class="meta-item" :title="eventTimeTitle">
                    <i class="far fa-clock" aria-hidden="true"></i> {{ eventTime }}
                </span>
            </div>
            <ul v-if="eventTags.length" class="tags" aria-label="Event tags">
                <li v-for="tag in shownTags" :key="tag.name" class="tag" :title="tag.local ? `${tag.name} (local tag)` : tag.name">
                    <span class="tag-name">{{ tag.name }}</span><span v-if="tag.local" class="tag-local">local</span>
                </li>
                <li v-if="eventTags.length > TAG_LIMIT" class="tag-more">
                    <button type="button" class="link-btn" @click="allTags = !allTags">{{ allTags ? "fewer" : `+${eventTags.length - TAG_LIMIT}` }}</button>
                </li>
            </ul>
        </section>

        <!-- Nothing held anywhere -->
        <section v-if="view && !holders.length && !running" class="block" aria-label="Not found">
            <div class="empty">
                <i class="fas fa-magnifying-glass lead-icon" aria-hidden="true"></i>
                <div>
                    <b>No server you manage holds this event</b>
                    <p v-if="counts && counts.failed > 0" class="muted-note">{{ failedNote }}</p>
                </div>
            </div>
        </section>

        <!-- Where it was created -->
        <section v-if="view && (holders.length || origin.waiting)" class="block origin" aria-label="Where it was created">
            <div class="block-head"><span class="block-title">Where it was created</span></div>
            <div class="origin-body">
                <div v-if="origin.serverId !== null" class="origin-line">
                    <i :class="['fas', tracedFrom ? 'fa-right-to-bracket' : 'fa-paper-plane', 'lead-icon', 'i-source']" aria-hidden="true"></i>
                    <div class="grow">
                        <span class="origin-what">{{ origin.how === "entered" ? "Entered on" : tracedFrom ? "Traced from" : "Created on" }}</span>
                        <button
                            v-if="originTarget"
                            type="button"
                            class="where"
                            :title="originLabel"
                            @click="activate(originTarget)"
                        >{{ originLabel }}</button>
                        <b v-else class="where-plain" :title="originLabel">{{ originLabel }}</b>
                        <small class="muted-line">{{ originNote }}</small>
                    </div>
                </div>
                <div v-else-if="origin.waiting" class="origin-line waiting">
                    <i class="fas fa-spinner fa-spin lead-icon" aria-hidden="true"></i>
                    <span class="muted-line inline">Looking for the original…</span>
                </div>
                <div v-else-if="origin.candidates.length" class="picker">
                    <p class="picker-ask">{{ pickerQuestion }}</p>
                    <button
                        v-for="item in candidateRows"
                        :key="item.id"
                        type="button"
                        class="pick"
                        @click="$emit('pick-origin', item.id)"
                    >
                        <span class="pick-name" :title="item.label">{{ item.label }}</span>
                        <small class="pick-text">{{ item.text }}</small>
                        <small v-if="item.byCreator" class="pick-hint"><i class="fas fa-building" aria-hidden="true"></i> created by its host organisation</small>
                    </button>
                </div>

                <div v-if="origin.serverId !== null && origin.holders.length > 1" class="another">
                    <button type="button" class="link-btn" :aria-expanded="showOthers ? 'true' : 'false'" @click="showOthers = !showOthers">
                        {{ showOthers ? "Hide the other copies" : "Trace from another copy" }}
                    </button>
                    <div v-if="showOthers" class="picker">
                        <button
                            v-for="item in holderRows"
                            :key="item.id"
                            type="button"
                            class="pick"
                            :disabled="item.id === origin.serverId"
                            @click="pickOther(item.id)"
                        >
                            <span class="pick-name" :title="item.label">{{ item.label }}</span>
                            <small class="pick-text">{{ item.text }}</small>
                            <small v-if="item.byCreator" class="pick-hint"><i class="fas fa-building" aria-hidden="true"></i> created by its host organisation</small>
                        </button>
                    </div>
                </div>

                <div v-if="unpublished" class="callout c-degraded">
                    <i class="fas fa-triangle-exclamation" aria-hidden="true"></i>
                    <div>The original isn't published: the map shows what its next publish does. Copies elsewhere came from an earlier publish.</div>
                </div>
                <div v-if="predictionError" class="callout c-broken" role="alert">
                    <i class="fas fa-circle-exclamation" aria-hidden="true"></i>
                    <div>{{ predictionError }}</div>
                </div>
                <div v-if="predicting" class="predicting" role="status">
                    <i class="fas fa-spinner fa-spin" aria-hidden="true"></i> predicting…
                </div>
            </div>
        </section>

        <!-- Summary -->
        <section v-if="view && counts && (holders.length || counts.failed || counts.asked)" class="block summary" aria-label="Summary">
            <div class="headline">
                On <b>{{ counts.holders }}</b> of {{ counts.asked }} {{ counts.asked === 1 ? "server" : "servers" }} you manage
            </div>
            <ul v-if="chips.length" class="chips">
                <li v-for="chip in chips" :key="chip.id" class="chip" :title="chip.title">
                    <b>{{ chip.count }}</b>
                    <span class="chip-label"><span :class="['dot', `d-${chip.id}`]"></span>{{ chip.label }}</span>
                </li>
            </ul>
        </section>

        <!-- Sections by attention -->
        <section v-for="section in sections" :key="section.id" :class="['block', `tone-${section.id}`]" :aria-label="section.title">
            <div class="block-head">
                <i :class="['fas', section.icon, 'head-icon']" aria-hidden="true"></i>
                <span class="block-title">{{ section.title }}</span>
                <span :class="['count', `count-${section.id}`]">{{ section.rows.length }}</span>
            </div>
            <p v-if="section.explain" class="explain">{{ section.explain }}</p>
            <button
                v-for="item in visibleRows(section)"
                :key="item.key"
                type="button"
                class="item"
                @click="$emit('select', item.key)"
            >
                <i v-if="item.blocked" class="fas fa-ban item-icon" title="On its event blocklist" aria-label="On its event blocklist"></i>
                <span :class="['dot', `d-${section.id}`]"></span>
                <span class="grow">
                    <span class="item-name" :title="item.label">{{ item.label }}</span>
                    <small v-if="item.sub" class="item-sub" :title="item.sub">{{ item.sub }}</small>
                </span>
            </button>
            <button v-if="section.rows.length > LIST_LIMIT" type="button" class="more" @click="toggleAll(section.id)">
                {{ expanded[section.id] ? "Show fewer" : `Show all ${section.rows.length}` }}
            </button>
        </section>

        <!-- Not held, not expected -->
        <section v-if="lists && lists.absent.length" class="block" aria-label="Doesn't hold it, not expected">
            <button type="button" class="block-head toggle" :aria-expanded="showAbsent ? 'true' : 'false'" @click="showAbsent = !showAbsent">
                <i :class="['fas', 'fa-chevron-right', 'chev', { flipped: showAbsent }]" aria-hidden="true"></i>
                <span class="block-title">Doesn't hold it, not expected</span>
                <span class="count count-absent">{{ lists.absent.length }}</span>
            </button>
            <template v-if="showAbsent">
                <button v-for="item in lists.absent" :key="item.key" type="button" class="item" @click="$emit('select', item.key)">
                    <i v-if="item.blocked" class="fas fa-ban item-icon" title="On its event blocklist" aria-label="On its event blocklist"></i>
                    <span class="dot d-absent"></span>
                    <span class="grow"><span class="item-name" :title="item.label">{{ item.label }}</span></span>
                </button>
            </template>
        </section>

        <section v-if="lists && lists.asking.length" class="block" aria-label="Being asked">
            <div class="block-head">
                <i class="fas fa-hourglass-half head-icon" aria-hidden="true"></i>
                <span class="block-title">Being asked</span>
                <span class="count count-absent">{{ lists.asking.length }}</span>
            </div>
        </section>

        <!-- Other fleets -->
        <section v-if="view && view.offMap.length" class="block" aria-label="Other fleets">
            <div class="block-head"><span class="block-title">Other fleets</span></div>
            <component
                :is="group.fleetId !== null ? 'button' : 'div'"
                v-for="group in view.offMap"
                :key="`fleet-${group.fleetId}`"
                :type="group.fleetId !== null ? 'button' : null"
                :class="['item', { static: group.fleetId === null }]"
                :aria-label="group.fleetId !== null ? `Open fleet ${group.name}` : null"
                @click="group.fleetId !== null && $emit('switch-fleet', group.fleetId)"
            >
                <i class="fas fa-diagram-project lead-icon" aria-hidden="true"></i>
                <span class="grow">
                    <b class="fleet-name">{{ group.name }}</b>
                    <small class="item-sub">{{ fleetText(group) }}</small>
                </span>
                <i v-if="group.fleetId !== null" class="fas fa-arrow-right go" aria-hidden="true"></i>
            </component>
        </section>

        <!-- Where it stops -->
        <section v-if="view && stopGroups.length" class="block" aria-label="Where it stops">
            <div class="block-head">
                <span class="block-title">Where it stops</span>
                <span class="count">{{ view.frontier.length }}</span>
            </div>
            <button v-for="group in shownStops" :key="group.to" type="button" class="item stop" @click="$emit('select', group.stops[0].edge.id)">
                <i :class="['fas', group.health ? 'fa-unlink s-health' : 'fa-filter s-rule', 'lead-icon']" aria-hidden="true"></i>
                <span class="grow">
                    <b class="ends" :title="group.title">{{ group.title }}</b>
                    <small class="reason" :title="group.reason">{{ group.reason }}</small>
                </span>
            </button>
            <button v-if="stopGroups.length > STOP_LIMIT" type="button" class="more" @click="allStops = !allStops">
                {{ allStops ? "Show fewer" : `${stopGroups.length - STOP_LIMIT} more` }}
            </button>
        </section>
    </section>
</template>

<script>
import moment from "moment"
import { indexTopology } from "../map/mapModel"
import { DISTRIBUTION_LABEL } from "../map/flowModel"
import { copyText, jobFinished, missingReasons, serverNodes, traceCounts, traceLists } from "../map/traceModel"
import { MECHANISM_META, nodeLabel, plural } from "./panelHelpers"

const LIST_LIMIT = 8
const STOP_LIMIT = 5
const TAG_LIMIT = 12

export default {
    name: "PanelTraceResult",
    props: {
        topology: { type: Object, required: true },
        view: { type: Object, default: null },
        answers: { type: Map, required: true },
        origin: { type: Object, default: () => ({ serverId: null, how: null, candidates: [], originals: [], holders: [], creator: null, waiting: false }) },
        job: { type: Object, default: null },
        predicting: { type: Boolean, default: false },
        predictionError: { type: String, default: "" },
    },
    data() {
        return {
            LIST_LIMIT,
            STOP_LIMIT,
            TAG_LIMIT,
            allStops: false,
            allTags: false,
            showOthers: false,
            showAbsent: false,
            expanded: {},
        }
    },
    computed: {
        index() {
            return indexTopology(this.topology)
        },
        nodesByServer() {
            return serverNodes(this.topology)
        },
        running() {
            return Boolean(this.job) && !jobFinished(this.job)
        },
        progress() {
            let done = 0
            for (const answer of this.answers.values()) {
                if (answer.state !== "pending") {
                    done += 1
                }
            }
            const total = Math.max(Number.isFinite(this.job && this.job.total) ? this.job.total : 0, this.answers.size, 1)
            return { done, total, percent: Math.min(100, Math.round((done / total) * 100)) }
        },
        counts() {
            return this.view ? traceCounts(this.view, this.answers) : null
        },
        lists() {
            return this.view ? traceLists(this.view, this.topology, this.index) : null
        },
        holders() {
            return [...this.answers.values()].filter((answer) => answer.state === "present")
        },
        eventCopy() {
            const origin = this.view && this.view.originAnswer
            if (origin && origin.copy) {
                return origin.copy
            }
            const holder = this.holders.find((answer) => answer.copy)
            return holder ? holder.copy : null
        },
        eventTitle() {
            const copy = this.eventCopy
            if (copy && copy.info) {
                return copy.info
            }
            const uuid = (this.job && this.job.params && this.job.params.uuid) || ""
            return uuid ? `Event ${uuid.slice(0, 8)}` : "Event"
        },
        eventDistribution() {
            return this.distributionText(this.eventCopy)
        },
        eventTime() {
            const time = this.eventCopy && this.eventCopy.timestamp
            return Number.isFinite(time) ? moment.unix(time).fromNow() : ""
        },
        eventTimeTitle() {
            const time = this.eventCopy && this.eventCopy.timestamp
            return Number.isFinite(time) ? `Version of ${moment.unix(time).format("LLL")}` : ""
        },
        eventTags() {
            return ((this.eventCopy && this.eventCopy.tags) || []).filter((tag) => tag && tag.name)
        },
        shownTags() {
            return this.allTags ? this.eventTags : this.eventTags.slice(0, TAG_LIMIT)
        },
        originAnswer() {
            return this.origin.serverId !== null ? this.answers.get(this.origin.serverId) || null : null
        },
        originNode() {
            return this.origin.serverId !== null ? this.nodesByServer.get(this.origin.serverId) || null : null
        },
        originLabel() {
            if (this.originNode) {
                return nodeLabel(this.index, this.originNode.key)
            }
            return (this.originAnswer && this.originAnswer.name) || `Server ${this.origin.serverId}`
        },
        originFleet() {
            if (this.originNode || !this.view) {
                return null
            }
            return this.view.offMap.find((group) => group.servers.some((answer) => answer.serverId === this.origin.serverId)) || null
        },
        // What clicking the server's name does: select its node, or open its fleet
        originTarget() {
            if (this.originNode) {
                return { type: "select", id: this.originNode.key }
            }
            if (this.originFleet && this.originFleet.fleetId !== null) {
                return { type: "fleet", id: this.originFleet.fleetId }
            }
            return null
        },
        // Not created on that server: the trace starts where the copy entered what you manage
        tracedFrom() {
            return this.origin.how === "chosen" || this.origin.how === "entered"
        },
        originNote() {
            if (this.origin.how === "original") {
                return "The only original copy (not locked)"
            }
            if (this.origin.how === "creator") {
                return "Several original copies; this server's host organisation created it"
            }
            if (this.origin.how === "chosen") {
                return "You picked this copy"
            }
            if (this.origin.how === "entered") {
                return "Every copy you can see came by sync, and only this server holds it: the original is on a server you don't manage"
            }
            return ""
        },
        unpublished() {
            const copy = this.view && this.view.originAnswer && this.view.originAnswer.copy
            return Boolean(copy) && copy.published === false
        },
        pickerQuestion() {
            if (this.origin.originals.length > 1) {
                return "Several servers hold an original copy: which one was it created on?"
            }
            return "Every copy you can see came by sync: the original is on a server you don't manage. Pick the copy where it entered:"
        },
        candidateRows() {
            return this.pickRows(this.origin.candidates)
        },
        holderRows() {
            return this.pickRows(this.origin.holders)
        },
        chips() {
            if (!this.counts) {
                return []
            }
            const states = this.counts.states
            const all = [
                { id: "missing", label: "Missing", title: "Should hold it, doesn't", count: states.missing },
                { id: "older", label: "Older", title: "Holds an older version", count: states.older },
                { id: "unexplained", label: "Unseen way", title: "Holds it, by a way the map can't see", count: states.unexplained },
                { id: "there", label: "Holds it", title: "Holds it", count: states.there + states.origin + states.entry },
                { id: "unsure", label: "Can't tell", title: "Couldn't be asked, or can't tell", count: states.unsure + states.failed + states.not_asked },
                { id: "elsewhere", label: "Other fleets", title: "Asked in your other fleets: see below", count: this.offMapServers },
            ]
            return all.filter((chip) => chip.count > 0)
        },
        // Servers of the viewer's other fleets asked by this trace (not on this map)
        offMapServers() {
            return this.view ? this.view.offMap.reduce((sum, group) => sum + group.servers.length, 0) : 0
        },
        failedNote() {
            const elsewhere = this.view ? this.view.offMap.reduce((sum, group) => sum + group.failed, 0) : 0
            const text = `${plural(this.counts.failed, "server")} couldn't be asked`
            return elsewhere > 0 ? `${text}, ${elsewhere} of them in your other fleets.` : `${text}.`
        },
        sections() {
            const lists = this.lists
            if (!lists) {
                return []
            }
            const view = this.view
            const date = (time) => (Number.isFinite(time) ? moment.unix(time).format("lll") : "unknown")
            const all = [
                {
                    id: "missing",
                    title: "Missing",
                    icon: "fa-xmark",
                    rows: lists.missing.map((row) => {
                        const reasons = missingReasons(view, row.key, this.index)
                        return Object.assign({}, row, { sub: reasons.length ? reasons[0].text : "" })
                    }),
                },
                {
                    id: "older",
                    title: "Older copies",
                    icon: "fa-clock",
                    rows: lists.older.map((row) => {
                        const time = row.answer && row.answer.copy ? row.answer.copy.timestamp : null
                        const reference = view.reference !== null ? ` (the original: ${date(view.reference)})` : ""
                        return Object.assign({}, row, { sub: `Version of ${date(time)}${reference}` })
                    }),
                },
                {
                    id: "unexplained",
                    title: "By a way the map can't see",
                    icon: "fa-route",
                    explain: "They hold it, but the configuration doesn't get it there: a link the map doesn't know, a manual import, or a feed.",
                    rows: lists.unexplained.map((row) => Object.assign({}, row, { sub: copyText(row.answer && row.answer.copy) })),
                },
                {
                    id: "unsure",
                    title: "Couldn't tell",
                    icon: "fa-eye-slash",
                    rows: lists.unsure.map((row) => Object.assign({}, row, { sub: this.unsureText(row) })),
                },
                {
                    id: "there",
                    title: view.predicted ? "Holds it as expected" : "Holds it",
                    icon: "fa-check",
                    rows: lists.there.map((row) => Object.assign({}, row, { sub: copyText(row.answer && row.answer.copy) })),
                },
            ]
            return all.filter((section) => section.rows.length > 0)
        },
        stopGroups() {
            if (!this.view) {
                return []
            }
            const groups = new Map()
            for (const stop of this.view.frontier) {
                const to = stop.edge.to
                if (!groups.has(to)) {
                    groups.set(to, { to, stops: [], health: false })
                }
                const group = groups.get(to)
                group.stops.push(stop)
                group.health = group.health || Boolean(stop.health)
            }
            const list = [...groups.values()]
            list.sort((a, b) => Number(b.health) - Number(a.health))
            for (const group of list) {
                group.stops.sort((a, b) => Number(Boolean(b.health)) - Number(Boolean(a.health)))
                const froms = [...new Set(group.stops.map((stop) => this.label(stop.edge.from)))]
                group.title = `${froms.length > 2 ? `${froms[0]} + ${froms.length - 1} more` : froms.join(", ")} → ${this.label(group.to)}`
                group.reason = this.stopText(group.stops[0])
            }
            return list
        },
        shownStops() {
            return this.allStops ? this.stopGroups : this.stopGroups.slice(0, STOP_LIMIT)
        },
    },
    methods: {
        plural,
        label(key) {
            return nodeLabel(this.index, key)
        },
        serverLabel(serverId) {
            const node = this.nodesByServer.get(serverId)
            if (node) {
                return nodeLabel(this.index, node.key)
            }
            const answer = this.answers.get(serverId)
            return (answer && answer.name) || `Server ${serverId}`
        },
        distributionText(copy) {
            if (!copy) {
                return ""
            }
            if (copy.distribution === 4) {
                const group = copy.sharing_group
                return `Sharing group ${(group && (group.name || group.uuid)) || ""}`.trim()
            }
            return DISTRIBUTION_LABEL[copy.distribution] || `Distribution ${copy.distribution}`
        },
        pickRows(ids) {
            const creator = this.origin.creator && this.origin.creator.uuid
            const rows = ids.map((id) => {
                const node = this.nodesByServer.get(id)
                const host = node && node.host_org
                const answer = this.answers.get(id)
                return {
                    id,
                    label: this.serverLabel(id),
                    text: copyText(answer && answer.copy),
                    byCreator: Boolean(creator && host && host.uuid === creator),
                }
            })
            return rows.sort((a, b) => Number(b.byCreator) - Number(a.byCreator))
        },
        pickOther(id) {
            this.showOthers = false
            this.$emit("pick-origin", id)
        },
        activate(target) {
            if (target.type === "fleet") {
                this.$emit("switch-fleet", target.id)
            } else {
                this.$emit("select", target.id)
            }
        },
        unsureText(row) {
            if (row.state === "failed") {
                return (row.answer && row.answer.summary) || "Couldn't be asked"
            }
            if (row.state === "not_asked") {
                return "Not asked: added after this trace"
            }
            return "Its key isn't a site admin's: it may not see the event"
        },
        fleetText(group) {
            const parts = []
            if (group.holders > 0 || group.failed === 0) {
                parts.push(group.holders > 0 ? plural(group.holders, "copy", "copies") : "No copy")
            }
            if (group.failed > 0) {
                parts.push(`${plural(group.failed, "server")} couldn't be asked`)
            }
            if (group.pending > 0) {
                parts.push(`${group.pending} being asked`)
            }
            if (group.origin) {
                parts.push("created there")
            }
            return parts.join(" · ")
        },
        visibleRows(section) {
            return this.expanded[section.id] ? section.rows : section.rows.slice(0, LIST_LIMIT)
        },
        toggleAll(id) {
            this.$set(this.expanded, id, !this.expanded[id])
        },
        stopText(stop) {
            const prefix = stop.mechanisms.length > 1
            const parts = []
            for (const entry of stop.mechanisms) {
                const edgeMechanism = (stop.edge.mechanisms || []).find((mechanism) => mechanism.id === entry.id)
                const kind = edgeMechanism && MECHANISM_META[edgeMechanism.kind] ? MECHANISM_META[edgeMechanism.kind].label : ""
                const reason = entry.reasons[0]
                if (reason) {
                    parts.push(prefix && kind ? `${kind}: ${reason.message}` : reason.message)
                }
            }
            return parts.join(" · ")
        },
    },
}
</script>

<style scoped>
.trace-result { font-size: 0.875rem; color: #212529; transition: opacity 150ms; }
.block { border-top: 8px solid #f4f5f7; }
.block-head { display: flex; align-items: center; gap: 8px; width: 100%; padding: 8px 16px; border: 0; background: transparent; text-align: left; font-family: inherit; }
.block-title { font-size: 0.6875rem; text-transform: uppercase; letter-spacing: .05em; font-weight: 600; color: #6c757d; }
.head-icon { font-size: .6875rem; color: #6c757d; }
.muted-note { margin: 2px 0 0; font-size: 0.75rem; color: #6c757d; }
.muted-line { display: block; margin-top: 1px; font-size: 0.75rem; color: #6c757d; line-height: 1.35; }
.muted-line.inline { display: inline; }
.grow { flex: 1; min-width: 0; }
.lead-icon { flex: 0 0 16px; width: 16px; text-align: center; font-size: .75rem; color: #2c649d; }
.i-source { color: #1d71b8; }

.waiting-note { padding: 12px 16px; margin: 0; }
.waiting-note i { margin-right: 4px; color: #1d71b8; }

.event { padding: 12px 16px; }
.event-title { font-size: 1rem; font-weight: 600; color: #003a5a; line-height: 1.3; overflow: hidden; text-overflow: ellipsis; display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; word-break: break-word; }
.event-meta { display: flex; flex-wrap: wrap; gap: 2px 12px; margin-top: 4px; font-size: 0.75rem; color: #6c757d; }
.meta-item { min-width: 0; max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.meta-item i { margin-right: 2px; color: #2c649d; }
.tags { list-style: none; margin: 8px 0 0; padding: 0; display: flex; flex-wrap: wrap; gap: 4px; }
.tag { display: inline-flex; align-items: center; max-width: 100%; border: 1px solid #dbe7f3; border-radius: 10px; background: #f2f7fb; padding: 0 8px; line-height: 18px; font-size: 0.6875rem; color: #1d3f5c; }
.tag-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tag-local { margin-left: 4px; font-size: 0.625rem; text-transform: uppercase; letter-spacing: .04em; color: #6c757d; }
.tag-more { display: inline-flex; align-items: center; }

.empty { display: flex; gap: 12px; align-items: flex-start; padding: 12px 16px; }
.empty b { color: #003a5a; font-weight: 600; }
.empty .lead-icon { margin-top: 3px; color: #6c757d; }

.origin-body { padding: 0 16px 12px; }
.origin-line { display: flex; gap: 8px; align-items: flex-start; }
.origin-line .lead-icon { margin-top: 3px; }
.origin-what { margin-right: 4px; color: #212529; }
.where, .where-plain { font-weight: 600; color: #003a5a; }
.where { display: inline; max-width: 100%; border: 0; background: transparent; padding: 0; font-family: inherit; font-size: inherit; color: #1d71b8; cursor: pointer; text-align: left; overflow-wrap: anywhere; }
.where:hover { text-decoration: underline; }
.where:focus-visible { outline: 2px solid #30a1db; outline-offset: 1px; border-radius: 2px; }
.waiting { align-items: center; }
.another { margin-top: 8px; }
.predicting { margin-top: 8px; font-size: 0.75rem; color: #6c757d; }

.picker { margin-top: 6px; }
.picker-ask { margin: 0 0 6px; font-size: 0.8125rem; line-height: 1.4; }
.pick { display: block; width: 100%; margin-top: 4px; padding: 4px 8px; border: 1px solid #dbe7f3; border-radius: 4px; background: #fff; text-align: left; cursor: pointer; font-family: inherit; transition: background-color 150ms; }
.pick:hover:not(:disabled) { background: var(--health-focus-bg, #f4f8fc); }
.pick:focus-visible { outline: 2px solid #30a1db; outline-offset: 1px; }
.pick:disabled { cursor: default; opacity: .55; }
.pick-name { display: block; font-size: 0.8125rem; font-weight: 600; color: #003a5a; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.pick-text, .pick-hint { display: block; font-size: 0.6875rem; color: #6c757d; line-height: 1.35; }
.pick-hint { color: #1d71b8; }

.link-btn { display: inline; border: 0; background: transparent; padding: 0; color: #1d71b8; font: inherit; font-size: 0.75rem; font-weight: 600; cursor: pointer; }
.link-btn:hover { text-decoration: underline; }
.link-btn:focus-visible { outline: 2px solid #30a1db; outline-offset: 1px; border-radius: 2px; }

.callout { display: flex; gap: 12px; margin: 8px 0 0; padding: 8px 12px; border-radius: 4px; border-left: 3px solid; font-size: 0.8125rem; line-height: 1.45; }
.callout > i { margin-top: 3px; width: 14px; text-align: center; }
.c-broken { background: #fdecee; border-color: #dc3545; color: #6b1b24; }
.c-broken > i { color: #dc3545; }
.c-degraded { background: var(--health-warning-tint, #fff6e0); border-color: #e09a00; color: #5c4000; }
.c-degraded > i { color: #e09a00; }

.summary { padding-bottom: 12px; }
.headline { padding: 12px 16px 0; font-size: 1rem; font-weight: 400; color: #003a5a; line-height: 1.3; }
.headline b { font-weight: 700; }
.chips { list-style: none; margin: 10px 16px 0; padding: 0; display: flex; flex-wrap: wrap; border: 1px solid var(--health-rule, #e3e6ea); border-radius: 6px; overflow: hidden; }
.chip { flex: 1 1 0; display: flex; flex-direction: column; align-items: center; gap: 2px; padding: 6px 4px; min-width: 64px; border-left: 1px solid var(--health-rule, #e3e6ea); }
.chip:first-child { border-left: 0; }
.chip b { font-size: 1.125rem; font-weight: 600; line-height: 1.2; color: #29235c; font-variant-numeric: tabular-nums; }
.chip-label { display: inline-flex; align-items: center; gap: 4px; max-width: 100%; font-size: 0.6875rem; color: #6c757d; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

.dot { flex: 0 0 auto; display: inline-block; width: 8px; height: 8px; border-radius: 50%; box-sizing: border-box; }
.d-there { background: #1d71b8; }
.d-older { background: #e09a00; }
.d-unexplained { background: #29235c; }
.d-missing { background: #dc3545; }
.d-unsure, .d-absent { background: #adb5bd; }
.d-elsewhere { border: 1.5px solid #6c757d; }

.tone-missing .block-title, .tone-missing .head-icon { color: #b02a37; }
.tone-older .block-title, .tone-older .head-icon { color: #8a5a00; }
.tone-unexplained .block-title, .tone-unexplained .head-icon { color: #29235c; }
.tone-there .block-title, .tone-there .head-icon { color: #1d71b8; }
.explain { margin: 0; padding: 0 16px 8px; font-size: 0.75rem; color: #6c757d; line-height: 1.4; }

.count { font-size: 0.6875rem; font-weight: 600; background: #1d71b8; color: #fff; border-radius: 9px; padding: 0 6px; min-width: 18px; text-align: center; }
.count-missing { background: #dc3545; }
.count-older { background: #e09a00; }
.count-unexplained { background: #29235c; }
.count-unsure, .count-absent { background: #eef1f5; color: #495057; }

.toggle { cursor: pointer; transition: background-color 150ms; }
.toggle:hover { background: var(--health-focus-bg, #f4f8fc); }
.toggle:focus-visible { outline: 2px solid #30a1db; outline-offset: -2px; }
.chev { font-size: .625rem; color: #6c757d; transition: transform 150ms; }
.chev.flipped { transform: rotate(90deg); }

/* Not named `row`: that is also Bootstrap's grid row, with negative margins */
.item { display: flex; flex-wrap: nowrap; align-items: center; gap: 8px; width: 100%; margin: 0; padding: 6px 16px; min-height: 30px; border: 0; border-top: 1px solid var(--health-rule, #e3e6ea); background: transparent; text-align: left; cursor: pointer; font-family: inherit; font-size: 0.8125rem; color: #212529; transition: background-color 150ms; }
.item:hover { background: var(--health-focus-bg, #f4f8fc); }
.item:focus-visible { outline: 2px solid #30a1db; outline-offset: -2px; }
.item.static { cursor: default; }
.item.static:hover { background: transparent; }
.item-icon { flex: 0 0 auto; font-size: .6875rem; color: #6c757d; }
.item-name { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.item-sub { display: block; margin-top: 1px; font-size: 0.75rem; color: #6c757d; line-height: 1.35; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.fleet-name { display: block; font-weight: 600; color: #003a5a; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.go { color: #ced4da; font-size: .625rem; transition: transform 150ms, color 150ms; }
.item:hover .go { color: #1d71b8; transform: translateX(2px); }

.stop { align-items: flex-start; }
.stop .lead-icon { margin-top: 2px; }
.s-health { color: #dc3545; }
.s-rule { color: #616263; }
.ends { display: block; font-weight: 600; color: #003a5a; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.reason { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; margin-top: 2px; font-size: 0.75rem; color: #6c757d; line-height: 1.35; }

.more { display: block; width: 100%; border: 0; border-top: 1px solid var(--health-rule, #e3e6ea); background: transparent; padding: 4px 16px; text-align: left; font-size: 0.75rem; font-weight: 600; color: #1d71b8; cursor: pointer; font-family: inherit; }
.more:hover { text-decoration: underline; background: var(--health-focus-bg, #f4f8fc); }
.more:focus-visible { outline: 2px solid #30a1db; outline-offset: -2px; }
</style>
