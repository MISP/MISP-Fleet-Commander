<template>
    <Layout name="LayoutStretch">
        <!-- Another fleet is another network: the Strategic View is built again rather than patched. As text: a link
             names the fleet by number, the URL by text, and the same fleet must not count as another -->
        <router-view :key="String($route.params.fleet_id)"></router-view>
    </Layout>
</template>

<script>
import Layout from "@/components/layout/Layout.vue"

export default {
    name: "layoutWrapperStretch",
    components: {
        Layout
    }
}
</script>
