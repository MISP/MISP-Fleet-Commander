// The map model in Pivotick's terms: raw nodes and edges with their styles, and the options the canvas is created
// with. Kept free of Vue and of the Pivotick module itself so it can be tested on its own.

import { COLORS, degrees, displayLabels, edgeVisual, nodeVisual } from "./mapModel"
import { flowEdgeVisual, flowNodeVisual } from "./flowModel"
import { boundaryEdgeVisual, boundaryNodeVisual } from "./boundaryModel"
import { orgEdgeVisual, orgNodeVisual } from "./orgModel"
import { traceNodeVisual } from "./traceModel"

export const REDUNDANCY_MARKER = "mfcRedundancy"
export const STOP_MARKER = "mfcStop"
export const GATE_MARKER = "mfcGate"

export function nodeStyle(node, degree, label) {
    return nodeStyleOf(nodeVisual(node, degree, label))
}

// The same node in a flow (`state`: source, reached, maybe, cut_off, unreached)
export function flowNodeStyle(node, degree, label, state) {
    return nodeStyleOf(flowNodeVisual(node, degree, label, state))
}

// The same node at the boundary (`state`: see boundaryModel's NODE_STATE_LABEL)
export function boundaryNodeStyle(node, degree, label, state) {
    return nodeStyleOf(boundaryNodeVisual(node, degree, label, state))
}

// The same node in the Organisations lens (`state`: see orgModel's NODE_STATE_LABEL; `variant`: its position in the
// picked conflict, or null)
export function orgNodeStyle(node, degree, label, state, variant) {
    return nodeStyleOf(orgNodeVisual(node, degree, label, state, variant))
}

// The same node in a real event's trace (`state`: see traceModel's TRACE_STATE_LABEL; `blocked`: on its blocklist)
export function traceNodeStyle(node, degree, label, state, blocked) {
    return nodeStyleOf(traceNodeVisual(node, degree, label, state, blocked))
}

function nodeStyleOf(visual) {
    const style = {
        shape: visual.shape,
        size: visual.radius,
        color: visual.fill,
        strokeColor: visual.stroke,
        strokeWidth: visual.strokeWidth,
        text: visual.label,
        textColor: visual.labelColor,
        textFontSize: visual.labelSize,
        textVerticalShift: -1,
        textTruncate: false,
        badges: [],
    }
    if (visual.badge) {
        style.badges.push({
            position: "ne",
            color: visual.badge.color,
            iconClass: visual.badge.icon,
            title: visual.badge.title,
        })
    }
    if (visual.flowBadge) {
        style.badges.push({
            position: "nw",
            color: visual.flowBadge.color,
            iconClass: visual.flowBadge.icon,
            title: visual.flowBadge.title,
        })
    }
    return style
}

export function edgeStyle(edge) {
    return edgeStyleOf(edgeVisual(edge))
}

// The same edge in a flow (`state`: see flowModel's EDGE_STATE_LABEL)
export function flowEdgeStyle(edge, state) {
    return edgeStyleOf(flowEdgeVisual(edge, state))
}

// The same edge at the boundary (`entry`: boundaryModel's edgeState)
export function boundaryEdgeStyle(edge, entry) {
    return edgeStyleOf(boundaryEdgeVisual(edge, entry))
}

// The same edge in the Organisations lens (`state`: see orgModel's EDGE_STATE_LABEL)
export function orgEdgeStyle(edge, state) {
    return edgeStyleOf(orgEdgeVisual(edge, state))
}

function edgeStyleOf(visual) {
    const style = {
        strokeColor: visual.color,
        strokeWidth: visual.width,
        opacity: visual.opacity,
        dashed: visual.dashed,
        animateDash: false,
        curveStyle: "bidirectional",
        markerEnd: visual.marker === "stop" ? STOP_MARKER : "arrow",
    }
    // Pivotick merges styles: say explicitly that there is no start marker, so a live update can remove one
    style.markerStart = visual.gate ? GATE_MARKER : visual.redundancyMarker ? REDUNDANCY_MARKER : null
    return { edge: style }
}

