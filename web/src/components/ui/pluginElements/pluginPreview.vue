<template>
    <section class="plugin-preview" aria-label="Preview">
        <header class="preview-head">
            <span class="preview-title"><i class="fas fa-eye mr-2" aria-hidden="true"></i>Preview</span>
            <span class="preview-summary">{{ summary }}</span>
        </header>

        <div v-if="shown.length" class="preview-body">
            <div v-for="entry in shown" :key="entry.server_id" class="preview-server">
                <div class="preview-server-name">
                    <i class="fas fa-server mr-2" aria-hidden="true"></i>
                    <span>{{ entry.name }}</span>
                    <span v-if="entry.change.length" class="preview-count">{{ pickedCount(entry) }} of {{ plural(entry.change.length, "change") }} picked</span>
                </div>
                <div v-if="!entry.change.length && !entry.unchanged.length && !entry.impossible.length" class="preview-empty">
                    Nothing found on this server.
                </div>
                <ul class="preview-items">
                    <li
                        v-for="item in entry.change"
                        :key="`c-${item.key}`"
                        :class="['preview-item', 'is-change', { 'is-unpicked': !picked(entry, item) }]"
                    >
                        <b-form-checkbox
                            :checked="picked(entry, item)"
                            @change="setPicked(entry, item, $event)"
                        >
                            <span class="item-label">{{ item.label }}</span>
                            <span v-if="item.flag" class="item-flag">{{ item.flag }}</span>
                        </b-form-checkbox>
                        <div v-if="item.detail" class="item-detail">{{ item.detail }}</div>
                        <div v-if="item.action" class="item-action">
                            <i class="fas fa-arrow-right mr-1" aria-hidden="true"></i>{{ picked(entry, item) ? item.action : "left as is" }}
                        </div>
                        <div v-else-if="!picked(entry, item)" class="item-action">left as is</div>
                    </li>
                    <li v-for="item in entry.unchanged" :key="`u-${item.key}`" class="preview-item is-unchanged">
                        <i class="fas fa-equals fa-fw mr-1" aria-hidden="true"></i>
                        <span class="item-label">{{ item.label }}</span>
                        <span v-if="item.detail" class="item-inline-detail">{{ item.detail }}</span>
                    </li>
                    <li v-for="item in entry.impossible" :key="`i-${item.key}`" class="preview-item is-impossible">
                        <i class="fas fa-ban fa-fw mr-1" aria-hidden="true"></i>
                        <span class="item-label">{{ item.label }}</span>
                        <span v-if="item.detail" class="item-inline-detail">{{ item.detail }}</span>
                    </li>
                </ul>
            </div>
        </div>

        <div v-if="collapsed.length" class="preview-section">
            <b-link class="preview-toggle" @click="showNothing = !showNothing">
                <i :class="['fas fa-fw mr-1', showNothing ? 'fa-caret-down' : 'fa-caret-right']" aria-hidden="true"></i>
                Nothing to change on {{ plural(collapsed.length, "server") }}
            </b-link>
            <ul v-if="showNothing" class="preview-nothing">
                <li v-for="entry in collapsed" :key="entry.server_id">
                    <span class="nothing-name">{{ entry.name }}</span>
                    <span class="nothing-text">{{ nothingText(entry) }}</span>
                    <ul v-if="entry.unchanged.length || entry.impossible.length" class="preview-items is-compact">
                        <li v-for="item in entry.unchanged" :key="`u-${item.key}`" class="preview-item is-unchanged">
                            <i class="fas fa-equals fa-fw mr-1" aria-hidden="true"></i>
                            <span class="item-label">{{ item.label }}</span>
                            <span v-if="item.detail" class="item-inline-detail">{{ item.detail }}</span>
                        </li>
                        <li v-for="item in entry.impossible" :key="`i-${item.key}`" class="preview-item is-impossible">
                            <i class="fas fa-ban fa-fw mr-1" aria-hidden="true"></i>
                            <span class="item-label">{{ item.label }}</span>
                            <span v-if="item.detail" class="item-inline-detail">{{ item.detail }}</span>
                        </li>
                    </ul>
                </li>
            </ul>
        </div>

        <div v-if="sections.failed.length" class="preview-section is-failed">
            <div class="failed-title">
                <i class="fas fa-triangle-exclamation mr-1" aria-hidden="true"></i>
                Could not be previewed on {{ plural(sections.failed.length, "server") }}: not run there
            </div>
            <ul class="preview-nothing">
                <li v-for="entry in sections.failed" :key="entry.server_id">
                    <span class="nothing-name">{{ entry.name }}</span>
                    <span class="nothing-text">{{ entry.error }}</span>
                </li>
            </ul>
        </div>
    </section>
</template>

<script>
import { groups, isPicked, nothingText, plural, targetIds, withPick } from "@/helpers/pluginPreview"

