<template>
<Layout name="LayoutStretch" class="position-relative h-100">
    <div class="sv-page">
        <section class="sv-canvas" aria-label="Data-flow map">
            <FleetMap
                v-if="topology && layoutLoaded && hasServers"
                ref="map"
                :key="mapKey"
                :topology="topology"
                :positions="savedPositions"
                :selected-id="selectedId"
                :focus="mapFocus"
                :overlay="connectOverlay || flowView || traceView || boundaryView || orgView"
                :hull-label="hullLabel"
                :insets="insets"
                :connecting="connect.mode"
                :connect-ends="connectEnds"
                @select="selectFromMap"
                @positions="queuePositions"
                @ready="onMapReady"
                @connect="onMapConnect"
                @connect-escape="escapeConnect"
            ></FleetMap>

            <div v-if="loading && !topology" class="sv-state" role="status">
                <i class="fas fa-circle-notch fa-spin mr-2" aria-hidden="true"></i>Loading the map…
            </div>
            <div v-else-if="loadError && !topology" class="sv-state sv-state-error" role="alert">
                <div class="sv-state-title">The map could not be loaded</div>
                <div class="sv-state-text">{{ loadError }}</div>
                <b-button size="sm" variant="outline-secondary" class="mt-2" @click="load()">Try again</b-button>
            </div>
            <div v-else-if="topology && !hasServers" class="sv-state">
                <div class="sv-state-title">This fleet has no servers yet</div>
                <div class="sv-state-text">Add servers to the fleet: the map shows how data flows between them.</div>
                <b-button size="sm" variant="primary" class="mt-2" :to="{ name: 'fleet.view' }">Go to the servers</b-button>
            </div>

            <div class="sv-bar">
                <div class="sv-lenses" role="tablist" aria-label="Lens">
                    <button
                        v-for="entry in lenses"
                        :key="entry.value"
                        type="button"
                        :class="['sv-lens', { active: lens === entry.value }]"
                        role="tab"
                        :aria-selected="lens === entry.value ? 'true' : 'false'"
                        :title="entry.title"
                        @click="setLens(entry.value)"
                    >
                        <i :class="entry.icon" aria-hidden="true"></i> {{ entry.label }}
                    </button>
                </div>
                <div class="sv-bar-right">
                    <div class="sv-search" @keydown.down.prevent="moveSearch(1)" @keydown.up.prevent="moveSearch(-1)">
                        <i class="fas fa-search sv-search-icon" aria-hidden="true"></i>
                        <input
                            ref="searchInput"
                            v-model="searchQuery"
                            type="search"
                            class="form-control form-control-sm"
                            placeholder="Find a server…"
                            aria-label="Find a server on the map"
                            :disabled="!mapReady"
                            @keydown.enter.prevent="pickSearch(searchIndex)"
                            @keydown.esc.stop="searchQuery = ''"
                            @blur="closeSearchSoon"
                            @focus="searchOpen = true"
                        >
                        <ul v-if="searchOpen && searchResults.length" class="sv-search-results" role="listbox">
                            <li
                                v-for="(node, i) in searchResults"
                                :key="node.key"
                                role="option"
                                :aria-selected="i === searchIndex"
                                :class="{ active: i === searchIndex }"
                                @mousedown.prevent="pickSearch(i)"
                                @mouseenter="searchIndex = i"
                            >
                                <span class="sv-search-label">{{ node.label }}</span>
                                <span class="sv-search-kind">{{ kindLabel(node) }}</span>
                            </li>
                        </ul>
                        <div v-else-if="searchOpen && searchQuery.trim()" class="sv-search-results sv-search-none">No server matches</div>
                    </div>
                    <b-button
                        size="sm"
                        :variant="connect.mode ? 'primary' : 'outline-primary'"
                        :pressed="connect.mode"
                        :disabled="!mapReady || connectRunning"
                        class="text-nowrap"
                        title="Set up sync between two servers you manage: draw the link on the map"
                        @click="toggleConnectMode"
                    >
                        <i class="fas fa-plug mr-1" aria-hidden="true"></i>Connect servers
                    </b-button>
                    <b-button
                        size="sm"
                        :variant="linkTestInProgress ? 'secondary' : 'primary'"
                        :disabled="linkTestInProgress || !hasServers"
                        class="text-nowrap"
                        title="Test every sync link of the fleet's servers"
                        @click="fleetLinkTest"
                    >
                        <span v-if="linkTestInProgress"><i class="fas fa-circle-notch fa-spin mr-1" aria-hidden="true"></i>Testing links<span v-if="linkTestRunning > 1"> ({{ linkTestRunning }})</span></span>
                        <span v-else><i class="fas fa-link mr-1" aria-hidden="true"></i>Test all links</span>
                    </b-button>
                    <b-button
                        size="sm"
                        variant="outline-secondary"
                        class="text-nowrap"
                        :disabled="!mapReady"
                        title="Lay the whole map out again (replaces the saved positions)"
                        @click="rearrange"
                    >
                        <i class="fas fa-magic mr-1" aria-hidden="true"></i>Re-arrange
                    </b-button>
                </div>
            </div>

            <transition name="sv-hint-fade">
                <div v-if="mapReady && connectHint" class="sv-hint" role="status">
                    <i class="fas fa-plug sv-hint-icon" aria-hidden="true"></i>
                    <span>{{ connectHint }}</span>
                    <kbd>Esc</kbd>
                    <button v-if="connect.mode" type="button" class="sv-hint-stop" @click="stopConnectMode">Stop</button>
                </div>
            </transition>

            <div v-if="mapReady" class="sv-zoom" role="group" aria-label="Zoom">
                <button type="button" title="Zoom in" aria-label="Zoom in" @click="$refs.map.zoomBy(1.3)"><i class="fas fa-plus" aria-hidden="true"></i></button>
                <button type="button" title="Zoom out" aria-label="Zoom out" @click="$refs.map.zoomBy(1 / 1.3)"><i class="fas fa-minus" aria-hidden="true"></i></button>
                <button type="button" title="Fit the map" aria-label="Fit the map" @click="$refs.map.fit(true)"><i class="fas fa-expand" aria-hidden="true"></i></button>
            </div>

            <MapLegend v-if="mapReady" class="sv-legend" :lens="legendLens"></MapLegend>
        </section>

        <aside class="sv-column" aria-label="Details">
            <header class="sv-column-head">
                <div class="sv-column-title">
                    <span class="sv-fleet-name">{{ selectedFleet ? selectedFleet.name : "" }}</span>
                    <span :class="['sv-live', wsConnected ? 'on' : 'off']" :title="wsConnected ? 'The map updates by itself' : 'Not connected: reload to see changes'">
                        <span class="sv-live-dot" aria-hidden="true"></span>{{ wsConnected ? "live" : "offline" }}
                    </span>
                </div>
                <div class="sv-column-sub">
                    <span v-if="latestSnapshot">Stored data, latest refresh <span :title="latestSnapshotTitle">{{ latestSnapshotAgo }}</span></span>
                    <span v-else-if="topology">No server data stored yet</span>
                    <span
                        v-if="reloading || mapPending"
                        class="sv-reloading"
                        :title="mapPending ? 'Recent changes are being worked in: the map updates in a moment' : ''"
                    ><i class="fas fa-circle-notch fa-spin" aria-hidden="true"></i> updating</span>
                </div>
            </header>
            <transition :name="columnTransition" mode="out-in">
                <div v-if="!topology && loading" key="loading" class="sv-column-body" role="status" aria-label="Loading">
                    <div class="sv-skeleton" aria-hidden="true">
                        <span class="w-40"></span>
                        <span class="w-90"></span>
                        <span class="w-70"></span>
                        <span class="sv-skeleton-block"></span>
                        <span class="w-50"></span>
                        <span class="w-80"></span>
                        <span class="w-60"></span>
                    </div>
                </div>
                <div v-else-if="topology && !hasServers" key="empty" class="sv-column-body">
                    <p class="sv-column-note">No servers in this fleet yet. Once it has some, this column sums up how data flows between them, what crosses the edge of what you manage, and what doesn't get through.</p>
                </div>
                <div v-else-if="connect.open" key="connect" class="sv-column-body">
                    <button v-if="!connectRunning" type="button" class="sv-back" @click="closeConnect">
                        <i class="fas fa-arrow-left" aria-hidden="true"></i> {{ backLabel }}
                        <kbd class="sv-back-key">Esc</kbd>
                    </button>
                    <ConnectPanel
                        ref="connectPanel"
                        :topology="topology"
                        :index="index"
                        :ends="connectEnds"
                        :form="connect.form"
                        :plan="connect.plan"
                        :planning="connect.planning"
                        :plan-error="connect.planError"
                        :starting="connect.starting"
                        :start-error="connect.startError"
                        :job="connectJob"
                        :phase="connectPhase"
                        @change="setConnectForm"
                        @start="startSetup"
                        @close="closeConnect"
                        @again="openConnect(connect.form.source, connect.form.target)"
                        @undo="askUndo"
                        @open-link="openSetupLink"
                        @open-mechanism="openAlreadyLinked"
                        @show-organisation="showOrganisation"
                        @locate="locate"
                    ></ConnectPanel>
                </div>
                <div v-else-if="!selectedId && lens === 'flow'" key="flow" ref="overviewScroll" class="sv-column-body" @scroll.passive="overviewScroll = $event.target.scrollTop">
                    <div v-if="topology" class="sv-flow-kinds" role="radiogroup" aria-label="What to trace">
                        <button
                            v-for="kind in flowKinds"
                            :key="kind.value"
                            type="button"
                            role="radio"
                            :aria-checked="flowKind === kind.value ? 'true' : 'false'"
                            :class="['sv-flow-kind', { active: flowKind === kind.value }]"
                            :title="kind.title"
                            @click="setFlowKind(kind.value)"
                        ><i :class="kind.icon" aria-hidden="true"></i> {{ kind.label }}</button>
                    </div>
                    <template v-if="topology && flowKind === 'real'">
                        <TraceForm
                            :job="traceJob"
                            :starting="traceStarting"
                            :cancelling="traceCancelling"
                            :error="traceError"
                            @trace="startTrace"
                            @cancel="cancelTrace"
                            @open="openTrace"
                        ></TraceForm>
                        <TraceResult
                            v-if="traceView"
                            :topology="topology"
                            :view="traceView"
                            :answers="traceAnswers"
                            :origin="traceOrigin"
                            :job="traceJob"
                            :predicting="tracePredicting"
                            :prediction-error="tracePredictionError"
                            @select="selectFromPanel"
                            @pick-origin="pickTraceOrigin"
                            @switch-fleet="switchFleet"
                        ></TraceResult>
                    </template>
                    <template v-else-if="topology && flowQuery">
                        <FlowForm
                            :topology="topology"
                            :query="flowQuery"
                            :loading="flowLoading"
                            :error="flowError"
                            @change="setFlowQuery"
                        ></FlowForm>
                        <FlowResult
                            v-if="flowView"
                            :topology="topology"
                            :view="flowView"
                            :query="flowQuery"
                            :loading="flowLoading"
                            @select="selectFromPanel"
                            @switch-fleet="switchFleet"
                            @mode="setFlowMode"
                        ></FlowResult>
                    </template>
                    <p v-else-if="topology" class="sv-column-note">The fleet has no server to trace an event from.</p>
                </div>
                <div v-else-if="!selectedId && lens === 'boundary'" key="boundary" ref="overviewScroll" class="sv-column-body" @scroll.passive="overviewScroll = $event.target.scrollTop">
                    <BoundarySummary
                        v-if="topology"
                        :topology="topology"
                        :view="boundaryView"
                        :filter="boundaryFilter"
                        :loading="boundaryLoading"
                        :error="boundaryError"
                        @filter="setBoundaryFilter"
                        @select="selectFromPanel"
                        @switch-fleet="switchFleet"
                    ></BoundarySummary>
                </div>
                <div
                    v-else-if="!selectedId && lens === 'organisations'"
                    :key="orgView && orgView.picked ? 'org-conflict' : 'organisations'"
                    ref="overviewScroll"
                    class="sv-column-body"
                    @scroll.passive="overviewScroll = $event.target.scrollTop"
                >
                    <OrgConflict
                        v-if="topology && orgView && orgView.picked"
                        :key="orgView.picked.id"
                        :topology="topology"
                        :conflict="orgView.picked"
                        @pick="pickConflict"
                        @select="selectFromPanel"
                    ></OrgConflict>
                    <OrgSummary
                        v-else-if="topology"
                        :topology="topology"
                        :view="orgView"
                        :filter="orgFilter"
                        :loading="orgLoading"
                        :error="orgError"
                        @filter="setOrgFilter"
                        @pick="pickConflict"
                        @select="selectFromPanel"
                    ></OrgSummary>
                </div>
                <div v-else-if="!selectedId" key="overview" ref="overviewScroll" class="sv-column-body" @scroll.passive="overviewScroll = $event.target.scrollTop">
                    <template v-if="topology">
                        <OverviewSection :topology="topology"></OverviewSection>
                        <FindingsSection :topology="topology" :active-id="findingId" @focus="focusFinding" @trace="traceQuery"></FindingsSection>
                    </template>
                </div>
                <div v-else key="selection" class="sv-column-body">
                    <button type="button" class="sv-back" @click="clearSelection">
                        <i class="fas fa-arrow-left" aria-hidden="true"></i> {{ backLabel }}
                        <kbd class="sv-back-key">Esc</kbd>
                    </button>
                    <BoundarySelection
                        v-if="lens === 'boundary' && boundaryView"
                        :key="`boundary:${selectedId}`"
                        :topology="topology"
                        :view="boundaryView"
                        :selected-id="selectedId"
                        @select="selectFromPanel"
                        @trace="traceFrom"
                    ></BoundarySelection>
                    <OrgSelection
                        v-if="lens === 'organisations' && orgView"
                        :key="`org:${selectedId}`"
                        :topology="topology"
                        :view="orgView"
                        :selected-id="selectedId"
                        @pick="pickConflict"
                        @select="selectFromPanel"
                    ></OrgSelection>
                    <TraceSelection
                        v-if="traceView && selectedNode"
                        :key="`trace:${selectedId}`"
                        :topology="topology"
                        :view="traceView"
                        :selected-id="selectedId"
                        @select="selectFromPanel"
                    ></TraceSelection>
                    <FlowSelection
                        v-if="traceView && traceView.flow && selectedEdge"
                        :key="`trace-flow:${selectedId}`"
                        :topology="topology"
                        :view="traceView.flow"
                        :result="traceHealth"
                        :query="traceFlowQuery"
                        :selected-id="selectedId"
                        @select="selectFromPanel"
                    ></FlowSelection>
                    <FlowSelection
                        v-if="lens === 'flow' && flowView"
                        :key="`flow:${selectedId}`"
                        :topology="topology"
                        :view="flowView"
                        :result="flowResult"
                        :query="flowQuery"
                        :selected-id="selectedId"
                        @select="selectFromPanel"
                    ></FlowSelection>
                    <LinkPanel
                        v-if="selectedEdge"
                        :key="selectedId"
                        :topology="topology"
                        :edge-id="selectedId"
                        :focus-mechanism="focusMechanism"
                        :highlighted-findings="impactFindings"
                        @select="selectFromPanel"
                        @locate="locate"
                        @highlight="highlightImpact"
                        @remove="askRemove"
                    ></LinkPanel>
                    <NodePanel
                        v-else-if="selectedNode"
                        :key="selectedId"
                        :topology="topology"
                        :node-key="selectedId"
                        :traceable="lens !== 'flow' || flowKind === 'real' || !flowQuery || flowQuery.source !== selectedId"
                        :highlighted-findings="impactFindings"
                        @select="selectFromPanel"
                        @locate="locate"
                        @highlight="highlightImpact"
                        @switch-fleet="switchFleet"
                        @trace="traceFrom"
                        @connect="connectFrom"
                    ></NodePanel>
                </div>
            </transition>
        </aside>
        <!-- Inside the page's root: Layout renders its slot's first element only -->
        <RemoveLinkModal v-if="index" :removal="removal" :index="index" @close="closeRemoval" @confirm="confirmRemoval"></RemoveLinkModal>
    </div>
