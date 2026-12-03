<template>
    <div class="fleet-map">
        <div ref="canvas" class="fleet-map-canvas"></div>
        <transition name="fleet-map-fade">
            <div v-if="busy" class="fleet-map-busy" role="status">
                <i class="fas fa-circle-notch fa-spin mr-2" aria-hidden="true"></i>{{ busy }}
            </div>
        </transition>
    </div>
</template>

<script>
// The fleet's data-flow map, drawn by Pivotick. It opens at the saved layout (nothing simulated), or lays the map out
// once and reports the positions to save; drags report the moved node. Selection and emphasis follow the props, a new
// topology restyles in place. The parent owns the data, the selection and the saving.

import "pivotick/dist/pivotick.css"
import { Pivotick } from "pivotick"
import { KIND_LABEL, LEVEL_LABEL, RING_LABEL, degrees, displayLabels, edgeSignature, edgeVisual, indexTopology, neighbourhood, nodeSignature, topologyDiff } from "./mapModel"
import { EDGE_STATE_LABEL, STATUS_LABEL, flowEdgeSignature, flowEdgeVisual, flowNodeSignature } from "./flowModel"
import {
    EDGE_STATE_LABEL as BOUNDARY_EDGE_LABEL, NODE_STATE_LABEL as BOUNDARY_NODE_LABEL, OUTSIDE_KINDS, boundaryEdgeSignature, boundaryEdgeVisual,
    boundaryNodeSignature, live,
} from "./boundaryModel"
import { TRACE_STATE_LABEL, copyText, traceNodeSignature } from "./traceModel"
import {
    EDGE_STATE_LABEL as ORG_EDGE_LABEL, NODE_STATE_LABEL as ORG_NODE_LABEL, orgEdgeSignature, orgEdgeVisual, orgNodeSignature, variantLabel,
} from "./orgModel"
import { completePositions, settleOutside } from "./layoutPlacement"
import { connectionCheck, endCheck } from "./provisionModel"
import {
    boundaryEdgeStyle, boundaryNodeStyle, edgeStyle, flowEdgeStyle, flowNodeStyle, graphOptions, nodeStyle, orgEdgeStyle, orgNodeStyle,
    proposalEdgeStyle, rawEdge, rawGraph, rawNode, traceNodeStyle,
} from "./pivotickAdapter"

const HULL_RULE = {
    kind: "custom",
    id: "fleet-hull",
    label: "Fleet",
    minSize: 1,
}
const MAX_ZOOM = 1.6
const MAX_FIT_ZOOM = 1.3     // fitting a small fleet doesn't blow it up; "Show on map" may go closer
const MIN_ZOOM = 0.15
const FIT_PADDING = 28
const READY_FALLBACK_MS = 15000

function round(value) {
    return Math.round(value * 10) / 10
}

function el(tag, className, text) {
    const element = document.createElement(tag)
    if (className) {
        element.className = className
    }
    if (text !== undefined) {
        element.textContent = text
    }
    return element
}

