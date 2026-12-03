---
title: ROS 2 robotics with nix-ros-overlay
---

# ROS 2 robotics with nix-ros-overlay

`nix-ros-overlay` packages full ROS 2 distributions (Humble, Jazzy, Kilted, and Rolling) as pure Nix derivations generated from upstream `rosdistro` metadata. Instead of binding a robotics stack to a specific Ubuntu LTS release and mutating `/opt/ros` with `apt` and `rosdep`, every C++ library, Python binding, message generator, and simulation tool lives in `/nix/store` and composes cleanly across developer laptops, CI runners, and NixOS robots.

## Architecture of `nix-ros-overlay`

`nix-ros-overlay` exposes a Nixpkgs overlay (`overlays.default`) that adds `rosPackages.<distro>` (for example, `rosPackages.jazzy`, `rosPackages.kilted`, `rosPackages.humble`, `rosPackages.rolling`) alongside ROS-aware build helpers:

- **Generated `rosdistro` package sets**: Each distribution maps `package.xml` dependencies to Nix `buildRosPackage` derivations, handling `ament_cmake`, `ament_python`, and plain `cmake` packages uniformly.
- **Workspace composition with `buildEnv`**: Because ROS 2 tools (`ros2`, `colcon`, `rviz2`) expect a unified `AMENT_PREFIX_PATH` and `CMAKE_PREFIX_PATH`, `rosPackages.jazzy.buildEnv` merges multiple ROS packages into a single coherent environment derivation.
- **Dedicated binary cache**: `https://ros.cachix.org` caches pre-built ROS 2 closures (including `rclcpp`, `rviz2`, `moveit`, `pcl`, and Gazebo) for `x86_64-linux` and `aarch64-linux`.

> [!IMPORTANT]
> Avoid forcing `inputs.nix-ros-overlay.inputs.nixpkgs.follows = "nixpkgs"` unless you are prepared to rebuild the entire ROS 2 stack locally. `nix-ros-overlay` pins a tested `nixpkgs` revision so Python, Boost, Qt, and OpenCV ABIs match `ros.cachix.org`; overriding `nixpkgs` invalidates those binary cache hits and frequently breaks C++ or Python ROS packages.

## Setting up a reproducible ROS 2 flake

Create a `flake.nix` that consumes `nix-ros-overlay`'s pinned `nixpkgs` and configures `ros.cachix.org` for binary substitution:

```nix
{
  description = "ROS 2 Jazzy robotics workspace";

  inputs = {
    nix-ros-overlay.url = "github:lopsided98/nix-ros-overlay/master";
    nixpkgs.follows = "nix-ros-overlay/nixpkgs";
  };

  nixConfig = {
    extra-substituters = [ "https://ros.cachix.org" ];
    extra-trusted-public-keys = [
      "ros.cachix.org-1:dSyZxI8geDCJrwgvCOHDoAfOm5sV1wCPjBkKL+38Rvo="
    ];
  };

  outputs =
    {
      self,
      nixpkgs,
      nix-ros-overlay,
    }:
    let
      system = "x86_64-linux";
      pkgs = import nixpkgs {
        inherit system;
        overlays = [ nix-ros-overlay.overlays.default ];
      };
      rosDistro = pkgs.rosPackages.jazzy;
      rosEnv = rosDistro.buildEnv {
        paths = with rosDistro; [
          ros-core
          rclcpp
          rclpy
          std-msgs
          geometry-msgs
          ament-cmake-core
          rviz2
        ];
      };
    in
    {
      devShells.${system}.default = pkgs.mkShell {
        name = "ros2-jazzy-shell";
        packages = [
          rosEnv
          pkgs.colcon
          pkgs.cmake
          pkgs.ninja
          pkgs.pkg-config
        ];
      };
    };
}
```

Enter the shell and verify that `ros2` and `colcon` resolve from `/nix/store`:

```bash
nix develop --accept-flake-config
which ros2
ros2 topic list
```

## Building and packaging custom ROS 2 nodes

During active development, run `colcon` inside the `nix develop` shell just as you would on Ubuntu, using `--symlink-install` for Python nodes and fast incremental CMake builds:

