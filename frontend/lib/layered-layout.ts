export interface LayoutNode {
  id: string;
  width: number;
  height: number;
}

export interface LayoutEdge {
  source: string;
  target: string;
}

export interface LayoutOptions {
  direction: "RIGHT" | "DOWN";
  layerGap: number;
  nodeGap: number;
  componentGap: number;
  padding?: number;
}

export function layoutGraph(
  inputNodes: LayoutNode[],
  inputEdges: LayoutEdge[],
  options: LayoutOptions
): Record<string, { x: number; y: number }> {
  const nodes = inputNodes
    .filter((node) => node.id && Number.isFinite(node.width) && Number.isFinite(node.height))
    .map((node) => ({ ...node, width: Math.max(1, node.width), height: Math.max(1, node.height) }))
    .sort((left, right) => left.id.localeCompare(right.id));
  const nodeById = new Map(nodes.map((node) => [node.id, node]));
  const edges = inputEdges
    .filter((edge) => edge.source !== edge.target && nodeById.has(edge.source) && nodeById.has(edge.target))
    .sort((left, right) => `${left.source}\0${left.target}`.localeCompare(`${right.source}\0${right.target}`));
  const neighbors = new Map(nodes.map((node) => [node.id, new Set<string>()]));
  for (const edge of edges) {
    neighbors.get(edge.source)?.add(edge.target);
    neighbors.get(edge.target)?.add(edge.source);
  }

  const components: string[][] = [];
  const visited = new Set<string>();
  for (const node of nodes) {
    if (visited.has(node.id)) continue;
    const component: string[] = [];
    const queue = [node.id];
    visited.add(node.id);
    while (queue.length) {
      const id = queue.shift()!;
      component.push(id);
      const next = [...(neighbors.get(id) ?? [])].sort((left, right) => left.localeCompare(right));
      for (const neighbor of next) {
        if (visited.has(neighbor)) continue;
        visited.add(neighbor);
        queue.push(neighbor);
      }
    }
    components.push(component.sort((left, right) => left.localeCompare(right)));
  }

  const positions: Record<string, { x: number; y: number }> = {};
  const padding = options.padding ?? 0;
  let componentOffset = padding;

  for (const component of components) {
    const ids = new Set(component);
    const componentEdges = edges.filter((edge) => ids.has(edge.source) && ids.has(edge.target));
    const incoming = new Map(component.map((id) => [id, 0]));
    const outgoing = new Map(component.map((id) => [id, [] as string[]]));
    for (const edge of componentEdges) {
      incoming.set(edge.target, (incoming.get(edge.target) ?? 0) + 1);
      outgoing.get(edge.source)?.push(edge.target);
    }
    for (const targets of outgoing.values()) targets.sort((left, right) => left.localeCompare(right));

    const layer = new Map(component.map((id) => [id, 0]));
    const ready = component.filter((id) => incoming.get(id) === 0);
    const processed = new Set<string>();
    while (ready.length) {
      ready.sort((left, right) => left.localeCompare(right));
      const id = ready.shift()!;
      processed.add(id);
      for (const target of outgoing.get(id) ?? []) {
        layer.set(target, Math.max(layer.get(target) ?? 0, (layer.get(id) ?? 0) + 1));
        incoming.set(target, (incoming.get(target) ?? 1) - 1);
        if (incoming.get(target) === 0) ready.push(target);
      }
    }
    // Cycles cannot be topologically ordered. Keep their nodes together in a
    // deterministic layer; the node gap still guarantees no overlap.
    for (const id of component) if (!processed.has(id)) layer.set(id, 0);

    const groups = new Map<number, LayoutNode[]>();
    for (const id of component) {
      const depth = layer.get(id) ?? 0;
      const group = groups.get(depth) ?? [];
      group.push(nodeById.get(id)!);
      groups.set(depth, group);
    }
    const depths = [...groups.keys()].sort((left, right) => left - right);
    let layerOffset = padding;
    let componentSpan = 0;
    for (const depth of depths) {
      const group = groups.get(depth)!.sort((left, right) => left.id.localeCompare(right.id));
      let crossOffset = componentOffset;
      let layerThickness = 0;
      for (const node of group) {
        if (options.direction === "RIGHT") {
          positions[node.id] = { x: layerOffset, y: crossOffset };
          crossOffset += node.height + options.nodeGap;
          layerThickness = Math.max(layerThickness, node.width);
        } else {
          positions[node.id] = { x: crossOffset, y: layerOffset };
          crossOffset += node.width + options.nodeGap;
          layerThickness = Math.max(layerThickness, node.height);
        }
      }
      componentSpan = Math.max(componentSpan, crossOffset - componentOffset - options.nodeGap);
      layerOffset += layerThickness + options.layerGap;
    }
    componentOffset += Math.max(componentSpan, 1) + options.componentGap;
  }

  return positions;
}
