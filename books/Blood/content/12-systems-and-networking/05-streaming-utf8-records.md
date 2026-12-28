# Streaming UTF-8 Records Across Reads

A client writes `éé` followed by a newline. The first read returns a single byte, 195. Converting it to a string immediately would reject a valid message. Waiting for the entire connection to close could leave the client waiting forever for a reply.

Use the delimiter to decide when to validate. LF is byte 10 and cannot appear inside a multibyte UTF-8 scalar. Even if the payload is malformed, the next LF gives us a place to resume.

## Specify the wire format

Each record ends with LF and contains at most **four payload bytes**. This deliberately small limit makes the edge cases easy to inspect. Empty records are legal. A carriage return counts as data. Reject malformed text, oversized records and a nonempty final fragment without LF. Count each rejected record once.

| Input event | Collecting a record | Skipping an oversized record |
| :--- | :--- | :--- |
| LF | Validate, emit or reject, then clear | Resume collecting |
| Another byte | Append if there is room, otherwise reject once and start skipping | Ignore |
| End of stream | Reject a nonempty fragment | Finish without counting again |

The order matters. A delimiter after exactly four bytes completes a legal record. Checking capacity before checking LF would discard every full record.

## Keep state across calls

Add both blocks to `lines.blood` beside `main.blood` in a package created with `blood new records`. This lab also works independently of the [byte budget exercise](../02-language-foundations/04-utf8-and-byte-budgets.md).

```blood
namespace records

priv struct Lines {
    pending: std.bytes.Bytes,
    skipping: bool,
    rejected: u64,
    rows: Vec<str>,
}

priv fn start() -> Lines {
    Lines { pending: std.bytes.Bytes.new(), skipping: false, rejected: 0, rows: [] }
}

priv fn feed(mut state: Lines, chunk: [u8]) {
    for i in 0..chunk.len() {
        let b = chunk[i]
        if state.skipping {
            if b == '\n' { state.skipping = false }
        } else if b == '\n' {
            let row = state.pending.to_str() catch {
                std.Malformed { .. } => {
                    state.rejected += 1
                    state.pending.clear()
                    continue
                }
            }
            state.rows.push(move row)
            state.pending.clear()
        } else if state.pending.len() == 4 {
            state.rejected += 1
            state.pending.clear()
            state.skipping = true
        } else {
            state.pending.push_byte(b)
        }
    }
}

priv fn finish(mut state: Lines) {
    if !state.pending.is_empty() { state.rejected += 1 }
    state.pending.clear()
    state.skipping = false
}
```

Call `feed` with just the bytes received, including any delimiters. Call `finish` once at actual end of input. A short read or a temporary lack of data leaves the decoder waiting for more bytes.

The decoder borrows each chunk for one call. It copies unfinished payload bytes into `pending`, so the caller can reuse the read buffer immediately. On success, `to_str()` gives the row its own storage. Clearing the scratch buffer cannot erase an earlier result.

> [!WARNING]
> Only the pending payload is bounded to four bytes. The test harness retains every accepted row, so even a stream of empty lines can grow `rows` indefinitely. In a server, deliver each row to a consumer and pause reads when that consumer cannot keep up.

## Test every split of a mixed stream

```blood
test "every two-chunk split gives the same records" {
    let data = std.bytes.of_str("éé\n12345tail\n\nok\nX")
    for cut in 0..=data.len() {
        let state = start()
        feed(mut state, data[..cut])
        feed(mut state, data[cut..])
        finish(mut state)
        assert state.rows.len() == 3
        assert state.rows[0] == "éé"
        assert state.rows[1] == ""
        assert state.rows[2] == "ok"
        assert state.rejected == 2
    }
}

test "malformed text and an oversized tail" {
    let state = start()
    let bad: Vec<u8> = [195, 10, 65, 10]
    feed(mut state, bad)
    feed(mut state, "12345")
    finish(mut state)
    assert state.rows.len() == 1
    assert state.rows[0] == "A"
    assert state.rejected == 2
}
```

Run `blood test`. The first fixture has 20 bytes and therefore 21 cut positions, including an empty first or last chunk. At cut 1 the decoder holds half an é. At cut 4 it holds a full payload with no delimiter yet. At cut 10 it has rejected `12345` and must ignore `tail` even though those four bytes would fit on their own.

The second fixture starts with an incomplete UTF-8 sequence terminated by LF. The valid A that follows proves that rejection cleared the scratch buffer. The final oversized fragment has already been counted by the time `finish` runs.

## Extend the test

Two chunks cover every single cut, but they cannot expose a bug that requires two interruptions. Nest another loop over `cut..=data.len()` and feed the three slices `[..cut]`, `[cut..second]` and `[second..]` into a fresh decoder. Keep the same expected rows and rejection count. For this fixture there are 231 ordered pairs allowing equal cuts.

For a protocol without delimiters, revisit [length-prefixed TCP frames](02-tcp-udp-and-custom-wire-protocols.md). Which header bytes must survive a short read? If the advertised length is unacceptable, decide whether the receiver can afford to drain that many bytes before it accepts another header.
