"""The background remover, run by matte.py in the matte environment (.venv-matte: onnxruntime and numpy, put in place by
scripts/install_matte.py), never imported by the studio. One job as JSON on stdin:

    {"model", "ffmpeg", "source", "mask", "fps", "provider": "cpu" | "dml", "threads"?}

It reads every frame of `source` through ffmpeg at 320x320, finds the person in it with U^2-Net's human segmentation
(u2net_human_seg, Apache-2.0: the model HyperFrames' own remove-background uses, prepared the same way: the frame
scaled to 320x320, divided by its brightest value, ImageNet's mean and spread taken out; the answer stretched to 0-255),
and writes the masks, 320x320 and lossless (FFV1), to `mask`. It prints {"done": n} as it goes and {"frames": n,
"provider": ...} at the end, on stdout. Nothing here reaches the network: the model is a file, checked when it was
installed."""

import json
import subprocess
import sys

import numpy as np
import onnxruntime as ort

SIDE = 320
MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32).reshape(3, 1, 1)
SPREAD = np.array([0.229, 0.224, 0.225], dtype=np.float32).reshape(3, 1, 1)
EVERY = 10   # frames between two progress lines
NO_WINDOW = 0x08000000


def session(model, provider, threads):
    options = ort.SessionOptions()
    options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    options.log_severity_level = 3
    if threads:
        options.intra_op_num_threads = int(threads)
    wanted = ["DmlExecutionProvider", "CPUExecutionProvider"] if provider == "dml" else ["CPUExecutionProvider"]
    found = [p for p in wanted if p in ort.get_available_providers()] or ["CPUExecutionProvider"]
    return ort.InferenceSession(model, options, providers=found)


def mask_of(run, name, frame):
    """The person's mask (320x320, 0-255) of one 320x320 RGB frame."""
    x = frame.astype(np.float32)
    x /= max(float(x.max()), 1.0)
    x = (x.transpose(2, 0, 1) - MEAN) / SPREAD
    out = run(None, {name: x[None].astype(np.float32)})[0][0, 0]
    low, high = float(out.min()), float(out.max())
    return np.clip(np.rint((out - low) / ((high - low) or 1.0) * 255.0), 0, 255).astype(np.uint8)


def read_exactly(stream, size):
    data = bytearray()
    while len(data) < size:
        chunk = stream.read(size - len(data))
        if not chunk:
            break
        data += chunk
    return bytes(data)


def main():
    job = json.load(sys.stdin)
    ai = session(job["model"], job.get("provider", "cpu"), job.get("threads"))
    name = ai.get_inputs()[0].name
    flags = {"creationflags": NO_WINDOW} if sys.platform == "win32" else {}
    decode = subprocess.Popen([job["ffmpeg"], "-nostdin", "-v", "error", "-i", job["source"], "-map", "0:v:0", "-fps_mode", "passthrough",
                               "-vf", "scale={0}:{0}:flags=lanczos,format=rgb24".format(SIDE), "-f", "rawvideo", "-"],
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **flags)
    encode = subprocess.Popen([job["ffmpeg"], "-nostdin", "-v", "error", "-f", "rawvideo", "-pix_fmt", "gray", "-s", "{0}x{0}".format(SIDE),
                               "-r", str(job["fps"]), "-i", "-", "-c:v", "ffv1", "-y", job["mask"]],
                              stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **flags)
    size, done = SIDE * SIDE * 3, 0
    try:
        while True:
            data = read_exactly(decode.stdout, size)
            if len(data) < size:
                break
            frame = np.frombuffer(data, dtype=np.uint8).reshape(SIDE, SIDE, 3)
            encode.stdin.write(mask_of(ai.run, name, frame).tobytes())
            done += 1
            if done % EVERY == 0:
                print(json.dumps({"done": done}), flush=True)
    finally:
        encode.stdin.close()
        decode.stdout.close()
        decode.wait()
        encode.wait()
    if decode.returncode or encode.returncode or not done:
        sys.stderr.write("ffmpeg could not read or write the frames ({} made)\n".format(done))
        sys.exit(2)
    print(json.dumps({"frames": done, "provider": ai.get_providers()[0]}), flush=True)


if __name__ == "__main__":
    main()
