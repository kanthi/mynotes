---
title: 'Precision Time Protocol (PTP): Beyond NTP'
---

# Precision Time Protocol (PTP): Beyond NTP

Network Time Protocol (NTP) over standard Ethernet typically achieves 0.5 to 5 milliseconds of accuracy on a local network—more than sufficient for TLS certificates, log correlation, and authentication tokens. However, high-frequency financial trading (MiFID II / FINRA sub-microsecond timestamps), 5G TDD radio synchronization (requiring +/- 1.5 microseconds across cell sites), broadcast SMPTE ST 2110 video/audio fabrics, and distributed database `TrueTime`-style commit ordering demand sub-microsecond to nanosecond synchronization.

**Precision Time Protocol (PTP, IEEE 1588-2008 / IEEE 1588-2019)** overcomes NTP's millisecond ceiling by moving packet timestamping out of the operating system kernel and directly into NIC and switch hardware.

## Why NTP Hits a Millisecond Ceiling

NTP timestamps packets in software inside the OS kernel or user space:
1. **Interrupt & Queuing Jitter**: Between a packet arriving at the NIC PHY and `chronyd` reading `SO_TIMESTAMPNS`, the kernel experiences interrupt coalescing, NAPI polling delays, CPU scheduling, and lock contention—easily adding 50–500 microseconds of variable latency.
2. **Switch Store-and-Forward Buffering**: Standard Ethernet switches queue frames behind bursty data traffic, adding unpredictable microsecond-to-millisecond residence time that NTP cannot measure.

PTP eliminates both sources of error through **NIC Hardware Timestamping (PHC)** and **PTP-aware switches (Boundary and Transparent Clocks)**.

## PTP Clock Hierarchy and Switch Roles

A PTP domain organizes devices into a strict master-slave hierarchy:

| Role | Function |
| :--- | :--- |
| **Grandmaster (GM)** | Top-level Stratum-0-equivalent reference, disciplined by GNSS (GPS/Galileo), Rubidium, or Cesium atomic clocks |
| **Boundary Clock (BC)** | A PTP-aware switch or router that acts as a Slave on its upstream port and a Master on all downstream ports, terminating PTP traffic and eliminating upstream switch queuing jitter |
| **Transparent Clock (TC)** | A PTP-aware switch that forwards PTP frames while measuring exact internal residence time (ingress-to-egress in hardware) and adding it to the packet's `correctionField` |
| **Ordinary Clock (OC)** | An endpoint (server NIC or radio unit) with a single PTP port operating as a Slave (or GM) |

```text
[GNSS Antenna]
      |
[Grandmaster (GM)]
      |  (Sync / Follow_Up)
[Boundary Clock Switch (BC)]  <-- Terminates PTP; re-generates clean timing
   |                    |
[Server A: OC]     [Server B: OC]
  /dev/ptp0          /dev/ptp0
```

> [!IMPORTANT]
> Running PTP across standard, non-PTP-aware Ethernet switches degrades accuracy from nanoseconds to tens of microseconds under load because variable switch buffer queuing looks like asymmetric network delay. Production sub-microsecond deployments require Boundary Clocks or Transparent Clocks at every hop.

## The Best Master Clock Algorithm (BMCA)

PTP domains elect their Grandmaster automatically using the **Best Master Clock Algorithm (BMCA)** via periodic `Announce` messages. BMCA compares clocks in strict priority order:
1. **`priority1`** (0–255, lowest wins; primary operator override)
2. **`clockClass`** (e.g., `6` = locked to primary GNSS reference, `7` = holdover, `248` = default unsynchronized OC)
3. **`clockAccuracy`** (encoded precision tier, e.g., `0x20` = within 25 ns, `0x21` = within 100 ns)
4. **`offsetScaledLogVariance`** (Allan variance stability metric)
5. **`priority2`** (0–255, lowest wins; tie-breaker among identical GMs)
6. **`clockIdentity`** (64-bit EUI-64 MAC-derived ID; final deterministic tie-breaker)

## Two-Step Delay Measurement Math

In a standard **Two-Step** End-to-End (E2E) PTP exchange, the Master and Slave exchange four hardware-timestamped messages:

1. **Master sends `Sync`** at hardware time `t1`.
2. **Master sends `Follow_Up`** carrying the exact hardware timestamp `t1` (since a two-step MAC cannot write `t1` into the `Sync` frame on the fly; One-Step hardware inserts `t1` inline).
3. **Slave receives `Sync`** at hardware time `t2`.
4. **Slave sends `Delay_Req`** at hardware time `t3`.
5. **Master receives `Delay_Req`** at hardware time `t4` and returns `t4` in **`Delay_Resp`**.

Assuming symmetric path delay (`delay_MS == delay_SM`), the Slave computes:

```text
Mean Path Delay = ((t2 - t1) + (t4 - t3)) / 2
Clock Offset    = ((t2 - t1) - (t4 - t3)) / 2
```

Notice that any `correctionField` accumulated across Transparent Clocks is subtracted from `(t2 - t1)` and `(t4 - t3)` before computing offset, removing switch residence time from the calculation.

## PTP Profiles

IEEE 1588 leaves transport (Layer 2 Ethernet `0x88F7` vs. UDP/IPv4/IPv6 ports `319`/`320`), message rates, and BMCA rules configurable via **Profiles**:

