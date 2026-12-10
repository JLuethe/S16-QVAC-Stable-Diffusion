"""Time same-seed SD 2.1 requests on the A16. Run from beside sd-npu."""
import argparse
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import socket
import subprocess
import time
import urllib.request
from PIL import Image

parser = argparse.ArgumentParser()
parser.add_argument("label")
parser.add_argument("steps", nargs="*", type=int)
parser.add_argument("--backend-library", type=Path, help="preload a saved backend for A/B testing")
parser.add_argument("--fast-attention", action="store_true", help="benchmark the installed A16 attention bundle")
parser.add_argument("--cases", type=Path, help="JSON array of 20-step prompt and seed pairs")
parser.add_argument("--reverse", action="store_true", help="reverse measured request order")
parser.add_argument("--output-dir", type=Path)
args = parser.parse_args()
if bool(args.steps) == bool(args.cases):
    parser.error("supply either a list of steps or --cases")
root = Path(__file__).resolve().parent
output = args.output_dir or root / "results" / "v81"
output.mkdir(parents=True, exist_ok=True)
prompt = "a red ceramic mug on a wooden table"
warmup = (prompt, 42, 20)
if args.cases:
    cases = [(row["prompt"], row["seed"], 20) for row in json.loads(args.cases.read_text())]
else:
    cases = [(prompt, 42, steps) for steps in args.steps]
if args.reverse:
    cases.reverse()
with socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
url = f"http://127.0.0.1:{port}"
cmd = ["./sd-npu", "--serve", "--listen-ip", "127.0.0.1", "--listen-port", str(port),
       "--prediction", "v", "-m", "models/sd21-q8.gguf", "--taesd", "models/taesd.safetensors"]
if args.fast_attention:
    if args.backend_library:
        parser.error("--fast-attention selects its own backend library")
    cmd.insert(1, "--fast-attention")
with (output / f"{args.label}.log").open("w") as log:
    env = os.environ.copy()
    if args.backend_library:
        env["LD_PRELOAD"] = str(args.backend_library.resolve(strict=True))
    server = subprocess.Popen(cmd, cwd=root, stdout=log, stderr=log, env=env)
    try:
        for _ in range(200):
            if server.poll() is not None:
                raise RuntimeError("server exited before accepting requests")
            try:
                with urllib.request.urlopen(url + "/sdcpp/v1/models/status", timeout=1) as response:
                    if json.load(response)["state"] == "ready":
                        break
            except OSError:
                pass
            time.sleep(0.1)
        else:
            raise RuntimeError("model readiness timed out")
        for i, (prompt, seed, steps) in enumerate([warmup] + cases):
            payload = dict(prompt=prompt, width=512, height=512, steps=steps, cfg_scale=7,
                           seed=seed, sampler_name="Euler a")
            request = urllib.request.Request(url + "/sdapi/v1/txt2img", data=json.dumps(payload).encode(),
                                             headers={"Content-Type": "application/json"})
            start = time.monotonic()
            with urllib.request.urlopen(request, timeout=120) as response:
                body = response.read()
            seconds = time.monotonic() - start
            png = base64.b64decode(json.loads(body)["images"][0])
            with Image.open(io.BytesIO(png)) as image:
                assert image.size == (512, 512)
                digest = hashlib.sha256(image.convert("RGB").tobytes()).hexdigest()
            suffix = f"{i}-{seed}" if args.cases else str(steps)
            (output / f"{args.label}-{suffix}.png").write_bytes(png)
            print(json.dumps(dict(label=args.label, warmup=i == 0, steps=steps,
                                  prompt=prompt, seed=seed, seconds=seconds, pixels_sha256=digest)), flush=True)
    finally:
        server.terminate()
        try:
            server.wait(timeout=90)
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"server {server.pid} did not shut down cleanly")
    if server.returncode != 0:
        raise RuntimeError(f"server exited with status {server.returncode}")