</Layout>
</template>

<script>
import { mapGetters, mapState } from "vuex"
import moment from "moment"
import Layout from "@/components/layout/Layout.vue"
import { websocketMixin } from "@/helpers/websocketMixin"
import { agoLabel } from "@/helpers/linkHealth"
import topologyApi from "@/api/topology"
import FleetMap from "@/views/strategicView/map/FleetMap.vue"
import { KIND_LABEL, allFindings, edgeImpact, edgeOfLink, findingFocus, findingsFocus, indexTopology, searchNodes, serverImpact } from "@/views/strategicView/map/mapModel"
import { analyseFlow, apiQuery, defaultSource, emptyQuery, flowFocus, pathTo, queryReady, restoreQuery, withSource } from "@/views/strategicView/map/flowModel"
import { FILTERS as BOUNDARY_FILTERS, analyseBoundary, boundaryFocus, selectionFocus } from "@/views/strategicView/map/boundaryModel"
import { TRACE_KEY, analyseTrace, jobFinished, traceAnswers, traceFocus, traceOrigin, tracePath, traceQuery as traceFlowBody } from "@/views/strategicView/map/traceModel"
import { FILTERS as ORG_FILTERS, analyseOrganisations, orgFocus, orgSelectionFocus } from "@/views/strategicView/map/orgModel"
import OverviewSection from "@/views/strategicView/panels/OverviewSection.vue"
import BoundarySummary from "@/views/strategicView/panels/BoundarySummary.vue"
import BoundarySelection from "@/views/strategicView/panels/BoundarySelection.vue"
import FlowForm from "@/views/strategicView/panels/FlowForm.vue"
import FlowResult from "@/views/strategicView/panels/FlowResult.vue"
import FlowSelection from "@/views/strategicView/panels/FlowSelection.vue"
import FindingsSection from "@/views/strategicView/panels/FindingsSection.vue"
import TraceForm from "@/views/strategicView/panels/TraceForm.vue"
import TraceResult from "@/views/strategicView/panels/TraceResult.vue"
import TraceSelection from "@/views/strategicView/panels/TraceSelection.vue"
import OrgConflict from "@/views/strategicView/panels/OrgConflict.vue"
import OrgSelection from "@/views/strategicView/panels/OrgSelection.vue"
import OrgSummary from "@/views/strategicView/panels/OrgSummary.vue"
import NodePanel from "@/views/strategicView/panels/NodePanel.vue"
import LinkPanel from "@/views/strategicView/panels/LinkPanel.vue"
import MapLegend from "@/views/strategicView/panels/MapLegend.vue"
import ConnectPanel from "@/views/strategicView/panels/ConnectPanel.vue"
import RemoveLinkModal from "@/views/strategicView/panels/RemoveLinkModal.vue"
import { connectMixin } from "@/views/strategicView/connectMixin"
import { isFinalJob } from "@/helpers/jobs"

