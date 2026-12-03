<template>
    <section class="connect" aria-label="Connect servers">
        <header class="head">
            <h2 class="title">{{ title }}</h2>
            <p class="lead">{{ lead }}</p>
        </header>

        <div v-if="!job" class="block ends">
            <ServerPicker
                ref="source"
                label="From"
                :value="form.source"
                :choices="choices"
                :exclude="form.target"
                :disabled="locked"
                @input="$emit('change', { source: $event })"
            ></ServerPicker>
            <div class="ends-mid">
                <i class="fas fa-arrow-down" aria-hidden="true"></i>
                <button
                    v-if="!locked && form.source && form.target"
                    type="button"
                    class="swap"
                    title="Swap: events flow the other way"
                    aria-label="Swap the two servers"
                    @click="$emit('change', { source: form.target, target: form.source })"
                ><i class="fas fa-exchange-alt fa-rotate-90" aria-hidden="true"></i> Swap</button>
            </div>
            <ServerPicker
                ref="target"
                label="To"
                :value="form.target"
                :choices="choices"
                :exclude="form.source"
                :disabled="locked"
                @input="$emit('change', { target: $event })"
            ></ServerPicker>
        </div>

        <template v-if="ready && !job">
            <div class="block" role="radiogroup" aria-label="How">
                <div class="block-title">How</div>
                <label :class="['way', { active: form.mechanism === 'push', locked }]">
                    <input type="radio" name="sync-way" value="push" :checked="form.mechanism === 'push'" :disabled="locked" @change="$emit('change', { mechanism: 'push' })">
                    <span class="way-body">
                        <b>{{ name(form.source) }} pushes to {{ name(form.target) }}</b>
                        <small>Immediate: each publication goes at once. {{ name(form.source) }} must reach {{ name(form.target) }}.</small>
                    </span>
                </label>
                <label :class="['way', { active: form.mechanism === 'pull', locked }]">
                    <input type="radio" name="sync-way" value="pull" :checked="form.mechanism === 'pull'" :disabled="locked" @change="$emit('change', { mechanism: 'pull' })">
                    <span class="way-body">
                        <b>{{ name(form.target) }} pulls from {{ name(form.source) }}</b>
                        <small>At {{ name(form.target) }}'s next scheduled pull. {{ name(form.target) }} must reach {{ name(form.source) }}.</small>
                    </span>
                </label>
                <b-form-checkbox class="mt-2 small" :checked="form.both" :disabled="locked" @change="$emit('change', { both: $event })">
                    Also the other way ({{ name(form.target) }} → {{ name(form.source) }}), on the same entry
                </b-form-checkbox>
            </div>
        </template>

        <!-- The plan -->
        <template v-if="ready && !job">
            <p v-if="planning && !plan" class="state" role="status"><i class="fas fa-circle-notch fa-spin mr-1" aria-hidden="true"></i> Checking what this needs…</p>
            <div v-else-if="planError" class="callout c-broken" role="alert">
                <i class="fas fa-times-circle" aria-hidden="true"></i><div>{{ planError }}</div>
            </div>
            <template v-else-if="plan">
                <div v-for="(alternative, i) in plan.alternatives" :key="`alt-${i}`" class="callout c-info">
                    <i class="fas fa-lightbulb" aria-hidden="true"></i>
                    <div>
                        <b>{{ alternative.kind === 'linked' ? 'Already there' : 'Cheaper' }}</b><br>{{ alternative.message }}
                        <div class="callout-actions">
                            <button v-if="alternative.kind !== 'linked'" type="button" class="btn btn-sm btn-outline-primary" @click="$emit('change', { mechanism: alternative.mechanism })">Use this instead</button>
                        </div>
                    </div>
                </div>
                <div v-if="plan.kind === 'linked'" class="callout c-ok">
                    <i class="fas fa-check-circle" aria-hidden="true"></i>
                    <div>
                        <b>Already set up</b><br>{{ plan.title }}: the entry "{{ plan.entry.name }}" does it. Nothing to write.
                        <div class="callout-actions">
                            <button type="button" class="btn btn-sm btn-primary" @click="$emit('open-mechanism', plan.open)">Open the link</button>
                        </div>
                    </div>
                </div>
                <div v-else-if="alreadyLine" class="callout c-plain">
                    <i class="fas fa-info-circle" aria-hidden="true"></i><div>{{ alreadyLine }}</div>
                </div>

                <div v-if="plan.blockers.length" class="callout c-broken" role="alert">
                    <i class="fas fa-ban" aria-hidden="true"></i>
                    <div>
                        <b>{{ plan.blockers.length === 1 ? 'Fix this first' : 'Fix these first' }}</b>
                        <ul class="plain">
                            <li v-for="(blocker, i) in plan.blockers" :key="i">
                                {{ blocker.message }}
                                <button v-if="blocker.code === 'org_clash'" type="button" class="link-btn" @click="$emit('show-organisation', blocker.uuid)">Show in Organisations</button>
                            </li>
                        </ul>
                    </div>
                </div>

                <template v-if="plan.kind === 'create' || plan.kind === 'edit'">
                    <div class="block">
                        <div class="block-title">What it would carry</div>
                        <p class="qualifier">For a published event shared with all communities, as the servers are configured.</p>
                        <p v-if="gain" class="carry">{{ gain }}</p>
                        <p v-else class="carry muted">Nothing new: the servers it would reach get these events already.</p>
                        <button v-if="plan.reach.gains.length > 1" type="button" class="link-btn" :aria-expanded="showGains ? 'true' : 'false'" @click="showGains = !showGains">
                            {{ showGains ? 'Hide' : 'Show' }} each server
                        </button>
                        <ul v-if="showGains" class="gains">
                            <li v-for="entry in plan.reach.gains" :key="entry.node">
                                <button type="button" class="link-btn strong" @click="$emit('locate', entry.node)">{{ name(entry.node) }}</button>
                                <span class="muted"> from {{ entry.sources.map(name).join(', ') }}<span v-if="entry.status === 'maybe'"> (maybe)</span></span>
                            </li>
                        </ul>
                        <p v-if="outside" class="carry outside"><i class="fas fa-sign-out-alt" aria-hidden="true"></i> {{ outside }}</p>
                        <div v-if="lower.length" class="lower">
                            <div class="lower-title">Events of {{ name(lowerSender) }} shared less widely</div>
                            <ul class="plain">
                                <li v-for="entry in lower" :key="`${entry.mechanism}-${entry.distribution}`">
                                    <span class="dist">{{ distribution(entry.distribution) }}</span>
                                    <span :class="['fate', entry.result === 'stops' ? 'stops' : '']">{{ fate(entry) }}</span>
                                </li>
                            </ul>
                        </div>
                    </div>

                    <div v-if="plan.conflicts.length" class="callout c-degraded">
                        <i class="fas fa-building" aria-hidden="true"></i>
                        <div>
                            <b>Organisation {{ plan.conflicts.length === 1 ? 'conflict' : 'conflicts' }} it would carry</b>
                            <ul class="plain">
                                <li v-for="(conflict, i) in plan.conflicts" :key="i">
                                    {{ conflictLine(conflict) }}
                                    <button type="button" class="link-btn" @click="$emit('show-organisation', conflict.uuid)">Show</button>
                                </li>
                            </ul>
                        </div>
                    </div>

                    <div class="block">
                        <div class="block-title">What will be written</div>
                        <section v-for="write in plan.writes" :key="write.server" class="write" :aria-label="`On ${write.name}`">
                            <h3 class="write-server">On {{ write.name }}</h3>
                            <ul class="write-list">
                                <li v-for="(line, i) in write.lines" :key="i" :class="['write-item', `w-${line.action}`]">
                                    <i :class="['fas', writeIcon(line.action)]" aria-hidden="true"></i>
                                    <span class="write-body">
                                        <span class="write-text">{{ line.text }}</span>
                                        <span v-if="line.detail" class="write-detail">{{ line.detail }}</span>
                                    </span>
                                </li>
                            </ul>
                        </section>
                    </div>

                    <div v-if="plan.kind === 'create'" class="block settings">
                        <div class="block-title">Settings</div>
                        <label class="field">
                            <span class="field-label">Sync user on {{ name(plan.remote) }}</span>
                            <b-form-input size="sm" :value="form.email || plan.user.email" @input="$emit('change', { email: $event })" aria-label="Email of the new sync user"></b-form-input>
                            <small class="field-help">A new user for this link only, in {{ plan.user.org.name || 'its organisation' }}. No email is sent.</small>
                        </label>
                        <label v-if="plan.user.roles.length" class="field">
                            <span class="field-label">Its role</span>
                            <b-form-select size="sm" :value="plan.user.role ? plan.user.role.id : null" :options="roleOptions" @change="$emit('change', { roleId: $event })"></b-form-select>
                        </label>
                        <p class="field-help">{{ keyLine }}</p>
                        <label class="field">
                            <span class="field-label">{{ name(plan.holder) }} reaches {{ name(plan.remote) }} at</span>
                            <b-form-input size="sm" :value="form.url || plan.entry.url" @input="$emit('change', { url: $event })" aria-label="URL of the remote server"></b-form-input>
                            <span v-if="plan.entry.urls.length > 1" class="url-choices">
                                <button
                                    v-for="choice in plan.entry.urls"
                                    :key="choice.url"
                                    type="button"
                                    :class="['chip', { on: choice.url === (form.url || plan.entry.url) }]"
                                    :title="choice.url"
                                    @click="$emit('change', { url: choice.url })"
                                >{{ choice.label }}</button>
                            </span>
                            <small class="field-help">Tested once the entry exists: nothing can test it from {{ name(plan.holder) }} before.</small>
                        </label>
                        <label class="field">
                            <span class="field-label">Entry name</span>
                            <b-form-input size="sm" :value="form.name || plan.entry.name" @input="$emit('change', { name: $event })" aria-label="Name of the sync entry"></b-form-input>
                        </label>
                        <div class="field">
                            <span class="field-label">Also carries</span>
                            <b-form-checkbox
                                v-for="extra in extras"
                                :key="extra.name"
                                class="small"
                                :checked="extra.on"
                                :disabled="!extra.available"
                                :title="extra.reason || ''"
                                @change="setExtra(extra.name, $event)"
                            >{{ extra.label }}<small v-if="extra.reason" class="muted"> · {{ extra.reason }}</small></b-form-checkbox>
                        </div>
                        <b-form-checkbox class="small" :checked="plan.entry.self_signed" @change="$emit('change', { selfSigned: $event })">
                            Accept a self-signed certificate on {{ name(plan.remote) }}<small class="muted"> · as MFC does for it</small>
                        </b-form-checkbox>
                        <b-form-checkbox v-if="plan.entry.internal.offered" class="small" :checked="plan.entry.internal.on" @change="$emit('change', { internal: $event })">
                            Internal<small class="muted"> · both are of the same host organisation: distribution kept, local tags sent</small>
                        </b-form-checkbox>
                        <button type="button" class="link-btn mt-1" :aria-expanded="showMore ? 'true' : 'false'" @click="showMore = !showMore">
                            More options <i :class="['fas', 'fa-chevron-down', { flipped: showMore }]" aria-hidden="true"></i>
                        </button>
                        <div v-if="showMore" class="more">
                            <b-form-checkbox
                                v-for="option in options"
                                :key="option"
                                class="small"
                                :checked="plan.entry.options[option]"
                                @change="setOption(option, $event)"
                            >{{ optionLabel[option] }}</b-form-checkbox>
                        </div>
                        <b-form-checkbox class="small mt-2 paused" :checked="form.paused" @change="$emit('change', { paused: $event })">
                            <b>Start paused</b><small class="muted"> · the entry is created with push and pull off, so you can add filter rules first</small>
                        </b-form-checkbox>
                    </div>

                    <p v-for="(note, i) in notes" :key="`note-${i}`" class="note"><i class="fas fa-info-circle" aria-hidden="true"></i> {{ note.message }}</p>
                    <p v-for="(warning, i) in plan.warnings" :key="`warn-${i}`" class="note warn"><i class="fas fa-exclamation-triangle" aria-hidden="true"></i> {{ warning.message }}</p>
                </template>
            </template>
            <p v-if="startError" class="callout c-broken" role="alert"><i class="fas fa-times-circle" aria-hidden="true"></i><span>{{ startError }}</span></p>
        </template>

        <!-- The job -->
        <template v-if="job">
            <div :class="['outcome', `o-${phase}`]" role="status">
                <i :class="['fas', outcomeIcon]" aria-hidden="true"></i>
                <div>
                    <b>{{ outcomeTitle }}</b>
                    <div v-if="outcomeText" class="outcome-text">{{ outcomeText }}</div>
                </div>
            </div>
            <div class="block">
                <SetupSteps :job="job"></SetupSteps>
            </div>
        </template>

        <div class="foot">
            <template v-if="!job">
                <b-button
                    v-if="!plan || plan.kind !== 'linked'"
                    size="sm"
                    variant="primary"
                    :disabled="!canStart"
                    @click="$emit('start')"
                >
                    <b-spinner v-if="starting" small class="mr-1"></b-spinner><i v-else class="fas fa-link mr-1" aria-hidden="true"></i>{{ startLabel }}
                </b-button>
                <b-button size="sm" variant="outline-secondary" @click="$emit('close')">Cancel</b-button>
            </template>
            <template v-else>
                <b-button v-if="phase === 'done' || phase === 'test_failed'" size="sm" variant="primary" @click="$emit('open-link')">
                    <i class="fas fa-sliders-h mr-1" aria-hidden="true"></i>{{ phase === 'test_failed' ? 'Open the link to fix it' : 'Open the link' }}
                </b-button>
                <b-button v-if="phase === 'test_failed'" size="sm" variant="outline-danger" @click="$emit('undo', job.id)">
                    <i class="fas fa-undo mr-1" aria-hidden="true"></i>Undo this setup
                </b-button>
                <b-button v-if="phase === 'rolled_back' || phase === 'stopped' || phase === 'failed'" size="sm" variant="primary" @click="$emit('again')">
                    <i class="fas fa-redo mr-1" aria-hidden="true"></i>Plan again
                </b-button>
                <router-link class="job-link" :to="{ name: 'jobs.view', params: { job_id: job.id } }">Open the job <i class="fas fa-external-link-alt" aria-hidden="true"></i></router-link>
                <b-button v-if="final" size="sm" variant="outline-secondary" @click="$emit('close')">Close</b-button>
            </template>
        </div>
    </section>
