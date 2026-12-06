# From Signals to Ethernet Frames

Software sockets operate on byte streams and datagrams, yet physical cables and fibers only carry voltage transitions, light pulses, or RF symbols. Bridging those two worlds requires a clean handoff between the Linux network stack, the **MAC (Media Access Control)** sublayer, and the **PHY (Physical Layer)** transceiver.

## The Transmit and Receive Pipeline

![A transmitting MAC supplies a frame to a PHY, signals cross the medium, and the receiving PHY and MAC recover and check the frame.](../../images/diagram-frame-signal-path.svg)

On transmit, the Linux kernel passes an `sk_buff` (socket buffer) across the PCIe bus to the NIC's DMA ring. From there, hardware takes over in deterministic stages:

1. **MAC Sublayer (Layer 2)**:
   - Prepends the 7-byte **Preamble** (`0x55` × 7) and 1-byte **Start Frame Delimiter (SFD, `0xD5`)** so the receiver can lock onto byte boundaries.
   - Enforces minimum frame size (64 bytes including 4-byte FCS; pads shorter payloads) and appends the 4-byte **FCS (Frame Check Sequence)**, a 32-bit CRC computed over Destination MAC through Payload.
   - Enforces the **Interframe Gap (IFG)**—96 bit times (e.g., 9.6 ns at 10 Gbps)—between consecutive frames.
2. **PCS / PMA / PMD (Physical Layer / PHY)**:
   - **Line coding & scrambling**: Maps bytes into line symbols (8b/10b on 1G, 64b/66b on 10G/25G, 256b/257b + PAM4 on 100G/400G) to guarantee enough clock transitions for Clock and Data Recovery (CDR) and DC balance.
   - **Forward Error Correction (FEC)** (25G+): Adds parity symbols so the receiver can correct bit errors introduced by noise or dispersion without retransmission.
   - **Physical signaling**: Drives differential copper pairs (PAM-5 / PAM-16) or modulates a laser diode (NRZ or PAM4) onto fiber.

On receive, the pipeline runs in reverse:
1. The PHY recovers the clock from incoming transitions, de-scrambles and decodes line symbols, applies FEC decoding, and strips the Preamble/SFD.
2. The MAC recomputes the CRC-32 over the received frame and compares it to the trailing FCS.
3. If the FCS matches, the frame is DMA'd into a host RX ring buffer and an interrupt (or NAPI poll) hands it to the kernel. If the FCS fails, the MAC **silently drops** the frame and increments `rx_crc_errors`—Ethernet does not retransmit corrupted frames at Layer 2.

> [!NOTE]
> The 7-byte Preamble, 1-byte SFD, and 12-byte IFG (20 bytes total) exist only on the wire between PHYs. Neither `tcpdump` nor Wireshark sees them unless you use a hardware capture card configured to record raw PHY preambles.

## Why Line Coding and Clock Recovery Matter

Ethernet does not run a separate clock wire alongside data. The receiver's Phase-Locked Loop (PLL) extracts timing directly from signal transitions in the data stream. A long string of identical bits (`00000000...` or `11111111...`) would starve the PLL of transitions and cause clock drift, while DC imbalance would charge-saturate AC-coupled transformers and optical receivers.

Line codes solve both problems:
- **1000BASE-T**: Uses 4D-PAM5 (5 voltage levels across all 4 twisted pairs simultaneously in full duplex via echo cancellation).
- **10GBASE-R / 25GBASE-R**: Uses **64b/66b** encoding (only 3.125% overhead, compared to 25% for 8b/10b) plus a self-synchronizing scrambler (`x^58 + x^39 + 1`) to randomize bit patterns.
- **100G/400G (PAM4)**: Encodes 2 bits per symbol across 4 amplitude levels (`00`, `01`, `10`, `11`), doubling throughput per baud at the cost of tighter Signal-to-Noise Ratio (SNR) margins—which is why RS-FEC is mandatory.

## Inspecting the MAC–PHY Boundary on Linux

You can observe the exact state of the MAC, PHY, and ring buffers without specialized test gear:

```bash
# 1. Inspect PHY link state, speed, duplex, and auto-negotiation
ethtool eth0

# 2. Check MAC/PHY error counters (CRC, alignment, symbol, FEC)
ethtool -S eth0 | grep -iE 'crc|fcs|err|drop|symbol|fec|miss'

# 3. Inspect RX/TX DMA ring sizes and kernel drops (overruns vs physical errors)
ethtool -g eth0
ip -s -s link show dev eth0
```

Distinguishing **PHY/MAC errors** from **host/ring drops** is critical:
- `rx_crc_errors` / `rx_fcs_errors` / `rx_symbol_err`: Physical medium, transceiver, or FEC mismatch (Layer 1).
- `rx_missed_errors` / `rx_fifo_errors` / `overruns`: The frame had a valid FCS, but the host CPU/PCIe/RX ring could not drain frames fast enough (increase ring size with `ethtool -G eth0 rx 4096` or tune RPS/RSS).

## Common Frame-to-Signal Failure Modes

| Symptom | Layer | Root Cause |
|---|---|---|
| `rx_crc_errors` rising, `rx_dropped` flat | Layer 1 (PHY/medium) | Dirty fiber, marginal optical power, bad DAC, or EMI on copper |
| `rx_missed_errors` or `rx_fifo_errors` rising | Host DMA / Ring | RX ring buffer too small or CPU IRQ/NAPI starvation under burst traffic |
| `tcpdump` shows frames > 1500 bytes on wire | NIC Offload (TSO/GRO) | Kernel segmentation/coalescing offload; actual wire frames respect interface MTU |
| Link up with zero traffic passing | PCS / FEC / VLAN | Uncorrected FEC errors, VLAN tag mismatch, or STP/port-security blocking |

> [!TIP]
> When capturing with `tcpdump -i eth0`, remember that **TSO (TCP Segmentation Offload)** and **GRO (Generic Receive Offload)** mean `tcpdump` sees large 64 KB "super-frames" between the kernel and NIC driver, even though the NIC segments them into MTU-sized Ethernet frames on the wire.

Related: [Link Layer and Ethernet](04-link-layer-and-ethernet.md) and [Physical Ethernet: Media, Optics, PoE and Fault Isolation](04b-physical-ethernet-diagnostics.md).
