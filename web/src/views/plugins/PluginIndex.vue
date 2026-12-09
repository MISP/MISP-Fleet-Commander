<template>
    <div>
        <div class="d-flex align-items-center pb-1">
            <h4 class="d-flex align-items-center">
                <span class="panel-icon"><i class="fas fa-plug" aria-hidden="true"></i></span>
                Plugins
            </h4>
            <span
                v-if="plugins.length"
                class="ml-auto mb-2 on-count"
                v-b-tooltip.hover
                title="Plugins are turned on per account: other users pick their own"
            >
                <b>{{ enabledCount }}</b> of {{ plugins.length }} on
            </span>
            <b-button
                size="sm" variant="link"
                :class="['mb-2 text-secondary', plugins.length ? 'ml-1' : 'ml-auto']"
                title="Reload the plugin list"
                :disabled="refreshInProgress"
                @click="refreshPlugins"
            >
                <i :class="['fas fa-sync-alt', { 'fa-spin': refreshInProgress }]" aria-hidden="true"></i>
                <span class="sr-only">Reload the plugin list</span>
            </b-button>
        </div>

        <b-card v-if="!plugins.length && refreshInProgress" no-body class="plugin-card">
            <div class="p-4 text-center text-muted">
                <b-spinner small class="mr-2"></b-spinner>Loading plugins…
            </div>
        </b-card>
        <b-alert v-else-if="!plugins.length" show variant="light" class="border">
            No plugin is installed.
        </b-alert>

        <b-card v-else no-body class="plugin-card">
            <section v-for="group in groups" :key="group.name" :aria-label="group.name">
                <div class="plugin-group">
                    <span>{{ group.name }}</span>
                    <span class="ml-auto plugin-group-count">{{ group.on }} / {{ group.plugins.length }}</span>
                </div>
                <div
                    v-for="plugin in group.plugins"
                    :key="plugin.id"
                    :ref="`plugin-${plugin.id}`"
                    :class="['plugin-row', { 'is-on': isOn(plugin), 'is-highlighted': highlightedId === plugin.id }]"
                >
                    <span class="plugin-icon" aria-hidden="true">
                        <i :class="[plugin.icon || 'fas fa-puzzle-piece', 'fa-fw']"></i>
                    </span>
                    <div class="plugin-text">
                        <div class="plugin-title">
                            <label :for="switchId(plugin)" class="plugin-name">{{ plugin.name }}</label>
                            <span
                                v-for="use in usesOf(plugin)"
                                :key="use.key"
                                class="plugin-use"
                                v-b-tooltip.hover
                                :title="use.help"
                            >
                                <i :class="[use.icon, 'mr-1']" aria-hidden="true"></i>{{ use.label }}
                            </span>
                        </div>
                        <div v-if="plugin.description" class="plugin-description" :title="plugin.description">
                            {{ plugin.description }}
                        </div>
                    </div>
                    <div class="plugin-switch">
                        <b-spinner v-if="pending[plugin.id]" small variant="secondary" label="Saving"></b-spinner>
                        <b-form-checkbox
                            switch
                            :id="switchId(plugin)"
                            :checked="isOn(plugin)"
                            :disabled="!!pending[plugin.id]"
                            @change="setPlugin(plugin, $event)"
                        >
                            <span class="sr-only">{{ plugin.name }}</span>
                        </b-form-checkbox>
                    </div>
                </div>
            </section>
        </b-card>
    </div>
</template>

<script>
import { mapGetters } from "vuex"

// Groups listed first, in this order; any other group follows, `Other` last
const GROUP_ORDER = ["Server state", "Libraries", "Users & organisations", "Synchronisation"]