const LINK_TEST_START_TIMEOUT = 15000
const SAVE_DELAY = 600
// The floating bar over the top of the canvas, and a margin elsewhere: fitting and revealing keep clear of them
const MAP_INSETS = { top: 64, right: 52, bottom: 12, left: 12 }
const FLOW_DELAY = 200
// A map served while a change is being worked in (`pending`) is asked for again after this, if no change notice came
const PENDING_RELOAD_DELAY = 3000
const LENS_KEY = "mfc.strategicView.lens"
const FLOW_KEY = "mfc.strategicView.flow."
const LENSES = [
    { value: "map", label: "Map", icon: "fas fa-map", title: "The fleet's flows and their health" },
    { value: "flow", label: "Flow", icon: "fas fa-route", title: "Where an event would go, and where it stops" },
    { value: "boundary", label: "Boundary", icon: "far fa-object-ungroup", title: "What crosses the edge of the servers you manage, and through which filters" },
    { value: "organisations", label: "Organisations", icon: "fas fa-building", title: "Organisations your servers don't agree on, and the flows where sync makes copies of them" },
]
const LENS_VALUES = LENSES.map((entry) => entry.value)
// The Flow lens traces an event like this one (nothing is asked from the servers), or a real event found by its UUID
const FLOW_KINDS = [
    { value: "what_if", label: "What if", icon: "fas fa-flask", title: "Where an event like this would go: nothing is asked from the servers" },
    { value: "real", label: "Real event", icon: "fas fa-satellite-dish", title: "Look an event up by its UUID on every server you manage, and compare with where it should be" },
]

// Browser storage is a convenience: private windows and blocked site data make it throw
function stored(storage, key) {
    try {
        return window[storage].getItem(key)
    } catch (error) {
        return null
    }
}

function store(storage, key, value) {
    try {
        window[storage].setItem(key, value)
    } catch (error) {
        // Not kept: the default comes back next time
    }
}

