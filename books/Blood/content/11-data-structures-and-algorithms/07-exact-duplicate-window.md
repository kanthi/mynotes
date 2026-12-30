# Track Recent Duplicates with a 64-Bit Window

A telemetry receiver observes 254, 1, 255, 255. Keeping only the newest ID loses the ability to distinguish the first delayed 255 from its duplicate. Keeping every ID forever would eventually reject legitimate reuse after wraparound.

Use [the eight-bit comparator](06-wrapping-sequence-numbers.md) and remember a window of 64 **sequence positions**. The window can contain holes. Advancing three positions consumes three places even when the intervening messages never arrived.

## Give each bit one meaning

A zero word denotes an empty window. Once initialized, bit zero records the newest ID. Bit `k` records whether an ID exactly `k` steps behind it has been observed. With the newest ID at 1, bit one corresponds to 0, bit two to 255 and bit three to 254.

| Arrival | Newest | Low four bits | Verdict |
| ---: | ---: | ---: | --- |
| 254 | 254 | `0001` | First arrival |
| 1 | 1 | `1001` | Advance by three |
| 255 | 1 | `1101` | Fill the hole at age two |
| 255 | 1 | `1101` | Already seen |
| 129 | 1 | `1101` | Halfway, leave state alone |

The [Bloom filter](04-sorting-searching-and-bloom-filters.md) can map several keys to the same bit. Here each retained age has its own bit. Outside the window, the receiver lacks evidence to decide whether an old ID is a duplicate. That is why `TooOld` gets its own verdict.

## Update the window

Add `window.blood` to the same `sequence` package as `serial.blood` and run `blood test`.

```blood
namespace sequence

@derive(Copy)
priv struct Window {
    newest: u8,
    seen: u64,
}

@derive(Copy)
priv enum Verdict {
    Fresh,
    Late,
    Duplicate,
    TooOld,
    Unclear,
}

priv fn observe(mut w: Window, id: u8) -> Verdict {
    if w.seen == 0 {
        w.newest = id
        w.seen = 1
        return .Fresh
    }
    match compare(w.newest, id) {
        .Same => .Duplicate,
        .Ambiguous => .Unclear,
        .Ahead(n) => {
            w.seen = if n >= 64 { 1 } else { (w.seen << n) | 1 }
            w.newest = id
            .Fresh
        },
        .Behind(n) => {
            if n >= 64 { return .TooOld }
            let bit: u64 = 1 << n
            if (w.seen & bit) != 0 { return .Duplicate }
            w.seen = w.seen | bit
            .Late
        },
    }
}

test "fill a gap across zero once" {
    let w = Window { newest: 0, seen: 0 }
    assert observe(mut w, 254) is .Fresh
    assert observe(mut w, 1) is .Fresh
    assert w.seen == 9
    assert observe(mut w, 255) is .Late
    assert w.seen == 13
    assert observe(mut w, 255) is .Duplicate
    assert observe(mut w, 129) is .Unclear
    assert w.newest == 1
    assert w.seen == 13
}

test "age 63 survives until the next advance" {
    let w = Window { newest: 0, seen: 0 }
    assert observe(mut w, 0) is .Fresh
    assert observe(mut w, 63) is .Fresh
    assert observe(mut w, 0) is .Duplicate
    assert observe(mut w, 64) is .Fresh
    assert observe(mut w, 0) is .TooOld
    assert observe(mut w, 128) is .Fresh
    assert w.seen == 1
    assert observe(mut w, 65) is .Late
    assert observe(mut w, 65) is .Duplicate
}
```

A forward step of `n` turns every old age `k` into `k + n`. Shifting left performs this update for all retained positions at once. Setting bit zero records the arrival. A jump of at least 64 moves every previous bit out of range, so the new word is exactly one. The separate branch also keeps the shift count below the word width.

An older arrival must pass the age check before the shift. If its bit is clear, setting that one bit leaves the newest ID unchanged. A duplicate, an ambiguous ID and an expired position leave both fields untouched. The second test exercises the two sides of the age boundary and a forward jump of exactly 64.

## Separate observation from acceptance

Suppose a worker queue is full when 255 first arrives. Calling `observe` before checking capacity marks it as seen. A retry of 255 will then be classified as a duplicate even though the worker never saw it.

Choose the meaning of the word deliberately. To count arrivals, update it on receipt. To track queue admissions, copy the small `Window` value, apply the update to the copy and commit it only when admission succeeds. Keep that decision under one owner. If the worker can fail after admission, a separate completion record is still needed.

## Test an admission that fails once

Append this test to `window.blood`. Model queue refusal by discarding the proposed update. The second attempt should still see a gap. After committing the second proposal, a third copy must be rejected.

```blood
test "refusing a late packet leaves its slot available" {
    let committed = Window { newest: 0, seen: 0 }
    assert observe(mut committed, 254) is .Fresh
    assert observe(mut committed, 1) is .Fresh

    let refused = committed
    assert observe(mut refused, 255) is .Late
    assert committed.seen == 9

    let retry = committed
    assert observe(mut retry, 255) is .Late
    committed = retry
    assert observe(mut committed, 255) is .Duplicate
    assert committed.seen == 13
}
```

The copy is cheap because the window holds two scalar fields. Sharing one mutable window across independent senders would break the reasoning. Give each sender session its own history.

## Exercise

Start with a fresh window, observe 250, then 58, then 251. Predict the three verdicts before running the code. The forward jump is 64, so 250 falls outside the window. The final ID sits at age 63 and fills a hole. Repeating 251 should produce `Duplicate`. Replace the first jump with 128 and check that the ambiguous arrival changes neither field.