| Profile | Transport | Typical Domain | Key Characteristics |
| :--- | :--- | :--- | :--- |
| **Default (IEEE 1588)** | L2 or UDP/IPv4 | Lab / General Enterprise | 1 Hz `Sync`, E2E or P2P delay |
| **G.8275.1** | L2 Multicast (`01:80:c2:00:00:0e`) | 5G RAN / Telecom | Full timing support (BC on every hop), 16 Hz `Sync` |
| **G.8275.2** | UDP/IPv4 or IPv6 Unicast | Telecom Edge / WAN | Partial timing support, unicast negotiation |
| **Enterprise / Datacenter** | UDP/IPv4 Multicast (`224.0.1.129`) | Financial / Cloud DBs | Hybrid multicast `Sync` + unicast `Delay_Req` |

## Production Linux Deployment with `linuxptp`

On Linux, **`linuxptp`** provides two coordinated daemons:
- **`ptp4l`**: Runs the PTP protocol on the NIC's **PTP Hardware Clock (PHC)** (`/dev/ptp0`), disciplining the NIC hardware clock to the Grandmaster.
- **`phc2sys`**: Synchronizes the Linux kernel system clock (`CLOCK_REALTIME`) from `/dev/ptp0` (since applications call `clock_gettime(CLOCK_REALTIME)`, not `/dev/ptp0` directly).

### Step 1: Verify NIC Hardware Timestamping Support

```bash
ethtool -T eth0
```

Look for `hardware-transmit`, `hardware-receive`, `hardware-raw-clock`, and a valid `PTP Hardware Clock: 0` (`/dev/ptp0`). If only `software-transmit` appears, the NIC/driver lacks PHC support and cannot achieve sub-microsecond PTP accuracy.

### Step 2: Configure `ptp4l` and `phc2sys`

Configure `/etc/linuxptp/ptp4l.conf` for an Ordinary Clock slave over Layer 2 Ethernet:

```text
# /etc/linuxptp/ptp4l.conf
[global]
slaveOnly               1
network_transport       L2
delay_mechanism         E2E
time_stamping           hardware
tx_timestamp_timeout    10

[eth0]
```

Run `ptp4l` and `phc2sys` (typically via `systemd` units `ptp4l.service` and `phc2sys.service`):

```bash
# Synchronize NIC PHC (/dev/ptp0) to Grandmaster
sudo ptp4l -f /etc/linuxptp/ptp4l.conf -m

# Synchronize Linux CLOCK_REALTIME from /dev/ptp0 (-w waits for ptp4l lock, -O 0 uses UTC/TAI offset)
sudo phc2sys -s eth0 -c CLOCK_REALTIME -w -O 0 -m
```

> [!NOTE]
> PTP operates natively on **TAI** (International Atomic Time), which differs from **UTC** by 37 leap seconds (as of 2026). `phc2sys -w` automatically queries `ptp4l` for the current `currentUtcOffset` announced by the Grandmaster so `CLOCK_REALTIME` stays on UTC while `/dev/ptp0` stays on TAI. Passing `-O 0` manually disables automatic TAI-to-UTC conversion and will put your system clock 37 seconds ahead of UTC unless your Grandmaster itself runs on arbitrary/UTC time. Always verify `pmc -u -b 0 'GET TIME_PROPERTIES_DATA_SET'`!

### Integrating PHC with `chrony`

In hybrid environments where a server also acts as a Stratum-1 NTP server or wants NTP fallback if PTP fails, feed `/dev/ptp0` directly into `chrony` as a hardware `refclock` instead of running `phc2sys`:

```text
# /etc/chrony/chrony.conf
refclock PHC /dev/ptp0 poll 0 dpoll -2 offset 0 tai
```

## Failure Modes and Diagnostics

### Path Asymmetry Error

**Symptom**: `ptp4l` reports `rms` offset of `0–10 ns`, yet an external oscilloscope/PPS probe shows a constant `500 ns` error relative to GNSS.
**Cause**: PTP's delay equation assumes forward and reverse paths have identical latency (`delay_MS == delay_SM`). Asymmetric fiber lengths (e.g., 100 m difference in simplex Tx/Rx strands), asymmetric optical transceivers, or asymmetric switch buffering introduce an unobservable static bias equal to `(delay_MS - delay_SM) / 2`.
**Fix**: Measure asymmetry with a calibrated tester and configure `delayAsymmetry` in `ptp4l.conf` (in nanoseconds).

### Rogue Grandmaster Takeover via BMCA

**Symptom**: Fleet clocks suddenly jump or drift together after a new server or switch is plugged in.
**Cause**: A misconfigured server booted with `slaveOnly 0` and a low `priority1` value (e.g., `priority1 1`), winning BMCA over the real GNSS Grandmaster.
**Fix**: Set `slaveOnly 1` on all endpoints, enable `masterOnly` / `ptp role master` on Boundary Clock downlink ports facing servers so switches drop client `Announce` frames, and monitor Grandmaster `clockIdentity` changes.

### Software Timestamping Silent Fallback or Timeout

**Symptom**: `ptp4l` logs `timed out while polling for tx timestamp` or shows 50+ microsecond jitter.
**Cause**: `tx_timestamp_timeout` (default `1` ms) is too short for the NIC driver under load, or the interface is a bonded/VLAN/virtual interface where the driver does not forward hardware timestamp requests to the physical slave NIC.
**Fix**: Increase `tx_timestamp_timeout 10` and bind `ptp4l` to the physical slave interface or verify kernel bonding PHC pass-through (`ethtool -T bond0`).
