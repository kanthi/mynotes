# Lesson 14 — WLAN Architecture and Wireless Security

## Why this matters on the exam

CCNA tests autonomous vs. controller-based (split-MAC) APs, CAPWAP tunnels (UDP 5246/5247), Local vs. FlexConnect modes, WPA2 vs. WPA3-SAE, and 802.1X EAP roles.

## From one AP to a whole building

A single AP broadcasts a **BSS (Basic Service Set)** identified by a **BSSID** (its radio MAC). Linking multiple APs under the same **SSID** over a wired Distribution System (DS) forms an **ESS (Extended Service Set)**, allowing seamless roaming.

## Autonomous or controlled

- **Autonomous AP:** Self-contained; configured individually via CLI/GUI, bridges SSIDs directly to local VLAN trunks. Practical for 1–3 APs only.
- **Lightweight AP (LAP) + WLC (Split-MAC):** AP handles real-time RF (beacons, ACKs, encryption); **Wireless LAN Controller (WLC)** handles management, authentication, RRM, and roaming policies centrally.

## CAPWAP

Lightweight APs connect to the WLC using **CAPWAP (Control and Provisioning of Wireless Access Points)** over two UDP tunnels:
- **UDP 5246 (Control):** Encrypted with **DTLS** by default—carries AP config, RRM, and client auth control.
- **UDP 5247 (Data):** Carries encapsulated client Ethernet frames (DTLS encryption optional).

## Local mode and FlexConnect

| Mode | Where Client Data Switches | Switch Port Required | Best Used For |
|---|---|---|---|
| **Local Mode** | Tunneled via CAPWAP all the way to the WLC, then dropped onto the VLAN at HQ | **Access port** (single AP management VLAN) | HQ campus where WLC is local |
| **FlexConnect (Local Switching)** | Switched **locally** onto branch VLANs by the AP; only CAPWAP control goes to HQ WLC | **Trunk port** (native = AP mgmt VLAN + allowed client VLANs) | Remote branches (survives WAN outage!) |

## The history of Wi-Fi security in one table

| Standard | Encryption | Key Exchange / Auth | Status |
|---|---|---|---|
| **WEP** | RC4 (broken) | Static key | Deprecated / insecure |
| **WPA** | TKIP | PSK or 802.1X | Deprecated |
| **WPA2** | AES-CCMP | PSK (Personal) or 802.1X (Enterprise) | Legacy / still widely deployed |
| **WPA3** | AES-GCMP / CCMP + PMF mandatory | **SAE** (Personal) or 802.1X 192-bit (Enterprise) | Current recommended standard |

## Why SAE is better than PSK

WPA2-PSK uses a 4-way handshake that can be passively captured and attacked **offline** with a dictionary/GPU. **WPA3-Personal** replaces PSK with **SAE (Simultaneous Authentication of Equals / Dragonfly)**—an interactive zero-knowledge handshake that provides **forward secrecy** and blocks offline dictionary attacks.

## 802.1X: three roles

Enterprise Wi-Fi (WPA2/WPA3-Enterprise) authenticates each user individually via **802.1X / EAP**:
1. **Supplicant:** The client laptop/phone.
2. **Authenticator:** The AP/WLC (relays EAP frames as RADIUS).
3. **Authentication Server (AS):** RADIUS server (e.g., Cisco ISE) checking Active Directory/certificates.

## Networks without a password

Open public Wi-Fi traditionally sent frames in cleartext. **OWE (Opportunistic Wireless Encryption / Wi-Fi Enhanced Open)** encrypts each client's wireless link individually with Diffie-Hellman without requiring a shared password—often paired with a captive web portal.

## Transition mode: old and new together

**WPA2/WPA3 Transition Mode** advertises both WPA2-PSK and WPA3-SAE on the same SSID so older IoT/legacy laptops connect with WPA2 while modern clients negotiate WPA3-SAE automatically.

### Use case: one hospital, three worlds

A hospital deploys three SSIDs on the same Catalyst 9800 WLC:
1. **`Hosp-Staff` (WPA3-Enterprise / 802.1X):** Doctors/nurses authenticate with per-user certificates via Cisco ISE.
2. **`Hosp-Medical-IoT` (WPA2/WPA3 Transition or MAB + isolated VLAN):** Infusion pumps that do not support 802.1X or WPA3.
3. **`Hosp-Guest` (OWE + Web Captive Portal):** Patients and visitors get encrypted airwaves isolated from internal VLANs.

## Summary

Enterprise WLANs pair split-MAC CAPWAP management with Local or FlexConnect switching and per-SSID security (WPA3-Enterprise for staff, WPA3-SAE for small sites, OWE for guests).

## Key Takeaways

- CAPWAP uses **UDP 5246 (Control, DTLS-encrypted)** and **UDP 5247 (Data)**.
- **Local mode** APs need an **access** switch port; **FlexConnect** APs need a **trunk** switch port.
- **WPA3-SAE** defeats offline dictionary attacks and mandates Protected Management Frames (PMF).

## Exercise

### Exercise 14 — Choose the Wi-Fi security for four networks

1. In Packet Tracer, add a **WLC (`WLC-2504`)**, a **Lightweight AP (`LAP-PT`)**, a **2960 switch**, a **RADIUS server**, and two laptops.
2. Configure `WLC-2504` via the web GUI from a management PC: create two WLANs—`NetCo-Corp` (**WPA2-Enterprise** pointing to the RADIUS server) and `NetCo-Guest` (**WPA2-PSK**).
3. Verify the LAP joins the WLC (CAPWAP) and both laptops associate to their respective SSIDs.

## Quiz

### Quiz 14 — WLAN architecture and security

1. Which UDP ports are used by CAPWAP for Control and Data tunnels?
   - A. TCP 22 and TCP 443
   - B. UDP 5246 (Control) and UDP 5247 (Data)
   - C. UDP 1812 and UDP 1813
   - D. UDP 67 and UDP 68
2. Which AP mode allows a remote branch office's Wi-Fi clients to keep accessing local printers even if the WAN link to the HQ WLC goes down?
   - A. Local Mode
   - B. Monitor Mode
   - C. FlexConnect (Local Switching)
   - D. Sniffer Mode
3. In 802.1X wireless authentication, which device acts as the **Authenticator**?
   - A. The end-user laptop
   - B. The WLC / Access Point
   - C. The RADIUS / Cisco ISE server
   - D. The DHCP server
4. What primary vulnerability of WPA2-PSK does WPA3-SAE eliminate?
   - A. Rogue DHCP servers
   - B. Offline dictionary cracking of captured 4-way handshakes
   - C. ARP spoofing
   - D. DNS cache poisoning

### Quiz 14 — Answer key and explanations

1. **B** — CAPWAP Control = UDP 5246 (DTLS encrypted); Data = UDP 5247.
2. **C** — FlexConnect switches client traffic locally onto branch VLANs and survives WAN loss to the central WLC.
3. **B** — Client = Supplicant; WLC/AP = Authenticator; RADIUS/ISE = Authentication Server.
4. **B** — SAE uses an interactive Diffie-Hellman handshake with forward secrecy, defeating offline password cracking.