export default {
    name: "TheStrategicView",
    mixins: [websocketMixin, connectMixin],
    components: {
        Layout,
        FleetMap,
        OverviewSection,
        BoundarySummary,
        BoundarySelection,
        FindingsSection,
        FlowForm,
        FlowResult,
        FlowSelection,
        TraceForm,
        TraceResult,
        TraceSelection,
        OrgConflict,
        OrgSelection,
        OrgSummary,
        NodePanel,
        LinkPanel,
        MapLegend,
        ConnectPanel,
        RemoveLinkModal,
    },
    props: {
        fleet_id: { type: Number, default: 0 },
    },
    data() {
        return {
            topology: null,
            savedPositions: {},
            layoutLoaded: false,
            loading: false,
            reloading: false,
            loadError: "",
            mapKey: 0,
            mapReady: false,
            selectedId: null,
            focusMechanism: null,
            findingId: null,
            // The cut-offs a selected link or server is behind, highlighted from its panel ("Highlight on map")
            impactFindings: null,
            columnTransition: "sv-forward",
            overviewScroll: 0,
            searchQuery: "",
            searchOpen: false,
            searchIndex: 0,
            now: Date.now(),
            linkTest: { startedAt: null, waiting: false, timer: null },
            insets: MAP_INSETS,
            lenses: LENSES,
            lens: LENS_VALUES.includes(stored("localStorage", LENS_KEY)) ? stored("localStorage", LENS_KEY) : "map",
            // The event traced in the Flow lens, and the answers for it ("as configured" too, to see what is cut off)
            flowQuery: null,
            flowResult: null,
            flowCompare: null,
            flowLoading: false,
            flowError: "",
            // What crosses the edge of the servers the viewer manages, and which of it the column and the map keep
            boundary: null,
            boundaryLoading: false,
            boundaryError: "",
            boundaryFilter: "all",
            // The organisations the fleet's servers don't agree on, the conflict the column shows, and the kind it lists
            organisations: null,
            orgLoading: false,
            orgError: "",
            orgFilter: "all",
            orgPicked: null,
            // An organisation asked for by `?org=<uuid>` while the lens was still reading its answer
            orgWanted: null,
            // A real event looked up on every server (a job the jobs store keeps current), the copy it is traced from
            // when the viewer picked one, and the engine's answers from there ("as configured" and "as they are now")
            flowKinds: FLOW_KINDS,
            flowKind: "what_if",
            traceJobId: null,
            traceOriginChoice: null,
            traceHealth: null,
            traceConfig: null,
            tracePredicting: false,
            tracePredictionError: "",
            traceStarting: false,
            traceCancelling: false,
            traceError: "",
        }
    },
    // Not reactive on purpose; set before the immediate fleet watcher runs `load()`
    beforeCreate() {
        this.pendingPositions = {}
        this.saveTimer = null
        this.reloadQueued = false
        this.pendingTimer = null
        this.ticker = null
        this.loadedFleet = null
        this.flowTimer = null
        this.flowToken = 0
        this.boundaryToken = 0
        this.orgToken = 0
        this.traceToken = 0
    },
    computed: {
        ...mapState({
            selectedFleet: state => state.fleets.selected,
            server_link_test: state => state.servers.server_link_test,
        }),
        ...mapGetters({
            getServerList: "servers/getServerList",
            wsConnected: "websocket/wsConnected",
            topologyChangedAt: "websocket/topologyChangedAt",
        }),
        index() {
            return this.topology ? indexTopology(this.topology) : null
        },
        hasServers() {
            return Boolean(this.topology && this.topology.nodes.some(node => node.kind === "managed"))
        },
        selectedNode() {
            return this.index && this.selectedId ? this.index.nodes.get(this.selectedId) || null : null
        },
        selectedEdge() {
            return this.index && this.selectedId ? this.index.edges.get(this.selectedId) || null : null
        },
        // The deep link in the URL (see focusFromRoute), as one value: a URL carrying a link and a finding is applied once
        routeFocusKey() {
            const query = this.$route.query
            return [query.link, query.node, query.finding, query.trace, query.org, query.setup].map(value => value || "").join("|")
        },
        activeFinding() {
            return this.topology && this.findingId ? allFindings(this.topology).find(f => f.id === this.findingId) || null : null
        },
        findingFocus() {
            return this.activeFinding ? findingFocus(this.topology, this.activeFinding, this.index) : null
        },
        flowView() {
            if (this.lens !== "flow" || this.flowKind === "real" || !this.topology || !this.flowResult) {
                return null
            }
            return analyseFlow(this.topology, this.flowResult, this.flowCompare, this.index)
        },
        traceJob() {
            return this.traceJobId ? this.$store.getters["jobs/job"](this.traceJobId) : null
        },
        traceAnswers() {
            return traceAnswers(this.traceJob)
        },
        traceOrigin() {
            if (!this.traceJob || !this.topology) {
                return null
            }
            return traceOrigin(this.traceAnswers, this.topology, this.traceOriginChoice, jobFinished(this.traceJob))
        },
        // The flow question for the event as its origin holds it (null while the origin is unknown, or its copy can't
        // be read), as text: the prediction is asked again only when it changes
        traceRequest() {
            const origin = this.traceOrigin
            if (!origin || origin.serverId === null) {
                return null
            }
            const body = traceFlowBody(this.traceAnswers.get(origin.serverId), "config")
            return body ? JSON.stringify(body) : null
        },
        traceView() {
            if (this.lens !== "flow" || this.flowKind !== "real" || !this.topology || !this.traceJob) {
                return null
            }
            return analyseTrace(this.topology, this.traceAnswers, this.traceOrigin, this.traceHealth, this.traceConfig, this.index)
        },
        // What FlowSelection needs to name the traced event on an edge
        traceFlowQuery() {
            const query = this.traceHealth && this.traceHealth.query
            return query ? { source: query.source, distribution: query.distribution, sharingGroup: query.sharing_group || null } : null
        },
        legendLens() {
            return this.lens === "flow" && this.flowKind === "real" ? "trace" : this.lens
        },
        boundaryView() {
            if (this.lens !== "boundary" || !this.topology || !this.boundary) {
                return null
            }
            return analyseBoundary(this.topology, this.boundary, this.index)
        },
        orgView() {
            if (this.lens !== "organisations" || !this.topology || !this.organisations) {
                return null
            }
            return analyseOrganisations(this.topology, this.organisations, this.index, this.orgPicked)
        },
        // What stays bright: in Flow, the event's way (to the selection when there is one); in Boundary, what crosses
        // (the selection's crossings, or those the column's filter keeps); else a finding
        mapFocus() {
            if (this.connectOverlay) {
                return this.connectOverlay.focus
            }
            if (this.lens === "flow" && this.flowKind === "real") {
                if (!this.traceView) {
                    return null
                }
                return this.selectedId ? tracePath(this.traceView, this.selectedId, this.index) : traceFocus(this.traceView, this.topology, this.index)
            }
            if (this.lens === "flow") {
                if (!this.flowView) {
                    return null
                }
                return this.selectedId ? pathTo(this.flowView, this.selectedId, this.index) : flowFocus(this.flowView, this.topology, this.index)
            }
            if (this.lens === "boundary") {
                if (!this.boundaryView) {
                    return null
                }
                return this.selectedId ? selectionFocus(this.boundaryView, this.selectedId, this.index) : boundaryFocus(this.boundaryView, this.boundaryFilter)
            }
            if (this.lens === "organisations") {
                if (!this.orgView) {
                    return null
                }
                return this.selectedId ? orgSelectionFocus(this.orgView, this.selectedId, this.index) : orgFocus(this.orgView, this.orgFilter)
            }
            return this.impactFindings ? findingsFocus(this.topology, this.impactFindings, this.index) : this.findingFocus
        },
        connectRunning() {
            return Boolean(this.connectJob) && !isFinalJob(this.connectJob)
        },
        connectHint() {
            if (this.connect.mode) {
                return "Click a server, then the server its events should reach (or drag between them)."
            }
            if (this.connect.open && !this.connect.jobId && (!this.connect.form.source || !this.connect.form.target)) {
                return this.connect.form.source ? "Click the server its events should reach, or pick it in the column." : "Click the server whose events should go out."
            }
            return ""
        },
        backLabel() {
            if (this.lens === "flow") {
                return "Flow"
            }
            if (this.lens === "organisations") {
                return this.orgView && this.orgView.picked ? this.orgView.picked.name : "Organisations"
            }
            return this.lens === "boundary" ? "Boundary" : "Overview & findings"
        },
        hullLabel() {
            const count = this.topology ? this.topology.nodes.filter(node => node.kind === "managed").length : 0
            const name = this.selectedFleet ? this.selectedFleet.name : "Fleet"
            return `${name} · ${count} server${count === 1 ? "" : "s"}`
        },
        latestSnapshot() {
            if (!this.topology) {
                return null
            }
            const times = this.topology.nodes.filter(node => node.kind === "managed" && typeof node.snapshot_at === "number").map(node => node.snapshot_at)
            return times.length ? Math.max(...times) : null
        },
        latestSnapshotAgo() {
            return this.latestSnapshot ? agoLabel(this.latestSnapshot, this.now) : ""
        },
        latestSnapshotTitle() {
            return this.latestSnapshot ? moment.unix(this.latestSnapshot).format("LLL") : ""
        },
        topologyStamp() {
            return this.selectedFleet ? this.topologyChangedAt(this.selectedFleet.id) : 0
        },
        // The map as it was before a change still being worked in: it updates in place shortly
        mapPending() {
            return Boolean(this.topology && this.topology.pending)
        },
        searchResults() {
            return this.topology ? searchNodes(this.topology, this.searchQuery) : []
        },
        linkTestRunning() {
            return this.getServerList.filter(server => this.server_link_test[server.id] && this.server_link_test[server.id].testing).length
        },
        linkTestSeen() {
            // Servers the workers reported on since the test was asked for (compared by time: a server without API
            // key starts and ends within the same tick)
            if (this.linkTest.startedAt === null) {
                return []
            }
            return this.getServerList.filter(server => ((this.server_link_test[server.id] || {}).updated || 0) >= this.linkTest.startedAt)
        },
        linkTestInProgress() {
            return this.linkTestRunning > 0 || (this.linkTest.waiting && this.linkTestSeen.length === 0)
        },
        linkTestFinished() {
            return this.linkTest.startedAt !== null && this.linkTestSeen.length > 0 && this.linkTestRunning === 0
        },
    },
    methods: {
        kindLabel(node) {
            return node.kind === "other_fleet" && node.fleet_name ? `${KIND_LABEL.other_fleet} · ${node.fleet_name}` : KIND_LABEL[node.kind]
        },

        // ---- Data
        async load() {
            const fleet = this.selectedFleet
            if (!fleet) {
                return
            }
            this.loadedFleet = fleet.id
            this.loading = true
            this.loadError = ""
            this.mapReady = false
            this.layoutLoaded = false
            this.selectedId = null
            this.findingId = null
            this.impactFindings = null
            this.focusMechanism = null
            this.resetFlow()
            this.resetTrace()
            this.resetBoundary()
            this.resetOrganisations()
            this.closeConnect()
            this.closeRemoval()
            this.connectEnds = null
            this.flushPositions()
            clearTimeout(this.pendingTimer)
            try {
                const [topology, layout] = await Promise.all([topologyApi.topology(fleet.id), topologyApi.layout(fleet.id)])
                if (this.loadedFleet !== fleet.id) {
                    return
                }
                this.topology = Object.freeze(topology)
                this.followPending()
                this.savedPositions = Object.freeze((layout && layout.positions) || {})
                this.layoutLoaded = true
                this.mapKey += 1
                if (this.lens === "flow") {
                    this.startFlow()
                } else if (this.lens === "boundary") {
                    this.loadBoundary()
                } else if (this.lens === "organisations") {
                    this.loadOrganisations()
                }
            } catch (error) {
                this.topology = null
                this.loadError = typeof error === "string" ? error : "The server did not answer."
            } finally {
                this.loading = false
            }
            this.$store.dispatch("servers/fetchServers", { force: false }).catch(() => {})
        },
        // A change announced by the backend: the map restyles in place (positions stay)
        async reload() {
            if (!this.selectedFleet || !this.topology) {
                return
            }
            if (this.reloading) {
                this.reloadQueued = true
                return
            }
            const fleetID = this.selectedFleet.id
            this.reloading = true
            try {
                const topology = await topologyApi.topology(fleetID)
                if (this.selectedFleet && this.selectedFleet.id === fleetID) {
                    this.topology = Object.freeze(topology)
                    this.followPending()
                    this.dropMissingSelection()
                    this.refreshFlow()
                    if (this.lens === "boundary") {
                        this.loadBoundary()
                    } else if (this.lens === "organisations") {
                        this.loadOrganisations()
                    }
                }
            } catch (error) {
                // The next change notice or a page reload brings it back; a pending map is asked for again
                this.followPending()
            } finally {
                this.reloading = false
            }
            if (this.reloadQueued) {
                this.reloadQueued = false
                this.reload()
            }
        },
        // A map served while a change is still being worked in: the change notice reloads it, or this does if the notice
        // is slow to come (the server stops serving a pending map once its notice is overdue)
        followPending() {
            clearTimeout(this.pendingTimer)
            this.pendingTimer = null
            if (this.mapPending) {
                this.pendingTimer = setTimeout(() => {
                    this.pendingTimer = null
                    this.reload()
                }, PENDING_RELOAD_DELAY)
            }
        },
        dropMissingSelection() {
            if (this.selectedId && !this.selectedNode && !this.selectedEdge) {
                this.selectedId = null
                this.focusMechanism = null
            }
            if (this.findingId && !this.activeFinding) {
                this.findingId = null
            }
            if (this.impactFindings) {
                const known = new Set(allFindings(this.topology).map(finding => finding.id))
                const kept = this.impactFindings.filter(id => known.has(id))
                this.impactFindings = kept.length ? kept : null
            }
        },
        onMapReady() {
            this.mapReady = true
            this.focusFromRoute()
        },

        // ---- Layout saving: drags are batched, a re-arrange replaces everything
        queuePositions({ positions, replace }) {
            if (!this.selectedFleet) {
                return
            }
            if (replace) {
                clearTimeout(this.saveTimer)
                this.pendingPositions = {}
                this.savePositions(this.selectedFleet.id, positions, true)
                return
            }
            Object.assign(this.pendingPositions, positions)
            clearTimeout(this.saveTimer)
            this.saveTimer = setTimeout(() => this.flushPositions(), SAVE_DELAY)
        },
        flushPositions() {
            clearTimeout(this.saveTimer)
            const positions = this.pendingPositions
            this.pendingPositions = {}
            if (Object.keys(positions).length && this.loadedFleet !== null) {
                this.savePositions(this.loadedFleet, positions, false)
            }
        },
        savePositions(fleetID, positions, replace) {
            topologyApi.saveLayout(fleetID, positions, replace).catch(error => {
                this.$bvToast.toast(typeof error === "string" ? error : "The server did not answer.", {
                    title: "Could not save the map layout",
                    variant: "warning",
                })
            })
        },
        async rearrange() {
            const ok = await this.$bvModal.msgBoxConfirm("The whole map is laid out again; the positions saved for this fleet are replaced.", {
                title: "Re-arrange the map?",
                size: "sm",
                okTitle: "Re-arrange",
                cancelTitle: "Cancel",
                centered: true,
            }).catch(() => false)
            if (ok && this.$refs.map) {
                this.$refs.map.rearrange()
            }
        },

        // ---- Selection
        selectFromMap(id) {
            if (this.isProposalEdge(id) || this.pickEndFromMap(id)) {
                return
            }
            if (this.connect.open && id !== null) {
                if (this.connectRunning) {
                    return
                }
                this.closeConnect()
            }
            this.select(id)
        },
        selectFromPanel(id) {
            this.select(id)
            this.$nextTick(() => this.$refs.map && this.$refs.map.reveal(id))
        },
        select(id) {
            if (id === this.selectedId) {
                return
            }
            if (id !== null) {
                this.findingId = null
            }
            this.impactFindings = null
            this.columnTransition = id === null ? "sv-backward" : "sv-forward"
            this.focusMechanism = null
            this.selectedId = id
        },
        clearSelection() {
            this.select(null)
        },
        locate(id) {
            if (this.$refs.map) {
                this.$refs.map.locate(id)
            }
        },
        focusFinding(id) {
            this.findingId = id
            this.impactFindings = null
            if (id && this.findingFocus && this.$refs.map) {
                this.$refs.map.revealKeys(this.findingFocus.nodes)
            }
        },
        // From a link or server panel: the cut-offs it is behind (null clears)
        highlightImpact(ids) {
            this.impactFindings = ids && ids.length ? ids.slice() : null
            if (this.impactFindings && this.$refs.map) {
                this.$refs.map.revealKeys(findingsFocus(this.topology, this.impactFindings, this.index).nodes)
            }
        },

        // ---- Lenses and the Flow lens
        setLens(lens) {
            if (lens === this.lens) {
                return
            }
            this.lens = lens
            store("localStorage", LENS_KEY, lens)
            this.findingId = null
            this.impactFindings = null
            if (lens === "flow") {
                this.startFlow()
            } else {
                this.flowToken += 1
                clearTimeout(this.flowTimer)
                this.flowLoading = false
            }
            if (lens === "boundary") {
                this.loadBoundary()
            } else {
                this.boundaryToken += 1
                this.boundaryLoading = false
            }
            if (lens === "organisations") {
                this.loadOrganisations()
            } else {
                this.orgToken += 1
                this.orgLoading = false
                this.orgWanted = null
            }
        },

        // ---- The Organisations lens: asked when the lens opens and after every change of the map (a change of what
        // the fleet's servers list is one); an answer for an older question is dropped
        async loadOrganisations() {
            const fleet = this.selectedFleet
            if (!fleet || !this.topology) {
                return
            }
            const token = ++this.orgToken
            this.orgLoading = true
            this.orgError = ""
            try {
                const answer = await topologyApi.organisations(fleet.id)
                if (token !== this.orgToken) {
                    return
                }
                this.organisations = Object.freeze(answer)
                // A conflict that cleared since: back to the list
                if (this.orgPicked && !(answer.conflicts || []).some(conflict => conflict.id === this.orgPicked)) {
                    this.orgPicked = null
                }
                this.applyWantedOrganisation()
            } catch (error) {
                if (token === this.orgToken) {
                    this.organisations = null
                    this.orgError = typeof error === "string" ? error : "The server did not answer."
                    this.orgWanted = null
                }
            } finally {
                if (token === this.orgToken) {
                    this.orgLoading = false
                }
            }
        },
        resetOrganisations() {
            this.orgToken += 1
            this.organisations = null
            this.orgLoading = false
            this.orgError = ""
            this.orgFilter = "all"
            this.orgPicked = null
            this.orgWanted = null
        },
        setOrgFilter(filter) {
            this.orgFilter = ORG_FILTERS[filter] ? filter : "all"
            if (this.orgFilter !== "all" && this.$refs.map && this.mapFocus && this.mapFocus.nodes.size) {
                this.$refs.map.revealKeys(this.mapFocus.nodes)
            }
        },
        // The column shows one conflict (null: the list); its servers come into view
        pickConflict(id) {
            if (this.selectedId) {
                this.select(null)
            }
            this.columnTransition = id ? "sv-forward" : "sv-backward"
            this.orgPicked = id || null
            this.$nextTick(() => {
                if (id && this.$refs.map && this.mapFocus && this.mapFocus.nodes.size) {
                    this.$refs.map.revealKeys(this.mapFocus.nodes)
                }
            })
        },
        // `?org=<uuid>` (Needs attention), once the lens has its answer: the conflict that organisation is in
        applyWantedOrganisation() {
            const uuid = this.orgWanted
            if (!uuid || !this.orgView) {
                return
            }
            this.orgWanted = null
            const conflict = this.orgView.byUuid.get(uuid)
            if (conflict) {
                this.pickConflict(conflict.id)
            } else {
                this.$bvToast.toast("The servers of this fleet agree on that organisation now.", {
                    title: "Cleared since",
                    variant: "info",
                })
            }
        },

        // ---- The Boundary lens: asked when the lens opens and after every change of the map (cheap: no event is
        // traced); an answer for an older question is dropped
        async loadBoundary() {
            const fleet = this.selectedFleet
            if (!fleet || !this.topology) {
                return
            }
            const token = ++this.boundaryToken
            this.boundaryLoading = true
            this.boundaryError = ""
            try {
                const answer = await topologyApi.boundary(fleet.id)
                if (token === this.boundaryToken) {
                    this.boundary = Object.freeze(answer)
                }
            } catch (error) {
                if (token === this.boundaryToken) {
                    this.boundary = null
                    this.boundaryError = typeof error === "string" ? error : "The server did not answer."
                }
            } finally {
                if (token === this.boundaryToken) {
                    this.boundaryLoading = false
                }
            }
        },
        resetBoundary() {
            this.boundaryToken += 1
            this.boundary = null
            this.boundaryLoading = false
            this.boundaryError = ""
            this.boundaryFilter = "all"
        },
        setBoundaryFilter(filter) {
            this.boundaryFilter = BOUNDARY_FILTERS[filter] ? filter : "all"
            // A narrower filter may keep only part of the map: bring it into view
            if (this.boundaryFilter !== "all" && this.$refs.map && this.mapFocus && this.mapFocus.nodes.size) {
                this.$refs.map.revealKeys(this.mapFocus.nodes)
            }
        },
        // Entering the lens: the selected server becomes the source; else the query of this fleet kept in this tab,
        // else the server sending to the most others. A query already there is asked again (the map may have changed)
        startFlow() {
            if (!this.topology) {
                return
            }
            if (this.flowKind === "real") {
                this.restoreTrace()
                return
            }
            const selected = this.selectedNode && this.selectedNode.kind === "managed" ? this.selectedNode.key : null
            if (selected) {
                this.select(null)
                this.setFlowQuery(withSource(this.flowQuery, selected, this.index))
                return
            }
            if (this.flowQuery && this.index.nodes.has(this.flowQuery.source)) {
                this.revealFlowSource()
                this.scheduleFlow(0)
                return
            }
            let saved = null
            try {
                saved = JSON.parse(stored("sessionStorage", FLOW_KEY + this.topology.fleet_id) || "null")
            } catch (error) {
                saved = null
            }
            const restored = restoreQuery(saved, this.index)
            const source = restored ? null : defaultSource(this.topology, {}, this.index)
            this.setFlowQuery(restored || (source ? emptyQuery(source) : null))
        },
        setFlowQuery(query) {
            const before = this.flowQuery
            this.flowQuery = query
            if (query && this.topology) {
                store("sessionStorage", FLOW_KEY + this.topology.fleet_id, JSON.stringify(query))
            }
            if (query && (!before || before.source !== query.source)) {
                this.revealFlowSource()
            }
            this.scheduleFlow(FLOW_DELAY)
        },
        // Where the event starts stays in view (the map may still be zoomed on an earlier selection)
        revealFlowSource() {
            this.$nextTick(() => {
                if (this.lens === "flow" && this.flowQuery && this.$refs.map) {
                    this.$refs.map.reveal(this.flowQuery.source)
                }
            })
        },
        setFlowMode(mode) {
            if (this.flowQuery && mode !== this.flowQuery.mode) {
                this.setFlowQuery(Object.assign({}, this.flowQuery, { mode }))
            }
        },
        // "Trace an event" of a server's panel
        traceFrom(key) {
            this.select(null)
            this.useFlowKind("what_if")
            this.setFlowQuery(withSource(this.flowQuery, key, this.index))
            this.setLens("flow")
        },
        // "Trace in Flow" of a finding: its exact query
        traceQuery(query) {
            this.findingId = null
            this.select(null)
            this.useFlowKind("what_if")
            this.setFlowQuery(query)
            this.setLens("flow")
        },
        resetFlow() {
            this.flowToken += 1
            clearTimeout(this.flowTimer)
            this.flowQuery = null
            this.flowResult = null
            this.flowCompare = null
            this.flowLoading = false
            this.flowError = ""
        },
        // The map changed: the source may be gone, or its sharing group; otherwise the same event is traced again
        refreshFlow() {
            if (this.lens === "flow" && this.flowKind === "real") {
                this.runTracePrediction()
                return
            }
            if (this.lens !== "flow" || !this.flowQuery) {
                return
            }
            const source = this.index.nodes.get(this.flowQuery.source)
            if (!source || source.kind !== "managed") {
                this.flowQuery = null
                this.flowResult = null
                this.flowCompare = null
                this.startFlow()
                return
            }
            const checked = Object.assign(withSource(this.flowQuery, this.flowQuery.source, this.index), { org: this.flowQuery.org })
            if (JSON.stringify(checked) !== JSON.stringify(this.flowQuery)) {
                this.setFlowQuery(checked)
            } else {
                this.scheduleFlow(0)
            }
        },
        scheduleFlow(delay) {
            clearTimeout(this.flowTimer)
            if (this.lens !== "flow") {
                return
            }
            this.flowTimer = setTimeout(() => this.runFlow(), delay)
        },
        // Asks for the flow; "as they are now" also asks "as configured", to show what current health cuts off. An
        // answer for an older query is dropped.
        async runFlow() {
            const query = this.flowQuery
            const fleet = this.selectedFleet
            if (!fleet || !this.topology || !queryReady(query, this.index)) {
                this.flowResult = null
                this.flowCompare = null
                this.flowLoading = false
                return
            }
            const token = ++this.flowToken
            this.flowLoading = true
            this.flowError = ""
            try {
                const asked = topologyApi.flow(fleet.id, apiQuery(query, this.index))
                const configured = query.mode === "health"
                    ? topologyApi.flow(fleet.id, apiQuery(query, this.index, "config")).catch(() => null)
                    : Promise.resolve(null)
                const [result, compare] = await Promise.all([asked, configured])
                if (token !== this.flowToken) {
                    return
                }
                this.flowResult = Object.freeze(result)
                this.flowCompare = compare ? Object.freeze(compare) : null
            } catch (error) {
                if (token !== this.flowToken) {
                    return
                }
                this.flowResult = null
                this.flowCompare = null
                this.flowError = typeof error === "string" ? error : "The server did not answer."
            } finally {
                if (token === this.flowToken) {
                    this.flowLoading = false
                }
            }
        },

        // ---- The real event: looked up on every server as a job, laid over what the engine predicts from its origin
        // The Flow lens's kind: what if / real event, remembered per fleet in this tab with the trace shown
        setFlowKind(kind) {
            if (kind === this.flowKind) {
                return
            }
            this.select(null)
            this.useFlowKind(kind)
            if (this.lens === "flow") {
                this.startFlow()
            }
        },
        useFlowKind(kind) {
            this.flowKind = kind === "real" ? "real" : "what_if"
            if (this.flowKind === "real") {
                this.flowToken += 1
                clearTimeout(this.flowTimer)
                this.flowLoading = false
            }
            this.keepTrace()
        },
        // Keyed by the fleet being loaded: `load()` reads it before the new fleet's topology arrives
        keptTrace() {
            if (this.loadedFleet === null) {
                return null
            }
            try {
                const kept = JSON.parse(stored("sessionStorage", TRACE_KEY + this.loadedFleet) || "null")
                return kept && typeof kept === "object" ? kept : null
            } catch (error) {
                return null
            }
        },
        keepTrace() {
            if (this.loadedFleet !== null) {
                store("sessionStorage", TRACE_KEY + this.loadedFleet, JSON.stringify({
                    kind: this.flowKind, job_id: this.traceJobId, origin: this.traceOriginChoice,
                }))
            }
        },
        // Entering the real-event kind: the trace already shown, else the one kept for this fleet in this tab
        restoreTrace() {
            if (this.traceJobId) {
                if (!this.traceJob) {
                    this.loadTraceJob(this.traceJobId, this.traceOriginChoice)
                } else {
                    this.runTracePrediction()
                }
                return
            }
            const kept = this.keptTrace()
            if (kept && typeof kept.job_id === "string") {
                this.loadTraceJob(kept.job_id, Number.isInteger(kept.origin) ? kept.origin : null)
            }
        },
        // Shows a trace that exists (a recent one, a deep link, the kept one): the jobs store fetches it and keeps it
        // current; no new job is started
        loadTraceJob(jobID, origin = null) {
            this.traceToken += 1
            this.traceJobId = jobID
            this.traceOriginChoice = origin
            this.traceHealth = null
            this.traceConfig = null
            this.tracePredictionError = ""
            this.traceError = ""
            this.keepTrace()
            this.$store.dispatch("jobs/fetch", jobID).then(() => {
                if (this.traceJobId === jobID && this.traceJob && this.traceJob.kind !== "event_trace") {
                    this.forgetTrace("This job is not an event trace.")
                }
            }).catch(() => {
                if (this.traceJobId === jobID) {
                    this.forgetTrace("This trace is no longer available.")
                }
            })
        },
        forgetTrace(message) {
            this.traceToken += 1
            this.traceJobId = null
            this.traceOriginChoice = null
            this.traceHealth = null
            this.traceConfig = null
            this.traceError = message || ""
            this.keepTrace()
        },
        async startTrace(uuid) {
            const fleet = this.selectedFleet
            if (!fleet || this.traceStarting) {
                return
            }
            this.traceStarting = true
            this.traceError = ""
            try {
                const answer = await topologyApi.trace(fleet.id, uuid)
                if (!this.selectedFleet || this.selectedFleet.id !== fleet.id) {
                    return
                }
                // Not tracked: the column shows its progress, so no toast when it ends
                this.$store.commit("jobs/setJob", answer.job)
                this.select(null)
                this.loadTraceJob(answer.job_id)
            } catch (error) {
                this.traceError = typeof error === "string" ? error : "The server did not answer."
            } finally {
                this.traceStarting = false
            }
        },
        openTrace(jobID) {
            this.select(null)
            this.loadTraceJob(jobID)
        },
        async cancelTrace() {
            if (!this.traceJobId || this.traceCancelling) {
                return
            }
            this.traceCancelling = true
            try {
                await this.$store.dispatch("jobs/cancel", this.traceJobId)
            } catch (error) {
                this.$bvToast.toast(typeof error === "string" ? error : "The server did not answer.", { title: "Could not cancel the trace", variant: "warning" })
            } finally {
                this.traceCancelling = false
            }
        },
        pickTraceOrigin(serverID) {
            this.traceOriginChoice = serverID
            this.keepTrace()
        },
        resetTrace() {
            this.traceToken += 1
            this.traceJobId = null
            this.traceOriginChoice = null
            this.traceHealth = null
            this.traceConfig = null
            this.tracePredicting = false
            this.tracePredictionError = ""
            this.traceStarting = false
            this.traceCancelling = false
            this.traceError = ""
            const kept = this.keptTrace()
            this.flowKind = kept && kept.kind === "real" ? "real" : "what_if"
        },
        // Where the event should be, from its origin with its real distribution, sharing group, creator and tags: "as
        // configured", and "as they are now" (what current health lets through). Asked again when the origin or the map
        // changes; presence is not asked again
        async runTracePrediction() {
            const fleet = this.selectedFleet
            const request = this.traceRequest
            const token = ++this.traceToken
            if (!fleet || !request || this.lens !== "flow" || this.flowKind !== "real") {
                this.traceHealth = null
                this.traceConfig = null
                this.tracePredicting = false
                const origin = this.traceOrigin
                this.tracePredictionError = origin && origin.serverId !== null && !request
                    ? "The copy it is traced from can't be read: the map shows where the event is, not where it should be."
                    : ""
                return
            }
            const body = JSON.parse(request)
            this.tracePredicting = true
            this.tracePredictionError = ""
            try {
                const [configured, health] = await Promise.all([
                    topologyApi.flow(fleet.id, body),
                    topologyApi.flow(fleet.id, Object.assign({}, body, { mode: "health" })),
                ])
                if (token !== this.traceToken) {
                    return
                }
                this.traceConfig = Object.freeze(configured)
                this.traceHealth = Object.freeze(health)
            } catch (error) {
                if (token !== this.traceToken) {
                    return
                }
                this.traceConfig = null
                this.traceHealth = null
                this.tracePredictionError = typeof error === "string" ? error : "The server did not answer."
            } finally {
                if (token === this.traceToken) {
                    this.tracePredicting = false
                }
            }
        },

        switchFleet(fleetID) {
            if (fleetID && (!this.selectedFleet || fleetID !== this.selectedFleet.id)) {
                this.$router.push({ name: "strategicView", params: { fleet_id: fleetID } }).catch(() => {})
            }
        },
        onKeydown(event) {
            if (event.key !== "Escape" || event.defaultPrevented) {
                return
            }
            const target = event.target
            if (target && (/^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName) || target.isContentEditable)) {
                return
            }
            if (document.querySelector(".modal.show")) {
                return
            }
            if (this.escapeConnect()) {
                return
            }
            if (this.selectedId) {
                this.clearSelection()
            } else if (this.lens === "boundary" && this.boundaryFilter !== "all") {
                this.boundaryFilter = "all"
            } else if (this.lens === "organisations" && this.orgPicked) {
                this.pickConflict(null)
            } else if (this.lens === "organisations" && this.orgFilter !== "all") {
                this.orgFilter = "all"
            } else if (this.findingId) {
                this.findingId = null
            }
        },

        // ---- Search
        moveSearch(step) {
            if (!this.searchResults.length) {
                return
            }
            this.searchOpen = true
            this.searchIndex = (this.searchIndex + step + this.searchResults.length) % this.searchResults.length
        },
        pickSearch(i) {
            const node = this.searchResults[i]
            if (!node) {
                return
            }
            this.searchQuery = ""
            this.searchOpen = false
            // Esc then goes back to the overview, not to the emptied search box
            if (this.$refs.searchInput) {
                this.$refs.searchInput.blur()
            }
            this.select(node.key)
            this.$nextTick(() => this.locate(node.key))
        },
        closeSearchSoon() {
            setTimeout(() => { this.searchOpen = false }, 120)
        },

        // ---- Deep links, dropped from the URL once applied: `?link=<vid>` (from the Connections page, Needs attention)
        // selects the edge carrying that link; `?node=<key>` selects a node; `&finding=<id>` (Needs attention) also
        // highlights what it cuts off, or alone highlights that finding with the overview
        focusFromRoute() {
            const { link, node, finding, trace, org, setup } = this.$route.query
            if ((!link && !node && !finding && !trace && !org && !setup) || !this.mapReady || !this.topology) {
                return
            }
            const query = Object.assign({}, this.$route.query)
            delete query.link
            delete query.node
            delete query.finding
            delete query.trace
            delete query.org
            delete query.setup
            this.$router.replace({ query }).catch(() => {})
            // `?setup=<job id>` (the Jobs page): that sync link setup, its steps and outcome, in the connect panel
            if (setup) {
                this.findingId = null
                this.openSetupJob(String(setup))
                return
            }
            // `?org=<uuid>` (Needs attention): the Organisations lens on that organisation's conflict
            if (org) {
                this.select(null)
                this.findingId = null
                this.orgWanted = String(org)
                if (this.lens === "organisations") {
                    if (this.organisations && !this.orgLoading) {
                        this.applyWantedOrganisation()
                    }
                } else {
                    this.setLens("organisations")
                }
                return
            }
            // `?trace=<job id>` (the Jobs page): that trace in the Flow lens
            if (trace) {
                this.select(null)
                this.findingId = null
                this.useFlowKind("real")
                if (this.lens === "flow") {
                    this.loadTraceJob(String(trace))
                } else {
                    // Entering the lens loads the trace shown (restoreTrace)
                    this.traceJobId = String(trace)
                    this.traceOriginChoice = null
                    this.setLens("flow")
                }
                return
            }
            const wanted = finding ? allFindings(this.topology).find(item => item.id === String(finding)) || null : null
            if (finding && this.lens !== "map") {
                this.setLens("map")
            }
            let selected = null
            if (link) {
                const found = this.linkFor(String(link), wanted)
                if (!found) {
                    this.$bvToast.toast("It is not on this fleet's map: the fleet or its links may have changed.", {
                        title: "Link not found",
                        variant: "warning",
                    })
                } else {
                    this.select(found.edge.id)
                    this.focusMechanism = found.mechanism.id
                    selected = found.edge.id
                }
            } else if (node) {
                if (this.index.nodes.has(String(node))) {
                    this.select(String(node))
                    selected = String(node)
                } else {
                    this.$bvToast.toast("That server is not on this fleet's map any more.", {
                        title: "Server not found",
                        variant: "warning",
                    })
                }
            }
            if (finding && !wanted) {
                const gap = String(finding).startsWith("sg_gap:")
                this.$bvToast.toast(gap ? "The sharing group's events get there now." : "Nothing is cut off there any more.", {
                    title: "Cleared since",
                    variant: "info",
                })
            } else if (wanted && selected) {
                // The selection's whole impact, when the finding is part of it: what its panel says
                const impact = link ? edgeImpact(this.topology, selected, this.index) : serverImpact(this.topology, selected, this.index)
                this.highlightImpact(impact && impact.findings.includes(wanted.id) ? impact.findings : [wanted.id])
            } else if (wanted) {
                this.focusFinding(wanted.id)
            }
            if (selected) {
                this.$nextTick(() => this.locate(selected))
            }
        },
        // The edge carrying a link: the one behind the finding when there is one (a link that pushes and pulls is on two
        // edges), else the one the Connections page means
        linkFor(vid, finding) {
            const cause = finding && finding.kind === "cutoff"
                ? (finding.causes || []).find(item => String(item.mechanism || "").split(":").slice(1).join("-") === vid)
                : null
            const edge = cause ? this.index.edges.get(cause.edge) : null
            const mechanism = edge ? edge.mechanisms.find(item => item.id === cause.mechanism) : null
            return mechanism ? { edge, mechanism } : edgeOfLink(this.topology, vid)
        },

        // ---- Test all links
        fleetLinkTest() {
            this.linkTest.startedAt = Date.now()
            this.linkTest.waiting = true
            clearTimeout(this.linkTest.timer)
            this.linkTest.timer = setTimeout(() => {
                this.linkTest.waiting = false
                if (this.linkTest.startedAt !== null && this.linkTestSeen.length === 0) {
                    this.$bvToast.toast("The workers have not started it yet: they may be busy with other tasks, or not running. It runs as soon as one is free.", {
                        title: "Link test waiting",
                        variant: "warning",
                    })
                }
            }, LINK_TEST_START_TIMEOUT)
            this.wsFleetLinkTest(this.selectedFleet.id)
        },
        reportLinkTest() {
            const failed = this.linkTestSeen
                .filter(server => this.server_link_test[server.id] && this.server_link_test[server.id].error)
                .map(server => `${server.name}: ${this.server_link_test[server.id].error}`)
            if (failed.length > 0) {
                const h = this.$createElement
                this.$bvToast.toast([h("ul", { class: "mb-0 pl-3" }, failed.map(text => h("li", text)))], {
                    title: `Links of ${failed.length} server${failed.length > 1 ? "s" : ""} could not be tested`,
                    variant: "danger",
                })
            } else {
                this.$bvToast.toast("The map shows the latest test results.", {
                    title: "Links tested",
                    variant: "success",
                    autoHideDelay: 3000,
                })
            }
        },
    },
    watch: {
        "selectedFleet.id": {
            handler(id) {
                if (id && id !== this.loadedFleet) {
                    this.load()
                }
            },
            immediate: true,
        },
        topologyStamp(stamp, previous) {
            if (stamp && stamp !== previous) {
                this.reload()
            }
        },
        routeFocusKey(key) {
            if (key !== "||||") {
                this.focusFromRoute()
            }
        },
        // The origin found, changed or picked, or its copy read: the prediction is asked again
        traceRequest() {
            this.runTracePrediction()
        },
        searchQuery() {
            this.searchIndex = 0
            this.searchOpen = true
        },
        selectedId(id, previous) {
            // Back on the overview: where the column was
            if (!id && previous) {
                this.$nextTick(() => {
                    setTimeout(() => {
                        if (this.$refs.overviewScroll) {
                            this.$refs.overviewScroll.scrollTop = this.overviewScroll
                        }
                    }, 200)
                })
            }
        },
        linkTestFinished(finished) {
            if (finished) {
                this.reportLinkTest()
                this.linkTest.startedAt = null
                this.linkTest.waiting = false
                clearTimeout(this.linkTest.timer)
            }
        },
    },
    mounted() {
        document.addEventListener("keydown", this.onKeydown)
        this.ticker = setInterval(() => { this.now = Date.now() }, 30 * 1000)
    },
    beforeDestroy() {
        document.removeEventListener("keydown", this.onKeydown)
        clearInterval(this.ticker)
        clearTimeout(this.linkTest.timer)
        clearTimeout(this.flowTimer)
        clearTimeout(this.pendingTimer)
        this.flushPositions()
    },
}
</script>

