<template>
    <section class="overview" aria-label="Fleet overview">
        <div class="tiles">
            <div class="tile"><b>{{ stats.counts.managed }}</b><span>servers</span></div>
            <div class="tile"><b>{{ stats.counts.external }}</b><span>external</span></div>
            <div class="tile"><b>{{ stats.counts.sync_org }}</b><span>sync orgs</span></div>
            <div class="tile"><b>{{ stats.counts.other_fleet }}</b><span>other fleet</span></div>
        </div>

        <div class="block">
            <div class="block-head">
                Flows <span class="muted">{{ stats.flows.total }} {{ stats.flows.total === 1 ? "direction" : "directions" }} carrying events</span>
            </div>
            <div class="bar" role="img" aria-label="Flow health">
                <i
                    v-for="level in levels"
                    v-show="stats.flows[level] > 0"
                    :key="level"
                    :class="`bar-${level}`"
                    :style="{ flex: stats.flows[level] }"
                    :title="`${stats.flows[level]} ${labels[level].toLowerCase()}`"
                ></i>
            </div>
            <div class="bar-key">
                <span v-for="level in levels" :key="level">
                    <i :class="['dot', `dot-${level}`]"></i><b>{{ stats.flows[level] }}</b> {{ labels[level].toLowerCase() }}
                </span>
            </div>
        </div>

        <div class="block block-flat">
            <div class="kv">
                <span><i class="fas fa-ban text-broken" aria-hidden="true"></i> Won't forward</span>
                <b>{{ stats.rings.wont_forward }}</b>
            </div>
            <div class="kv">
                <span><i class="fas fa-clock text-degraded" aria-hidden="true"></i> Config may be outdated</span>
                <b>{{ stats.rings.config_outdated }}</b>
            </div>
            <div class="kv">
                <span><i class="far fa-clock" aria-hidden="true"></i> Oldest snapshot</span>
                <b>{{ oldest }}</b>
            </div>
        </div>
    </section>
</template>

<script>
import { LEVEL_LABEL, summary } from "../map/mapModel"
import { agoLabel } from "@/helpers/linkHealth"

export default {
    name: "PanelOverviewSection",
    props: {
        topology: {
            type: Object,
            required: true,
        },
    },
    data() {
        return {
            levels: ["ok", "degraded", "unknown", "broken"],
            labels: LEVEL_LABEL,
        }
    },
    computed: {
        stats() {
            return summary(this.topology)
        },
        oldest() {
            if (this.stats.oldestSnapshot === null) {
                return "unknown"
            }
            return agoLabel(this.stats.oldestSnapshot, Date.now()).replace(/ ago$/, "")
        },
    },
}
</script>

<style scoped>
.overview { font-size: 0.875rem; color: #212529; border-bottom: 8px solid #f4f5f7; }
.tiles { display: grid; grid-template-columns: repeat(4, 1fr); border-bottom: 1px solid var(--health-rule, #e3e6ea); }
.tile { padding: 12px 8px; text-align: center; border-right: 1px solid var(--health-rule, #e3e6ea); min-width: 0; }
.tile:last-child { border-right: 0; }
.tile b { display: block; font-size: 1.25rem; font-weight: 600; line-height: 1.2; color: #29235c; font-variant-numeric: tabular-nums; }
.tile span { font-size: 0.6875rem; color: #6c757d; text-transform: uppercase; letter-spacing: .04em; white-space: nowrap; }
.block { padding: 12px 16px; border-bottom: 1px solid var(--health-rule, #e3e6ea); }
.block:last-child { border-bottom: 0; }
.block-flat { padding-top: 8px; padding-bottom: 8px; }
.block-head { font-size: 0.6875rem; text-transform: uppercase; letter-spacing: .05em; font-weight: 600; color: #6c757d; margin-bottom: 8px; display: flex; justify-content: space-between; align-items: baseline; }
.muted { text-transform: none; letter-spacing: 0; font-weight: 400; }
.bar { display: flex; height: 8px; border-radius: 4px; overflow: hidden; gap: 2px; background: #eef1f5; }
.bar i { display: block; min-width: 4px; }
.bar-ok { background: #2c649d; opacity: .55; }
.bar-degraded { background: #e09a00; }
.bar-unknown { background: #9d9d9c; }
.bar-broken { background: #dc3545; }
.bar-key { display: flex; flex-wrap: wrap; gap: 4px 12px; margin-top: 8px; font-size: 0.75rem; color: #495057; }
.bar-key span { display: inline-flex; align-items: center; gap: 4px; }
.bar-key b { font-variant-numeric: tabular-nums; }
.dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; }
.dot-ok { background: #2c649d; opacity: .6; }
.dot-degraded { background: #e09a00; }
.dot-broken { background: #dc3545; }
.dot-unknown { background: #fff; border: 1.5px dashed #9d9d9c; }
.kv { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 4px 0; min-height: 28px; font-size: 0.8125rem; }
.kv > span { color: #6c757d; }
.kv > b { font-weight: 500; }
.text-broken { color: #dc3545; }
.text-degraded { color: #e09a00; }
</style>