```bash
colcon build --symlink-install --cmake-args -GNinja
source install/setup.bash
ros2 run my_robot_pkg controller_node
```

When deploying to a robot or CI artifact, package each node as a deterministic Nix derivation with `buildRosPackage` so it can be cached and installed directly into a NixOS `environment.systemPackages` or systemd service:

```nix
# nix/my-robot-pkg.nix
{
  lib,
  buildRosPackage,
  ament-cmake,
  rclcpp,
  geometry-msgs,
}:

buildRosPackage {
  pname = "my-robot-pkg";
  version = "0.1.0";
  src = ../src/my_robot_pkg;

  buildType = "ament_cmake";
  nativeBuildInputs = [ ament-cmake ];
  propagatedBuildInputs = [
    rclcpp
    geometry-msgs
  ];

  meta = {
    description = "Deterministic velocity controller node";
    license = lib.licenses.apache20;
  };
}
```

For large multi-package repositories, `ros2nix` (included in `nix-ros-overlay`) parses `package.xml` files and generates `package.nix` definitions automatically, keeping `nativeBuildInputs` and `propagatedBuildInputs` synchronized with upstream ROS manifests.

## Hardware, DDS networking, and simulation

Running ROS 2 on NixOS requires explicit configuration for DDS discovery, real-time scheduling, and GPU rendering:

- **DDS middleware selection**: Set `RMW_IMPLEMENTATION` in your `devShell` or systemd unit (for example, `rmw_cyclonedds_cpp`, `rmw_fastrtps_cpp`, or `rmw_zenoh_cpp` in Jazzy/Kilted) and include the matching `rmw-*` package in `buildEnv`.
- **Firewall rules for DDS multicast**: ROS 2 DDS discovery uses UDP multicast on ports `7400–7500+` (depending on `ROS_DOMAIN_ID`). On NixOS robots, either trust the dedicated robotics VLAN interface (`networking.firewall.trustedInterfaces = [ "eth0" ];`) or open the DDS UDP port range explicitly, or switch to `rmw_zenoh_cpp` with a single TCP router port (`7447`).
- **Real-time scheduling**: Grant `rtprio` and `memlock` limits declaratively on NixOS for deterministic control loops:

```nix
{
  security.rtkit.enable = true;
  security.pam.loginLimits = [
    {
      domain = "@realtime";
      type = "-";
      item = "rtprio";
      value = "99";
    }
    {
      domain = "@realtime";
      type = "-";
      item = "memlock";
      value = "unlimited";
    }
  ];
}
```

- **GPU acceleration for RViz2 and Gazebo**: On NixOS, `hardware.graphics.enable = true` exposes Vulkan/OpenGL drivers cleanly to Nix-built binaries. On non-NixOS Linux hosts (Ubuntu/Fedora), wrap `rviz2` or `gz sim` with `nixGL` so Nix-linked Mesa/Qt libraries find the host GPU driver.

## Failure modes and pitfalls

- **Cache misses from `nixpkgs.follows`**: Pointing `nix-ros-overlay.inputs.nixpkgs` to an arbitrary `nixos-unstable` commit forces local compilation of LLVM, Qt5/Qt6, Boost, and Gazebo. Always follow `nix-ros-overlay/nixpkgs` (`nixpkgs.follows = "nix-ros-overlay/nixpkgs"`), not the reverse.
- **Host environment pollution**: Sourcing `/opt/ros/*/setup.bash` or inheriting a host `PYTHONPATH` before running `nix develop` mixes Ubuntu system Python wheels with `/nix/store` libraries, causing `rclpy` ABI segfaults. Launch isolated shells with `nix develop --ignore-environment --keep HOME --keep DISPLAY --keep WAYLAND_DISPLAY`.
- **Stale `colcon` build artifacts**: After updating `flake.lock`, CMake caches in `build/` and `install/` still point to old `/nix/store` paths that may be garbage-collected. Run `rm -rf build install log` whenever `flake.lock` changes.
- **Missing `rosPackages.<distro>.buildEnv`**: Passing individual ROS packages directly into `mkShell.packages` without `buildEnv` skips the setup hooks that populate `AMENT_PREFIX_PATH`, causing `ros2 pkg list` to miss packages. Always wrap runtime ROS dependencies in `buildEnv`.