// What a plugin adds to the app, in the words of the pages it adds to
const USES = [
    { key: "index", label: "Server list", icon: "fas fa-table-list", help: "Adds a column to the server list" },
    { key: "view", label: "Server page", icon: "fas fa-server", help: "Adds a line to the summary of each server's page" },
    { key: "action", label: "Action", icon: "fas fa-play", help: "Runs from a server's Plugins tab, or on several servers from the server list (Selection › Batch Plugin Action)" },
    { key: "quickAction", label: "Quick action", icon: "fas fa-bolt", help: "One-click button on each server's page and in the server list menus" },
    { key: "notifications", label: "Notifications", icon: "fas fa-bell", help: "Adds entries to the Notifications board of each server's page" },
]

function groupRank(name) {
    const index = GROUP_ORDER.indexOf(name)
    if (index >= 0) {
        return index
    }
    return name === "Other" ? GROUP_ORDER.length + 1 : GROUP_ORDER.length
}

export default {
    name: "PluginIndex",
    data: function () {
        return {
            refreshInProgress: false,
            // Switch state shown while its request runs, by plugin id
            overrides: {},
            pending: {},
            highlightedId: null,
        }
    },
    computed: {
        ...mapGetters({
            getLoggedUserSettingByName: "userSettings/getLoggedUserSettingsByName",
            plugins: "plugins/allPlugins",
        }),
        enabledIds() {
            if (this.getLoggedUserSettingByName && this.getLoggedUserSettingByName["Plugins.enabled_plugins"]) {
                return this.getLoggedUserSettingByName["Plugins.enabled_plugins"]
            }
            return []
        },
        enabledCount() {
            return this.plugins.filter(plugin => this.isOn(plugin)).length
        },
        groups() {
            const byName = {}
            this.plugins.forEach(plugin => {
                const name = plugin.category || "Other"
                byName[name] = byName[name] || []
                byName[name].push(plugin)
            })
            return Object.keys(byName)
                .sort((a, b) => groupRank(a) - groupRank(b) || a.localeCompare(b))
                .map(name => {
                    const plugins = byName[name].slice().sort((a, b) => a.name.localeCompare(b.name))
                    return { name, plugins, on: plugins.filter(plugin => this.isOn(plugin)).length }
                })
        },
        requestedId() {
            return this.$route.query.plugin || null
        },
    },
    methods: {
        isOn(plugin) {
            if (plugin.id in this.overrides) {
                return this.overrides[plugin.id]
            }
            return this.enabledIds.includes(plugin.id)
        },
        usesOf(plugin) {
            const features = plugin.features || {}
            return USES.filter(use => features[use.key])
        },
        switchId(plugin) {
            return `plugin-switch-${plugin.id}`
        },
        refreshPlugins() {
            this.refreshInProgress = true
            return this.$store.dispatch("plugins/getPlugins", { use_cache: false })
                .catch((error) => {
                    this.$bvToast.toast(error, {
                        title: "Could not fetch plugin list",
                        variant: "danger",
                    })
                })
                .finally(() => {
                    this.refreshInProgress = false
                })
        },
        setPlugin(plugin, on) {
            // The endpoint flips the plugin: never send a second flip while one runs
            if (this.pending[plugin.id] || this.isOn(plugin) === on) {
                return
            }
            this.$set(this.overrides, plugin.id, on)
            this.$set(this.pending, plugin.id, true)
            this.$store.dispatch("userSettings/togglePlugin", plugin.id)
                .then(() => this.$store.dispatch("userSettings/getUserSettings"))
                .catch(error => {
                    this.$bvToast.toast(error, {
                        title: `Could not turn ${on ? "on" : "off"} ${plugin.name}`,
                        variant: "danger",
                    })
                })
                .finally(() => {
                    this.$delete(this.overrides, plugin.id)
                    this.$delete(this.pending, plugin.id)
                })
        },
        showRequested() {
            const id = this.requestedId
            if (!id || !this.plugins.some(plugin => plugin.id === id)) {
                return
            }
            this.$nextTick(() => {
                const row = (this.$refs[`plugin-${id}`] || [])[0]
                if (row) {
                    row.scrollIntoView({ block: "center", behavior: "smooth" })
                }
                this.highlightedId = id
                clearTimeout(this.highlightTimer)
                this.highlightTimer = setTimeout(() => { this.highlightedId = null }, 2600)
            })
        },
    },
    watch: {
        requestedId() {
            this.showRequested()
        },
    },
    mounted() {
        this.refreshPlugins().then(this.showRequested)
    },
    beforeDestroy() {
        clearTimeout(this.highlightTimer)
    },
}
</script>