export default {
    name: "FleetMap",
    props: {
        topology: { type: Object, required: true },
        // Saved node positions (node key → {x, y}); empty: the map is laid out once and the result reported
        positions: { type: Object, default: () => ({}) },
        selectedId: { type: String, default: null },
        // What stays bright: {nodes: Set, edges: Set} (a finding, a flow); it wins over the selection's neighbourhood
        focus: { type: Object, default: null },
        // A lens drawn over the map: a flow (flowModel's analyseFlow: {status, edgeStates, nodes}), a real event's
        // trace (traceModel's analyseTrace: {kind: "trace", status, blocked, byKey, edgeStates as a flow's}) or the
        // boundary (boundaryModel's analyseBoundary: {kind: "boundary", nodeStates, edgeStates, byNode}) or the organisations
        // (orgModel's analyseOrganisations: {kind: "organisations", nodeStates, edgeStates, variantOf, …}); null = base map
        overlay: { type: Object, default: null },
        hullLabel: { type: String, default: "" },
        // Pixels of the canvas covered by floating controls: fitting and revealing keep clear of them
        insets: { type: Object, default: () => ({ top: 0, right: 0, bottom: 0, left: 0 }) },
        // Connect mode: a click on a server then on another (or a drag between them) reports the pair (`connect`);
        // `connectEnds` says which nodes can be joined (the API's `{nodes: {key: {ok, reason}}}`)
        connecting: { type: Boolean, default: false },
        connectEnds: { type: Object, default: null },
    },
    data() {
        return {
            ready: false,
            busy: "",
        }
    },
    created() {
        // Out of Vue's reactivity on purpose: Pivotick objects are large, mutable and not meant to be observed
        this.graph = null
        this.drawn = null
        this.index = null
        this.managedKeys = new Set()
        this.labels = new Map()
        this.readyTimer = null
        // Node key / edge id → signature of the look it is drawn with: a restyle touches only what changes
        this.styled = new Map()
        // The edges the parent draws itself (a proposed sync link), id → state
        this.proposalIds = new Map()
    },
    mounted() {
        this.build()
    },
    beforeDestroy() {
        this.teardown()
    },
    watch: {
        topology(next) {
            if (this.ready) {
                this.applyTopology(next)
            }
        },
        selectedId() {
            this.applySelection()
        },
        focus() {
            this.applyEmphasis()
        },
        overlay() {
            if (this.ready) {
                this.restyle()
                this.applyProposal()
                this.graph.renderer.update(false)
            }
        },
        connecting(on) {
            this.applyConnecting(on)
        },
    },
    methods: {
        build() {
            const topology = this.topology
            const saved = this.positions || {}
            const hasSaved = Object.keys(saved).length > 0
            const { positions, added } = hasSaved ? completePositions(saved, topology) : { positions: null, added: {} }
            this.drawn = topology
            this.index = indexTopology(topology)
            this.labels = displayLabels(topology)
            this.managedKeys = new Set(topology.nodes.filter((node) => node.kind === "managed").map((node) => node.key))
            // Every node pinned: Pivotick would still run its opening cool-down (about 45 frames) before it is ready,
            // with nothing to move. Ended at its first tick; later runs (a drag, Re-arrange) go on as usual
            let coolOpening = hasSaved
            const options = graphOptions({
                pinned: hasSaved,
                callbacks: this.callbacks(),
                simulationCallbacks: {
                    onTick: () => {
                        if (coolOpening) {
                            coolOpening = false
                            this.settleNow()
                        }
                    },
                },
                tooltip: (element) => this.tooltip(element),
                hullLabel: () => this.hullLabel,
                managedKeys: this.managedKeys,
            })
            // The hull is added once the map is laid out: a group starts folded, and the layout must see its members
            options.UI.simplify.rules = []
            this.busy = hasSaved ? "" : "Laying out the map…"
            this.graph = new Pivotick(this.$refs.canvas, rawGraph(topology, positions), options)
            this.styled = this.baseSignatures(topology)
            let done = false
            const finish = () => {
                if (done || !this.graph) {
                    return
                }
                done = true
                clearTimeout(this.readyTimer)
                this.onReady(hasSaved, added)
            }
            this.graph.on("ready", finish)
            this.readyTimer = setTimeout(finish, READY_FALLBACK_MS)
        },
        onReady(hasSaved, added) {
            // Laid out once, then pinned: Pivotick's automatic tuning would reheat the simulation after each change of
            // the graph (the hull added next, a server arriving later), ticking for seconds with nothing to move
            const simulation = this.graph.simulation
            if (simulation && typeof simulation.disableAutoPhysics === "function") {
                simulation.disableAutoPhysics()
            }
            if (!hasSaved) {
                // Laid out by Pivotick: the outside nodes move to the ring around the managed servers, then all is pinned
                const settled = settleOutside(this.currentPositions(), this.drawn)
                this.pinAll(settled)
                this.$emit("positions", { positions: settled, replace: true })
            } else if (Object.keys(added).length > 0) {
                this.$emit("positions", { positions: added, replace: false })
            }
            this.addHull()
            // Opening the hull warms the simulation again (about 50 frames over pinned nodes)
            this.settleNow()
            this.busy = ""
            this.ready = true
            this.$nextTick(() => {
                this.fit(false)
                this.trackZoom(this.transform().k)
                if (this.topology !== this.drawn) {
                    this.applyTopology(this.topology)
                } else if (this.overlay) {
                    this.restyle()
                    this.graph.renderer.update(false)
                }
                if (this.overlay && this.overlay.edges) {
                    this.applyProposal()
                    this.graph.renderer.update(false)
                }
                this.applySelection()
                this.applyConnecting(this.connecting)
                this.$emit("ready")
            })
        },
        // End the simulation's current run at its next tick, the way a run ends by itself (heat 0): its frame loop
        // keeps going, so a drag still moves and redraws its node (stopping the simulation would end the loop too)
        settleNow() {
            const simulation = this.graph && this.graph.simulation
            if (simulation && typeof simulation.reheat === "function") {
                simulation.reheat(0)
            }
        },
        teardown() {
            clearTimeout(this.readyTimer)
            if (this.graph) {
                try {
                    this.graph.destroy()
                } catch (error) {
                    // A half-built graph may fail to tear down: the container is emptied anyway
                }
                this.graph = null
            }
            this.proposalIds.clear()
            if (this.$refs.canvas) {
                this.$refs.canvas.innerHTML = ""
            }
        },
        callbacks() {
            return {
                // In connect mode, clicks pick the link's ends (Pivotick's gesture): they select nothing
                onNodeClick: (event, node) => !this.connecting && this.$emit("select", String(node.id)),
                onEdgeClick: (event, edge) => !this.connecting && this.$emit("select", String(edge.id)),
                onCanvasClick: () => !this.connecting && this.$emit("select", null),
                isValidConnection: (source, target) => this.connectionValid(source, target),
                onBeforeEdgeCreate: (context) => this.connectionDrawn(context),
                onCanvasZoom: (event) => this.trackZoom(event && event.transform ? event.transform.k : null),
                onNodeDragended: (event, node) => {
                    if (Number.isFinite(node.x) && Number.isFinite(node.y)) {
                        this.$emit("positions", { positions: { [node.id]: { x: round(node.x), y: round(node.y) } }, replace: false })
                    }
                },
            }
        },
        // The zoom, for the CSS that keeps the hull's chip one size on screen whatever the zoom. Set on the chips' layer
        // only: on an element holding the whole map, each zoom step would restyle every node, edge and label
        trackZoom(k) {
            const chips = this.$refs.canvas && this.$refs.canvas.querySelector("g.pvt-group-chips")
            if (chips && Number.isFinite(k) && k > 0) {
                chips.style.setProperty("--fleet-map-zoom", String(k))
            }
        },
        // Hull around the managed servers: a Simplify group, opened as soon as it exists
        addHull() {
            const simplify = this.graph && this.graph.simplify
            if (!simplify || this.managedKeys.size === 0) {
                return
            }
            const managedKeys = this.managedKeys
            simplify.setRules([Object.assign({}, HULL_RULE, {
                partition: (view) => new Map(view.nodes.filter((node) => managedKeys.has(node.id)).map((node) => [node.id, "fleet"])),
            })])
            let groups = simplify.getGroups()
            if (!groups.length) {
                simplify.recompute()
                groups = simplify.getGroups()
            }
            for (const group of groups) {
                if (group.rule === HULL_RULE.id && !group.open) {
                    simplify.open(group.id)
                }
            }
        },
        currentPositions() {
            const positions = {}
            for (const node of this.graph.getMutableNodes()) {
                if (Number.isFinite(node.x) && Number.isFinite(node.y)) {
                    positions[node.id] = { x: round(node.x), y: round(node.y) }
                }
            }
            return positions
        },
        pinAll(positions) {
            for (const node of this.graph.getMutableNodes()) {
                const p = positions[node.id]
                if (p) {
                    node.x = p.x
                    node.y = p.y
                }
                node.freeze()
            }
            this.graph.nextTick()
        },

        // ---- Live updates: restyle what changed, add and remove what came and went; nothing else moves
        applyTopology(next) {
            const graph = this.graph
            if (!graph) {
                return
            }
            const diff = topologyDiff(this.drawn, next)
            this.drawn = next
            this.index = indexTopology(next)
            const counts = degrees(next)
            const labels = displayLabels(next)
            this.labels = labels
            this.managedKeys.clear()
            next.nodes.filter((node) => node.kind === "managed").forEach((node) => this.managedKeys.add(node.key))
            let added = {}
            if (diff.addedNodes.length) {
                added = completePositions(this.currentPositions(), next).added
            }
            graph.batchChanges(() => {
                for (const id of diff.removedEdges) {
                    if (graph.getMutableEdge(id)) {
                        graph.removeEdge(id)
                    }
                }
                for (const key of diff.removedNodes) {
                    if (graph.getMutableNode(key)) {
                        graph.removeNode(key)
                    }
                }
                for (const key of diff.removedNodes) {
                    this.styled.delete(key)
                }
                for (const id of diff.removedEdges) {
                    this.styled.delete(id)
                }
                for (const node of diff.addedNodes) {
                    graph.addNode(rawNode(node, counts.get(node.key), added[node.key], labels.get(node.key)))
                    this.styled.set(node.key, nodeSignature(node, counts.get(node.key), labels.get(node.key)))
                }
                for (const edge of diff.addedEdges) {
                    if (graph.getMutableNode(edge.from) && graph.getMutableNode(edge.to)) {
                        graph.addEdge(rawEdge(edge))
                        this.styled.set(edge.id, edgeSignature(edge))
                    }
                }
                // Changed looks, and the flow's looks for what was just added
                this.restyle()
            })
            graph.renderer.update(false)
            if (Object.keys(added).length) {
                this.$emit("positions", { positions: added, replace: false })
            }
            this.applySelection()
        },

        // ---- Looks: the base map, or the flow drawn over it
        baseSignatures(topology) {
            const counts = degrees(topology)
            const labels = displayLabels(topology)
            const styled = new Map()
            for (const node of topology.nodes) {
                styled.set(node.key, nodeSignature(node, counts.get(node.key), labels.get(node.key)))
            }
            for (const edge of topology.edges) {
                styled.set(edge.id, edgeSignature(edge))
            }
            return styled
        },
        // Gives every node and edge the look it should have now; sets only those whose look changes (the caller
        // repaints)
        restyle() {
            const graph = this.graph
            const topology = this.drawn
            if (!graph || !topology) {
                return
            }
            const counts = degrees(topology)
            const labels = this.labels
            for (const node of topology.nodes) {
                const look = this.nodeLook(node, counts.get(node.key), labels.get(node.key))
                if (this.styled.get(node.key) === look.signature) {
                    continue
                }
                const drawn = graph.getMutableNode(node.key)
                if (drawn) {
                    drawn.setStyle(look.style())
                    this.styled.set(node.key, look.signature)
                }
            }
            for (const edge of topology.edges) {
                const look = this.edgeLook(edge)
                if (this.styled.get(edge.id) === look.signature) {
                    continue
                }
                const drawn = graph.getMutableEdge(edge.id)
                if (drawn) {
                    drawn.setStyle(look.style())
                    this.styled.set(edge.id, look.signature)
                }
            }
        },
        // The look a node should have under the current lens: its signature, and its style (built only when needed)
        nodeLook(node, degree, label) {
            const overlay = this.overlay
            if (overlay && (overlay.kind === "provision" || overlay.kind === "removal")) {
                // The servers a new link would reach (Flow's look), or that a removal would cut off; the rest as usual
                const state = overlay.nodeStates.get(node.key)
                if (state) {
                    const look = overlay.kind === "removal" ? "cut_off" : state
                    return { signature: flowNodeSignature(node, degree, label, look), style: () => flowNodeStyle(node, degree, label, look) }
                }
                return { signature: nodeSignature(node, degree, label), style: () => nodeStyle(node, degree, label) }
            }
            if (overlay && overlay.kind === "boundary") {
                const state = overlay.nodeStates.get(node.key) || "inside"
                return { signature: boundaryNodeSignature(node, degree, label, state), style: () => boundaryNodeStyle(node, degree, label, state) }
            }
            if (overlay && overlay.kind === "organisations") {
                const state = overlay.nodeStates.get(node.key) || "outside"
                const variant = overlay.variantOf.has(node.key) ? overlay.variantOf.get(node.key) : null
                return { signature: orgNodeSignature(node, degree, label, state, variant), style: () => orgNodeStyle(node, degree, label, state, variant) }
            }
            if (overlay && overlay.kind === "trace") {
                const state = overlay.status.get(node.key) || "outside"
                const blocked = overlay.blocked.has(node.key)
                return { signature: traceNodeSignature(node, degree, label, state, blocked), style: () => traceNodeStyle(node, degree, label, state, blocked) }
            }
            if (overlay) {
                const state = overlay.status.get(node.key) || "unreached"
                return { signature: flowNodeSignature(node, degree, label, state), style: () => flowNodeStyle(node, degree, label, state) }
            }
            return { signature: nodeSignature(node, degree, label), style: () => nodeStyle(node, degree, label) }
        },
        edgeLook(edge) {
            const overlay = this.overlay
            if (overlay && (overlay.kind === "provision" || overlay.kind === "removal")) {
                return { signature: edgeSignature(edge), style: () => edgeStyle(edge) }
            }
            if (overlay && overlay.kind === "boundary") {
                const entry = overlay.edgeStates.get(edge.id) || { state: "inside" }
                return { signature: boundaryEdgeSignature(edge, entry), style: () => boundaryEdgeStyle(edge, entry) }
            }
            if (overlay && overlay.kind === "organisations") {
                const state = overlay.edgeStates.get(edge.id) || "quiet"
                return { signature: orgEdgeSignature(edge, state), style: () => orgEdgeStyle(edge, state) }
            }
            if (overlay) {
                const state = overlay.edgeStates.get(edge.id) || "untouched"
                return { signature: flowEdgeSignature(edge, state), style: () => flowEdgeStyle(edge, state) }
            }
            return { signature: edgeSignature(edge), style: () => edgeStyle(edge) }
        },

        // ---- Connect mode (a sync link drawn between two servers). Pivotick runs the gesture, MFC never lets it add the
        // edge: the pair is reported, the parent ends the mode and draws its own proposed edge. This keeps clear of
        // Pivotick's undo history and of its busy state while a decision is pending
        applyConnecting(on) {
            const manager = this.graph && this.graph.editing ? this.graph.editing.connectManager : null
            if (!manager || !this.ready) {
                return
            }
            if (on && !manager.isActive()) {
                manager.startNodeClickConnection()
            } else if (!on && manager.isActive()) {
                manager.exitClickConnectionMode()
            }
        },
        connectionValid(source, target) {
            return this.connecting && connectionCheck(this.connectEnds, String(source.id), String(target.id)).ok
        },
        connectionDrawn(context) {
            if (context && context.kind === "edge" && this.connecting) {
                const pair = { from: String(context.source.id), to: String(context.target.id) }
                // Once Pivotick has dropped its preview
                setTimeout(() => this.$emit("connect", pair), 0)
            }
            return false
        },
        // The edges the parent draws itself (`overlay.edges`: a proposed sync link), added, restyled and removed to
        // match it. The caller repaints
        applyProposal() {
            const graph = this.graph
            if (!graph || !this.ready) {
                return
            }
            const wanted = new Map(((this.overlay && this.overlay.edges) || []).map((edge) => [edge.id, edge]))
            graph.batchChanges(() => {
                for (const id of [...this.proposalIds.keys()]) {
                    if (!wanted.has(id)) {
                        if (graph.getMutableEdge(id)) {
                            graph.removeEdge(id)
                        }
                        this.proposalIds.delete(id)
                    }
                }
                for (const edge of wanted.values()) {
                    if (!graph.getMutableNode(edge.from) || !graph.getMutableNode(edge.to)) {
                        continue
                    }
                    const drawn = graph.getMutableEdge(edge.id)
                    if (!drawn) {
                        graph.addEdge({ id: edge.id, from: edge.from, to: edge.to, data: { id: edge.id, proposal: true }, style: proposalEdgeStyle(edge.state) })
                        this.proposalIds.set(edge.id, edge.state)
                    } else if (this.proposalIds.get(edge.id) !== edge.state) {
                        drawn.setStyle(proposalEdgeStyle(edge.state))
                        this.proposalIds.set(edge.id, edge.state)
                    }
                }
            })
        },

        // ---- Selection and emphasis
        element(id) {
            if (!this.graph || !id) {
                return null
            }
            return this.graph.getMutableNode(id) || this.graph.getMutableEdge(id) || null
        },
        applySelection() {
            if (!this.ready || !this.graph) {
                return
            }
            const element = this.element(this.selectedId)
            if (element) {
                this.graph.selectElement(element)
            } else {
                this.graph.deselectAll()
            }
            this.applyEmphasis()
        },
        applyEmphasis() {
            if (!this.ready || !this.graph) {
                return
            }
            const focus = this.focus || (this.selectedId ? neighbourhood(this.drawn, this.selectedId, this.index) : null)
            if (!focus || (focus.nodes.size === 0 && focus.edges.size === 0)) {
                this.graph.clearEmphasis()
                return
            }
            const elements = [...focus.nodes].map((key) => this.graph.getMutableNode(key))
                .concat([...focus.edges].map((id) => this.graph.getMutableEdge(id)))
                .filter(Boolean)
            this.graph.emphasiseElements(elements)
        },

        // ---- Camera
        canvasSize() {
            const canvas = this.$refs.canvas
            return { width: canvas ? canvas.clientWidth : 0, height: canvas ? canvas.clientHeight : 0 }
        },
        area() {
            const { width, height } = this.canvasSize()
            const inset = Object.assign({ top: 0, right: 0, bottom: 0, left: 0 }, this.insets)
            return { width, height, inset, w: Math.max(1, width - inset.left - inset.right), h: Math.max(1, height - inset.top - inset.bottom) }
        },
        // The viewport centre that puts graph point (x, y) in the middle of the uncovered area at `scale`
        aim(x, y, scale, animate) {
            const { inset } = this.area()
            this.graph.renderer.setViewport({
                x: x - (inset.left - inset.right) / 2 / scale,
                y: y - (inset.top - inset.bottom) / 2 / scale,
                scale,
                animate,
            })
        },
        transform() {
            const renderer = this.graph && this.graph.renderer
            return renderer && renderer.getZoomTransform ? renderer.getZoomTransform() : { k: 1, x: 0, y: 0 }
        },
        bounds(keys) {
            let x0 = Infinity
            let y0 = Infinity
            let x1 = -Infinity
            let y1 = -Infinity
            for (const node of this.graph.getMutableNodes()) {
                if ((keys && !keys.has(node.id)) || !Number.isFinite(node.x) || !Number.isFinite(node.y)) {
                    continue
                }
                x0 = Math.min(x0, node.x - 24)
                x1 = Math.max(x1, node.x + 24)
                y0 = Math.min(y0, node.y - 24)
                y1 = Math.max(y1, node.y + 36)
            }
            return Number.isFinite(x0) ? { x0, y0, x1, y1 } : null
        },
        fit(animate = true) {
            if (!this.graph) {
                return
            }
            const box = this.bounds(null)
            const { w, h } = this.area()
            if (!box) {
                return
            }
            const scale = Math.min(MAX_FIT_ZOOM, Math.max(MIN_ZOOM,
                Math.min((w - 2 * FIT_PADDING) / (box.x1 - box.x0), (h - 2 * FIT_PADDING) / (box.y1 - box.y0))))
            this.aim((box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2, scale, animate)
        },
        zoomBy(factor) {
            if (!this.graph) {
                return
            }
            const t = this.transform()
            const { width, height } = this.canvasSize()
            const scale = Math.min(MAX_ZOOM * 1.5, Math.max(MIN_ZOOM, t.k * factor))
            this.graph.renderer.setViewport({ x: (width / 2 - t.x) / t.k, y: (height / 2 - t.y) / t.k, scale, animate: true })
        },
        endsOf(id) {
            const edge = this.index && this.index.edges.get(id)
            return edge ? new Set([edge.from, edge.to]) : new Set([id])
        },
        // Is every point of `box` in the uncovered part of the canvas?
        visible(box) {
            const t = this.transform()
            const { width, height, inset } = this.area()
            const sx0 = box.x0 * t.k + t.x
            const sx1 = box.x1 * t.k + t.x
            const sy0 = box.y0 * t.k + t.y
            const sy1 = box.y1 * t.k + t.y
            return sx0 >= inset.left && sx1 <= width - inset.right && sy0 >= inset.top && sy1 <= height - inset.bottom
        },
        // Moves the camera only when the node (or both ends of the edge) is not in view
        reveal(id) {
            this.revealKeys(this.endsOf(id))
        },
        // Same, for a set of nodes (a finding's servers)
        revealKeys(keys) {
            if (!this.ready || !keys || keys.size === 0) {
                return
            }
            const box = this.bounds(keys)
            if (!box || this.visible(box)) {
                return
            }
            const { w, h } = this.area()
            const t = this.transform()
            const fits = Math.min((w - 2 * FIT_PADDING) / (box.x1 - box.x0), (h - 2 * FIT_PADDING) / (box.y1 - box.y0))
            const scale = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, Math.min(Math.max(t.k, 0.6), fits)))
            this.aim((box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2, scale, true)
        },
        // "Show on map": always centres it, zoomed in
        locate(id) {
            if (!this.ready) {
                return
            }
            const box = this.bounds(this.endsOf(id))
            if (!box) {
                return
            }
            const { w, h } = this.area()
            const fits = Math.min((w - 2 * FIT_PADDING) / (box.x1 - box.x0), (h - 2 * FIT_PADDING) / (box.y1 - box.y0))
            const scale = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, Math.min(fits, Math.max(this.transform().k, 1.2))))
            this.aim((box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2, scale, true)
        },
        // Lays the whole map out again; reports every position (they replace the saved layout)
        async rearrange() {
            if (!this.ready || !this.graph) {
                return
            }
            this.busy = "Re-arranging…"
            this.graph.clearEmphasis()
            try {
                for (const node of this.graph.getMutableNodes()) {
                    node.unfreeze()
                }
                await this.graph.simulation.changeLayout("force", { warmupTicks: "auto" })
                const settled = settleOutside(this.currentPositions(), this.drawn)
                this.pinAll(settled)
                this.$emit("positions", { positions: settled, replace: true })
                this.fit(true)
            } finally {
                this.busy = ""
                this.applyEmphasis()
            }
        },

        // ---- Tooltip: a few facts; the side column has the rest
        tooltip(element) {
            const id = element && element.id !== undefined ? String(element.id) : null
            const index = this.index
            if (!id || !index) {
                return null
            }
            const box = el("div", "fleet-map-tip")
            const node = index.nodes.get(id)
            if (node) {
                box.appendChild(el("div", "fleet-map-tip-title", (this.labels && this.labels.get(id)) || node.label))
                const kind = node.kind === "other_fleet" && node.fleet_name ? `${KIND_LABEL[node.kind]} · ${node.fleet_name}` : KIND_LABEL[node.kind]
                box.appendChild(el("div", "fleet-map-tip-sub", kind))
                if (node.kind === "managed" && node.ring && node.ring !== "ok") {
                    box.appendChild(el("div", `fleet-map-tip-state fleet-map-tip-${node.ring}`, RING_LABEL[node.ring]))
                }
                if (this.connecting) {
                    const check = endCheck(this.connectEnds, id)
                    if (!check.ok) {
                        box.appendChild(el("div", "fleet-map-tip-state fleet-map-tip-invalid", check.reason))
                    }
                    return box
                }
                if (this.overlay && (this.overlay.kind === "provision" || this.overlay.kind === "removal")) {
                    const state = this.overlay.nodeStates.get(id)
                    if (state) {
                        const text = this.overlay.kind === "removal" ? "Would stop receiving events" : state === "maybe" ? "May newly receive events" : "Newly receives events"
                        box.appendChild(el("div", `fleet-map-tip-state fleet-map-tip-${this.overlay.kind}`, text))
                    }
                    return box
                }
                if (this.overlay && this.overlay.kind === "boundary") {
                    box.appendChild(this.boundaryTipLine(id, node))
                    return box
                }
                if (this.overlay && this.overlay.kind === "trace") {
                    box.appendChild(this.traceTipLine(id))
                    return box
                }
                if (this.overlay && this.overlay.kind === "organisations") {
                    box.appendChild(this.orgTipLine(id))
                    return box
                }
                if (this.overlay) {
                    box.appendChild(this.flowTipLine(id))
                    return box
                }
                const edges = index.edgesOf.get(id) || []
                const out = edges.filter((edge) => edge.from === id && edge.events).length
                const incoming = edges.filter((edge) => edge.to === id && edge.events).length
                box.appendChild(el("div", "fleet-map-tip-sub", `Sends to ${out} · receives from ${incoming}`))
                return box
            }
            const edge = index.edges.get(id)
            const proposal = !edge && this.overlay && this.overlay.edges ? this.overlay.edges.find((entry) => entry.id === id) : null
            if (proposal) {
                const name = (key) => (this.labels && this.labels.get(key)) || key
                box.appendChild(el("div", "fleet-map-tip-title", `${name(proposal.from)} → ${name(proposal.to)}`))
                const words = { proposed: "Proposed sync link: not set up yet", pending: "Being set up…", failed: "Not set up" }
                box.appendChild(el("div", "fleet-map-tip-sub", words[proposal.state] || ""))
                return box
            }
            if (!edge) {
                return null
            }
            const from = index.nodes.get(edge.from)
            const to = index.nodes.get(edge.to)
            const name = (key, node) => (this.labels && this.labels.get(key)) || (node ? node.label : key)
            box.appendChild(el("div", "fleet-map-tip-title", `${name(edge.from, from)} → ${name(edge.to, to)}`))
            if (this.overlay && this.overlay.kind === "boundary") {
                const entry = this.overlay.edgeStates.get(id) || { state: "inside" }
                const line = el("div", "fleet-map-tip-sub")
                const mark = el("span", "fleet-map-tip-dot")
                mark.style.background = boundaryEdgeVisual(edge, entry).color
                line.appendChild(mark)
                const uncertain = entry.uncertain ? " · inferred or untested" : ""
                line.appendChild(document.createTextNode(BOUNDARY_EDGE_LABEL[entry.state] + uncertain))
                box.appendChild(line)
                return box
            }
            if (this.overlay && this.overlay.kind === "organisations") {
                box.appendChild(this.orgEdgeTipLine(edge))
                return box
            }
            if (this.overlay) {
                const state = this.overlay.edgeStates.get(id) || "untouched"
                const line = el("div", "fleet-map-tip-sub")
                const mark = el("span", "fleet-map-tip-dot")
                mark.style.background = flowEdgeVisual(edge, state).color
                line.appendChild(mark)
                line.appendChild(document.createTextNode(EDGE_STATE_LABEL[state]))
                box.appendChild(line)
                return box
            }
            const level = el("div", "fleet-map-tip-sub")
            const dot = el("span", "fleet-map-tip-dot")
            dot.style.background = edgeVisual(edge).color
            level.appendChild(dot)
            level.appendChild(document.createTextNode(edge.events ? LEVEL_LABEL[edge.level] || edge.level : "Carries no events"))
            box.appendChild(level)
            const count = (edge.mechanisms || []).length
            box.appendChild(el("div", "fleet-map-tip-sub", `${count} mechanism${count === 1 ? "" : "s"}${edge.redundancy_degraded ? " · redundancy degraded" : ""}`))
            return box
        },
        // "Receives your data · from 2 servers" / "Crosses the edge · 3 out, 1 in"
        boundaryTipLine(key, node) {
            const state = this.overlay.nodeStates.get(key) || "inside"
            const mine = (this.overlay.byNode.get(key) || []).filter(live)
            const parts = [BOUNDARY_NODE_LABEL[state]]
            if (OUTSIDE_KINDS.has(node.kind)) {
                const borders = new Set(mine.map((crossing) => crossing.inside)).size
                if (borders > 0) {
                    parts.push(`with ${borders} server${borders === 1 ? "" : "s"}`)
                }
            } else if (mine.length > 0) {
                const out = mine.filter((crossing) => crossing.direction === "out").length
                parts.push(`${out} out, ${mine.length - out} in`)
            }
            return el("div", `fleet-map-tip-state fleet-map-tip-boundary-${state}`, parts.join(" · "))
        },
        // "Holds a copy of an organisation · 2 conflicts"; a conflict picked: "Holds it · 11111111… as “CIRCL”"
        orgTipLine(key) {
            const overlay = this.overlay
            const state = overlay.nodeStates.get(key) || "outside"
            const parts = [ORG_NODE_LABEL[state]]
            const picked = overlay.picked
            if (picked && (state === "variant" || state === "copy")) {
                const held = picked.variants
                    .map((variant) => ({ variant, holder: variant.servers.find((entry) => entry.node === key) }))
                    .filter((entry) => entry.holder)
                parts[0] = state === "copy" ? "Holds it twice" : "Holds it"
                parts.push(held.map((entry) => (picked.kind === "uuid" ? `${variantLabel(picked, entry.variant)} as “${entry.holder.name}”` : `as “${entry.holder.name}”`)).join(", "))
            } else if (!picked && state !== "agrees") {
                const count = (overlay.byNode.get(key) || []).length
                if (count > 0) {
                    parts.push(`${count} conflict${count === 1 ? "" : "s"}`)
                }
            }
            return el("div", `fleet-map-tip-state fleet-map-tip-org-${state}`, parts.join(" · "))
        },
        // The state of a flow, then the organisations it carries across
        orgEdgeTipLine(edge) {
            const overlay = this.overlay
            const state = overlay.edgeStates.get(edge.id) || "quiet"
            const wrap = el("div", "fleet-map-tip-org-edge")
            const line = el("div", "fleet-map-tip-sub")
            const mark = el("span", "fleet-map-tip-dot")
            mark.style.background = orgEdgeVisual(edge, state).color
            line.appendChild(mark)
            line.appendChild(document.createTextNode(ORG_EDGE_LABEL[state]))
            wrap.appendChild(line)
            const carried = (overlay.byEdge.get(edge.id) || []).filter((entry) => !overlay.picked || entry.conflict.id === overlay.picked.id)
            if (carried.length) {
                const names = [...new Set(carried.map((entry) => entry.item.name))]
                wrap.appendChild(el("div", "fleet-map-tip-sub", names.length > 3 ? `${names.slice(0, 3).join(", ")} and ${names.length - 3} more` : names.join(", ")))
            }
            return wrap
        },
        // "Holds it · Synced copy · published · All communities" / "Should hold it, doesn't · on its event blocklist"
        traceTipLine(key) {
            const state = this.overlay.status.get(key) || "outside"
            const answer = this.overlay.byKey.get(key)
            const parts = [TRACE_STATE_LABEL[state]]
            if (state === "older" && answer && answer.copy && Number.isFinite(answer.copy.timestamp)) {
                parts.push(`version of ${new Date(answer.copy.timestamp * 1000).toLocaleString()}`)
            } else if (answer && answer.state === "present") {
                parts.push(copyText(answer.copy))
            } else if (this.overlay.blocked.has(key)) {
                parts.push("on its event blocklist")
            } else if (state === "failed" && answer && answer.summary) {
                parts.push(answer.summary)
            }
            return el("div", `fleet-map-tip-state fleet-map-tip-trace-${state}`, parts.join(" · "))
        },
        // "Reached · 2 hops · at the next pull"
        flowTipLine(key) {
            const state = this.overlay.status.get(key) || "unreached"
            const entry = (this.overlay.nodes && this.overlay.nodes[key]) || {}
            const parts = [STATUS_LABEL[state]]
            if ((state === "reached" || state === "maybe") && Number.isFinite(entry.hops)) {
                parts.push(`${entry.hops} hop${entry.hops === 1 ? "" : "s"}`)
                parts.push(entry.timing === "immediate" ? "immediately" : "at the next pull")
            }
            return el("div", `fleet-map-tip-state fleet-map-tip-flow-${state}`, parts.join(" · "))
        },
    },
}
</script>