export default {
    name: "pluginPreview",
    props: {
        preview: {
            type: Object,
            required: true,
        },
        // Server id → the keys of the changes picked on it
        selection: {
            type: Object,
            required: true,
        },
    },
    data: function() {
        return {
            showNothing: false,
        }
    },
    computed: {
        sections() {
            return groups(this.preview)
        },
        total() {
            return (this.preview.servers || []).length
        },
        // One server is shown whole, whatever it holds: why nothing runs is the answer
        shown() {
            if (this.total === 1 && !this.sections.failed.length) {
                return this.preview.servers
            }
            return this.sections.changing
        },
        collapsed() {
            return this.total === 1 ? [] : this.sections.nothing
        },
        summary() {
            const targets = targetIds(this.preview, this.selection).length
            const { changing, nothing, failed } = this.sections
            if (this.total === 1) {
                if (failed.length) {
                    return "Could not be previewed"
                }
                if (!changing.length) {
                    return "Nothing to change on this server"
                }
                return targets ? "Runs on this server" : "Nothing picked: nothing runs"
            }
            const parts = [targets ? `Runs on ${targets} of ${plural(this.total, "server")}` : "Nothing picked: nothing runs"]
            if (nothing.length) {
                parts.push(`nothing to change on ${nothing.length}`)
            }
            if (failed.length) {
                parts.push(`not previewed on ${failed.length}`)
            }
            return parts.join(" · ")
        },
    },
    methods: {
        plural,
        nothingText,
        picked(entry, item) {
            return isPicked(this.selection, entry.server_id, item.key)
        },
        pickedCount(entry) {
            return entry.change.filter(item => this.picked(entry, item)).length
        },
        setPicked(entry, item, picked) {
            this.$emit("update:selection", withPick(this.selection, entry.server_id, item.key, picked))
        },
    },
}
</script>

<style scoped>
.plugin-preview {
    border: 1px solid #dee2e6;
    border-radius: 0.3rem;
    background-color: #fff;
    overflow: hidden;
}

.preview-head {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: 0.25rem 0.75rem;
    padding: 0.5rem 0.75rem;
    background-color: #f8f9fa;
    border-bottom: 1px solid #dee2e6;
}
.preview-title {
    font-weight: 600;
}
.preview-summary {
    font-size: 0.85rem;
    color: #6c757d;
}

.preview-body {
    max-height: 50vh;
    overflow-y: auto;
}

.preview-server {
    padding: 0.5rem 0.75rem;
}
.preview-server + .preview-server {
    border-top: 1px solid rgba(0, 0, 0, 0.075);
}
.preview-server-name {
    display: flex;
    align-items: center;
    font-weight: 600;
    margin-bottom: 0.25rem;
}
.preview-empty {
    padding-left: 1.4rem;
    font-size: 0.875rem;
    color: #6c757d;
}
.preview-server-name .fa-server {
    color: #6c757d;
    font-size: 0.8rem;
}
.preview-count {
    margin-left: auto;
    font-size: 0.75rem;
    font-weight: 400;
    color: #6c757d;
    font-variant-numeric: tabular-nums;
}

.preview-items {
    list-style: none;
    margin: 0;
    padding: 0 0 0 1.4rem;
}
.preview-items.is-compact {
    padding-left: 0.5rem;
    margin-top: 0.15rem;
}
.preview-item {
    padding: 0.15rem 0;
    font-size: 0.875rem;
}
.preview-item.is-change .item-label {
    font-weight: 500;
}
.preview-item.is-unpicked .item-label,
.preview-item.is-unpicked .item-detail {
    color: #6c757d;
}
.item-flag {
    display: inline-block;
    margin-left: 0.4rem;
    padding: 0.05rem 0.4rem;
    font-size: 0.7rem;
    font-weight: 600;
    color: #856404;
    background-color: #fff3cd;
    border: 1px solid #ffeeba;
    border-radius: 999px;
    vertical-align: 1px;
}
.item-detail {
    margin-left: 1.5rem;
    font-size: 0.8rem;
    color: #6c757d;
}
.item-action {
    margin-left: 1.5rem;
    font-size: 0.8rem;
    color: #0062cc;
}
.preview-item.is-unpicked .item-action {
    color: #6c757d;
    font-style: italic;
}
.preview-item.is-unchanged,
.preview-item.is-impossible {
    color: #6c757d;
}
.preview-item.is-impossible .fa-ban {
    color: #c82333;
}
.item-inline-detail {
    margin-left: 0.4rem;
    font-size: 0.8rem;
}
.item-inline-detail::before {
    content: "— ";
}

.preview-section {
    padding: 0.5rem 0.75rem;
    border-top: 1px solid #dee2e6;
    font-size: 0.875rem;
}
.preview-toggle {
    color: #495057;
}
.preview-section.is-failed {
    background-color: #fffbeb;
}
.failed-title {
    color: #856404;
    font-weight: 600;
}
.preview-nothing {
    list-style: none;
    margin: 0.35rem 0 0;
    padding-left: 1.4rem;
}
.preview-nothing > li + li {
    margin-top: 0.2rem;
}
.nothing-name {
    font-weight: 600;
    margin-right: 0.4rem;
}
.nothing-text {
    color: #6c757d;
    font-size: 0.8rem;
    overflow-wrap: anywhere;
}
</style>
