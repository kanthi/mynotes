---
title: '10. Closing'
---

# 10. Closing

Opening a TCP connection takes 3 packets; closing it cleanly takes **4** because TCP is **full-duplex**—each direction closes independently. Understanding half-close, `TIME_WAIT`, and `RST` validation is essential to avoid leaked file descriptors and hung peers.

![RFC 9293 TCP state machine showing active close FIN_WAIT_1, FIN_WAIT_2, TIME_WAIT and passive close CLOSE_WAIT, LAST_ACK](../../images/diagram-rust-tcpip-state-machine.svg)

## The four-way teardown and half-close

1. **Active closer** calls `shutdown(Write)` or `close()`, queuing a `FIN` (which consumes 1 sequence number) and moving `ESTABLISHED -> FIN_WAIT_1`.
2. **Passive closer** receives `FIN`, delivers EOF to its reader, replies with `ACK`, and enters `CLOSE_WAIT`. Critically, the passive closer **may still send remaining response data** while in `CLOSE_WAIT` (half-close).
3. When the passive closer finishes writing and calls `close()`, it sends its own `FIN` and enters `LAST_ACK`.
4. The active closer receives `FIN`, replies with the final `ACK`, and enters `TIME_WAIT`. When the passive closer receives that `ACK`, it immediately frees its TCB (`CLOSED`).

> [!IMPORTANT]
> If your server accumulates thousands of sockets stuck in `CLOSE_WAIT`, that is **your application's bug**—the peer sent `FIN`, your TCP stack ACKed it, and your application forgot to call `close()` on the handle!

## Why `TIME_WAIT` (2 × MSL) exists

Only the **active closer** enters `TIME_WAIT` for $2 \times \text{MSL}$ (Maximum Segment Lifetime, classically 60–120 seconds):
1. **Reliable final ACK**: If the final `ACK` is lost, the passive closer retransmits its `FIN`. Because the active closer still holds `TIME_WAIT` state, it re-sends `ACK` instead of replying with `RST`.
2. **Old duplicate protection**: Delayed packets from the old connection die in the network before the same 4-tuple is reused.

## Validating `RST` segments (RFC 5961 / RFC 9293)

An unvalidated `RST` lets an off-path attacker kill any long-lived BGP or database connection. Follow [RFC 9293](https://www.rfc-editor.org/info/rfc9293/) strict `RST` acceptance:
- If `rst.seq == rcv_nxt`: accept immediately and tear down to `CLOSED`.
- If `rst.seq` is merely inside `[rcv_nxt + 1, rcv_nxt + rcv_wnd)`: **do not close**—send a **challenge ACK** with your current `rcv_nxt`. A legitimate peer responds with an exact-sequence `RST`; an attacker cannot.
- Otherwise: drop silently.

## Reference materials

- [RFC 9293 — Closing a Connection & Reset Processing](https://www.rfc-editor.org/info/rfc9293/)
- [RFC 5927 — ICMP Attacks against TCP](https://www.rfc-editor.org/rfc/rfc5927)
