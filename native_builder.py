import argparse
import ctypes
import shutil
import struct
import sys

from pathlib import Path


# ============================================================
# OpenSCR Native Builder
# ============================================================

ROOT = Path(
    __file__
).resolve().parent


def resource_path(
    relative_path,
):
    if getattr(
        sys,
        "frozen",
        False,
    ):
        base = Path(
            sys._MEIPASS
        )

    else:
        base = ROOT


    return (
        base
        /
        relative_path
    )


def get_runtime_template():
    return resource_path(
        "resources/OpenSCRNativeRuntime.exe"
    )


# ============================================================
# Resource IDs
# ============================================================

RT_RCDATA = 10

RESOURCE_CONFIG = 900

RESOURCE_TEXT = 901
RESOURCE_TEXT_CONFIG = 902
RESOURCE_TEXT_LAYERS = 903
RESOURCE_MEDIA_INFO = 904
RESOURCE_BEHAVIOR = 905
RESOURCE_INFO = 906
RESOURCE_ELEMENTS = 907

RT_STRING = 6
RT_VERSION = 16
# Windows shows string 1 of a .scr as its name in the screen saver list.
IDS_DESCRIPTION = 1

RESOURCE_IMAGE_START = 1000


# "OSCR" em little endian
CONFIG_MAGIC = 0x5243534F

CONFIG_VERSION = 3

# "OSTL" em little endian: camadas de texto independentes.
TEXT_LAYERS_MAGIC = 0x4C54534F
TEXT_LAYERS_VERSION = 1
MAX_TEXT_LAYERS = 32
MAX_TEXT_CHARS = 20000

# "OSMD" em little endian: tipo de cada slide (imagem, vídeo ou página web).
MEDIA_INFO_MAGIC = 0x444D534F
MEDIA_INFO_VERSION = 1
MEDIA_TYPE_CODES = {"image": 0, "video": 1, "web": 2}
MEDIA_FLAG_PLAY_TO_END = 1
MAX_MEDIA_EXTENSION = 7
MAX_VIDEO_BYTES = 30 * 1024 * 1024


# ============================================================
# Windows API
# ============================================================

kernel32 = ctypes.WinDLL(
    "kernel32",
    use_last_error=True,
)


kernel32.BeginUpdateResourceW.argtypes = [
    ctypes.c_wchar_p,
    ctypes.c_bool,
]

kernel32.BeginUpdateResourceW.restype = (
    ctypes.c_void_p
)


kernel32.UpdateResourceW.argtypes = [
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_void_p,
    ctypes.c_ushort,
    ctypes.c_void_p,
    ctypes.c_uint32,
]

kernel32.UpdateResourceW.restype = (
    ctypes.c_bool
)


kernel32.EndUpdateResourceW.argtypes = [
    ctypes.c_void_p,
    ctypes.c_bool,
]

kernel32.EndUpdateResourceW.restype = (
    ctypes.c_bool
)


# ============================================================
# Helpers
# ============================================================

def make_int_resource(value):
    return ctypes.c_void_p(
        value
    )

def parse_color(
    value,
):
    value = (
        value
        .strip()
        .lstrip("#")
    )

    if len(value) == 6:
        return (
            0xFF000000
            |
            int(
                value,
                16,
            )
        )

    if len(value) == 8:
        return int(
            value,
            16,
        )

    raise ValueError(
        (
            "Cor inválida. "
            "Use #RRGGBB."
        )
    )

def build_text_config(
    enabled,
    font_size,
    color,
    position,
    margin_top,
    margin_right,
    margin_bottom,
    margin_left,

    shadow_enabled=True,
    shadow_color="#000000",
    shadow_offset_x=2,
    shadow_offset_y=2,
    shadow_opacity=180,
):
    positions = {
        "top_left": 0,
        "top_center": 1,
        "top_right": 2,
        "center": 3,
        "bottom_left": 4,
        "bottom_center": 5,
        "bottom_right": 6,
        "center_left": 7,
        "center_right": 8,
    }

    return struct.pack(
        "<10I2iI",

        1 if enabled else 0,

        int(font_size),

        parse_color(
            color
        ),

        positions[
            position
        ],

        int(margin_top),
        int(margin_right),
        int(margin_bottom),
        int(margin_left),

        1 if shadow_enabled else 0,

        parse_color(
            shadow_color
        ),

        int(
            shadow_offset_x
        ),

        int(
            shadow_offset_y
        ),

        max(
            0,
            min(
                255,
                int(shadow_opacity),
            ),
        ),
    )
    

