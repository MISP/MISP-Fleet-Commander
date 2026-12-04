<template>
    <span :class="['level-pill', `level-pill-${level}`]">
        <i :class="['fas', icon]" aria-hidden="true"></i>{{ label }}
    </span>
</template>

<script>
import { LEVEL_LABEL } from "../map/mapModel"
import { LEVEL_ICON } from "./panelHelpers"

export default {
    name: "PanelLevelPill",
    props: {
        level: {
            type: String,
            default: "unknown",
        },
        disabled: {
            type: Boolean,
            default: false,
        },
    },
    computed: {
        key() {
            return this.disabled ? "disabled" : this.level
        },
        icon() {
            return LEVEL_ICON[this.key] || LEVEL_ICON.unknown
        },
        label() {
            return this.disabled ? "Disabled" : (LEVEL_LABEL[this.level] || this.level)
        },
    },
}
</script>

<style scoped>
.level-pill {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    font-size: 0.75rem;
    font-weight: 600;
    padding: 1px 8px;
    border-radius: 10px;
    line-height: 1.6;
    white-space: nowrap;
}
.level-pill-ok { color: #2c649d; background: #e8f0f8; }
.level-pill-degraded { color: #8a5a00; background: #fff3d6; }
.level-pill-broken { color: var(--health-critical-ink, #842029); background: var(--health-critical-tint, #fbe9eb); }
.level-pill-unknown,
.level-pill-disabled { color: #616263; background: #eef0f1; }
</style>
