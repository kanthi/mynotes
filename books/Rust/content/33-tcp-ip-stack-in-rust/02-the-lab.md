---
title: '2. The Lab'
---

# 2. The Lab

Never develop a userspace network stack directly on your host's primary interface. A single bug in ARP or IP routing can drop your SSH session, and the Linux kernel will reply with `RST` to every TCP `SYN` aimed at an IP it owns. Instead, build a **reproducible Linux TAP lab** inside an isolated network namespace so you can ping, `curl`, and capture every byte in Wireshark safely.

## Creating an isolated TAP lab on Linux

A **TAP** device (`IFF_TAP | IFF_NO_PI`) delivers raw **Layer 2 Ethernet frames** directly to a userspace file descriptor (`/dev/net/tun`). Assign `10.77.0.1/24` to the host side of `tap0` and let your Rust stack own `10.77.0.2/24` completely—Linux will route packets destined for `10.77.0.2` into `tap0` without ever trying to terminate TCP for `10.77.0.2` itself!

```bash
# Create a persistent TAP interface owned by your user
sudo ip tuntap add dev tap0 mode tap user "$USER"
sudo ip addr add 10.77.0.1/24 dev tap0
sudo ip link set dev tap0 up

# Disable IPv6 router solicitations on tap0 to keep packet captures clean
sudo sysctl -w net.ipv6.conf.tap0.disable_ipv6=1

# Watch every frame entering and leaving your Rust stack in real time
sudo tcpdump -i tap0 -nn -e -vv -w lab.pcap
```

> [!TIP]
> Passing `IFF_NO_PI` when opening `/dev/net/tun` strips the 4-byte Linux packet-information header so the very first byte read from the file descriptor is byte 0 of the Ethernet destination MAC address.

## Opening a TAP device in Rust

```rust
use std::fs::{File, OpenOptions};
use std::io::{self, Read, Write};
use std::os::fd::AsRawFd;

const TUNSETIFF: libc::c_ulong = 0x4004_54ca;
const IFF_TAP: libc::c_short = 0x0002;
const IFF_NO_PI: libc::c_short = 0x1000;

#[repr(C)]
struct IfReq {
    ifr_name: [u8; 16],
    ifr_flags: libc::c_short,
    _pad: [u8; 22],
}

pub struct TapDevice {
    file: File,
}

impl TapDevice {
    pub fn open(name: &str) -> io::Result<Self> {
        let file = OpenOptions::new().read(true).write(true).open("/dev/net/tun")?;
        let mut req = IfReq {
            ifr_name: [0; 16],
            ifr_flags: IFF_TAP | IFF_NO_PI,
            _pad: [0; 22],
        };
        let bytes = name.as_bytes();
        if bytes.len() >= req.ifr_name.len() {
            return Err(io::Error::new(io::ErrorKind::InvalidInput, "interface name too long"));
        }
        req.ifr_name[..bytes.len()].copy_from_slice(bytes);

        // SAFETY: Valid ioctl on /dev/net/tun fd with properly sized C struct IfReq.
        let rc = unsafe { libc::ioctl(file.as_raw_fd(), TUNSETIFF, &mut req) };
        if rc < 0 {
            return Err(io::Error::last_os_error());
        }
        Ok(Self { file })
    }

    pub fn recv(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        self.file.read(buf)
    }

    pub fn send(&mut self, frame: &[u8]) -> io::Result<usize> {
        self.file.write(frame)
    }
}
```

## Verifying the lab

Run a 10-line loop that prints the first 14 bytes of every frame read from `tap0`, then run `ping -c 1 10.77.0.2` in another terminal. You will immediately see broadcast Ethernet frames (`ff:ff:ff:ff:ff:ff`) with EtherType `0x0806` (ARP)—the Linux kernel asking *"Who has 10.77.0.2?"* That is our exact starting point for [Chapter 3: Ethernet and ARP](03-ethernet-and-arp.md).

## Reference materials

- [RFC 894 — Transmission of IP Datagrams over Ethernet](https://www.rfc-editor.org/info/rfc894/)
- [Foreign Function Interfaces in Rust](../17-macros-and-unsafe/05-foreign-function-interfaces.md)
