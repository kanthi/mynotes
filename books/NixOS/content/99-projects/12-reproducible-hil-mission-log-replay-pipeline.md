---
title: '12. Project: Reproducible Embedded and HIL Mission Log Replay Pipeline'
---

# Project: Reproducible Embedded and HIL Mission Log Replay Pipeline

Autonomous robotics, subsea vehicles, and hardware-in-the-loop (HIL) test rigs generate gigabytes of binary sensor telemetry during field runs. When a control loop saturates or a state estimator diverges in the field, reproducing that bug six months later on a developer laptop routinely fails because local compilers, `protoc` runtimes, Python analytics packages, and test fixtures have drifted.

This project builds a complete **HIL telemetry and deterministic replay pipeline** inside a single Nix flake: a **C++20 sensor simulator** (`hil-sim`) emits length-delimited **Protobuf** telemetry logs, a **Python ETL pipeline** (`mission-etl`) validates and converts those logs into Zstd-compressed **Apache Parquet** and **DuckDB**, and a **Rust replay CLI** (`mission-replay`) deterministically reproduces fault windows locally and in `nix flake check`.

```text
hil-sim (C++20 + seeded PRNG + Protobuf)
   │
   ▼ mission_042.binpb (length-delimited MissionFrame stream)
mission-etl (Python + PyArrow + DuckDB)
   ├──▶ missions/mission_042/frames.parquet (Zstd columnar archive)
   └──▶ missions.duckdb (SQL anomaly views: IMU spikes, seq gaps)
          │
          ▼ slice window / .binpb
mission-replay (Rust + prost + sha2) ──▶ bit-for-bit state hash verification
```

---

## Repository Layout

Pin the Protobuf schema, C++ simulator, Python ETL, Rust replay CLI, and regression check in one flake so all three languages compile against the exact same `protobuf` revision:

```text
hil-replay/
├── flake.nix
├── flake.lock
├── proto/
│   └── telemetry.proto        # Single source of truth across C++, Python, and Rust
├── sim-cpp/
│   ├── CMakeLists.txt
│   └── src/main.cpp           # Deterministic C++20 HIL sensor simulator
├── etl/
│   ├── pyproject.toml
│   └── mission_etl/cli.py     # Protobuf -> Parquet + DuckDB loader
└── replay-rs/
    ├── Cargo.toml
    ├── Cargo.lock
    ├── build.rs               # prost-build codegen from proto/telemetry.proto
    └── src/main.rs            # Deterministic replay CLI & state-hash verifier
```

---

## Shared Protobuf Telemetry Schema

Every component imports `proto/telemetry.proto` directly. Using integer nanoseconds (`monotonic_ns`) and monotonic sequence counters (`seq`) rather than wall-clock timestamps guarantees identical ordering across HIL hardware and CI replay containers.

```protobuf
// proto/telemetry.proto
syntax = "proto3";
package hil.telemetry.v1;

message ImuSample {
  double accel_x_mps2 = 1;
  double accel_y_mps2 = 2;
  double accel_z_mps2 = 3;
  double gyro_z_radps = 4;
}

message DepthSample {
  double depth_m = 1;
  double pressure_kpa = 2;
}

message ActuatorCommand {
  double thrust_pct = 1;
  double rudder_deg = 2;
  bool saturated = 3;
}

message MissionFrame {
  string mission_id = 1;
  uint64 seq = 2;
  uint64 monotonic_ns = 3;
  uint32 fault_flags = 4;
  ImuSample imu = 5;
  DepthSample depth = 6;
  ActuatorCommand actuator = 7;
}
```

---

## Packaging the C++ Sensor Simulator (`sim-cpp`)

Build the C++20 sensor simulator with CMake and `pkgs.protobuf`. Notice two determinism rules in `CMakeLists.txt` and `src/main.cpp`:

1. **Seeded PRNG (`std::mt19937_64`)**: Never seed noise generators from `std::random_device` or `time(nullptr)`. Accept `--seed` explicitly so a failing field run can be regenerated identically.
2. **Strict IEEE-754 arithmetic**: Omit `-ffast-math` or `-Ofast` so floating-point contraction and NaN behavior remain identical between development workstations and CI runners.