<style scoped>
.panel-icon {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 32px;
    height: 32px;
    margin-right: 0.35rem;
    color: #6c757d;
}
.on-count {
    font-size: 0.85rem;
    color: #6c757d;
    cursor: default;
}
.on-count b {
    color: #212529;
}

.plugin-card {
    overflow: hidden;
}

.plugin-group {
    display: flex;
    align-items: center;
    padding: 0.35rem 0.9rem;
    font-size: 0.7rem;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: #6c757d;
    background-color: #f8f9fa;
    border-bottom: 1px solid rgba(0, 0, 0, 0.075);
}
section + section .plugin-group {
    border-top: 1px solid rgba(0, 0, 0, 0.075);
}
.plugin-group-count {
    font-weight: 600;
    letter-spacing: 0;
    font-variant-numeric: tabular-nums;
}

.plugin-row {
    display: flex;
    align-items: center;
    gap: 0.75rem;
    padding: 0.45rem 0.9rem 0.45rem 0.75rem;
    border-left: 3px solid transparent;
    transition: background-color 0.15s ease-in-out, border-color 0.15s ease-in-out;
}
.plugin-row + .plugin-row {
    border-top: 1px solid rgba(0, 0, 0, 0.05);
}
.plugin-row:hover {
    background-color: rgba(0, 0, 0, 0.015);
}
.plugin-row.is-on {
    border-left-color: var(--primary);
}
.plugin-row.is-highlighted {
    animation: plugin-flash 2.6s ease-out;
}
@keyframes plugin-flash {
    0%, 45% { background-color: #fff3cd; }
    100% { background-color: transparent; }
}

.plugin-icon {
    flex-shrink: 0;
    display: flex;
    align-items: center;
    justify-content: center;
    width: 2rem;
    height: 2rem;
    border-radius: 0.4rem;
    background-color: #f1f3f5;
    color: #868e96;
    transition: background-color 0.15s ease-in-out, color 0.15s ease-in-out;
}
.plugin-row.is-on .plugin-icon {
    background-color: rgba(0, 123, 255, 0.1);
    color: var(--primary);
}

.plugin-text {
    flex: 1 1 auto;
    min-width: 0;
}
.plugin-title {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.25rem 0.35rem;
}
.plugin-name {
    margin: 0 0.25rem 0 0;
    font-weight: 600;
    color: #495057;
    cursor: pointer;
}
.plugin-row.is-on .plugin-name {
    color: #212529;
}
.plugin-use {
    display: inline-flex;
    align-items: center;
    padding: 0.15rem 0.45rem;
    font-size: 0.7rem;
    line-height: 1.2;
    white-space: nowrap;
    color: #6c757d;
    background-color: #fff;
    border: 1px solid #dee2e6;
    border-radius: 999px;
    cursor: default;
}
.plugin-use i {
    font-size: 0.65rem;
    opacity: 0.8;
}
.plugin-description {
    margin-top: 0.1rem;
    font-size: 0.8rem;
    line-height: 1.35;
    color: #6c757d;
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
}

.plugin-switch {
    flex-shrink: 0;
    display: flex;
    align-items: center;
    gap: 0.5rem;
}
.plugin-switch .custom-switch {
    margin-right: -0.5rem;
}

@media (prefers-reduced-motion: reduce) {
    .plugin-row.is-highlighted {
        animation: none;
        background-color: #fff3cd;
    }
}
</style>
