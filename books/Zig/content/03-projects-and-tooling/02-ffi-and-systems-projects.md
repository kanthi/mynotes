# C interoperability and systems projects

Zig can call C libraries and can also provide C-compatible interfaces. FFI is useful when a mature system library already solves a problem, but crossing the boundary requires exact agreement on types, ownership, errors, and calling convention.

## Make the ABI contract explicit

Use the C-compatible types and calling convention expected by the library. Keep wrappers small and validate pointers and lengths before passing data across the boundary. Document whether returned memory must be freed by the caller and which allocator is responsible.

Build the dependency for the same target architecture and link mode as the Zig program. A header that compiles does not guarantee the correct library is present at runtime.

## Learn by building a small server or compiler

A single-threaded TCP server is a useful exercise in sockets, framing, partial reads, and connection cleanup. Define a protocol with explicit lengths and limits, then handle slow clients and disconnects without unbounded memory growth.

A small compiler can start with a tokenizer, parser, and interpreter or code generator. Keep each stage testable and report source locations on errors. Projects such as a chess engine or a C subset can teach data layout and performance, but first define a small milestone that can be completed and measured.

The goal of a systems project is to expose assumptions. Write down what the prototype omits before treating it as production software.
