<template>
    <div :class="['plugins-off', { 'is-inline': inline }]">
        <i class="fas fa-plug mr-2" aria-hidden="true"></i>
        <span>
            {{ text }}
            <router-link :to="{ name: 'home' }" class="plugins-off-link" @click.native="$emit('navigate')">Turn plugins on</router-link>
            from the home page.
        </span>
    </div>
</template>

<script>
// Where plugins of a kind would show and none is on: says so, and where to turn them on
export default {
    name: "PluginsOffHint",
    props: {
        text: {
            type: String,
            required: true,
        },
        // A line among other content, rather than a block of its own
        inline: {
            type: Boolean,
            default: false,
        },
    },
}
</script>

<style scoped>
.plugins-off {
    display: flex;
    align-items: baseline;
    padding: 1.25rem 1rem;
    font-size: 0.875rem;
    color: #6c757d;
}
.plugins-off.is-inline {
    display: inline-flex;
    padding: 0;
    font-size: 0.8rem;
}
.plugins-off .fa-plug {
    color: #adb5bd;
}
.plugins-off-link {
    font-weight: 500;
}
</style>
