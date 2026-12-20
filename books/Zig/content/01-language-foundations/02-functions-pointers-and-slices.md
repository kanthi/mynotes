# Functions, pointers, and slices

Functions make data ownership and failure visible through their types and arguments. A pointer refers to a value at an address; an array owns a fixed-size sequence; a slice describes a pointer and a length. Keeping these distinctions clear prevents accidental lifetime and bounds assumptions.

## Choose the right view

![Zig pointers vs slices at a glance](../../images/diagram-zig-pointers-and-slices.svg)

Use a pointer when a function needs to mutate a value or refer to storage without copying it. Use a slice for a variable-length view of contiguous elements, while remembering that the slice does not own the backing allocation. The caller and callee need an explicit agreement about how long that memory remains valid.

## Check boundaries explicitly

Parsing bytes from a network or file should validate lengths before indexing. Integer conversions should check that the source fits the destination. A sentinel-terminated pointer and a length-delimited slice have different contracts; prefer the latter for binary data that may contain zero bytes.

Zig's pointer and slice syntax can make low-level intent clear, but it does not eliminate aliasing or lifetime mistakes. Document whether a function retains a pointer, whether it mutates input, and who frees allocated output.

For C interoperability, match the exact C ABI type and ownership rule. A pointer crossing an FFI boundary is only safe when both sides agree on allocation, alignment, and lifetime.
