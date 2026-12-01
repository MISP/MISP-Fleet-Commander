// The map model in Pivotick's terms: raw nodes and edges with their styles, and the options the canvas is created
// with. Kept free of Vue and of the Pivotick module itself so it can be tested on its own.

import { COLORS, degrees, displayLabels, edgeVisual, nodeVisual } from "./mapModel"

export const REDUNDANCY_MARKER = "mfcRedundancy"

export function nodeStyle(node, degree, label) {
    const visual = nodeVisual(node, degree, label)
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
        style.badges = [{
            position: "ne",
            color: visual.badge.color,
            iconClass: visual.badge.icon,
            title: visual.badge.title,
        }]
    }
    return style
}

export function edgeStyle(edge) {
    const visual = edgeVisual(edge)
    const style = {
        strokeColor: visual.color,
        strokeWidth: visual.width,
        opacity: visual.opacity,
        dashed: visual.dashed,
        animateDash: false,
        curveStyle: "bidirectional",
        markerEnd: "arrow",
    }
    // Pivotick merges styles: say explicitly that there is no start marker, so a live update can remove one
    style.markerStart = visual.redundancyMarker ? REDUNDANCY_MARKER : null
    return { edge: style }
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