```cmake
# sim-cpp/CMakeLists.txt
cmake_minimum_required(VERSION 3.24)
project(hil_sim LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

find_package(Protobuf REQUIRED)

protobuf_generate_cpp(PROTO_SRCS PROTO_HDRS
  "${CMAKE_CURRENT_SOURCE_DIR}/../proto/telemetry.proto"
)

add_executable(hil-sim
  src/main.cpp
  ${PROTO_SRCS}
  ${PROTO_HDRS}
)
target_include_directories(hil-sim PRIVATE "${CMAKE_CURRENT_BINARY_DIR}")
target_link_libraries(hil-sim PRIVATE protobuf::libprotobuf)

install(TARGETS hil-sim RUNTIME DESTINATION bin)
```

Write fixed-length `uint32_t` little-endian frame headers ahead of each serialized `MissionFrame` so downstream ETL and Rust readers stream arbitrarily large logs without loading whole missions into RAM:

```cpp
// sim-cpp/src/main.cpp
#include "telemetry.pb.h"
#include <cstdint>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <random>
#include <string>

int main(int argc, char** argv) {
  GOOGLE_PROTOBUF_VERIFY_VERSION;

  std::string mission_id = "mission_042";
  std::string out_path = "mission.binpb";
  uint64_t seed = 1337;
  uint64_t frames = 500;
  uint64_t spike_seq = 250;

  for (int i = 1; i + 1 < argc; i += 2) {
    std::string arg = argv[i];
    if (arg == "--mission") mission_id = argv[i + 1];
    else if (arg == "--out") out_path = argv[i + 1];
    else if (arg == "--seed") seed = std::stoull(argv[i + 1]);
    else if (arg == "--frames") frames = std::stoull(argv[i + 1]);
    else if (arg == "--spike-seq") spike_seq = std::stoull(argv[i + 1]);
  }

  std::ofstream out(out_path, std::ios::binary | std::ios::trunc);
  if (!out) {
    std::cerr << "failed to open output: " << out_path << "\n";
    return 1;
  }

  std::mt19937_64 rng(seed);
  std::normal_distribution<double> imu_noise(0.0, 0.02);

  double depth = 10.0;
  constexpr uint64_t dt_ns = 10'000'000ULL; // Fixed 100 Hz step

  for (uint64_t seq = 0; seq < frames; ++seq) {
    hil::telemetry::v1::MissionFrame frame;
    frame.set_mission_id(mission_id);
    frame.set_seq(seq);
    frame.set_monotonic_ns(seq * dt_ns);

    const bool fault = (seq >= spike_seq && seq < spike_seq + 5);
    frame.set_fault_flags(fault ? 0x01U : 0x00U);

    auto* imu = frame.mutable_imu();
    imu->set_accel_x_mps2(imu_noise(rng));
    imu->set_accel_y_mps2(imu_noise(rng));
    imu->set_accel_z_mps2(9.80665 + (fault ? 14.5 : imu_noise(rng)));
    imu->set_gyro_z_radps(fault ? 2.40 : imu_noise(rng) * 0.1);

    depth += fault ? 0.35 : 0.02;
    auto* d = frame.mutable_depth();
    d->set_depth_m(depth);
    d->set_pressure_kpa(101.325 + depth * 9.80665);

    auto* act = frame.mutable_actuator();
    const double cmd = std::min(100.0, std::abs(imu->gyro_z_radps()) * 45.0);
    act->set_thrust_pct(cmd);
    act->set_rudder_deg(fault ? 30.0 : 2.5);
    act->set_saturated(cmd >= 99.9);

    std::string bytes;
    if (!frame.SerializeToString(&bytes)) {
      return 2;
    }
    const uint32_t len = static_cast<uint32_t>(bytes.size());
    out.write(reinterpret_cast<const char*>(&len), sizeof(len));
    out.write(bytes.data(), bytes.size());
  }

  google::protobuf::ShutdownProtobufLibrary();
  return 0;
}
```

---

## Protobuf-to-Parquet and DuckDB ETL Pipeline (`etl`)

Raw Protobuf logs excel at compact edge capture, but scanning gigabytes of sequential frames during incident triage is slow. Convert `.binpb` captures into Zstd-compressed **Parquet** files and register them inside **DuckDB** so engineers can query anomaly windows with SQL in milliseconds.

