<template>
    <b-form @submit.prevent="submitAction">
        <div v-if="isDynamic" class="col-lg-6 col-md-8 mb-3">
            <div v-if="serverCount === 0" class="small text-muted">
                Select the servers to act on first: the choices are listed from them.
            </div>
            <template v-else>
                <div class="listing-status small text-muted">
                    <template v-if="listing">
                        <b-spinner small class="mr-2" label="Listing"></b-spinner>
                        <span>{{ listingText }}</span>
                    </template>
                    <template v-else-if="parameters !== null">
                        <i class="fas fa-server mr-2" aria-hidden="true"></i>
                        <span>{{ listedText }}</span>
                        <b-link class="ml-2" @click="fetchParameters">
                            <i class="fas fa-sync-alt mr-1" aria-hidden="true"></i>Refresh
                        </b-link>
                    </template>
                </div>

                <b-alert
                    v-if="listingError"
                    show
                    variant="danger"
                    class="listing-alert mt-2 mb-0"
                >
                    <div class="d-flex align-items-center">
                        <span class="mr-auto">{{ listingError }}</span>
                        <b-button size="sm" variant="outline-danger" class="ml-2" @click="fetchParameters">Retry</b-button>
                    </div>
                </b-alert>

                <b-alert
                    v-if="!listing && unlisted.length > 0"
                    show
                    :variant="listed === 0 ? 'danger' : 'warning'"
                    class="listing-alert mt-2 mb-0"
                >
                    <div class="d-flex align-items-start">
                        <div class="mr-auto">
                            <strong>{{ unlistedTitle }}</strong> <span v-if="listed > 0">{{ unlistedConsequence }}</span>
                        </div>
                        <b-button v-if="listed === 0" size="sm" variant="outline-danger" class="ml-2" @click="fetchParameters">Retry</b-button>
                    </div>
                    <ul class="unlisted-servers">
                        <li v-for="entry in unlisted" :key="entry.server_id">
                            <span class="unlisted-name">{{ entry.name }}</span> <span class="unlisted-error">{{ entry.error }}</span>
                        </li>
                    </ul>
                </b-alert>
            </template>
        </div>

        <template v-if="showParameters">
            <b-form-group
                v-for="(param, i) in actionParameters"
                :key="`${plugin.id}-${param.key}`"
                :id="`${plugin.id}-${param.key}`"
                :label="param.label"
                :label-for="`input-${i}`"
                :description="param.description"
                class="col-lg-6 col-md-8"
            >

                <b-form-select
                    v-if="param.type == 'select'"
                    :id="`input-${i}`"
                    v-model="formData[param.key]"
                    :options="param.options"
                >
                    <template #first>
                        <b-form-select-option :value="null" disabled>-- Please select an option --</b-form-select-option>
                    </template>
                </b-form-select>

                <b-form-checkbox-group
                    v-else-if="param.type == 'checkbox'"
                    :id="`input-${i}`"
                    v-model="formData[param.key]"
                    stacked
                >
                    <b-form-checkbox
                        v-for="option, j in param.options"
                        :key="`${plugin.id}-${param.key}-${j}`"
                        :value="option.value"
                    >{{ option.text }}</b-form-checkbox>
                </b-form-checkbox-group>

                <b-form-textarea
                    v-else-if="param.type == 'textarea'"
                    :id="`input-${i}`"
                    v-model="formData[param.key]"
                    :type="param.type"
                    :placeholder="param.placeholder || ''"
                    rows="3"
                    max-rows="6"
                ></b-form-textarea>

                <selectPicker
                    v-else-if="param.type == 'picker'"
                    :id="`input-${i}`"
                    @input="(value) => { handleInput(param.key, value) }"
                    :options="param.options"
                    :value="param.default_value !== undefined ? param.default_value : []"
                ></selectPicker>

                <b-form-input
                    v-else
                    :id="`input-${i}`"
                    v-model="formData[param.key]"
                    type="text"
                    :placeholder="param.placeholder || ''"
                ></b-form-input>

            </b-form-group>
        </template>

        <template v-if="hasPreview">
            <b-alert v-if="previewError" show variant="danger" class="listing-alert mb-3">{{ previewError }}</b-alert>
            <pluginPreview
                v-if="previewCurrent"
                class="mb-3"
                :preview="preview"
                :selection.sync="selection"
            ></pluginPreview>
        </template>

        <div class="d-flex align-items-center flex-wrap form-actions">
            <b-button :variant="runsNext ? 'primary' : (hasPreview ? 'outline-primary' : 'primary')" type="submit" :disabled="!canSubmit">
                <b-spinner small v-if="postInProgress || previewing" class="mr-1"></b-spinner>
                <span v-if="postInProgress" class="sr-only">Submitting…</span>
                <span v-else-if="previewing">Previewing…</span>
                <template v-else>
                    <i v-if="hasPreview && !runsNext" class="fas fa-eye mr-1" aria-hidden="true"></i>
                    <i v-else-if="hasPreview && runTargets.length" class="fas fa-play mr-1" aria-hidden="true"></i>
                    {{ submitLabel }}
                </template>
            </b-button>
            <b-link v-if="previewCurrent && !postInProgress" class="small" @click="runPreview">
                <i class="fas fa-sync-alt mr-1" aria-hidden="true"></i>Preview again
            </b-link>
            <span v-if="hasPreview && !previewCurrent && !previewing" class="small text-muted">
                Nothing changes before you run it.
            </span>
        </div>
    </b-form>
