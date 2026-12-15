"""TEMPORARY (BUG-013): memory and speed of a local ONNX all-MiniLM-L6-v2 inside the backend.

Runs in the production backend image, in a container capped at 512 MB (Render free).
The model is downloaded beforehand, so the load time below is from disk.
Prints numbers only. Removed before the PR.
"""
import os
import time

CACHE = "/tmp/fastembed_cache"


def mem():
    vals = {}
    with open("/proc/self/status") as fh:
        for line in fh:
            if line.startswith(("VmRSS", "VmHWM")):
                key, kb = line.split()[:2]
                vals[key.rstrip(":")] = int(kb) / 1024
    return vals["VmRSS"], vals["VmHWM"]


def row(label):
    rss, peak = mem()
    print(f"| {label} | {rss:.0f} MB | {peak:.0f} MB |")


print("| Stage | Memory now | Peak so far |")
print("|---|---|---|")
row("Plain Python")

t = time.perf_counter()
import app.main  # noqa: E402,F401
row(f"Backend loaded ({time.perf_counter() - t:.1f} s)")

from fastembed import TextEmbedding  # noqa: E402

row("+ FastEmbed / ONNX libraries")

t = time.perf_counter()
model = TextEmbedding("sentence-transformers/all-MiniLM-L6-v2", cache_dir=CACHE)
row(f"+ model loaded from disk ({time.perf_counter() - t:.1f} s)")

samples = [
    "Build a habit tracker that reminds me to drink water",
    "An app that summarises my reading notes every week",
    "Startup idea: marketplace for second-hand lab equipment",
]
t = time.perf_counter()
first = next(iter(model.embed([samples[0]])))
first_ms = (time.perf_counter() - t) * 1000
row(f"+ first embedding ({first_ms:.0f} ms)")

single = []
for i in range(50):
    t = time.perf_counter()
    next(iter(model.embed([f"{samples[i % 3]} #{i}"])))
    single.append((time.perf_counter() - t) * 1000)
single.sort()
row("+ 50 single embeddings (like saving / searching)")

long_text = " ".join(["This idea is about planning a long trip with friends and sharing costs."] * 40)
batch = [f"{samples[i % 3]} — variant {i}. {long_text if i % 10 == 0 else ''}" for i in range(200)]
t = time.perf_counter()
list(model.embed(batch, batch_size=16))
batch_s = time.perf_counter() - t
row("+ 200 ideas in batches (like re-embedding)")

size = sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(CACHE) for f in fs)
print()
print(f"- Per embedding (single): median **{single[25]:.1f} ms**, slowest {single[-1]:.1f} ms")
print(f"- 200 ideas in batches: **{batch_s:.1f} s** ({batch_s / 200 * 1000:.1f} ms per idea)")
print(f"- Vector: {len(first)} dimensions")
print(f"- Model files on disk: {size / 1024 / 1024:.0f} MB")
print(f"- CPUs visible: {os.cpu_count()} (Render free gives about 0.1 CPU, so expect it slower there)")