```python
# etl/mission_etl/cli.py
import argparse
import struct
import duckdb
import pyarrow as pa
import pyarrow.parquet as pq
from pathlib import Path
from . import telemetry_pb2

def read_frames(binpb_path: Path):
    prev_seq = None
    prev_ns = None
    with binpb_path.open("rb") as fh:
        while header := fh.read(4):
            (size,) = struct.unpack("<I", header)
            payload = fh.read(size)
            if len(payload) != size:
                raise RuntimeError(f"truncated frame at seq {prev_seq}")
            frame = telemetry_pb2.MissionFrame()
            frame.ParseFromString(payload)

            if prev_seq is not None and frame.seq != prev_seq + 1:
                raise ValueError(f"sequence gap: {prev_seq} -> {frame.seq}")
            if prev_ns is not None and frame.monotonic_ns <= prev_ns:
                raise ValueError(f"non-monotonic timestamp at seq {frame.seq}")

            prev_seq = frame.seq
            prev_ns = frame.monotonic_ns
            yield {
                "mission_id": frame.mission_id,
                "seq": frame.seq,
                "monotonic_ns": frame.monotonic_ns,
                "fault_flags": frame.fault_flags,
                "accel_z_mps2": frame.imu.accel_z_mps2,
                "gyro_z_radps": frame.imu.gyro_z_radps,
                "depth_m": frame.depth.depth_m,
                "thrust_pct": frame.actuator.thrust_pct,
                "saturated": frame.actuator.saturated,
            }

def main():
    parser = argparse.ArgumentParser(description="Ingest HIL Protobuf logs to Parquet + DuckDB")
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--parquet-out", required=True, type=Path)
    parser.add_argument("--duckdb-out", required=True, type=Path)
    args = parser.parse_args()

    rows = list(read_frames(args.input))
    table = pa.Table.from_pylist(rows)
    args.parquet_out.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(table, args.parquet_out, compression="zstd")

    con = duckdb.connect(str(args.duckdb_out))
    con.execute("CREATE OR REPLACE TABLE frames AS SELECT * FROM read_parquet(?)", [str(args.parquet_out)])
    con.execute("""
        CREATE OR REPLACE VIEW anomaly_windows AS
        SELECT
            mission_id,
            MIN(seq) AS first_seq,
            MAX(seq) AS last_seq,
            COUNT(*) AS fault_frames,
            MAX(accel_z_mps2) AS peak_accel_z
        FROM frames
        WHERE fault_flags != 0 OR saturated = TRUE
        GROUP BY mission_id
    """)
    summary = con.execute("SELECT * FROM anomaly_windows").fetchall()
    print("Ingested frames:", len(rows), "Anomaly summary:", summary)

if __name__ == "__main__":
    main()
```

---

## Deterministic Replay CLI in Rust (`replay-rs`)

Package a pure-Rust CLI (`mission-replay`) using `prost` (compiling the identical `proto/telemetry.proto` via `build.rs`) and `sha2`. It streams the `.binpb` mission slice, replays the control law step-by-step against recorded sensor inputs, computes a deterministic SHA-256 digest over every actuator output, and optionally extracts a minimal reproducer slice (`--slice-start` .. `--slice-end`) for bug reports.

> [!TIP]
> Avoid compiling `duckdb-rs` with its `bundled` feature inside Nix sandboxes (which attempts to download or compile vendored C++ archives at Cargo build time). Keep DuckDB in the Python/CLI analytics layer reading Parquet files, and keep the Rust replay binary dependency-light with `prost` and `sha2`.

