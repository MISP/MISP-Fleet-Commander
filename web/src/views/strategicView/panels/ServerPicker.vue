<template>
    <div class="picker" @keydown.down.prevent="move(1)" @keydown.up.prevent="move(-1)">
        <label :for="inputId" class="picker-label">{{ label }}</label>
        <div :class="['picker-field', { open: open, empty: !picked }]">
            <i class="fas fa-server picker-icon" aria-hidden="true"></i>
            <input
                :id="inputId"
                ref="input"
                v-model="query"
                type="text"
                class="form-control form-control-sm"
                :placeholder="placeholder"
                autocomplete="off"
                role="combobox"
                :aria-expanded="open ? 'true' : 'false'"
                :aria-controls="`${inputId}-list`"
                :disabled="disabled"
                @focus="onFocus"
                @blur="closeSoon"
                @keydown.enter.prevent="choose(index)"
                @keydown.esc.stop="cancel"
            >
            <span v-if="picked && !open" class="picker-sub">{{ pickedSub }}</span>
        </div>
        <ul v-if="open" :id="`${inputId}-list`" class="picker-list" role="listbox">
            <li
                v-for="(choice, i) in shown"
                :key="choice.key"
                role="option"
                :aria-selected="choice.key === value ? 'true' : 'false'"
                :aria-disabled="choice.ok ? 'false' : 'true'"
                :class="{ active: i === index, invalid: !choice.ok, current: choice.key === value }"
                @mousedown.prevent="choose(i)"
                @mouseenter="index = i"
            >
                <span class="picker-name">{{ choice.label }}<small v-if="choice.fleet"> · {{ choice.fleet }}</small></span>
                <span v-if="!choice.ok" class="picker-reason">{{ choice.reason }}</span>
            </li>
            <li v-if="shown.length === 0" class="picker-none">No server matches</li>
        </ul>
    </div>
</template>

<script>
// A searchable server picker: the servers of the map that can be an end of a sync link, the others greyed with why
let uid = 0

export default {
    name: "PanelServerPicker",
    props: {
        label: { type: String, required: true },
        value: { type: String, default: null },
        // provisionModel's pickerChoices
        choices: { type: Array, required: true },
        placeholder: { type: String, default: "Pick a server, or click one on the map" },
        // A server the other picker holds: shown, not pickable
        exclude: { type: String, default: null },
        disabled: { type: Boolean, default: false },
    },
    data() {
        uid += 1
        return {
            inputId: `server-picker-${uid}`,
            query: "",
            open: false,
            index: 0,
        }
    },
    computed: {
        pickedChoice() {
            return this.choices.find((choice) => choice.key === this.value) || null
        },
        picked() {
            return Boolean(this.pickedChoice)
        },
        pickedSub() {
            const choice = this.pickedChoice
            return choice ? choice.url.replace(/^https?:\/\//, "") : ""
        },
        shown() {
            const text = this.open && this.query !== (this.pickedChoice ? this.pickedChoice.label : "") ? this.query.trim().toLowerCase() : ""
            return this.choices
                .map((choice) => choice.key === this.exclude ? Object.assign({}, choice, { ok: false, reason: "The other end" }) : choice)
                .filter((choice) => !text || choice.label.toLowerCase().includes(text) || choice.url.toLowerCase().includes(text))
                .slice(0, 50)
        },
    },
    watch: {
        value: {
            immediate: true,
            handler() {
                this.query = this.pickedChoice ? this.pickedChoice.label : ""
            },
        },
        choices() {
            if (!this.open) {
                this.query = this.pickedChoice ? this.pickedChoice.label : ""
            }
        },
    },
    methods: {
        onFocus() {
            this.open = true
            this.index = Math.max(0, this.shown.findIndex((choice) => choice.key === this.value))
            this.$nextTick(() => this.$refs.input && this.$refs.input.select())
        },
        move(step) {
            if (!this.open) {
                this.open = true
                return
            }
            if (this.shown.length) {
                this.index = (this.index + step + this.shown.length) % this.shown.length
            }
        },
        choose(i) {
            const choice = this.shown[i]
            if (!choice || !choice.ok) {
                return
            }
            this.$emit("input", choice.key)
            this.open = false
            this.query = choice.label
            this.$refs.input && this.$refs.input.blur()
        },
        cancel() {
            this.open = false
            this.query = this.pickedChoice ? this.pickedChoice.label : ""
            this.$refs.input && this.$refs.input.blur()
        },
        closeSoon() {
            setTimeout(() => {
                this.open = false
                this.query = this.pickedChoice ? this.pickedChoice.label : ""
            }, 120)
        },
        focus() {
            this.$refs.input && this.$refs.input.focus()
        },
    },
}
</script>

<style scoped>
.picker { position: relative; }
.picker-label { display: block; margin: 0 0 2px; font-size: 0.6875rem; font-weight: 600; letter-spacing: .02em; text-transform: uppercase; color: #6c757d; }
.picker-field { position: relative; }
.picker-icon { position: absolute; left: 9px; top: 9px; font-size: .6875rem; color: #9d9d9c; pointer-events: none; }
.picker-field input { padding-left: 26px; font-weight: 600; color: #003a5a; }
.picker-field.empty input { font-weight: 400; }
.picker-sub { display: block; margin-top: 2px; font-size: 0.6875rem; color: #6c757d; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; padding-left: 2px; }
.picker-list { position: absolute; z-index: 20; left: 0; right: 0; top: calc(100% + 2px); margin: 0; padding: 4px 0; list-style: none; max-height: 260px; overflow-y: auto; background: #fff; border: 1px solid #dfe1e2; border-radius: 4px; box-shadow: 0 4px 14px rgba(33, 45, 64, .14); }
.picker-list li { padding: 4px 10px; cursor: pointer; font-size: 0.8125rem; line-height: 1.35; }
.picker-list li.active { background: #eef5fb; }
.picker-list li.current .picker-name { font-weight: 600; }
.picker-list li.invalid { cursor: not-allowed; }
.picker-list li.invalid .picker-name { color: #9d9d9c; }
.picker-name { display: block; color: #212529; overflow-wrap: anywhere; }
.picker-name small { color: #6c757d; }
.picker-reason { display: block; font-size: 0.6875rem; color: #6c757d; }
.picker-none { color: #6c757d; cursor: default !important; }
</style>