<style scoped>
.fleet-map {
    position: relative;
    width: 100%;
    height: 100%;
}

.fleet-map-canvas {
    position: absolute;
    inset: 0;
}

.fleet-map-busy {
    position: absolute;
    left: 50%;
    top: 50%;
    transform: translate(-50%, -50%);
    padding: 8px 14px;
    border-radius: 6px;
    background: rgba(255, 255, 255, 0.94);
    box-shadow: 0 2px 10px rgba(33, 45, 64, 0.12);
    color: #003a5a;
    font-size: 0.875rem;
    pointer-events: none;
}

.fleet-map-fade-enter-active,
.fleet-map-fade-leave-active {
    transition: opacity 180ms;
}

.fleet-map-fade-enter,
.fleet-map-fade-leave-to {
    opacity: 0;
}
</style>

<style>
/* Pivotick draws outside Vue's scope. It defines its theme variables on its own `.pivotick` element, so they are
   overridden there, with a selector that outranks its theme rules: MFC's logo colours, no grid, no pulsing */
.fleet-map .fleet-map-canvas .pivotick {
    --pvt-bg: #f8f9fb;
    --pvt-graph-grid-color: transparent;
    --pvt-font-family: inherit;
    --pvt-theme-primary: #30a1db;
    --pvt-selection-color: #30a1db;
    --pvt-selection-stroke-color: #30a1db;
    --pvt-node-text-color: #003a5a;
    --pvt-node-selected-color: #30a1db;
    --pvt-node-selected-stroke: #30a1db;
    --pvt-node-selected-stroke-width: 3;
    --pvt-node-selected-filter: drop-shadow(0 0 4px rgba(48, 161, 219, 0.9));
    --pvt-node-selected-animation: none;
    --pvt-node-selected-big-animation: none;
    --pvt-edge-selected-stroke: #30a1db;
    --pvt-edge-selected-stroke-width: 4;
    --pvt-edge-selected-stroke-opacity: 0.9;
    --pvt-edge-label-color: #003a5a;
    --pvt-edge-label-bg: rgba(255, 255, 255, 0.82);
    --pvt-group-color: #30a1db;
    --pvt-chrome-bg: #ffffff;
    --pvt-chrome-border: #dfe1e2;
    --pvt-chrome-shadow: 0 1px 2px rgba(33, 45, 64, 0.06), 0 4px 12px rgba(33, 45, 64, 0.08);
    width: 100%;
    height: 100%;
    font-family: inherit;
}

