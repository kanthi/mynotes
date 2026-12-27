# Replicated Log & Consensus Simulation

Consensus algorithms (like Raft) are famous for subtle edge cases: two nodes thinking they are leader in the same term, or a newly elected leader overwriting a committed entry. Instead of testing against slow Docker containers, Blood lets you run a simulated 3-node cluster under `std.tasks.Tasks.Deterministic` and verify safety and liveness invariants with `pkg/verify`.

![Deterministic Replicated Log and Consensus Simulation](../../images/diagram-consensus-sim.svg)

## Modeling Cluster State & In-Memory Faulty Network

Represent each replica as a pure struct and route all RPCs through a deterministic `SimNet` that can drop, delay, or partition traffic according to a `std.Tape` seed:

```blood
pub enum Role {
    Follower,
    Candidate,
    Leader,
}

pub struct LogEntry {
    pub term: u64,
    pub value: u64,
}

pub struct Node {
    pub id: u64,
    pub term: u64,
    pub role: Role,
    pub voted_for: Option<u64>,
    pub log: Vec<LogEntry>,
    pub commit_index: u64,
}

pub struct Cluster {
    pub nodes: Vec<Node>,
    pub partitioned_node: Option<u64>,
}

pub fn new_cluster() -> Cluster {
    let nodes = Vec.new<Node>();
    let i: u64 = 0;
    while i < 3 {
        nodes.push(Node {
            id: i,
            term: 0,
            role: Role.Follower,
            voted_for: Option.None,
            log: Vec.new<LogEntry>(),
            commit_index: 0,
        });
        i += 1;
    }
    Cluster { nodes, partitioned_node: Option.None }
}
```

## Quorum Election & Log Replication Step

A candidate wins an election only if it receives votes from a majority (`>= 2` of 3 nodes) that are not partitioned from it and have not already voted in the same term:

```blood
pub fn can_communicate(c: view Cluster, a: u64, b: u64) -> bool {
    match c.partitioned_node {
        Option.None => true,
        Option.Some(iso) => (a == iso && b == iso) || (a != iso && b != iso),
    }
}

pub fn trigger_election(mut c: Cluster, candidate_id: u64) -> bool {
    let next_term = c.nodes.get_view(candidate_id).term + 1;
    let cand = c.nodes.get_mut(candidate_id);
    cand.term = next_term;
    cand.role = Role.Candidate;
    cand.voted_for = Option.Some(candidate_id);

    let votes: u64 = 1;
    let peer: u64 = 0;
    while peer < c.nodes.len() {
        if peer != candidate_id && can_communicate(c, candidate_id, peer) {
            let p = c.nodes.get_mut(peer);
            if p.term < next_term {
                p.term = next_term;
                p.role = Role.Follower;
                p.voted_for = Option.Some(candidate_id);
                votes += 1;
            }
        }
        peer += 1;
    }

    if votes >= 2 {
        c.nodes.get_mut(candidate_id).role = Role.Leader;
        true
    } else {
        false
    }
}
```

## Checking Election Safety Across Arbitrary Partitions

Election Safety requires that **at most one leader exists for any given term**. Using `std.Tape`, randomize elections, partitions, and heals across hundreds of steps and assert safety after every single transition:

```blood
fn assert_election_safety(c: view Cluster) {
    let i: u64 = 0;
    while i < c.nodes.len() {
        let j = i + 1;
        while j < c.nodes.len() {
            let a = c.nodes.get_view(i);
            let b = c.nodes.get_view(j);
            let both_leaders = match (a.role, b.role) {
                (Role.Leader, Role.Leader) => true,
                _ => false,
            };
            if both_leaders {
                std.assert(a.term != b.term);
            }
            j += 1;
        }
        i += 1;
    }
}

@test
fn election_safety_holds_under_random_partitions(seed: u64, mut random: std.Tape) {
    provide { std.tasks.Tasks.Deterministic(seed) } {
        let cluster = new_cluster();
        let step: u64 = 0;
        while step < 200 {
            let action = random.u64_range(0, 4);
            match action {
                0 => {
                    let iso = random.u64_range(0, 3);
                    cluster.partitioned_node = Option.Some(iso);
                }
                1 => {
                    cluster.partitioned_node = Option.None;
                }
                _ => {
                    let cand = random.u64_range(0, 3);
                    let _ = trigger_election(mut cluster, cand);
                }
            }
            assert_election_safety(cluster);
            step += 1;
        }
    }
}
```

### Extending to `pkg/verify` Model Checking

Once your step transitions are pure, wrap `Cluster` in a `verify.spec<Model, Cluster, ClusterAction>` to run exhaustive `try_explore` state-space searches and `verify.liveness` checks (confirming that after `partitioned_node` heals to `Option.None`, all three replicas converge to the same `commit_index`).
