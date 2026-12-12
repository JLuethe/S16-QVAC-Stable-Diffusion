# QVAC Stable Diffusion on the Zenbook A16

An ARM64 Linux build of QVAC Stable Diffusion that generates images on the Zenbook A16’s Qualcomm Hexagon v81 NPU under Omarchy. The fastest tested 20-step SD 2.1 configuration produced a 512×512 image in **6.71 seconds** on a warm server. The 12-step SD 2.1 preview took **4.20 seconds** in a separate test. A different model, one-step SDXS, averaged **0.235 seconds** across three warm requests.

## What we built and measured

| Experiment | Original | Tuned | What changed |
| --- | ---: | ---: | --- |
| SD 2.1, 20 steps, convolution tuning | 7.02 s | 6.95 s | Selected convolution tile sizes for the A16’s 8 MiB of on-chip memory. Decoded RGB pixels matched on the test case. |
| SD 2.1, 12 steps, convolution tuning | 4.27 s | 4.20 s | Same prompt, seed and resolution as the 20-step run. Using fewer steps changed the composition. |
| SD 2.1, 20 steps, Flash Attention tuning | 6.93 s | 6.71 s | Tuned six attention shapes and fixed handling of a partially filled vector in the DSP softmax kernel. |

The Flash Attention comparison used the convolution-tuned build as its control. We alternated builds, used three prompts and three seeds in six combinations, and ran each combination twice per build. Timings cover a complete local HTTP request through receipt of the encoded image. All runs used Euler a, CFG 7, SD 2.1 Q8 weights and TAESD. The table reports warm medians for SD 2.1. Starting a fresh process adds overhead.

Fast attention won **11 of 12** paired requests. Total profiled DSP attention time across 640 calls fell from 1.62 to 1.42 seconds. Each build reproduced its own output, but all six same-seed pairs differed between builds. Fast attention is opt-in. The first wide-tile candidate produced visibly corrupted images. Correcting the softmax tail mask restored recognizable output before the final comparison. A scheduling-only variant retained the original pixels and was slower in five of six cases. [Paired timings and pixel differences](benchmarks/attention.tsv) · [Step comparison](benchmarks/steps.tsv)

The Linux integration also adds libdeflate PNG encoding and graceful server shutdown so contexts can release FastRPC resources. During testing, restarting the compute DSP restored service after a FastRPC buffer mapping failure. The underlying cause remains unconfirmed.

## Build on ARM64 Linux

The tested setup already had a working compute DSP, access to its FastRPC device and DMA heap, a Queue Monitor–patched FastRPC userspace library, and matching OEM DSP runtime files. Bring these from your own compatible installation. This repository distributes the QVAC changes as source patches. The platform runtime, SDK, toolchain, firmware and model weights are separate prerequisites. These measurements cover one A16.

Use CMake, Ninja, a native C/C++ toolchain, libdeflate development files, and a Hexagon SDK with v81 support and Hexagon Tools 21.0.04. The tested ARM64 host used QEMU with x86-64 binary format support to execute the SDK’s x86-64 tools. Put the SDK in `hexagon-sdk/` and its compatible x86-64 userspace sysroot in `x86-sysroot/`, or set `HEXAGON_SDK_ROOT` and `QEMU_LD_PREFIX` to their locations.

Run these commands from the root of a fresh checkout of this repository.

```bash
git clone https://github.com/tetherto/qvac-ext-stable-diffusion.cpp sd
git -C sd checkout --detach b4cfa2bd25172629d3f2353a2ea2e423d5364608
git -C sd submodule update --init examples/server/frontend
git -C sd apply ../patches/sd-linux.patch

git clone https://github.com/tetherto/qvac-fabric-llm.cpp fabric
git -C fabric checkout --detach 44421f1d5ab187735ab4f12dab8d35f2bd4462a3
git -C fabric apply ../patches/fabric-convolution.patch
./build-a16
```

To build the optional fast-attention bundle, create a second Fabric worktree at the same revision. Both its host backend and DSP kernel must come from the fast-attention build.

```bash
git -C fabric worktree add --detach ../fabric-fast 44421f1d5ab187735ab4f12dab8d35f2bd4462a3
git -C fabric-fast apply ../patches/fabric-convolution.patch
git -C fabric-fast apply ../patches/fabric-fast-attention.patch
./build-a16 --fast-attention
```

## Generate an image

Place the SD 2.1 v-prediction Q8 GGUF at `models/sd21-q8.gguf` and the matching TAESD decoder at `models/taesd.safetensors`. Set `QVAC_FASTRPC_DIR` to the directory containing the compatible `libcdsprpc.so`, and `QVAC_FIRMWARE_DIR` to the directory containing the matching OEM DSP runtime files.

```bash
./sd21 -s 42 -p 'a red ceramic mug on a wooden table' -o mug.png
./sd21 --preview -s 42 -p 'a red ceramic mug on a wooden table' -o draft.png
./sd21 --fast-attention -s 42 -p 'a red ceramic mug on a wooden table' -o fast-mug.png
xdg-open fast-mug.png
```

## Repeat the benchmark

The harness uses Python 3 and Pillow. It starts a loopback server, sends a warm-up request, times each case, hashes the decoded RGB pixels and shuts down the server. Run one server at a time. The original comparison repeated the pair with the case order reversed.

```bash
python bench-v81.py original --cases benchmarks/cases.json
python bench-v81.py fast --fast-attention --cases benchmarks/cases.json
python bench-v81.py original-reverse --reverse --cases benchmarks/cases.json
python bench-v81.py fast-reverse --reverse --fast-attention --cases benchmarks/cases.json
```

## Acknowledgments

We used OpenAI Codex to adapt QVAC for the Zenbook A16, tune the Hexagon kernels, and test the changes on the laptop. Codex helped us catch an image regression by comparing same-seed outputs alongside timings. Thank you to OpenAI for building Codex.

## License

The scripts, patches, notes and measurements in this repository are released under the [MIT License](LICENSE). The patches modify Tether's qvac-ext-stable-diffusion.cpp and qvac-fabric-llm.cpp, both MIT licensed. Model weights are not included and keep their own licenses.