// A sync link the map draws before it exists (provisionModel's proposalEdges): `proposed` while its panel is open,
// `pending` (moving dashes) while the job runs, `failed` once rolled back
export function proposalEdgeStyle(state) {
    const color = state === "failed" ? COLORS.broken : state === "pending" ? COLORS.blue : COLORS.sky
    return {
        edge: {
            strokeColor: color,
            strokeWidth: 2.6,
            opacity: 1,
            dashed: true,
            animateDash: state === "pending",
            curveStyle: "bidirectional",
            markerEnd: "arrow",
            markerStart: null,
        },
    }
}

// A node as Pivotick takes it; `position` pins it where the saved layout put it
export function rawNode(node, degree, position, label) {
    const raw = { id: node.key, data: { key: node.key, kind: node.kind }, style: nodeStyle(node, degree, label) }
    if (position) {
        raw.x = position.x
        raw.y = position.y
        raw.fx = position.x
        raw.fy = position.y
    }
    return raw
}

export function rawEdge(edge) {
    return { id: edge.id, from: edge.from, to: edge.to, data: { id: edge.id }, style: edgeStyle(edge) }
}

// Every node and edge of the map; `positions` (node key → {x, y}) may cover all of them, some of them, or none
export function rawGraph(topology, positions) {
    const counts = degrees(topology)
    const labels = displayLabels(topology)
    const nodes = (topology.nodes || []).map((node) => rawNode(node, counts.get(node.key), positions && positions[node.key], labels.get(node.key)))
    const keys = new Set(nodes.map((node) => node.id))
    const edges = (topology.edges || []).filter((edge) => keys.has(edge.from) && keys.has(edge.to)).map(rawEdge)
    return { nodes, edges }
}

// The canvas options. `pinned`: every node has a saved position, so nothing is simulated on open.
export function graphOptions({ pinned, callbacks, simulationCallbacks, tooltip, hullLabel, managedKeys }) {
    return {
        isDirected: true,
        UI: {
            mode: "viewer",
            theme: "light",
            navigation: { enabled: false },
            contextMenu: { enabled: false },
            emptyState: false,
            notifications: { enabled: false },
            legend: false,
            table: false,
            minimap: { position: "bottom-right", width: 180, collapsed: false },
            tooltip: { render: tooltip, allowPinning: false },
            simplify: {
                rules: [{
                    kind: "custom",
                    id: "fleet-hull",
                    label: "Fleet",
                    minSize: 1,
                    partition: (view) => new Map(view.nodes
                        .filter((node) => managedKeys.has(node.id))
                        .map((node) => [node.id, "fleet"])),
                }],
                colorOf: () => COLORS.sky,
            },
        },
        render: {
            minLabelFontSize: 8,
            enableFocusMode: false,
            markerStyleMap: {
                [REDUNDANCY_MARKER]: {
                    pathD: "M5,5m-3.4,0a3.4,3.4 0 1,0 6.8,0a3.4,3.4 0 1,0 -6.8,0",
                    viewBox: "0 0 10 10",
                    refX: 5,
                    refY: 5,
                    markerWidth: 9,
                    markerHeight: 9,
                    markerUnits: "userSpaceOnUse",
                    orient: 0,
                    fill: COLORS.degraded,
                },
                // A bar across the edge just before its receiver: the event stops here (no fill: it follows the edge)
                [STOP_MARKER]: {
                    pathD: "M0,-5.5L2.6,-5.5L2.6,5.5L0,5.5Z",
                    viewBox: "0 -6 10 12",
                    refX: 7,
                    refY: 0,
                    markerWidth: 11,
                    markerHeight: 13,
                    markerUnits: "userSpaceOnUse",
                    orient: "auto",
                },
                // A hollow diamond just out of the sender: what leaves goes through filters (no fill: it follows the edge)
                [GATE_MARKER]: {
                    pathD: "M0,5L5,0L10,5L5,10Z M2.7,5L5,7.3L7.3,5L5,2.7Z",
                    viewBox: "0 0 10 10",
                    refX: -1.5,
                    refY: 5,
                    markerWidth: 11,
                    markerHeight: 11,
                    markerUnits: "userSpaceOnUse",
                    orient: "auto",
                },
            },
            groupOutline: () => hullLabel(),
        },
        simulation: Object.assign(
            { freezeNodesOnDrag: true, callbacks: simulationCallbacks || {} },
            pinned ? { warmupTicks: 0 } : {},
        ),
        callbacks,
    }
}