```rust
// replay-rs/src/main.rs
use prost::Message;
use sha2::{Digest, Sha256};
use std::env;
use std::fs::File;
use std::io::{BufReader, BufWriter, Read, Write};

pub mod telemetry {
    include!(concat!(env!("OUT_DIR"), "/hil.telemetry.v1.rs"));
}

fn step_controller(frame: &telemetry::MissionFrame) -> (f64, bool) {
    let gyro = frame.imu.as_ref().map(|i| i.gyro_z_radps).unwrap_or(0.0);
    let thrust = (gyro.abs() * 45.0).min(100.0);
    let saturated = thrust >= 99.9;
    (thrust, saturated)
}

fn main() {
    let args: Vec<String> = env::args().collect();
    let input_path = args.get(1).expect("usage: mission-replay <mission.binpb> [expected_digest]");
    let expected_digest = args.get(2).filter(|s| !s.is_empty() && *s != "-");
    let slice_out = args.get(3);

    let mut reader = BufReader::new(File::open(input_path).expect("open mission log"));
    let mut slice_writer = slice_out.map(|p| BufWriter::new(File::create(p).expect("create slice")));

    let mut hasher = Sha256::new();
    let mut len_buf = [0u8; 4];
    let mut replayed = 0u64;
    let mut faults = 0u64;

    while reader.read_exact(&mut len_buf).is_ok() {
        let len = u32::from_le_bytes(len_buf) as usize;
        let mut payload = vec![0u8; len];
        reader.read_exact(&mut payload).expect("read frame payload");

        let frame = telemetry::MissionFrame::decode(payload.as_slice()).expect("decode protobuf");
        let (recomputed_thrust, recomputed_sat) = step_controller(&frame);

        if let Some(recorded) = &frame.actuator {
            assert!(
                (recorded.thrust_pct - recomputed_thrust).abs() < 1e-9
                    && recorded.saturated == recomputed_sat,
                "controller divergence at seq {}: recorded={}, recomputed={}",
                frame.seq,
                recorded.thrust_pct,
                recomputed_thrust
            );
        }

        if frame.fault_flags != 0 || recomputed_sat {
            faults += 1;
            if let Some(w) = slice_writer.as_mut() {
                w.write_all(&len_buf).expect("write slice len");
                w.write_all(&payload).expect("write slice payload");
            }
        }

        hasher.update(frame.seq.to_le_bytes());
        hasher.update(recomputed_thrust.to_bits().to_le_bytes());
        replayed += 1;
    }

    let digest = format!("{:x}", hasher.finalize());
    println!("replayed={replayed} faults={faults} sha256={digest}");

    if let Some(exp) = expected_digest {
        assert_eq!(&digest, exp, "determinism regression: expected {exp}, got {digest}");
    }
}
```

---

## Wiring the Flake and Automated CI Regression Gate

Combine all three packages (`hil-sim`, `mission-etl`, `mission-replay`), an engineer `devShell`, and an end-to-end `checks.${system}.hil-replay-regression` derivation inside `flake.nix`:

```nix
# flake.nix
{
  description = "Reproducible HIL sensor simulator, Parquet/DuckDB ETL, and deterministic replay";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-25.11";
  };

  outputs = { self, nixpkgs }:
    let
      system = "x86_64-linux";
      pkgs = nixpkgs.legacyPackages.${system};

      # Generate Python Protobuf bindings directly from the pinned proto schema
      telemetryPy = pkgs.runCommand "telemetry-pb2" {
        nativeBuildInputs = [ pkgs.protobuf ];
      } ''
        mkdir -p "$out/mission_etl"
        protoc -I ${./proto} --python_out="$out/mission_etl" ${./proto/telemetry.proto}
      '';

      hilSim = pkgs.stdenv.mkDerivation {
        pname = "hil-sim";
        version = "0.1.0";
        src = ./.;
        strictDeps = true;
        nativeBuildInputs = [ pkgs.cmake pkgs.pkg-config pkgs.protobuf ];
        buildInputs = [ pkgs.protobuf ];
        cmakeDir = "../sim-cpp";
      };

      missionEtl = pkgs.python3Packages.buildPythonApplication {
        pname = "mission-etl";
        version = "0.1.0";
        pyproject = true;
        src = ./etl;
        build-system = [ pkgs.python3Packages.setuptools ];
        dependencies = with pkgs.python3Packages; [
          protobuf
          pyarrow
          duckdb
        ];
        postPatch = ''
          cp ${telemetryPy}/mission_etl/telemetry_pb2.py mission_etl/telemetry_pb2.py
        '';
      };

      missionReplay = pkgs.rustPlatform.buildRustPackage {
        pname = "mission-replay";
        version = "0.1.0";
        src = ./.;
        sourceRoot = "source/replay-rs";
        cargoLock.lockFile = ./replay-rs/Cargo.lock;
        nativeBuildInputs = [ pkgs.protobuf ];
        PROTOC = "${pkgs.protobuf}/bin/protoc";
        PROTO_ROOT = "${./proto}";
      };
    in
    {
      packages.${system} = {
        hil-sim = hilSim;
        mission-etl = missionEtl;
        mission-replay = missionReplay;
      };

      devShells.${system}.default = pkgs.mkShell {
        packages = [ hilSim missionEtl missionReplay pkgs.duckdb pkgs.protobuf ];
      };

      checks.${system}.hil-replay-regression = pkgs.runCommand "hil-replay-regression" {
        nativeBuildInputs = [ hilSim missionEtl missionReplay pkgs.duckdb ];
      } ''
        mkdir -p work && cd work
        hil-sim --mission test_run --seed 1337 --frames 400 --spike-seq 200 --out test.binpb
        mission-etl --input test.binpb --parquet-out frames.parquet --duckdb-out missions.duckdb

        # Verify DuckDB detects exact 5-frame fault window
        faults=$(duckdb missions.duckdb -csv -noheader -c "SELECT fault_frames FROM anomaly_windows;")
        test "$faults" = "5"

        # Verify deterministic controller replay across every frame and extract reproducer slice
        mission-replay test.binpb - reproducer.binpb
        test -s reproducer.binpb
        touch "$out"
      '';
    };
}
```

