# Checked Decimal Parsing & Error Positions

A queue accepts a retry count as text. A caller sends `12ms`. Returning zero on failure would silently disable retries. Returning a single “invalid count” error leaves the caller guessing which part to fix.

Build a parser that accepts one or more ASCII digits, including leading zeros. Reject signs, spaces and separators. Report the first offending byte, counting from zero. Keep the application's retry limit separate from the question of whether a number fits in a `u64`.

## Make the next operation safe

Suppose the prefix read so far has value `n`, and the next digit has value `d`. The update is safe exactly when `10 * n + d <= MAX`. Evaluating the left side to check it could itself overflow. Rearranging gives a test we can run before multiplying.

1. Establish that the byte lies between ASCII zero and nine. Subtracting `'0'` is now safe.
2. Subtract the digit from the maximum. This cannot underflow because the digit is at most nine.
3. Divide by ten, rounding down. Any prefix above this quotient would overflow on the next step.

Put both blocks in `number.blood` in the [records package](04-utf8-and-byte-budgets.md). The enum lets the caller distinguish an absent value, a syntax error and a range error with a single `match`.

```blood
namespace records

@derive(Copy)
priv enum Decimal {
    Value(u64),
    Empty,
    BadDigit(u64),
    Overflow(u64),
}

priv fn decimal(s: str) -> Decimal {
    if s.is_empty() { return .Empty }
    let n: u64 = 0
    for i in 0..s.len() {
        let b = s.byte(i)
        if b < '0' || b > '9' { return .BadDigit(i) }
        let digit = (b - '0').to_u64()
        if n > (std.u64.MAX - digit) / 10 { return .Overflow(i) }
        n = n * 10 + digit
    }
    .Value(n)
}
```

At the beginning of iteration `i`, the accumulator equals the exact value of the first `i` bytes. Each successful update preserves that statement. This also explains why a fixed limit of 20 digits would implement a different grammar. A string of 30 zeros still represents zero. If the input comes from a network, enforce a separate field size limit before parsing.

## Trace the last digit

After reading `1844674407370955161`, just one more digit separates two important cases.

| Next digit | Largest safe prefix | Decision |
| :--- | ---: | :--- |
| 5 | 1844674407370955161 | Equality is allowed. Return the maximum. |
| 6 | 1844674407370955160 | The prefix already exceeds the limit. Reject byte 19. |

Changing `>` to `>=` would lose the largest legal value. Changing the order of validation could also change which error wins when an overflowing number ends in a letter.

## Combine examples with a round trip

```blood
test "the last digit decides" {
    assert decimal("18446744073709551615") is .Value(std.u64.MAX)
    assert decimal("18446744073709551616") is .Overflow(19)
    assert decimal("007") is .Value(7)
    assert decimal("") is .Empty
    assert decimal("12é") is .BadDigit(2)
    assert decimal("18446744073709551616x") is .Overflow(19)
}

test "format then parse" {
    for n in 0..10000 {
        let result = decimal("$n")
        let .Value(parsed) = result else { assert false; return }
        assert parsed == n
    }
}
```

Run `blood test`. Formatting a number with `"$n"` gives an independent source of decimal input. The loop checks 10,000 small values, including transitions such as 99 to 100. It never generates leading zeros, invalid text or the upper boundary. The six hand-picked cases cover those gaps.

Try reversing the property. Does formatting a successfully parsed string always reproduce the input? The smallest counterexample is `"00"`. If a protocol demands canonical decimal, reject a leading zero whenever the field has more than one byte. Decide whether that error should take precedence over a later bad digit and encode the decision in a test.

Next, study [ownership and views](../03-ownership-and-memory/01-ownership-without-lifetimes.md), or apply the same byte-level reasoning to [records split across reads](../12-systems-and-networking/05-streaming-utf8-records.md).
