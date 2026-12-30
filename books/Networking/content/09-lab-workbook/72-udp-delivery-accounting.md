# Lab 72 — Separate UDP Arrivals from Queue Drops

A worker stops draining a queue for one short burst. Can its missing records be explained even if every datagram reached the socket? Reproduce the [six-record report](../08-transport-and-applications/09p-udp-delivery-accounting.md) with Python 3 and two IPv4 loopback sockets. No elevated privileges or container images are needed.

## Predict before running

The producer deliberately sends IDs out of order and repeats 102. Each send is followed by a receive before the next send. This makes the delivery order an experimental input. The sixth read represents a reporting cutoff, independent of wall-clock speed.

The list named `accepted` models a queue whose consumer is paused until the entire burst ends. On overflow it rejects the arriving item. Write down the IDs that occupy four slots, then predict how many distinct measurements the worker will see with seven slots.

## Replay the same burst twice

Save as `replay.py` and run `python3 replay.py` with assertions enabled. The extra byte in the receive buffer makes an overlong two-byte record fail the length check on systems that truncate the payload. A socket timeout means the experiment did not complete.

```python
from collections import Counter
from socket import AF_INET, SOCK_DGRAM, socket

expected = set(range(100, 106))
# IDs 100..105 belong to one reporting interval.
schedule = [100, 102, 102, 101, 104, 105, 103]

def replay(rx, tx, capacity):
    received, accepted, dropped = [], [], []
    for seq in schedule:
        tx.sendto(seq.to_bytes(2, "big"), rx.getsockname())
        data, peer = rx.recvfrom(3)
        assert peer == tx.getsockname() and len(data) == 2
        value = int.from_bytes(data, "big")
        assert value == seq
        received.append(value)
        if len(accepted) < capacity:
            accepted.append(value)
        else:
            dropped.append(value)
        if len(received) == 6:
            print("at cutoff", sorted(expected - set(received)))

    counts = Counter(received)
    duplicates = sum(n - 1 for n in counts.values())
    print("reads", len(received), "extra copies", duplicates)
    print("rejected", dropped, "missing at worker", sorted(expected - set(accepted)))
    assert len(received) == len(accepted) + len(dropped)
    assert set(received) == expected
    return accepted

with socket(AF_INET, SOCK_DGRAM) as rx, socket(AF_INET, SOCK_DGRAM) as tx:
    for sock in (rx, tx):
        sock.bind(("127.0.0.1", 0))
        sock.settimeout(2)
    assert replay(rx, tx, 4) == [100, 102, 102, 101]
    assert set(replay(rx, tx, 7)) == expected
```

## Read the evidence

```text
at cutoff [103]
reads 7 extra copies 1
rejected [104, 105, 103] missing at worker [103, 104, 105]
at cutoff [103]
reads 7 extra copies 1
rejected [] missing at worker []
```

The two trials agree at the socket. Only the admission decision changes. In the first run the worker processes four entries representing three distinct measurements. The extra 102 consumed a slot that could have held 104. Even the larger queue cannot make 103 arrive before the reporting cutoff.

## Change one variable

1. Change the first capacity to six and update its expected list to `schedule[:6]`. Only the final 103 is rejected. All six slots are occupied, yet one measurement is missing.
2. With six slots, skip an ID already in `accepted` before checking capacity. Count these skips separately. Expect six admissions, one duplicate skip and zero refusals. Update the accounting assertion to include skips and compare the first result with `expected` as a set.
3. Restore the original code and remove the final 103 from the schedule. The completeness assertion now fails even with seven slots. The sender omitted that ID in this trial. Calling it network loss would misdiagnose the experiment.

This lab holds the worker still to make queue occupancy predictable. It measures neither kernel queue capacity nor sustainable throughput. For a different failure at the read boundary, try [Lab 69 on short reads](69-tcp-and-udp-short-reads.md).
