<template>
    <b-card no-body>
        <PluginsOffHint v-if="actionPlugins.length === 0" text="No action plugin is on."></PluginsOffHint>
        <b-tabs v-else pills card vertical>
            <b-tab
                v-for="plugin in actionPlugins"
                v-bind:key="plugin.id"
                :title="plugin.name"
                lazy
            >
                <template #title>
                    <i v-if="plugin.icon" :class="[plugin.icon, 'fa-fw mr-1']" style="width: 1rem;"></i>
                    {{ plugin.name }}
                </template>
                <div>
                    <pluginAction
                        :server_id="server_id"
                        :plugin="plugin"
                    ></pluginAction>
                </div>
            </b-tab>
        </b-tabs>
    </b-card>
</template>

<script>
import { mapGetters } from "vuex"
import pluginAction from "@/views/servers/elements/pluginAction.vue"
import PluginsOffHint from "@/components/ui/pluginElements/PluginsOffHint.vue"

export default {
    name: "pluginActions",
    components: {
        pluginAction,
        PluginsOffHint,
    },
    props: {
        server_id: {
            type: Number,
            required: true
        },
    },
    data: function() {
        return {
        }
    },
    computed: {
        ...mapGetters({
            actionPlugins: "plugins/actionPlugins",
        }),
    },
    methods: {
    },
}
</script>

<style scoped>

</style>