<style scoped>
.sv-page {
    display: flex;
    height: 100%;
    min-height: 0;
    background: #f8f9fb;
}

.sv-canvas {
    position: relative;
    flex: 1 1 auto;
    min-width: 0;
    overflow: hidden;
}

/* ---- Floating bar over the top of the canvas */
.sv-bar {
    position: absolute;
    top: 12px;
    left: 12px;
    right: 12px;
    z-index: 3;
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 6px;
    border-radius: 8px;
    background: rgba(255, 255, 255, 0.94);
    box-shadow: 0 1px 2px rgba(33, 45, 64, 0.06), 0 4px 12px rgba(33, 45, 64, 0.08);
}

.sv-lenses {
    display: flex;
    gap: 2px;
    padding: 2px;
    border-radius: 6px;
    background: #f1f3f5;
}

.sv-lens {
    border: 0;
    background: transparent;
    padding: 4px 12px;
    border-radius: 4px;
    font-size: 0.8125rem;
    font-weight: 600;
    color: #616263;
    transition: background 150ms, color 150ms;
}

.sv-lens.active {
    background: #29235c;
    color: #fff;
}

.sv-lens:disabled {
    color: #b0b4b8;
    font-weight: 500;
    cursor: not-allowed;
}

.sv-lens i {
    margin-right: 4px;
}