</template>

<script>
// Setting up sync between two servers: the pair (picked on the map or here), the way (push or pull), what it needs
// and would carry (the plan, asked from the server as the choices change), then the job's steps and outcome
import SetupSteps from "./SetupSteps.vue"
import ServerPicker from "./ServerPicker.vue"
import {
    EXTRAS, EXTRA_LABEL, OPTIONS, OPTION_LABEL, distributionLabel, formReady, gainSentence, jobRows, outsideSentence, pickerChoices,
} from "../map/provisionModel"

// The icon of an item of "What will be written", by what it does
const WRITE_ICONS = {
    create: "fa-plus-circle",
    use: "fa-check-circle",
    change: "fa-pen",
    test: "fa-redo-alt",
    blocked: "fa-ban",
    none: "fa-minus",
}

const OUTCOME = {
    queued: { icon: "fa-hourglass-half", title: "Waiting for a worker" },
    running: { icon: "fa-circle-notch fa-spin", title: "Setting it up…" },
    done: { icon: "fa-check-circle", title: "Set up" },
    test_failed: { icon: "fa-exclamation-circle", title: "Created, but the test failed" },
    rolled_back: { icon: "fa-undo", title: "Not set up: rolled back" },
    stopped: { icon: "fa-hand-paper", title: "Nothing written" },
    failed: { icon: "fa-times-circle", title: "Not set up" },
    cancelled: { icon: "fa-ban", title: "Cancelled" },
}