</template>

<script>
import Vue from "vue"
import { mapState, mapGetters } from "vuex"

import selectPicker from "@/components/ui/pluginElements/selectPicker.vue"
import pluginPreview from "@/components/ui/pluginElements/pluginPreview.vue"
import pluginAPI from "@/api/plugins"
import { defaultSelection, plural, previewKey, selectionPayload, targetIds } from "@/helpers/pluginPreview"

// Pickers and checkboxes hold lists. A plugin may tick or pick some by default (`default_value`)
function initialValue(param) {
    const many = param.type == 'picker' || param.type == 'checkbox'
    if (param.default_value !== undefined) {
        return many && Array.isArray(param.default_value) ? [...param.default_value] : param.default_value
    }
    return many ? [] : null
}

export default {
    name: "pluginActionForm",
    components: {
        selectPicker,
        pluginPreview,
    },
    props: {
        plugin: {
            type: Object,
            required: true
        },
        submit_function: {
            type: Function,
        },
        // The servers the action will run on: plugins with dynamic parameters list their choices from them
        server_ids: {
            type: Array,
            default: () => [],
        },
    },
    data: function() {
        return {
            formData: {},
            postInProgress: false,
            parameters: null,
            listing: false,
            listingError: null,
            listed: 0,
            unlisted: [],
            listRequest: 0,
            // A plugin with a preview runs only after a preview of the current form and servers
            preview: null,
            previewedKey: null,
            previewing: false,
            previewError: null,
            previewRequest: 0,
            selection: {},
        }
    },
    computed: {
        ...mapGetters({
            actionPlugins: "plugins/actionPlugins",
        }),
        isDynamic() {
            return !!(this.plugin.features && this.plugin.features.dynamicParameters)
        },
        actionParameters() {
            if (this.isDynamic) {
                return this.parameters || []
            }
            return this.plugin.action_parameters || []
        },
        // Kept while a refresh runs, so that what is already picked stays picked
        showParameters() {
            return !this.isDynamic || this.parameters !== null
        },
        serverCount() {
            return (this.server_ids || []).length
        },
        serverIdsKey() {
            return (this.server_ids || []).join(",")
        },
        hasPreview() {
            return !!(this.plugin.features && this.plugin.features.preview)
        },
        currentKey() {
            return previewKey(this.formData, this.server_ids)
        },
        previewCurrent() {
            return this.preview !== null && this.previewedKey === this.currentKey
        },
        runTargets() {
            return this.previewCurrent ? targetIds(this.preview, this.selection) : []
        },
        // The button runs the action (rather than previewing it)
        runsNext() {
            return !this.hasPreview || this.previewCurrent
        },
        submitLabel() {
            if (!this.hasPreview) {
                return "Submit"
            }
            if (!this.previewCurrent) {
                return "Preview"
            }
            if (this.runTargets.length === 0) {
                return "Nothing to run"
            }
            if (this.serverCount === 1) {
                return "Run on this server"
            }
            return `Run on ${plural(this.runTargets.length, "server")}`
        },
        canSubmit() {
            if (this.postInProgress || this.previewing) {
                return false
            }
            if (this.isDynamic && !(!this.listing && this.parameters !== null && this.listed > 0)) {
                return false
            }
            if (this.hasPreview) {
                return this.previewCurrent ? this.runTargets.length > 0 : this.serverCount > 0
            }
            return true
        },
        listingText() {
            if (this.serverCount === 1) {
                return "Listing what this server holds…"
            }
            return `Listing what the ${this.serverCount} selected servers hold…`
        },
        listedText() {
            if (this.serverCount === 1) {
                return this.listed === 1 ? "Listed from this server" : "This server could not be listed"
            }
            if (this.listed === this.serverCount) {
                return `Listed from all ${this.serverCount} servers`
            }
            return `Listed from ${this.listed} of ${this.serverCount} servers`
        },
        unlistedConsequence() {
            return this.unlisted.length === 1
                ? "What it holds is not offered below, and the action may fail there."
                : "What they hold is not offered below, and the action may fail there."
        },
        unlistedTitle() {
            if (this.serverCount === 1) {
                return "This server could not be listed."
            }
            if (this.listed === 0) {
                return "No server could be listed."
            }
            return `${plural(this.unlisted.length, "server")} could not be listed.`
        },
    },
    watch: {
        serverIdsKey() {
            if (this.isDynamic) {
                this.fetchParameters()
            }
        },
        // A preview is of one form and one set of servers: any change drops it
        currentKey() {
            if (this.preview !== null && !this.previewCurrent) {
                this.dropPreview()
            }
        },
    },
    methods: {
        submitAction: function() {
            if (this.hasPreview && !this.previewCurrent) {
                this.runPreview()
                return
            }
            const finalData = {
                plugin_id: this.plugin.id,
                form_data: { ...this.formData },
            }
            if (this.hasPreview) {
                // The run goes only where a change is picked, and acts only on the changes picked
                finalData.form_data.preview_selection = selectionPayload(this.preview, this.selection)
                finalData.server_ids = [...this.runTargets]
            }
            this.postInProgress = true
            this.$emit('update:postInProgress', true)
            Promise.resolve(this.submit_function(finalData))
            .finally(() => {
                this.postInProgress = false
                this.$emit('update:postInProgress', false)
                // Running again needs a new look at the servers
                this.dropPreview()
                })
        },
        runPreview() {
            if (this.serverCount === 0) {
                return
            }
            const request = ++this.previewRequest
            const key = this.currentKey
            this.previewing = true
            this.previewError = null
            pluginAPI.getPreview(this.plugin.id, this.server_ids, { ...this.formData })
                .then((response) => {
                    if (request !== this.previewRequest) {
                        return
                    }
                    this.preview = response.data || { servers: [] }
                    this.selection = defaultSelection(this.preview)
                    this.previewedKey = key
                })
                .catch((error) => {
                    if (request !== this.previewRequest) {
                        return
                    }
                    this.dropPreview()
                    this.previewError = error.response?.data?.error || error.message || "Could not preview the action"
                })
                .finally(() => {
                    if (request === this.previewRequest) {
                        this.previewing = false
                    }
                })
        },
        dropPreview() {
            this.preview = null
            this.previewedKey = null
            this.selection = {}
            this.previewError = null
        },
        handleInput: function(formKey, value) {
            this.formData[formKey] = value
        },
        initFormData(parameters) {
            parameters.forEach(param => {
                if (param.key in this.formData) {
                    return
                }
                Vue.set(this.formData, param.key, initialValue(param))
            })
        },
        fetchParameters() {
            if (this.serverCount === 0) {
                return
            }
            const request = ++this.listRequest
            this.listing = true
            this.listingError = null
            pluginAPI.getActionParameters(this.plugin.id, this.server_ids)
                .then((response) => {
                    if (request !== this.listRequest) {
                        return
                    }
                    const data = response.data || {}
                    this.parameters = data.action_parameters || []
                    this.listed = data.listed || 0
                    this.unlisted = data.unlisted || []
                    this.initFormData(this.parameters)
                })
                .catch((error) => {
                    if (request !== this.listRequest) {
                        return
                    }
                    this.listingError = error.response?.data?.error || error.message || "Could not list the choices"
                })
                .finally(() => {
                    if (request === this.listRequest) {
                        this.listing = false
                    }
                })
        },
    },
    created() {
        if (this.isDynamic) {
            this.fetchParameters()
        } else {
            this.initFormData(this.actionParameters)
        }
    }
}
</script>

<style scoped>
.form-actions {
    gap: 0.75rem;
}

.listing-status {
    display: flex;
    align-items: center;
    min-height: 1.5rem;
}

.listing-alert {
    font-size: 0.85rem;
    padding: 0.5rem 0.75rem;
}

.unlisted-servers {
    list-style: none;
    padding-left: 0;
    margin: 0.35rem 0 0;
}

.unlisted-servers li + li {
    margin-top: 0.15rem;
}

.unlisted-name {
    font-weight: 600;
    white-space: nowrap;
    margin-right: 0.25rem;
}

.unlisted-error {
    opacity: 0.85;
    overflow-wrap: anywhere;
}
</style>
