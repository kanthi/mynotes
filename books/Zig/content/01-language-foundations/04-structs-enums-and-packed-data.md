# Structs, enums, and packed data

Structs and enums express the shape of data directly. They can be used for ordinary application models, system call interfaces, binary formats, and hardware registers, but the required guarantees differ across those uses.

## Model alternatives with enums

Use an enum to name a finite set of states and a tagged union when each state carries different data. Exhaustive switches make it clear when a new state needs handling. Keep serialization separate from in-memory representation unless the format contract explicitly requires a stable layout.

## Use packed layout only for a real ABI

Packed structs can express bit-level fields, but they constrain layout and may create alignment or portability concerns. Use them when matching a file format, protocol, or hardware interface. For a portable wire format, explicit encode/decode functions are often safer than relying on native memory layout.

Add tests with known byte sequences and boundary values. Document endianness, field widths, and reserved bits. A struct that compiles on one target is not proof that its binary representation matches the external contract on another target.