export default {
    name: "PanelConnectPanel",
    components: { SetupSteps, ServerPicker },
    props: {
        topology: { type: Object, required: true },
        index: { type: Object, required: true },
        ends: { type: Object, default: null },
        form: { type: Object, required: true },
        plan: { type: Object, default: null },
        planning: { type: Boolean, default: false },
        planError: { type: String, default: "" },
        starting: { type: Boolean, default: false },
        startError: { type: String, default: "" },
        job: { type: Object, default: null },
        phase: { type: String, default: null },
    },
    data() {
        return {
            showGains: false,
            showMore: false,
            options: OPTIONS,
            optionLabel: OPTION_LABEL,
        }
    },
    computed: {
        choices() {
            return pickerChoices(this.topology, this.ends, this.index.labels)
        },
        ready() {
            return formReady(this.form)
        },
        locked() {
            return Boolean(this.job) || this.starting
        },
        final() {
            return Boolean(this.phase) && !["queued", "running"].includes(this.phase)
        },
        title() {
            if (this.job) {
                return this.job.title.replace(/^Set up sync: /, "")
            }
            return "Connect servers"
        },
        lead() {
            if (this.job) {
                return "Set up by a job: it goes on if you leave the page."
            }
            if (!this.form.source) {
                return "Pick the server whose events should go out, here or on the map."
            }
            if (!this.form.target) {
                return `Pick the server ${this.name(this.form.source)}'s events should reach: here, or click it on the map.`
            }
            return "Check what it needs and would carry, then set it up. Nothing is written before."
        },
        gain() {
            return this.plan ? gainSentence(this.plan.reach, this.index.labels) : null
        },
        outside() {
            return this.plan ? outsideSentence(this.plan.reach, this.index.labels) : null
        },
        // What the drawn way does with its sender's events of lower distributions
        lower() {
            const lower = (this.plan && this.plan.reach && this.plan.reach.lower) || []
            return lower.filter((entry) => entry.mechanism.startsWith(`new:${this.form.mechanism}:`))
        },
        // A push sends the holder's events, a pull takes the remote's: the source either way
        lowerSender() {
            return this.form.source
        },
        alreadyLine() {
            const already = (this.plan && this.plan.already) || []
            if (!already.length) {
                return null
            }
            const ways = already.map((entry) => {
                const kind = entry.kind === "push" ? `${this.name(this.form.source)} pushes` : entry.kind === "pull" ? `${this.name(this.form.target)} pulls` : "a sync user"
                return entry.level === "broken" ? `${kind} (broken)` : kind
            })
            return `Events already flow from ${this.name(this.form.source)} to ${this.name(this.form.target)}: ${ways.join(", ")}.`
        },
        notes() {
            return (this.plan && this.plan.notes) || []
        },
        roleOptions() {
            return ((this.plan && this.plan.user && this.plan.user.roles) || []).map((role) => ({ value: role.id, text: role.name }))
        },
        keyLine() {
            const key = this.plan && this.plan.key
            if (!key) {
                return ""
            }
            const base = "Its API key goes straight into the entry: it is never shown, and MFC doesn't keep it."
            if (key.advanced && key.validity_days) {
                return `${base} An advanced auth key, valid ${key.validity_days} days (the server's limit).`
            }
            return key.advanced ? `${base} An advanced auth key, given a comment naming this setup.` : base
        },
        extras() {
            const extras = (this.plan && this.plan.entry && this.plan.entry.extras) || {}
            return EXTRAS.filter((name) => extras[name]).map((name) => Object.assign({ name, label: EXTRA_LABEL[name] }, extras[name]))
        },
        canStart() {
            return Boolean(this.plan) && !this.planning && !this.starting && this.plan.blockers.length === 0 &&
                (this.plan.kind === "create" || this.plan.kind === "edit")
        },
        startLabel() {
            if (this.plan && this.plan.kind === "edit") {
                return `Turn ${this.plan.entry.turn_on.join(" and ")} on`
            }
            return "Set up sync"
        },
        outcomeIcon() {
            return (OUTCOME[this.phase] || OUTCOME.running).icon
        },
        outcomeTitle() {
            return (OUTCOME[this.phase] || OUTCOME.running).title
        },
        // The summary that says most: the failing server's, else the holder's (the last row)
        outcomeText() {
            const rows = jobRows(this.job)
            if (!this.final || rows.length === 0) {
                return ""
            }
            const failed = rows.find((row) => row.status === "error" && !/^(Nothing written|Not set up)/.test(row.summary))
            return (failed || rows[rows.length - 1]).summary
        },
    },
    methods: {
        name(key) {
            return (this.index.labels && this.index.labels.get(key)) || (this.index.nodes.get(key) || {}).label || key || "?"
        },
        writeIcon(action) {
            return WRITE_ICONS[action] || "fa-circle"
        },
        distribution(value) {
            return distributionLabel(value)
        },
        fate(entry) {
            if (entry.result === "stops") {
                return "not sent"
            }
            const stored = entry.stored && entry.stored.length ? entry.stored[0] : entry.distribution
            const as = stored === entry.distribution ? "kept as is" : `arrives as ${distributionLabel(stored)}`
            return entry.result === "maybe" ? `${as} (maybe)` : as
        },
        conflictLine(conflict) {
            const verb = conflict.state === "copy" ? "would land in the copy" : "would make a copy"
            return `"${conflict.name}" from ${this.name(conflict.source)} ${verb} on ${this.name(conflict.target)}`
        },
        setExtra(name, value) {
            this.$emit("change", { extras: Object.assign({}, this.form.extras, { [name]: value }) })
        },
        setOption(name, value) {
            this.$emit("change", { options: Object.assign({}, this.form.options, { [name]: value }) })
        },
        focusPicker() {
            const picker = !this.form.source ? this.$refs.source : !this.form.target ? this.$refs.target : null
            if (picker) {
                picker.focus()
            }
        },
    },
}
</script>