.sv-bar-right {
    margin-left: auto;
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
}

.sv-search {
    position: relative;
    width: 240px;
    min-width: 120px;
    flex: 0 1 240px;
}

.sv-search input {
    padding-left: 28px;
}

.sv-search-icon {
    position: absolute;
    left: 10px;
    top: 50%;
    transform: translateY(-50%);
    color: #9d9d9c;
    font-size: 0.75rem;
    pointer-events: none;
}

.sv-search-results {
    position: absolute;
    top: calc(100% + 4px);
    left: 0;
    right: 0;
    margin: 0;
    padding: 4px 0;
    list-style: none;
    background: #fff;
    border: 1px solid #dfe1e2;
    border-radius: 6px;
    box-shadow: 0 6px 20px rgba(33, 45, 64, 0.14);
    max-height: 320px;
    overflow-y: auto;
    z-index: 5;
}

.sv-search-results li {
    display: flex;
    flex-direction: column;
    padding: 6px 10px;
    cursor: pointer;
    line-height: 1.25;
}

.sv-search-results li.active {
    background: #e8f1f8;
}

.sv-search-label {
    font-size: 0.8125rem;
    color: #003a5a;
    font-weight: 600;
}

.sv-search-kind {
    font-size: 0.7rem;
    color: #616263;
}