/* Node labels: navy text on a light pill below the node, not the edge-label grey */
.fleet-map .fleet-map-canvas .pvt-node-label {
    fill: #003a5a;
    font-weight: 500;
}

.fleet-map .fleet-map-canvas .pvt-node-label-group rect {
    fill: rgba(248, 249, 251, 0.85);
}

/* The fleet's hull: a light chip with its name; no ×, which would fold the whole fleet into one dot */
.fleet-map .fleet-map-canvas .pvt-group-chips .pvt-group-chip {
    height: 20px;
    padding: 0 7px 0 0;
    background: rgba(255, 255, 255, 0.9);
    color: #1d71b8;
    border: 1px solid rgba(48, 161, 219, 0.45);
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.02em;
}

.fleet-map .fleet-map-canvas .pvt-group-chips .pvt-group-chip-shell {
    transform: scale(calc(1 / var(--fleet-map-zoom, 1)));
    transform-origin: center;
}

.fleet-map .fleet-map-canvas .pvt-group-chips .pvt-group-chip-label {
    padding-left: 7px;
}

.fleet-map .fleet-map-canvas .pvt-group-chips .pvt-group-chip-close {
    display: none;
}

.fleet-map .fleet-map-canvas .pvt-group-outlines .pvt-group-outline {
    opacity: 0.1;
}

