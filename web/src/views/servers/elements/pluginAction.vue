<template>
    <div>
        <h6 class="mb-0">
            <i v-if="plugin.icon" :class="[plugin.icon, 'mr-1']" style="width: 1rem;"></i>
            {{ plugin.name }}
        </h6>
        <div class="text-muted mb-3 ml-4" style="font-size: 0.875">{{ plugin.description }}</div>
        <pluginActionForm
            :plugin="plugin"
            :server_ids="[server_id]"
            :submit_function="handlePluginActionSubmit"
            @update:postInProgress="postInProgress = $event"
        ></pluginActionForm>

        <div v-if="outcome && !postInProgress" :class="['action-outcome', outcome.ok ? 'is-ok' : 'is-failed']" role="status">
            <div class="outcome-title">
                <i :class="['fas fa-fw mr-1', outcome.ok ? 'fa-check' : 'fa-triangle-exclamation']" aria-hidden="true"></i>{{ outcome.message }}
            </div>
            <ul v-if="outcome.lines.length" class="outcome-lines">
                <li v-for="(line, i) in outcome.lines" :key="i" :class="`is-${line.kind}`">{{ line.text }}</li>
            </ul>
        </div>

        <APIResponsePanel
            v-show="hasRequestResponse"
            class="mt-2"
            :response="formatedResponse"
            :requestInProgress="postInProgress"
        ></APIResponsePanel>
    </div>
</template>

<script>
import { mapGetters } from "vuex"
import pluginActionForm from "@/components/ui/pluginElements/pluginActionForm.vue"
import APIResponsePanel from "@/views/servers/elements/mispRemoteAdministration/APIResponsePanel"
import pluginAPI from "@/api/plugins"
import { actionOutcome } from "@/helpers/pluginOutcome"

export default {
    name: "pluginAction",
    components: {
        pluginActionForm,
        APIResponsePanel,
    },
    props: {
        server_id: {
            type: Number,
            required: true
        },
        plugin: {
            type: Object,
            required: true
        },
    },
    data: function() {
        return {
            postInProgress: false,
            response: {},
            outcome: null,
        }
    },
    computed: {
        ...mapGetters({
            actionPlugins: "plugins/actionPlugins",
        }),
        hasRequestResponse() {
            return this.response.data?.request_response !== undefined
        },
        formatedResponse() {
            const formatedResponse =  Object.assign({}, this.response.data?.request_response)
            formatedResponse.data = this.response.data?.data
            return formatedResponse
        }
    },
    methods: {
        getToastVariant(state) {
            if (state == 'success') {
                return 'success'
            } else if (state == 'fail' || state == 'error') {
                return 'danger'
            }
            return 'primary'
        },
        handlePluginActionSubmit: function ({form_data}) {
            const name = this.plugin.name
            this.outcome = null
            return pluginAPI.submitAction(this.server_id, this.plugin.id, form_data)
                .then((response) => {
                    this.response = response
                    this.outcome = actionOutcome(response.data)
                    if (response.data.error) {
                        const errorMessage = response.data.error.join(', ')
                        this.$bvToast.toast(errorMessage, {
                            title: `${name} failed`,
                            variant: "danger",
                        })
                    } else {
                        const successMessage = response.data.data.message
                        this.$bvToast.toast(successMessage, {
                            title: name,
                            variant: this.getToastVariant(response.data.status),
                        })
                    }
                })
                .catch(error => {
                    const errorMessage = error.response?.data?.error || error.message
                    this.$bvToast.toast(Array.isArray(errorMessage) ? errorMessage.join(', ') : errorMessage, {
                        title: `Could not run ${name}`,
                        variant: "danger",
                    })
                })
        },
    },
}
</script>

<style scoped>
.action-outcome {
    margin-top: 1rem;
    padding: 0.6rem 0.75rem;
    font-size: 0.875rem;
    border: 1px solid;
    border-radius: 0.3rem;
}
.action-outcome.is-ok {
    color: #155724;
    background-color: #f3faf5;
    border-color: #c3e6cb;
}
.action-outcome.is-failed {
    color: #721c24;
    background-color: #fdf5f6;
    border-color: #f5c6cb;
}
.outcome-title {
    font-weight: 600;
}
.outcome-lines {
    margin: 0.35rem 0 0;
    padding-left: 1.6rem;
}
.outcome-lines li {
    overflow-wrap: anywhere;
}
.outcome-lines .is-done {
    color: #212529;
}
.outcome-lines .is-skipped {
    color: #6c757d;
}
</style>