.sv-search-none {
    padding: 8px 10px;
    font-size: 0.8125rem;
    color: #616263;
}

/* ---- Zoom group, legend: Pivotick's minimap holds the bottom-right corner */
.sv-hint {
    position: absolute;
    top: 64px;
    left: 50%;
    transform: translateX(-50%);
    z-index: 3;
    display: flex;
    align-items: center;
    gap: 10px;
    max-width: calc(100% - 140px);
    padding: 7px 8px 7px 14px;
    border-radius: 18px;
    background: #003a5a;
    color: #fff;
    font-size: 0.8125rem;
    box-shadow: 0 4px 14px rgba(0, 58, 90, 0.28);
}

.sv-hint-icon {
    color: #30a1db;
}

.sv-hint kbd {
    background: rgba(255, 255, 255, 0.16);
    color: #fff;
    font-size: 0.6875rem;
    padding: 1px 5px;
    box-shadow: none;
}

.sv-hint-stop {
    border: 0;
    border-radius: 12px;
    padding: 2px 10px;
    background: #fff;
    color: #003a5a;
    font-size: 0.75rem;
    font-weight: 600;
    cursor: pointer;
    font-family: inherit;
}

.sv-hint-stop:hover {
    background: #e8f1f9;
}

.sv-hint-fade-enter-active,
.sv-hint-fade-leave-active {
    transition: opacity 150ms, transform 150ms;
}

