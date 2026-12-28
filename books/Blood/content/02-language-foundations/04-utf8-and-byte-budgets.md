# UTF-8 & Byte Budgets

A log preview has room for six bytes. The field contains `Aé🦀Z`. What should the preview show?

The longest valid prefix is **`Aé`**, just three bytes. The crab needs four more. Dropping it and keeping the final Z would change the meaning of “prefix.”

## Choose the unit before the operation

| Question | Blood operation | Result for this field |
| :--- | :--- | :--- |
| How many bytes would I send? | `s.len()` | 8 |
| Which byte starts the second scalar? | `s.byte(1)` | 195, the first byte of é |
| How many Unicode scalar values are there? | Iterate over `s.chars()` | 4 |
| Where can a string slice end? | `s.is_char_boundary(i)` | 0, 1, 3, 7, 8 |

A slice end is exclusive. Offset 3 points to the **start** of the crab, so a slice ending there excludes it. The expression `s[..6]` would trap because offset 6 is inside its encoding. A bounds check alone cannot prevent this.

## Return a cut position

Run `blood new records` once. In the generated package, put the next two blocks in `text.blood` beside `main.blood`, then run `blood test`. Keep the generated entry point. The later labs use separate files in the same namespace.

```blood
namespace records

priv fn prefix_end(s: str, budget: u64) -> u64 {
    if budget >= s.len() { return s.len() }
    s.floor_char_boundary(budget)
}
```

The early return handles an oversized allowance and the empty string. Otherwise, rounding down preserves both the budget and the encoding. Returning an offset lets the caller choose when to borrow the prefix. Use it with the same unchanged string. An offset carries no information about which string it came from.

## Test the gaps between boundaries

```blood
test "prefix never splits a scalar" {
    let s = "Aé🦀Z"
    let ends: Vec<u64> = [0, 1, 1, 3, 3, 3, 3, 7, 8, 8]
    for limit in 0..ends.len() {
        let end = prefix_end(s, limit)
        assert end == ends[limit]
        assert s.is_char_boundary(end)
    }
    assert s[..prefix_end(s, 6)] == "Aé"
}

test "a combining mark can be left behind" {
    let accent = "é"
    assert accent.len() == 3
    assert accent[..prefix_end(accent, 1)] == "e"
}
```

The expected positions form a useful test oracle. For budgets 3 through 6 the answer stays at 3. Checking only that the answer is a valid boundary would also accept a function that always returned zero. The table checks that we kept **as much as fits**.

The second test uses U+0065 followed by U+0301, a combining acute accent. Saving the source with Unicode normalization can turn that pair into U+00E9, changing the fixture to two bytes. The length assertion makes that change visible.

> [!IMPORTANT]
> A scalar boundary can split a user-perceived character. For a UI that must keep such characters together, segment extended grapheme clusters before choosing the cut. Terminal column width is another measurement again.

## Exercise

Add a single `…` when truncating. It costs three UTF-8 bytes. First return the original text if it fits. For a truncated value with fewer than three bytes available, choose an empty preview. Otherwise reserve three bytes **before** calling `prefix_end`. With the sample field, budgets 2, 3, 6 and 8 should yield `""`, `"…"`, `"Aé…"` and the whole field respectively.

Continue to [checked decimal parsing](05-checked-decimal-parsing.md) for a case where inspecting individual bytes gives precise error positions.
