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

        <b-button variant="primary" type="submit" :disabled="!canSubmit">
            <b-spinner
                small
                v-if="postInProgress"
            ></b-spinner>
            <span class="sr-only">Submitting...</span>
            <span v-if="!postInProgress">Submit</span>
        </b-button>
    </b-form>
</template>

<script>
import Vue from "vue"
import { mapState, mapGetters } from "vuex"

import selectPicker from "@/components/ui/pluginElements/selectPicker.vue"
import pluginAPI from "@/api/plugins"

function plural(count, noun) {
    return `${count} ${noun}${count === 1 ? "" : "s"}`
}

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
        canSubmit() {
            if (this.postInProgress) {
                return false
            }
            if (this.isDynamic) {
                return !this.listing && this.parameters !== null && this.listed > 0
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
    },
    methods: {
        submitAction: function() {
            const finalData = {
                plugin_id: this.plugin.id,
                form_data: { ...this.formData }
            }
            this.postInProgress = true
            this.$emit('update:postInProgress', true)
            this.submit_function(finalData)
            .finally(() => {
                this.postInProgress = false
                this.$emit('update:postInProgress', false)
                })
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
