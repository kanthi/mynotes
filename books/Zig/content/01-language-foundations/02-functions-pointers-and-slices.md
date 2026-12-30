# Functions, pointers, and slices

Functions make data ownership and failure visible through their types and arguments. A pointer refers to a value at an address; an array owns a fixed-size sequence; a slice describes a pointer and a length. Keeping these distinctions clear prevents accidental lifetime and bounds assumptions.

## Choose the right view

![Zig pointers vs slices at a glance](../../images/diagram-zig-pointers-and-slices.svg)

Use a pointer when a function needs to mutate a value or refer to storage without copying it. Use a slice for a variable-length view of contiguous elements, while remembering that the slice does not own the backing allocation. The caller and callee need an explicit agreement about how long that memory remains valid.

## Check boundaries explicitly

Parsing bytes from a network or file should validate lengths before indexing. Integer conversions should check that the source fits the destination. A sentinel-terminated pointer and a length-delimited slice have different contracts; prefer the latter for binary data that may contain zero bytes.

Zig's pointer and slice syntax can make low-level intent clear, but it does not eliminate aliasing or lifetime mistakes. Document whether a function retains a pointer, whether it mutates input, and who frees allocated output.

For C interoperability, match the exact C ABI type and ownership rule. A pointer crossing an FFI boundary is only safe when both sides agree on allocation, alignment, and lifetime.

## Parse a field without copying it

A tiny record starts with a one-byte length followed by that many bytes. Return a borrowed slice for the first field and leave any following bytes available to the caller. Save as `field.zig` and run `zig test field.zig`.

```zig
const std = @import("std");

fn field(input: []const u8) error{MissingLength, Truncated}![]const u8 {
    if (input.len == 0) return error.MissingLength;
    const n: usize = input[0];
    if (n > input.len - 1) return error.Truncated;
    return input[1..][0..n];
}

test "empty, short and complete records" {
    const expect = std.testing.expect;
    try std.testing.expectError(error.MissingLength, field(&.{}));
    try std.testing.expectError(error.Truncated, field(&.{ 2, 65 }));
    try expect((try field(&.{0})).len == 0);

    var data = [_]u8{ 2, 65, 0, 99 };
    const value = try field(&data);
    try std.testing.expectEqualSlices(u8, &.{ 65, 0 }, value);
    data[1] = 66;
    try expect(value[0] == 66);
}
```

The empty-input check makes `input.len - 1` safe. A zero length succeeds because a header is present. In the last record, 0 belongs to the data and 99 remains outside the field. The final assertion demonstrates the lifetime contract. The reader cannot write through its const slice, yet changes through the original array remain visible. To keep the result beyond reuse of the input, [allocate an owned copy](../02-memory-and-comptime/01-allocators-and-ownership.md).
