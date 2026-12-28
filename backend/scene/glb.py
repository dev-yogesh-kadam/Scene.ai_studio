"""3D models a user brings in: binary glTF (.glb) files only, checked by hand before they join the library and again
before a render puts one in a project (Task 21 Part 6).

A .glb is one file: a 12-byte header ("glTF", version 2, the whole length), a JSON chunk (the scene) and at most one
binary chunk (its geometry and pictures). A glTF may also name other files or web addresses ("uri" on a buffer or an
image): the loader in the render would then go and fetch them. Here every byte the model needs must be inside the .glb:
any "uri" anywhere in its JSON is refused, so the 3D items read nothing but the file itself. Compressions that need a
decoder the studio doesn't keep (Draco, Meshopt, Basis/KTX2) are refused with what to do instead.
"""

import json
import struct
from pathlib import Path

GLB_MOST = 40 * 1024 * 1024          # bytes of one .glb (a product model with its textures; a scan is made smaller first)
JSON_MOST = 8 * 1024 * 1024          # bytes of its JSON chunk
COUNT_MOST = 20_000                  # nodes, meshes, materials, accessors... of one kind
DEPTH_MOST = 64                      # how deeply its JSON nests
MAGIC, VERSION = 0x46546C67, 2       # "glTF"
CHUNK_JSON, CHUNK_BIN = 0x4E4F534A, 0x004E4942
PICTURE_TYPES = {"image/png", "image/jpeg"}
PICTURE_SIDE = 8192                  # px: the longest side of a texture inside a .glb (read from its header, not decoded)
NEEDS_DECODER = {"KHR_draco_mesh_compression": "Draco compression", "EXT_meshopt_compression": "Meshopt compression",
                 "KHR_meshopt_compression": "Meshopt compression", "KHR_texture_basisu": "Basis (KTX2) textures"}
COMPONENT_BYTES = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}
TYPE_COMPONENTS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}


class GlbError(ValueError):
    pass


def _depth(value, level=0):
    if level > DEPTH_MOST:
        raise GlbError("its scene nests more than {} levels deep".format(DEPTH_MOST))
    if isinstance(value, dict):
        for v in value.values():
            _depth(v, level + 1)
    elif isinstance(value, list):
        for v in value:
            _depth(v, level + 1)


def _uris(value, where="the model"):
    """Every place in the JSON that names another file or an address: [(where, value)]."""
    found = []
    if isinstance(value, dict):
        for key, v in value.items():
            if key == "uri":
                found.append((where, str(v)[:80]))
            else:
                found += _uris(v, key)
    elif isinstance(value, list):
        for v in value:
            found += _uris(v, where)
    return found


def _whole(value, low=0):
    return isinstance(value, int) and not isinstance(value, bool) and value >= low


def _picture_size(blob):
    """(width, height) of a PNG or JPEG from its header bytes (nothing is decoded), or None when it can't be read."""
    if blob[:8] == b"\x89PNG\r\n\x1a\n" and len(blob) >= 24 and blob[12:16] == b"IHDR":
        return struct.unpack(">II", blob[16:24])
    if blob[:2] == b"\xff\xd8":
        at = 2
        while at + 4 <= len(blob):
            if blob[at] != 0xFF:
                return None
            marker = blob[at + 1]
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:   # no length
                at += 2
                continue
            size = struct.unpack(">H", blob[at + 2:at + 4])[0]
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):   # a start of frame: its height, then width
                if at + 9 > len(blob):
                    return None
                height, width = struct.unpack(">HH", blob[at + 5:at + 9])
                return width, height
            if size < 2:
                return None
            at += 2 + size
    return None


def check(data):
    """The facts of a .glb if it is one the render may use: {"bytes", "meshes", "triangles"?, "pictures", "generator"}.
    Raises GlbError with what is wrong: too large, not a binary glTF 2.0, a chunk that runs past the file, anything
    that points outside it (a "uri"), a compression without its decoder here, a part that reads past its data, data
    a loader would make up (an accessor with no data of its own), a picture over PICTURE_SIDE. Whatever is malformed in
    its JSON (a wrong type anywhere, nesting too deep) is a GlbError too, never another error."""
    try:
        return _check(data)
    except GlbError:
        raise
    except (TypeError, ValueError, RecursionError, AttributeError, KeyError, IndexError, OverflowError, struct.error):
        raise GlbError("its scene description is malformed")