<style scoped>
.connect { font-size: 0.875rem; color: #212529; }
.head { padding: 12px 16px 4px; }
.title { margin: 0; font-size: 1rem; font-weight: 600; color: #003a5a; overflow-wrap: anywhere; }
.lead { margin: 4px 0 0; font-size: 0.8125rem; color: #6c757d; line-height: 1.45; }
.block { padding: 12px 16px; border-top: 1px solid var(--health-rule, #e3e6ea); }
.block-title { font-size: 0.6875rem; font-weight: 600; letter-spacing: .02em; text-transform: uppercase; color: #6c757d; margin-bottom: 8px; }
.block-title small { text-transform: none; letter-spacing: 0; font-weight: 400; }
.ends { display: flex; flex-direction: column; gap: 2px; border-top: 0; }
.ends-mid { display: flex; align-items: center; gap: 8px; padding: 2px 0 2px 10px; color: #2c649d; }
.ends-mid > i { font-size: .75rem; opacity: .7; }
.swap { border: 0; background: transparent; padding: 0 4px; font-size: 0.75rem; color: #1d71b8; cursor: pointer; font-family: inherit; }
.swap:hover { text-decoration: underline; }
.way { display: flex; gap: 10px; align-items: flex-start; padding: 8px 10px; margin: 0 0 6px; border: 1px solid #dfe1e2; border-radius: 6px; cursor: pointer; transition: border-color 150ms, background-color 150ms; }
.way:hover { border-color: #9cc9e8; }
.way.active { border-color: #30a1db; background: #f2f8fd; }
.way.locked { cursor: default; }
.way input { margin-top: 3px; }
.way-body { display: flex; flex-direction: column; min-width: 0; }
.way-body b { font-weight: 600; color: #003a5a; overflow-wrap: anywhere; }
.way-body small { color: #6c757d; font-size: 0.75rem; line-height: 1.4; }
.state { margin: 0; padding: 12px 16px; color: #6c757d; font-size: 0.8125rem; }
.callout { display: flex; gap: 12px; margin: 0 16px 12px; padding: 8px 12px; border-radius: 4px; border-left: 3px solid; font-size: 0.8125rem; line-height: 1.45; }
.callout > i { margin-top: 3px; width: 14px; text-align: center; }
.callout-actions { margin-top: 6px; display: flex; gap: 8px; flex-wrap: wrap; }
.c-info { background: #eef5fb; border-color: #30a1db; color: #1d3f5c; }
.c-info > i { color: #1d71b8; }
.c-ok { background: #eef5fb; border-color: #2c649d; color: #1d3f5c; }
.c-ok > i { color: #2c649d; }
.c-plain { background: #f4f6f8; border-color: #9d9d9c; color: #495057; }
.c-plain > i { color: #616263; }
.c-degraded { background: var(--health-warning-tint, #fff6e0); border-color: #e09a00; color: #5c4000; }
.c-degraded > i { color: #e09a00; }
.c-broken { background: #fdf0f1; border-color: #dc3545; color: #842029; }
.c-broken > i { color: #dc3545; }
.plain { list-style: none; margin: 4px 0 0; padding: 0; }
.plain li { margin: 2px 0; overflow-wrap: anywhere; }
.qualifier { margin: -4px 0 8px; font-size: 0.6875rem; color: #6c757d; }
.carry { margin: 0 0 6px; line-height: 1.45; }
.lower { margin-top: 10px; }
.lower-title { font-size: 0.75rem; font-weight: 600; color: #495057; }
.lower li { display: flex; justify-content: space-between; gap: 12px; font-size: 0.75rem; padding: 1px 0; }
.lower .dist { color: #495057; }
.lower .fate { color: #2c649d; text-align: right; }
.lower .fate.stops { color: #6c757d; }
.job-link { align-self: center; font-size: 0.75rem; color: #1d71b8; margin-left: auto; }
.job-link i { font-size: .625rem; margin-left: 2px; }
.carry.outside { color: #5c4000; }
.carry.outside i { color: #e09a00; margin-right: 4px; }
.gains { list-style: none; margin: 4px 0 8px; padding: 0; font-size: 0.8125rem; }
.gains li { padding: 2px 0; }
.muted { color: #6c757d; }
.small { font-size: 0.8125rem; }
.link-btn { border: 0; background: transparent; padding: 0; color: #1d71b8; font-size: 0.75rem; cursor: pointer; font-family: inherit; }
.link-btn:hover { text-decoration: underline; }
.link-btn.strong { font-size: 0.8125rem; font-weight: 600; color: #003a5a; }
.link-btn i { font-size: .625rem; transition: transform 150ms; }
.link-btn i.flipped { transform: rotate(180deg); }
.write { margin-bottom: 12px; }
.write:last-child { margin-bottom: 0; }
.write-server { margin: 0 0 4px; font-weight: 600; font-size: 0.8125rem; color: #003a5a; }
.write-list { list-style: none; margin: 0; padding: 0; }
.write-item { display: flex; gap: 8px; padding: 3px 0; font-size: 0.8125rem; line-height: 1.4; }
.write-item > i { width: 14px; margin-top: 2px; text-align: center; font-size: .75rem; flex: none; color: #2c649d; }
.write-body { display: flex; flex-direction: column; min-width: 0; }
.write-text { color: #212529; overflow-wrap: anywhere; }
.write-detail { font-size: 0.75rem; color: #6c757d; overflow-wrap: anywhere; }
.w-use > i, .w-none > i { color: #9d9d9c; }
.w-none .write-text { color: #6c757d; }
.w-blocked > i, .w-blocked .write-text { color: #dc3545; }
.settings .field { display: block; margin-bottom: 10px; }
.field-label { display: block; font-size: 0.75rem; font-weight: 600; color: #495057; margin-bottom: 2px; }
.field-help { display: block; margin: 2px 0 8px; font-size: 0.6875rem; color: #6c757d; line-height: 1.4; }
.url-choices { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 4px; }
.chip { border: 1px solid #dfe1e2; background: #fff; border-radius: 10px; padding: 0 8px; font-size: 0.6875rem; line-height: 1.7; color: #495057; cursor: pointer; font-family: inherit; }
.chip.on { border-color: #30a1db; background: #eef5fb; color: #1d3f5c; }
.more { margin: 6px 0 0; padding-left: 4px; }
.paused { padding-top: 8px; border-top: 1px dashed #e3e6ea; }
.note { margin: 0 16px 8px; font-size: 0.75rem; color: #495057; line-height: 1.45; }
.note i { color: #9d9d9c; margin-right: 4px; }
.note.warn i { color: #e09a00; }
.outcome { display: flex; gap: 12px; margin: 4px 16px 0; padding: 10px 12px; border-radius: 6px; background: #f4f6f8; font-size: 0.8125rem; line-height: 1.45; }
.outcome > i { margin-top: 3px; font-size: 1rem; color: #1d71b8; }
.outcome-text { color: #495057; overflow-wrap: anywhere; }
.o-done { background: #eef5fb; }
.o-done > i { color: #2c649d; }
.o-test_failed, .o-rolled_back, .o-failed { background: #fdf0f1; }
.o-test_failed > i, .o-rolled_back > i, .o-failed > i { color: #dc3545; }
.o-stopped > i, .o-cancelled > i { color: #616263; }
.foot { display: flex; gap: 8px; flex-wrap: wrap; padding: 10px 16px; border-top: 1px solid var(--health-rule, #e3e6ea); position: sticky; bottom: 0; background: #fff; }
</style>
