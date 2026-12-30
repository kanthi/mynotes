# Compare Sequence Numbers Across Wraparound

A sensor has one byte for a sequence number. You last saw 254 and now receive 1. An ordinary integer comparison says the new value is smaller. If the sender advanced through 255 and 0, the new value is three steps ahead. How much history does the receiver need to choose between those explanations?

## State the assumption

Work within one sender session. Assume two records under comparison are separated by fewer than 128 increments in either direction. At 100 increments per second, a gap of 1.28 seconds already reaches the ambiguous boundary. If a sender can restart or remain silent across many increments, add a session identifier or a wider counter and a resynchronization rule.

For an eight-bit counter there are 256 positions. Measure the forward distance from the reference to the candidate. We adopt the half-range comparison from [RFC 1982](https://www.rfc-editor.org/rfc/rfc1982.html#section-3.2) and make the undefined ordering explicit in our result.

| Forward distance | Answer | Example from 254 |
| ---: | --- | --- |
| 0 | Same | 254 |
| 1 through 127 | Ahead by the distance | 1 is ahead by 3 |
| 128 | Ambiguous | 126 is half a turn away |
| 129 through 255 | Behind by 256 minus the distance | 253 is behind by 1 |

## Widen before subtracting

Run `blood new sequence`, enter the directory and add `serial.blood` beside `main.blood`. Keep both lab files in the same namespace.

```blood
namespace sequence

@derive(Copy)
priv enum Relation {
    Same,
    Ahead(u64),
    Behind(u64),
    Ambiguous,
}

priv fn compare(base: u8, candidate: u8) -> Relation {
    let d = (candidate.to_u64() + 256 - base.to_u64()) % 256
    if d == 0 { return .Same }
    if d == 128 { return .Ambiguous }
    if d < 128 { return .Ahead(d) }
    .Behind(256 - d)
}

test "wrap and half-turn" {
    assert compare(254, 1) is .Ahead(3)
    assert compare(1, 254) is .Behind(3)
    assert compare(9, 9) is .Same
    assert compare(9, 137) is .Ambiguous
}

test "walk forward and backward from every origin" {
    for origin in 0..256 {
        let base = origin.to_u8()
        let cursor = origin
        for step in 1..128 {
            cursor = if cursor == 255 { 0 } else { cursor + 1 }
            let other = cursor.to_u8()
            let .Ahead(a) = compare(base, other) else { assert false; return }
            let .Behind(b) = compare(other, base) else { assert false; return }
            assert a == step
            assert b == step
        }
        assert compare(base, base) is .Same
        assert compare(base, ((cursor + 1) % 256).to_u8()) is .Ambiguous
    }
}
```

Both inputs are at most 255. After widening, the addition gives a value between 256 and 511. Subtracting the base leaves a value from 1 through 511. Reducing modulo 256 produces exactly the forward distance. The expression never relies on an overflowing subtraction. Compare this strategy with [checking the next decimal digit](../02-language-foundations/05-checked-decimal-parsing.md).

## Why the second test walks

Run `blood test`. A second copy of the distance formula in the test could repeat the implementation's error. Instead the cursor advances one position at a time, explicitly stepping from 255 to 0. At each distance it checks both orientations. For each base, the 127 forward and 127 backward cases plus equality and the halfway case cover all 256 candidates. Across all bases that gives 65,536 ordered pairs.

## A comparator you must keep out of a sort

Try comparing 0 with 100, 100 with 200, then 200 with 0. The forward distances are 100, 100 and 56. Every candidate is ahead of its predecessor. That cycle violates the transitivity a sorting routine requires.

If records belong to a known short interval, choose its start as a common origin, compute the distance of each record from that origin and sort those distances. Reject records outside the interval. For a moving origin, continue to [the duplicate window](07-exact-duplicate-window.md).