.fleet-map-tip {
    max-width: 260px;
    font-size: 0.8rem;
    line-height: 1.35;
}

.fleet-map-tip-title {
    font-weight: 600;
    color: #003a5a;
}

.fleet-map-tip-sub {
    color: #616263;
}

.fleet-map-tip-state {
    font-weight: 600;
}

.fleet-map-tip-wont_forward {
    color: #b52a37;
}

/* The connect gesture's preview line, in MFC's colours. Pivotick's own tooltip header (its editing tools show it) is not
   used: MFC's tooltips carry their own title */
.fleet-map .fleet-map-canvas .pvt-shadow-edge {
    stroke: #1d71b8;
    opacity: 0.9;
}

.fleet-map .fleet-map-canvas .pvt-shadow-edge--invalid {
    stroke: #dc3545;
}

.fleet-map .pvt-tooltip-topbar {
    display: none;
}

.fleet-map-tip-invalid {
    color: #842029;
}

.fleet-map-tip-provision {
    color: #1d71b8;
}

.fleet-map-tip-removal {
    color: #842029;
}

.fleet-map-tip-config_outdated {
    color: #9a6b00;
}

.fleet-map-tip-flow-source,
.fleet-map-tip-flow-reached {
    color: #1d71b8;
}

.fleet-map-tip-flow-maybe {
    color: #2c649d;
}