def build_text_layers(layers):
    """Pack independent text layers for the runtime (RESOURCE_TEXT_LAYERS).

    Layout: <u32 magic, u32 version, u32 count> followed, for each layer,
    by the 52-byte text config, <u32 byte length> and the UTF-16LE text.
    """
    layers = list(layers)[:MAX_TEXT_LAYERS]
    data = bytearray(
        struct.pack("<3I", TEXT_LAYERS_MAGIC, TEXT_LAYERS_VERSION, len(layers))
    )
    for layer in layers:
        margin = layer["margin"]
        shadow = layer["shadow"]
        data += build_text_config(
            enabled=layer["enabled"] and bool(layer["text"]),
            font_size=layer["size"],
            color=layer["color"],
            position=layer["position"],
            margin_top=margin["top"],
            margin_right=margin["right"],
            margin_bottom=margin["bottom"],
            margin_left=margin["left"],
            shadow_enabled=shadow["enabled"],
            shadow_color=shadow["color"],
            shadow_offset_x=shadow["offset_x"],
            shadow_offset_y=shadow["offset_y"],
            shadow_opacity=shadow["opacity"],
        )
        text = layer["text"][:MAX_TEXT_CHARS].encode("utf-16-le")
        data += struct.pack("<I", len(text)) + text
    return bytes(data)


def build_media_info(media):
    """Pack the slide table (RESOURCE_MEDIA_INFO).

    Layout: <u32 magic, u32 version, u32 count> followed by one 32-byte record
    per slide: <u32 type, u32 flags, u32 refresh seconds, u32 reserved> and
    the file extension as 8 UTF-16 characters (Media Foundation uses it to
    pick the container parser)."""
    data = bytearray(
        struct.pack("<3I", MEDIA_INFO_MAGIC, MEDIA_INFO_VERSION, len(media))
    )
    for item in media:
        kind = item["type"]
        flags = 0
        refresh = 0
        extension = ""
        if kind == "video":
            if item.get("play_to_end"):
                flags |= MEDIA_FLAG_PLAY_TO_END
            extension = Path(item["path"]).suffix.lower()[:MAX_MEDIA_EXTENSION]
        elif kind == "web":
            refresh = int(item.get("refresh_minutes", 0)) * 60
        encoded = extension.encode("utf-16-le").ljust(16, b"\0")
        data += struct.pack("<4I", MEDIA_TYPE_CODES[kind], flags, refresh, 0) + encoded
    return bytes(data)


def media_payload(item):
    if item["type"] == "web":
        return item["url"].encode("utf-16-le") + b"\0\0"
    path = Path(item["path"])
    if not path.is_file():
        label = "Vídeo" if item["type"] == "video" else "Imagem"
        raise FileNotFoundError(f"{label} não encontrado(a):\n{path}")
    data = path.read_bytes()
    if item["type"] == "video" and len(data) > MAX_VIDEO_BYTES:
        raise RuntimeError(f"O vídeo excede o limite de 30 MB:\n{path}")
    return data


# "OSBH" em little endian: como a proteção de tela é encerrada.
BEHAVIOR_MAGIC = 0x4842534F
BEHAVIOR_VERSION = 1
MAX_EXIT_SEQUENCE = 32
KEYBOARD_MODES = {"any": 0, "sequence": 1, "none": 2}


def build_behavior(general):
    """Pack RESOURCE_BEHAVIOR: <8I> header and the exit sequence as 32
    UTF-16 characters."""
    flags = 0
    if general["exit_on_mouse_move"]:
        flags |= 1
    if general["exit_on_click"]:
        flags |= 2
    if general["show_cursor"]:
        flags |= 4
    if general["lock_on_exit"]:
        flags |= 8
    sequence = general["exit_sequence"][:MAX_EXIT_SEQUENCE]
    encoded = sequence.encode("utf-16-le")[: MAX_EXIT_SEQUENCE * 2]
    return struct.pack(
        "<8I",
        BEHAVIOR_MAGIC,
        BEHAVIOR_VERSION,
        flags,
        KEYBOARD_MODES[general["keyboard_exit"]],
        int(general["mouse_threshold"]),
        int(round(general["input_delay_seconds"] * 1000)),
        len(encoded) // 2,
        0,
    ) + encoded.ljust(MAX_EXIT_SEQUENCE * 2, b"\0")