.sv-hint-fade-enter,
.sv-hint-fade-leave-to {
    opacity: 0;
    transform: translate(-50%, -4px);
}

.sv-zoom {
    position: absolute;
    right: 12px;
    top: 76px;
    z-index: 2;
    display: flex;
    flex-direction: column;
    border-radius: 6px;
    background: #fff;
    box-shadow: 0 1px 2px rgba(33, 45, 64, 0.06), 0 4px 12px rgba(33, 45, 64, 0.08);
    overflow: hidden;
}

.sv-zoom button {
    width: 32px;
    height: 32px;
    border: 0;
    background: #fff;
    color: #29235c;
    font-size: 0.8rem;
    transition: background 150ms;
}

.sv-zoom button + button {
    border-top: 1px solid #eceef0;
}

.sv-zoom button:hover,
.sv-zoom button:focus-visible {
    background: #e8f1f8;
}

.sv-legend {
    position: absolute;
    left: 12px;
    bottom: 12px;
    z-index: 2;
}

.sv-state {
    position: absolute;
    top: 50%;
    left: 50%;
    transform: translate(-50%, -50%);
    max-width: 360px;
    text-align: center;
    color: #003a5a;
    font-size: 0.875rem;
}

.sv-state-title {
    font-weight: 700;
    font-size: 1rem;
    margin-bottom: 4px;
}

.sv-state-text {
    color: #616263;
}

.sv-state-error .sv-state-title {
    color: #b52a37;
}

/* ---- The column */
.sv-column {
    flex: 0 0 400px;
    width: 400px;
    display: flex;
    flex-direction: column;
    min-height: 0;
    background: #fff;
    border-left: 1px solid #e4e7ec;
}

.sv-column-head {
    flex: 0 0 auto;
    padding: 14px 16px 12px;
    border-bottom: 1px solid #e4e7ec;
}

.sv-column-title {
    display: flex;
    align-items: center;
    gap: 8px;
}

.sv-fleet-name {
    font-size: 1.05rem;
    font-weight: 700;
    color: #29235c;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}

.sv-live {
    margin-left: auto;
    display: inline-flex;
    align-items: center;
    gap: 5px;
    padding: 1px 8px;
    border-radius: 10px;
    font-size: 0.7rem;
    font-weight: 600;
}

.sv-live.on {
    background: #ebf6ef;
    color: #2a7a49;
}

.sv-live.off {
    background: #f1f3f5;
    color: #616263;
}

.sv-live-dot {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: currentColor;
}

.sv-column-sub {
    margin-top: 2px;
    font-size: 0.8rem;
    color: #616263;
    display: flex;
    gap: 8px;
}

.sv-reloading {
    color: #2c649d;
}

.sv-column-body {
    flex: 1 1 auto;
    min-height: 0;
    overflow-y: auto;
}

.sv-column-note {
    margin: 0;
    padding: 16px;
    font-size: 0.8125rem;
    color: #616263;
}

/* The column while the map loads */
.sv-skeleton {
    display: grid;
    gap: 10px;
    padding: 16px;
}

.sv-skeleton span {
    display: block;
    height: 12px;
    border-radius: 4px;
    background: linear-gradient(90deg, #eef1f4 25%, #f7f8fa 40%, #eef1f4 55%);
    background-size: 300% 100%;
    animation: sv-shimmer 1.4s ease-in-out infinite;
}

.sv-skeleton .sv-skeleton-block {
    height: 56px;
    margin: 6px 0;
}

.sv-skeleton .w-40 { width: 40%; }
.sv-skeleton .w-50 { width: 50%; }
.sv-skeleton .w-60 { width: 60%; }
.sv-skeleton .w-70 { width: 70%; }
.sv-skeleton .w-80 { width: 80%; }
.sv-skeleton .w-90 { width: 90%; }

@keyframes sv-shimmer {
    from { background-position: 100% 0; }
    to { background-position: 0 0; }
}

@media (prefers-reduced-motion: reduce) {
    .sv-skeleton span { animation: none; }
}

/* What the Flow lens traces: an event like this one, or a real event */
.sv-flow-kinds {
    display: flex;
    gap: 2px;
    margin: 12px 16px 0;
    padding: 2px;
    border-radius: 6px;
    background: #f1f3f5;
}

.sv-flow-kind {
    flex: 1 1 0;
    min-width: 0;
    border: 0;
    border-radius: 4px;
    background: transparent;
    padding: 5px 8px;
    font-size: 0.8125rem;
    font-weight: 600;
    color: #616263;
    white-space: nowrap;
    transition: background 150ms, color 150ms;
}

.sv-flow-kind i {
    margin-right: 4px;
    font-size: 0.75rem;
}

.sv-flow-kind:hover:not(.active) {
    background: #e6eaee;
    color: #29235c;
}

.sv-flow-kind.active {
    background: #fff;
    color: #1d71b8;
    box-shadow: 0 1px 2px rgba(33, 45, 64, 0.12);
}

.sv-flow-kind:focus-visible {
    outline: 2px solid #30a1db;
    outline-offset: 1px;
}

.sv-back {
    display: flex;
    align-items: center;
    gap: 8px;
    width: 100%;
    padding: 8px 16px;
    border: 0;
    border-bottom: 1px solid #e4e7ec;
    background: #f2f7fb;
    color: #1d71b8;
    font-size: 0.8125rem;
    text-align: left;
    transition: background 150ms;
}

.sv-back:hover,
.sv-back:focus-visible {
    background: #e8f1f8;
}

.sv-back-key {
    margin-left: auto;
    padding: 0 5px;
    border: 1px solid #c8cdd2;
    border-radius: 3px;
    background: #fff;
    color: #616263;
    font-size: 0.65rem;
    box-shadow: none;
}

/* ---- Column transitions: forward into a selection, back to the overview */
.sv-forward-enter-active,
.sv-forward-leave-active,
.sv-backward-enter-active,
.sv-backward-leave-active {
    transition: opacity 160ms, transform 160ms;
}

.sv-forward-enter,
.sv-backward-leave-to {
    opacity: 0;
    transform: translateX(16px);
}

.sv-forward-leave-to,
.sv-backward-enter {
    opacity: 0;
    transform: translateX(-16px);
}
</style>