.fleet-map-tip-flow-cut_off {
    color: #b52a37;
}

.fleet-map-tip-flow-unreached {
    color: #616263;
}

.fleet-map-tip-trace-origin,
.fleet-map-tip-trace-entry,
.fleet-map-tip-trace-there,
.fleet-map-tip-trace-expected {
    color: #1d71b8;
}

.fleet-map-tip-trace-older {
    color: #9a6b00;
}

.fleet-map-tip-trace-unexplained {
    color: #29235c;
}

.fleet-map-tip-trace-missing {
    color: #b52a37;
}

.fleet-map-tip-trace-absent,
.fleet-map-tip-trace-unsure,
.fleet-map-tip-trace-failed,
.fleet-map-tip-trace-asking,
.fleet-map-tip-trace-not_asked,
.fleet-map-tip-trace-expected_maybe,
.fleet-map-tip-trace-outside {
    color: #616263;
}

.fleet-map-tip-boundary-receives {
    color: #29235c;
}

.fleet-map-tip-boundary-sends {
    color: #1d71b8;
}

.fleet-map-tip-boundary-border {
    color: #003a5a;
}

.fleet-map-tip-boundary-quiet,
.fleet-map-tip-boundary-inside {
    color: #616263;
}

.fleet-map-tip-org-copy,
.fleet-map-tip-org-conflict {
    color: #9a6b00;
}

.fleet-map-tip-org-variant,
.fleet-map-tip-org-renamed {
    color: #29235c;
}

.fleet-map-tip-org-agrees,
.fleet-map-tip-org-absent,
.fleet-map-tip-org-not_compared,
.fleet-map-tip-org-outside {
    color: #616263;
}

.fleet-map-tip-dot {
    display: inline-block;
    width: 8px;
    height: 8px;
    border-radius: 50%;
    margin-right: 6px;
}
</style>
