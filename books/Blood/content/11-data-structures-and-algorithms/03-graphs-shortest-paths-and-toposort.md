# Graphs, Shortest Paths & Topological Sort

Graphs appear everywhere in systems software: build dependency DAGs, service `layer` initialization graphs, packet routing tables, and deadlock detectors. Representing vertices as dense integer IDs (`0..V`) keeps traversal loops fast and ownership-friendly.

## Compact Adjacency List Representation

```blood
pub struct WeightedEdge {
    pub to: u64,
    pub weight: u64,
}

pub struct Graph {
    pub adj: Vec<Vec<WeightedEdge>>,
}

pub fn new_graph(vertices: u64) -> Graph {
    let adj = Vec.with_capacity(vertices);
    let i: u64 = 0;
    while i < vertices {
        adj.push(Vec.new<WeightedEdge>());
        i += 1;
    }
    Graph { adj }
}

pub fn add_edge(mut g: Graph, from: u64, to: u64, weight: u64) {
    g.adj.get_mut(from).push(WeightedEdge { to, weight });
}
```

## Kahn's Topological Sort (Cycle Detection Included)

Blood's own `provide { ... }` layer resolver orders service dependencies topologically and rejects cycles at compile time. Here is the same algorithm in Blood using Kahn's in-degree queue:

```blood
pub enum GraphError {
    CycleDetected,
}

pub fn topo_sort(g: view Graph) -> Vec<u64> fails { GraphError } {
    let n = g.adj.len();
    let in_deg = Vec.with_capacity(n);
    let i: u64 = 0;
    while i < n {
        in_deg.push(0);
        i += 1;
    }

    let u: u64 = 0;
    while u < n {
        for e in g.adj.get_view(u) {
            in_deg.set(e.to, in_deg.get(e.to) + 1);
        }
        u += 1;
    }

    let queue = Vec.new<u64>();
    let v: u64 = 0;
    while v < n {
        if in_deg.get(v) == 0 {
            queue.push(v);
        }
        v += 1;
    }

    let order = Vec.with_capacity(n);
    let head: u64 = 0;
    while head < queue.len() {
        let cur = queue.get(head);
        head += 1;
        order.push(cur);

        for e in g.adj.get_view(cur) {
            let next_deg = in_deg.get(e.to) - 1;
            in_deg.set(e.to, next_deg);
            if next_deg == 0 {
                queue.push(e.to);
            }
        }
    }

    if order.len() != n {
        fail GraphError.CycleDetected;
    }
    order
}
```

## Dijkstra's Shortest Path

For non-negative edge weights, Dijkstra computes shortest path distances from a `source` vertex in $O((V + E) \log V)$ when backed by a min-heap (or $O(V^2)$ for small dense graphs):

```blood
pub fn dijkstra(g: view Graph, source: u64) -> Vec<u64> {
    let inf: u64 = 1_000_000_000_000;
    let n = g.adj.len();
    let dist = Vec.with_capacity(n);
    let visited = Vec.with_capacity(n);

    let i: u64 = 0;
    while i < n {
        dist.push(inf);
        visited.push(false);
        i += 1;
    }
    dist.set(source, 0);

    let step: u64 = 0;
    while step < n {
        let best_u = Option.None<u64>;
        let best_d = inf;
        let cand: u64 = 0;
        while cand < n {
            if !visited.get(cand) && dist.get(cand) < best_d {
                best_d = dist.get(cand);
                best_u = Option.Some(cand);
            }
            cand += 1;
        }

        match best_u {
            Option.None => break,
            Option.Some(u) => {
                visited.set(u, true);
                for e in g.adj.get_view(u) {
                    let alt = best_d + e.weight;
                    if alt < dist.get(e.to) {
                        dist.set(e.to, alt);
                    }
                }
            }
        }
        step += 1;
    }
    dist
}
```

## Verifying DAG Ordering & Triangle Inequality

```blood
@test
fn toposort_respects_all_edges_and_detects_cycles() {
    let g = new_graph(4);
    add_edge(mut g, 0, 1, 1);
    add_edge(mut g, 0, 2, 1);
    add_edge(mut g, 1, 3, 1);
    add_edge(mut g, 2, 3, 1);

    let order = topo_sort(g) ?? panic("DAG should sort cleanly");
    std.assert_eq(order.get(0), 0);
    std.assert_eq(order.get(3), 3);

    // Introduce a cycle 3 -> 0
    add_edge(mut g, 3, 0, 1);
    let cyclic = try topo_sort(g);
    std.assert(cyclic.is_err());
}

@test
fn dijkstra_finds_cheaper_multi_hop_route() {
    let g = new_graph(3);
    add_edge(mut g, 0, 2, 10);
    add_edge(mut g, 0, 1, 3);
    add_edge(mut g, 1, 2, 4);

    let dists = dijkstra(g, 0);
    std.assert_eq(dists.get(2), 7);
}
```
