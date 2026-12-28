"""Made-up 3D products as binary glTF (.glb), written here byte by byte, for the Part 6 tests and samples: no file is
downloaded, no real product is drawn. bottle() is "Monsoon Mist", a made-up glass bottle with a gold cap and a printed
label (a PNG inside the file); the options make the broken and unsafe files the checks must refuse."""

import io
import json
import math
import struct

from PIL import Image, ImageDraw, ImageFont


def _lathe(profile, segments, v_from=0.0, v_to=1.0):
    """A surface of revolution about Y: positions, normals, uvs and triangle indices."""
    pos, nor, uv, idx = [], [], [], []
    rings = len(profile)
    for i, (r, y) in enumerate(profile):
        # the profile's normal, from its neighbours
        r0, y0 = profile[max(0, i - 1)]
        r1, y1 = profile[min(rings - 1, i + 1)]
        dr, dy = r1 - r0, y1 - y0
        length = math.hypot(dr, dy) or 1.0
        nr, ny = dy / length, -dr / length
        for s in range(segments + 1):
            a = 2 * math.pi * s / segments
            c, si = math.cos(a), math.sin(a)
            pos.append((r * c, y, r * si))
            nor.append((nr * c, ny, nr * si))
            uv.append((1 - s / segments, v_from + (v_to - v_from) * (1 - i / (rings - 1))))
    for i in range(rings - 1):
        for s in range(segments):
            a = i * (segments + 1) + s
            b = a + segments + 1
            idx += [a, b, a + 1, a + 1, b, b + 1]
    return pos, nor, uv, idx


def _label_png(name="MONSOON MIST", ink=(28, 92, 88)):
    picture = Image.new("RGB", (1024, 128), (243, 236, 222))
    draw = ImageDraw.Draw(picture)
    draw.rectangle([0, 0, 1023, 12], fill=ink)
    draw.rectangle([0, 115, 1023, 127], fill=ink)
    font = ImageFont.load_default(size=34)   # Pillow's own font: the same picture on every machine
    for n in range(2):   # the same words twice round the bottle, so the label reads from any side
        draw.text((40 + n * 512, 44), name, fill=ink, font=font)
    out = io.BytesIO()
    picture.save(out, "PNG", optimize=False)
    return out.getvalue()


def bottle(*, external_buffer=False, external_image=None, draco=False, version=2, pad_to=0, texture=True, picture=None,
           name="MONSOON MIST", glass=(0.36, 0.72, 0.68), ink=(28, 92, 88)):
    """The made-up bottle as .glb bytes. external_buffer: its buffer names a file beside it; external_image: a picture
    that names "<that>" (a web address or a path) instead of being inside; draco: says it uses Draco compression;
    version: the header's version; pad_to: a large file (a binary chunk padded to this many bytes); name, glass, ink:
    another made-up product (its label's words, the glass colour, the label's ink)."""
    segments = 48
    body = [(0.0, 0.0), (0.46, 0.0), (0.5, 0.04), (0.5, 1.2), (0.44, 1.38), (0.2, 1.5), (0.17, 1.62)]
    label = [(0.505, 0.38), (0.505, 0.92)]
    cap = [(0.0, 1.95), (0.2, 1.95), (0.22, 1.92), (0.22, 1.6), (0.0, 1.6)]
    parts = [("glass", _lathe(body, segments)), ("label", _lathe(label, segments)), ("cap", _lathe(cap, segments))]
    binary, views, accessors, meshes = bytearray(), [], [], []

    def add(blob, target=None):
        while len(binary) % 4:
            binary.append(0)
        views.append({"buffer": 0, "byteOffset": len(binary), "byteLength": len(blob), **({"target": target} if target else {})})
        binary.extend(blob)
        return len(views) - 1

    def accessor(values, kind, component=5126, target=34962):
        flat = [x for v in values for x in (v if isinstance(v, tuple) else (v,))]
        blob = struct.pack("<{}{}".format(len(flat), "f" if component == 5126 else "I"), *flat)
        entry = {"bufferView": add(blob, target), "componentType": component, "count": len(values), "type": kind}
        if kind == "VEC3":
            entry["min"] = [min(v[i] for v in values) for i in range(3)]
            entry["max"] = [max(v[i] for v in values) for i in range(3)]
        accessors.append(entry)
        return len(accessors) - 1

    materials = [
        {"name": "glass", "pbrMetallicRoughness": {"baseColorFactor": [*glass, 1.0], "metallicFactor": 0.0, "roughnessFactor": 0.12}},
        {"name": "label", "pbrMetallicRoughness": {"baseColorFactor": [1, 1, 1, 1], "metallicFactor": 0.0, "roughnessFactor": 0.6,
                                                   **({"baseColorTexture": {"index": 0}} if texture else {})}},
        {"name": "cap", "pbrMetallicRoughness": {"baseColorFactor": [0.83, 0.64, 0.24, 1.0], "metallicFactor": 1.0, "roughnessFactor": 0.28}},
    ]
    for n, (part, (pos, nor, uv, idx)) in enumerate(parts):
        attributes = {"POSITION": accessor(pos, "VEC3"), "NORMAL": accessor(nor, "VEC3"), "TEXCOORD_0": accessor(uv, "VEC2")}
        meshes.append({"name": part, "primitives": [{"attributes": attributes, "indices": accessor(idx, "SCALAR", 5125, 34963),
                                                     "material": n}]})
    images = []
    if texture:
        if external_image:
            images.append({"uri": external_image, "mimeType": "image/png"})
        else:
            images.append({"bufferView": add(picture or _label_png(name, ink)), "mimeType": "image/png"})   # picture: other PNG bytes
    if pad_to:
        add(b"\0" * max(0, pad_to - len(binary)))
    while len(binary) % 4:
        binary.append(0)
    scene = {"asset": {"version": "2.0", "generator": "Scene.ai test maker (made-up product)"},
             "scene": 0, "scenes": [{"nodes": [0, 1, 2]}],
             "nodes": [{"mesh": 0, "name": "glass"}, {"mesh": 1, "name": "label"}, {"mesh": 2, "name": "cap"}],
             "meshes": meshes, "materials": materials, "accessors": accessors, "bufferViews": views,
             "buffers": [{"byteLength": len(binary), **({"uri": "bottle.bin"} if external_buffer else {})}]}
    if texture:
        scene.update(images=images, textures=[{"source": 0, "sampler": 0}],
                     samplers=[{"magFilter": 9729, "minFilter": 9729, "wrapS": 10497, "wrapT": 10497}])
    if draco:
        scene["extensionsUsed"] = scene["extensionsRequired"] = ["KHR_draco_mesh_compression"]
    text = json.dumps(scene, separators=(",", ":")).encode("utf-8")
    text += b" " * (-len(text) % 4)
    body_bytes = struct.pack("<II", len(text), 0x4E4F534A) + text + struct.pack("<II", len(binary), 0x004E4942) + bytes(binary)
    return struct.pack("<III", 0x46546C67, version, 12 + len(body_bytes)) + body_bytes


if __name__ == "__main__":   # python glb_maker.py out.glb: the made-up bottle, for samples
    import sys
    with open(sys.argv[1], "wb") as f:
        f.write(bottle())