def build_info(general):
    text = "\0".join(
        (general["name"], general["author"], general["description"])
    ) + "\0"
    return text.encode("utf-16-le")


def build_string_table(strings):
    """One RT_STRING block (ids 0-15): each entry is <u16 length> + UTF-16."""
    data = bytearray()
    for index in range(16):
        text = strings.get(index, "")
        encoded = text.encode("utf-16-le")
        data += struct.pack("<H", len(encoded) // 2) + encoded
    return bytes(data)


def _pad4(data):
    return data + b"\0" * ((4 - len(data) % 4) % 4)


def _version_block(key, value=b"", value_type=1, children=b""):
    """Serialize one VS_VERSIONINFO node: <wLength, wValueLength, wType>,
    the UTF-16 key, padding, the value, padding and the child nodes.
    wValueLength counts characters for text values and bytes otherwise."""
    node = _pad4(struct.pack("<3H", 0, 0, value_type) + (key + "\0").encode("utf-16-le"))
    if value:
        node = _pad4(node + value)
    node = bytearray(node + children)
    value_length = len(value) // 2 if value_type == 1 else len(value)
    struct.pack_into("<2H", node, 0, len(node), value_length)
    return bytes(node)


def build_version_info(general, version):
    """VS_VERSIONINFO with the project name, author and description, shown
    in the file's Properties > Details."""
    parts = [min(int(part), 0xFFFF) for part in version.split(".")[:4]
             if part.isdigit()] + [0, 0, 0, 0]
    major, minor, patch, build = parts[:4]
    fixed = struct.pack(
        "<13I",
        0xFEEF04BD, 0x00010000,
        (major << 16) | minor, (patch << 16) | build,
        (major << 16) | minor, (patch << 16) | build,
        0x3F, 0, 0x00040004, 1, 0, 0, 0,
    )
    name = general["name"] or "OpenSCR Screen Saver"
    strings = {
        "FileDescription": name,
        "ProductName": name,
        "CompanyName": general["author"],
        "LegalCopyright": general["author"],
        "Comments": general["description"] or "Created with OpenSCR",
        "FileVersion": version,
        "ProductVersion": version,
        "OriginalFilename": "OpenSCRNativeRuntime.exe",
    }
    entries = b"".join(
        _version_block(key, (value + "\0").encode("utf-16-le"))
        for key, value in strings.items() if value
    )
    string_table = _version_block("040904B0", children=entries)
    string_file_info = _version_block("StringFileInfo", children=string_table)
    translation = _version_block(
        "Translation", struct.pack("<2H", 0x0409, 0x04B0), value_type=0
    )
    var_file_info = _version_block("VarFileInfo", children=translation)
    return _version_block(
        "VS_VERSION_INFO", fixed, value_type=0,
        children=string_file_info + var_file_info,
    )


# "OSEL" em little endian: elementos sobre a apresentação.
ELEMENTS_MAGIC = 0x4C45534F
ELEMENTS_VERSION = 1
ELEMENT_TYPES = {"text": 0, "image": 1, "web": 2}
MOTION_MODES = {"fixed": 0, "corners": 1, "float": 2}
POSITION_CODES = {
    "top_left": 0, "top_center": 1, "top_right": 2, "center": 3,
    "bottom_left": 4, "bottom_center": 5, "bottom_right": 6,
    "center_left": 7, "center_right": 8,
}


def element_payload(element):
    kind = element["type"]
    if kind == "text":
        margin = element["margin"]
        shadow = element["shadow"]
        config = build_text_config(
            enabled=True,
            font_size=element["size"],
            color=element["color"],
            position=element["position"],
            margin_top=margin["top"],
            margin_right=margin["right"],
            margin_bottom=margin["bottom"],
            margin_left=margin["left"],
            shadow_enabled=shadow["enabled"],
            shadow_color=shadow["color"],
            shadow_offset_x=shadow["offset_x"],
            shadow_offset_y=shadow["offset_y"],
            shadow_opacity=shadow["opacity"],
        )
        return config + element["text"][:MAX_TEXT_CHARS].encode("utf-16-le")
    if kind == "image":
        return Path(element["path"]).read_bytes()
    url = element["url"].encode("utf-16-le")
    return (
        struct.pack("<I", len(url) // 2) + url
        + element.get("script", "").encode("utf-16-le")
    )


def build_elements(elements):
    """Pack RESOURCE_ELEMENTS: <3I magic, version, count>, then for each
    element a 64-byte header (<16I) followed by its payload."""
    elements = list(elements)[:MAX_TEXT_LAYERS]
    data = bytearray(struct.pack("<3I", ELEMENTS_MAGIC, ELEMENTS_VERSION, len(elements)))
    for element in elements:
        payload = element_payload(element)
        margin = element["margin"]
        web = element["type"] == "web"
        data += struct.pack(
            "<16I",
            ELEMENT_TYPES[element["type"]],
            POSITION_CODES[element["position"]],
            int(margin["top"]),
            int(margin["right"]),
            int(margin["bottom"]),
            int(margin["left"]),
            MOTION_MODES[element["motion"]],
            int(element["speed"]),
            int(element["interval_seconds"]) * 1000,
            round(int(element["opacity"]) * 255 / 100),
            int(element.get("width", 0)),
            int(element.get("height", 0)) if web else 0,
            int(element.get("zoom", 100)) if web else 100,
            int(element.get("refresh_minutes", 0)) * 60 if web else 0,
            1 if web and element.get("transparent") else 0,
            len(payload),
        ) + payload
    return bytes(data)


def raise_last_error(operation):
    error = ctypes.get_last_error()

    raise OSError(
        error,
        (
            f"{operation} falhou. "
            f"Erro Win32: {error}"
        ),
    )


# ============================================================
# Resource transaction
# ============================================================

def inject_resources(
    executable,
    resources,
):
    executable = Path(
        executable
    ).resolve()

    update_handle = (
        kernel32.BeginUpdateResourceW(
            str(executable),
            False,
        )
    )

    if not update_handle:
        raise_last_error(
            "BeginUpdateResourceW"
        )

    committed = False

    try:
        buffers = []

        for entry in resources:
            if len(entry) == 3:
                resource_type, resource_id, data = entry
            else:
                resource_type = RT_RCDATA
                resource_id, data = entry
            buffer = (
                ctypes.c_ubyte
                *
                len(data)
            ).from_buffer_copy(
                data
            )

            # Mantém o buffer vivo durante a operação.
            buffers.append(
                buffer
            )

            success = (
                kernel32.UpdateResourceW(
                    update_handle,

                    make_int_resource(
                        resource_type
                    ),

                    make_int_resource(
                        resource_id
                    ),

                    0,

                    ctypes.cast(
                        buffer,
                        ctypes.c_void_p,
                    ),

                    len(data),
                )
            )

            if not success:
                raise_last_error(
                    (
                        "UpdateResourceW "
                        f"(resource {resource_id})"
                    )
                )

        success = (
            kernel32.EndUpdateResourceW(
                update_handle,
                False,
            )
        )

        if not success:
            raise_last_error(
                "EndUpdateResourceW"
            )

        committed = True

    finally:
        if (
            update_handle
            and
            not committed
        ):
            kernel32.EndUpdateResourceW(
                update_handle,
                True,
            )


# ============================================================
# Config
# ============================================================

def build_transition_mask(effects, random_enabled):
    effect_bits = {
        "fade": 1 << 0,
        "slide_left": 1 << 1,
        "slide_right": 1 << 2,
        "zoom": 1 << 3,
        "gradient": 1 << 4,
        "slide_up": 1 << 5,
        "slide_down": 1 << 6,
        "pixel": 1 << 7,
        "dissolve": 1 << 8,
        "glitch": 1 << 9,
        "blinds": 1 << 10,
    }
    if effects is None:
        return 0x7FF if random_enabled else 0
    mask = 0
    for effect in effects:
        mask |= effect_bits.get(effect, 0)
    return mask

def build_config(
    image_count,
    display_seconds,
    transition_seconds,
    transition,
    fit,
    image_order,
    transition_mask,
    background_color,
):
    transition_modes = {
        "fade": 0,
        "slide_left": 1,
        "slide_right": 2,
        "zoom": 3,
        "gradient": 4,
        "slide_up": 5,
        "slide_down": 6,
        "pixel": 7,
        "dissolve": 8,
        "glitch": 9,
        "blinds": 10,
        "random": 11,
        "sequence": 12,
    }

    fit_modes = {
        "cover": 0,
        "contain": 1,
    }

    order_modes = {
        "forward": 0,
        "reverse": 1,
        "random": 2,
    }

    transition_mode = (
        transition_modes[
            transition
        ]
    )

    order_mode = order_modes[
        image_order
    ]

    fit_mode = (
        fit_modes[
            fit
        ]
    )

    display_ms = int(
        display_seconds
        *
        1000
    )

    transition_ms = int(
        transition_seconds
        *
        1000
    )

    return struct.pack(
        "<10I",

        CONFIG_MAGIC,
        CONFIG_VERSION,

        image_count,

        display_ms,
        transition_ms,

        transition_mode,
        fit_mode,
        order_mode,
        transition_mask,
        parse_color(background_color),
    )

# ============================================================
# Build
# ============================================================

def build_native_screensaver(
    image_paths,
    destination,

    display_seconds=8,
    transition_seconds=1.5,

    transition="fade",
    fit="cover",

    image_order="forward",
    transition_effects=None,
    transition_random=False,
    background_color="#000000",

    text="",
    text_enabled=True,

    text_size=32,
    text_color="#FFFFFF",

    text_position="bottom_right",
    text_margin_top=50,
    text_margin_right=50,
    text_margin_bottom=50,
    text_margin_left=50,

    text_shadow_enabled=True,
    text_shadow_color="#000000",
    text_shadow_offset_x=2,
    text_shadow_offset_y=2,
    text_shadow_opacity=180,

    text_layers=None,
    media=None,
    general=None,
    version="1.0.0",
    elements=None,
):
    """Build a .scr. `media` (list of {"type", "path"/"url", ...}) replaces
    `image_paths` and adds video and web page slides."""
    destination = Path(
        destination
    ).resolve()

    if (
        destination.suffix.lower()
        !=
        ".scr"
    ):
        destination = (
            destination.with_suffix(
                ".scr"
            )
        )

    template = (
        get_runtime_template()
    )

    if not template.exists():
        raise FileNotFoundError(
            (
                "OpenSCRNativeRuntime.exe "
                "não encontrado.\n\n"
                "Execute primeiro:\n"
                "python build_native_runtime.py"
            )
        )

    if media is None:
        media = [
            {"type": "image", "path": str(path)}
            for path in image_paths or []
        ]
    media = list(media)

    if not media:
        raise RuntimeError(
            "Informe pelo menos uma imagem."
        )

    # Read everything before touching the destination, so a missing file
    # never leaves a half-written .scr behind.
    payloads = [media_payload(item) for item in media]

    destination.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    shutil.copy2(
        template,
        destination,
    )

    # --------------------------------------------------------
    # Config
    # --------------------------------------------------------

    config_data = build_config(
        image_count=len(media),

        display_seconds=display_seconds,
        transition_seconds=transition_seconds,

        transition=transition,
        fit=fit,
        image_order=image_order,
        transition_mask=build_transition_mask(
            transition_effects,
            transition_random or transition == "random",
        ),
        background_color=background_color,
    )

    text_config_data = (
        build_text_config(
            enabled=(
                text_enabled
                and
                bool(text)
            ),

            font_size=text_size,

            color=text_color,

            position=text_position,

            margin_top=text_margin_top,
            margin_right=text_margin_right,
            margin_bottom=text_margin_bottom,
            margin_left=text_margin_left,

            shadow_enabled=text_shadow_enabled,
            shadow_color=text_shadow_color,
            shadow_offset_x=text_shadow_offset_x,
            shadow_offset_y=text_shadow_offset_y,
            shadow_opacity=text_shadow_opacity,
        )
    )


    resources = [
        (
            RESOURCE_CONFIG,
            config_data,
        ),
    ]

    if general is not None:
        resources += [
            (RESOURCE_BEHAVIOR, build_behavior(general)),
            (RESOURCE_INFO, build_info(general)),
            (RT_VERSION, 1, build_version_info(general, version)),
        ]
        if general["name"]:
            resources.append((
                RT_STRING,
                IDS_DESCRIPTION // 16 + 1,
                build_string_table({IDS_DESCRIPTION % 16: general["name"]}),
            ))

    if any(item["type"] != "image" for item in media):
        resources.append(
            (
                RESOURCE_MEDIA_INFO,
                build_media_info(media),
            )
        )

    if elements is not None:
        # Overlay elements (OpenSCR >= 2.1) replace every text resource.
        resources.append(
            (
                RESOURCE_ELEMENTS,
                build_elements(elements),
            )
        )
    elif text_layers is not None:
        # Independent texts (OpenSCR >= 2.1). The legacy single-text
        # resources are not written, so the runtime never mixes both.
        resources.append(
            (
                RESOURCE_TEXT_LAYERS,
                build_text_layers(text_layers),
            )
        )
    else:
        resources.append(
            (
                RESOURCE_TEXT_CONFIG,
                text_config_data,
            )
        )

    if (
        text_layers is None
        and
        elements is None
        and
        text_enabled
        and
        text
    ):
        text_data = (
            text.encode(
                "utf-16-le"
            )
        )


        resources.append(
            (
                RESOURCE_TEXT,
                text_data,
            )
        )

    # --------------------------------------------------------
    # Images
    # --------------------------------------------------------

    total_image_bytes = 0

    for index, data in enumerate(
        payloads
    ):
        total_image_bytes += len(
            data
        )

        resources.append(
            (
                RESOURCE_IMAGE_START
                +
                index,

                data,
            )
        )

    # --------------------------------------------------------
    # Inject
    # --------------------------------------------------------

    inject_resources(
        destination,
        resources,
    )

    size_mb = (
        destination.stat().st_size
        /
        1024
        /
        1024
    )

    image_size_mb = (
        total_image_bytes
        /
        1024
        /
        1024
    )

    print()
    print("=" * 60)
    print("OpenSCR Native Builder")
    print("=" * 60)

    print()
    print(
        f"Arquivo: {destination}"
    )

    print(
        f"Itens: {len(media)}"
    )

    print(
        f"Tamanho das imagens: "
        f"{image_size_mb:.2f} MB"
    )

    print(
        f"Tamanho final: "
        f"{size_mb:.2f} MB"
    )

    print(
        f"Exibição: "
        f"{display_seconds:.1f}s"
    )

    print(
        f"Transição: "
        f"{transition_seconds:.1f}s"
    )

    print(
        f"Ajuste: {fit}"
    )

    print()

    return destination


# ============================================================
# CLI
# ============================================================

def main():
    parser = argparse.ArgumentParser(
        description=(
            "OpenSCR Native Builder"
        )
    )

    parser.add_argument(
        "output",
        help="Arquivo .scr de saída",
    )

    parser.add_argument(
        "images",
        nargs="+",
        help="Imagens JPG/PNG",
    )

    parser.add_argument(
        "--text",
        default="",
        help="Texto exibido na tela",
    )


    parser.add_argument(
        "--text-size",
        type=int,
        default=32,
    )


    parser.add_argument(
        "--text-color",
        default="#FFFFFF",
    )


    parser.add_argument(
        "--text-position",
        choices=[
            "top_left",
            "top_center",
            "top_right",

            "center",

            "bottom_left",
            "bottom_center",
            "bottom_right",
        ],
        default="bottom_right",
    )


    parser.add_argument(
        "--text-margin",
        type=int,
        default=50,
    )

    parser.add_argument(
        "--display",
        type=float,
        default=8.0,
        help=(
            "Tempo de exibição "
            "em segundos"
        ),
    )

    parser.add_argument(
        "--transition",
        type=float,
        default=1.5,
        help=(
            "Duração da transição "
            "em segundos"
        ),
    )

    parser.add_argument(
        "--fit",
        choices=[
            "cover",
            "contain",
        ],
        default="cover",
    )

    parser.add_argument(
        "--effect",
        choices=[
            "fade",
            "slide_left",
            "slide_right",
            "zoom",
            "gradient",
            "pixel",
            "dissolve",
            "glitch",
            "blinds",
            "random",
        ],
        default="random",
    )

    args = parser.parse_args()

    build_native_screensaver(
        image_paths=args.images,

        destination=args.output,

        display_seconds=args.display,

        transition_seconds=args.transition,

        transition=args.effect,

        fit=args.fit,

        text=args.text,

        text_enabled=True,

        text_size=args.text_size,

        text_color=args.text_color,

        text_position=args.text_position,

        text_margin_top=args.text_margin,
        text_margin_right=args.text_margin,
        text_margin_bottom=args.text_margin,
        text_margin_left=args.text_margin,
    )


if __name__ == "__main__":
    main()