def _list(scene, key):
    value = scene.get(key, [])
    if not isinstance(value, list):
        raise GlbError("its {} is not a list".format(key))
    return value


def _check(data):
    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise GlbError("it is not a file")
    data = bytes(data)
    if len(data) > GLB_MOST:
        raise GlbError("it is larger than {} MB; export it smaller (fewer polygons, textures at 2048 px)".format(GLB_MOST // (1024 * 1024)))
    if len(data) < 20:
        raise GlbError("it is not a binary glTF (.glb) file")
    magic, version, length = struct.unpack_from("<III", data, 0)
    if magic != MAGIC:
        raise GlbError("it is not a binary glTF (.glb) file")
    if version != VERSION:
        raise GlbError("it is glTF version {}; only glTF 2.0 is taken".format(version))
    if length != len(data):
        raise GlbError("its header says {} bytes but the file has {}".format(length, len(data)))
    chunks, at = [], 12
    while at < len(data):
        if at + 8 > len(data):
            raise GlbError("it ends inside a chunk header")
        size, kind = struct.unpack_from("<II", data, at)
        if size % 4 or at + 8 + size > len(data):
            raise GlbError("a chunk runs past the end of the file")
        chunks.append((kind, data[at + 8:at + 8 + size]))
        at += 8 + size
    if not chunks or chunks[0][0] != CHUNK_JSON:
        raise GlbError("its first chunk is not the scene's JSON")
    if len(chunks) > 2 or (len(chunks) == 2 and chunks[1][0] != CHUNK_BIN):
        raise GlbError("it has chunks other than its JSON and one binary chunk")
    if len(chunks[0][1]) > JSON_MOST:
        raise GlbError("its scene description is larger than {} MB".format(JSON_MOST // (1024 * 1024)))
    try:
        scene = json.loads(chunks[0][1].decode("utf-8").rstrip(" \x00"))
    except (UnicodeDecodeError, ValueError):
        raise GlbError("its scene description is not valid JSON")
    except RecursionError:
        raise GlbError("its scene nests more than {} levels deep".format(DEPTH_MOST))
    if not isinstance(scene, dict):
        raise GlbError("its scene description is not a glTF object")
    _depth(scene)
    asset = scene.get("asset")
    if not isinstance(asset, dict) or not str(asset.get("version", "")).startswith("2"):
        raise GlbError("it does not say it is glTF 2.0")
    pointing = _uris(scene)
    if pointing:
        where, value = pointing[0]
        raise GlbError("it points outside itself ({} \"{}\"{}): export it as one .glb with everything embedded, nothing "
                       "linked".format(where, value, " and {} more".format(len(pointing) - 1) if len(pointing) > 1 else ""))
    used = set()
    for key in ("extensionsUsed", "extensionsRequired"):
        names = _list(scene, key)
        if not all(isinstance(n, str) for n in names):
            raise GlbError("its {} is not a list of names".format(key))
        used |= set(names)
    for name in sorted(used):
        if name in NEEDS_DECODER:
            raise GlbError("it uses {} ({}), which needs a decoder the studio doesn't load: export it without that "
                           "compression".format(NEEDS_DECODER[name], name))
    for key in ("nodes", "meshes", "materials", "accessors", "bufferViews", "images", "textures", "samplers", "animations",
                "skins", "cameras", "scenes", "buffers"):
        value = scene.get(key, [])
        if not isinstance(value, list):
            raise GlbError("its {} is not a list".format(key))
        if len(value) > COUNT_MOST:
            raise GlbError("it has more than {:,} {}".format(COUNT_MOST, key))
    binary = chunks[1][1] if len(chunks) == 2 else b""
    buffers = scene.get("buffers") or []
    if len(buffers) > 1:
        raise GlbError("it has {} buffers; a .glb keeps one, inside itself".format(len(buffers)))
    if buffers:
        size = buffers[0].get("byteLength") if isinstance(buffers[0], dict) else None
        if not _whole(size, 1) or size > len(binary):
            raise GlbError("its buffer is larger than the data inside the file")
    views = scene.get("bufferViews") or []
    for n, view in enumerate(views):
        if not isinstance(view, dict) or view.get("buffer") != 0 or not buffers:
            raise GlbError("part {} of its data is not in the file's own buffer".format(n))
        offset, size = view.get("byteOffset", 0), view.get("byteLength")
        if not _whole(offset) or not _whole(size, 1) or offset + size > buffers[0]["byteLength"]:
            raise GlbError("part {} of its data reads past the end of its buffer".format(n))
    triangles = 0
    for n, accessor in enumerate(scene.get("accessors") or []):
        if not isinstance(accessor, dict):
            raise GlbError("accessor {} can't be read".format(n))
        count = accessor.get("count")
        each = COMPONENT_BYTES.get(accessor.get("componentType"), 0) * TYPE_COMPONENTS.get(accessor.get("type"), 0)
        if not _whole(count, 1) or not each:
            raise GlbError("accessor {} can't be read".format(n))
        # An accessor with no data of its own is filled with zeros by the loader: count x size bytes made up in Chrome
        # (a 200-byte file could ask for gigabytes). Every accessor here reads data inside the file.
        if "bufferView" not in accessor:
            raise GlbError("accessor {} has no data of its own (the loader would make up {:,} bytes); export it with its "
                           "data".format(n, count * each))
        index = accessor["bufferView"]
        if not _whole(index) or index >= len(views):
            raise GlbError("accessor {} names data that isn't there".format(n))
        view = views[index]
        stride = view.get("byteStride") or each
        if not _whole(stride, 1) or not _whole(accessor.get("byteOffset", 0)) or \
                accessor.get("byteOffset", 0) + stride * (count - 1) + each > view["byteLength"]:
            raise GlbError("accessor {} reads past the end of its data".format(n))
        if accessor.get("sparse") is not None:
            raise GlbError("it uses sparse accessors, which the studio doesn't take; export without them")
    for n, image in enumerate(scene.get("images") or []):
        if not isinstance(image, dict) or not _whole(image.get("bufferView")) or image["bufferView"] >= len(views):
            raise GlbError("picture {} is not inside the file".format(n))
        if image.get("mimeType") not in PICTURE_TYPES:
            raise GlbError("picture {} is {}; a texture inside the .glb is a PNG or a JPEG".format(n, image.get("mimeType") or "of no type"))
        view = views[image["bufferView"]]
        start = view.get("byteOffset", 0)
        size = _picture_size(binary[start:start + view["byteLength"]])
        if size is None:
            raise GlbError("picture {} is not a PNG or JPEG that can be read".format(n))
        if max(size) > PICTURE_SIDE or min(size) < 1:
            raise GlbError("picture {} is {}x{} px; a texture is at most {} px a side".format(n, size[0], size[1], PICTURE_SIDE))
    meshes = _list(scene, "meshes")
    if not meshes:
        raise GlbError("it has no mesh: nothing to show")
    accessors = _list(scene, "accessors")
    for mesh in meshes:
        if not isinstance(mesh, dict):
            raise GlbError("a mesh can't be read")
        primitives = mesh.get("primitives") or []
        if not isinstance(primitives, list):
            raise GlbError("a mesh's primitives are not a list")
        for primitive in primitives:
            if not isinstance(primitive, dict):
                raise GlbError("a mesh's primitive can't be read")
            index = primitive.get("indices")
            if _whole(index) and index < len(accessors) and primitive.get("mode", 4) == 4:
                triangles += accessors[index]["count"] // 3
    return {"bytes": len(data), "meshes": len(meshes), "triangles": triangles, "pictures": len(scene.get("images") or []),
            "generator": " ".join(str(asset.get("generator") or "").split())[:60]}


def check_file(path):
    """check() of a file on disk, read once (refused above GLB_MOST before it is read)."""
    path = Path(path)
    try:
        if path.stat().st_size > GLB_MOST:
            raise GlbError("it is larger than {} MB".format(GLB_MOST // (1024 * 1024)))
        return check(path.read_bytes())
    except OSError:
        raise GlbError("it can't be read")