### Local Bug Reproduction Workflow

When an operator reports an anomaly from a field mission log stored in S3 or artifact storage, any engineer can inspect the fault window in DuckDB and replay it deterministically without installing global dependencies:

```bash
# 1. Convert captured mission log to Parquet + DuckDB and locate anomaly sequences
nix run .#mission-etl -- --input ~/logs/mission_042.binpb \
  --parquet-out ./out/frames.parquet \
  --duckdb-out ./out/missions.duckdb

# 2. Query peak IMU acceleration and actuator saturation windows in SQL
nix shell nixpkgs#duckdb -c duckdb ./out/missions.duckdb \
  "SELECT seq, accel_z_mps2, gyro_z_radps, thrust_pct FROM frames WHERE fault_flags != 0 LIMIT 10;"

# 3. Replay deterministically against the pinned controller and verify state digest
nix run .#mission-replay -- ~/logs/mission_042.binpb "" ./out/repro-slice.binpb

# 4. Run full CI verification across C++, Python, DuckDB, and Rust
nix flake check -L
```

---

## Failure Modes and Mitigations

| Failure Mode | Symptom | Root Cause | Mitigation |
| :--- | :--- | :--- | :--- |
| **Replay diverges across machines** | `mission-replay` fails with floating-point mismatch on `thrust_pct` | Simulator compiled with `-ffast-math` or seeded from `std::random_device` | Pin deterministic `std::mt19937_64` seed and forbid `-ffast-math` in CMake |
| **`protoc` / `libprotobuf` mismatch** | CMake or `prost-build` fails linking or emits incompatible runtime headers | Host system `protoc` leaked into build instead of Nix-pinned package | Pass `strictDeps = true;` and set `PROTOC = "${pkgs.protobuf}/bin/protoc"` |
| **DuckDB Rust build fails offline** | Cargo attempts downloading DuckDB tarball during `buildRustPackage` | Enabled `bundled` feature on `duckdb` crate inside networkless sandbox | Run DuckDB in Python/CLI layer on Parquet and keep Rust replay pure `prost` |
| **Git flake copy stalls on multi-GB logs** | `nix build` spends minutes hashing raw `.binpb` files | Large binary mission logs tracked inside Git repository | Keep raw `.binpb`/`.parquet` logs outside the flake tree and pass paths at runtime |
| **Silent frame truncation on crash** | ETL stops abruptly mid-mission without flagging incomplete capture | Edge vehicle lost power before flushing final Protobuf record | Validate `len(payload) == size` and gapless `seq` increments in `mission-etl` |

## Related Chapters

- [Project 1 — Hello CLI](01-derivation-hello-cli.md) and [Project 3 — Language package](03-derivation-language-package.md) cover `stdenv.mkDerivation`, `buildRustPackage`, and `buildPythonApplication` fundamentals.
- [Multi-Language Development Environments](../04-home-and-flake-layout/06b-multi-language-dev-environments.md) details composing C++, Python, and Rust toolchains inside a single `mkShell`.
- [Testing in CI Pipelines](../10-cicd/05-testing-in-ci-pipelines.md) explains gating pull requests with `checks.<system>` derivations.
