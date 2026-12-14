import json
import math
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit


# Limits mirror the clamps applied by the native runtime (main.cpp), so the
# editor never produces values the screen saver would silently change.
TEXT_SIZE_MIN = 8
TEXT_SIZE_MAX = 300
MARGIN_MAX = 2000
SHADOW_OFFSET_LIMIT = 100
DISPLAY_SECONDS_RANGE = (1.0, 3600.0)
TRANSITION_SECONDS_RANGE = (0.1, 30.0)
MAX_IMAGES = 1000
MAX_TEXT_LENGTH = 20000
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
# Containers Media Foundation decodes on every supported Windows version
# (.mkv needs Windows 10+). Videos are embedded in the .scr.
VIDEO_EXTENSIONS = {".mp4", ".m4v", ".mov", ".wmv", ".avi", ".mkv"}
MAX_VIDEO_BYTES = 30 * 1024 * 1024
MAX_WEB_PAGES = 8
MAX_URL_LENGTH = 2048
WEB_REFRESH_MINUTES_RANGE = (0, 1440)
MEDIA_TYPES = ("image", "video", "web")

_COLOR_PATTERN = re.compile(r"^#[0-9A-Fa-f]{6}$")
_SIZE_TAG_PATTERN = re.compile(r"\[size=([^\]]*)\]")


def clamp_number(value, minimum, maximum, default, cast=int):
    """Convert untrusted input to a number inside [minimum, maximum]."""
    try:
        number = cast(value)
    except (TypeError, ValueError, OverflowError):
        return default
    if isinstance(number, float) and not math.isfinite(number):
        return default
    return max(minimum, min(maximum, number))


def sanitize_color(value, default):
    """Accept only #RRGGBB; anything else could inject into Qt style sheets."""
    if isinstance(value, str) and _COLOR_PATTERN.match(value.strip()):
        return value.strip().upper()
    return default


def sanitize_choice(value, allowed, default):
    return value if value in allowed else default


def clamp_text_size(value):
    return clamp_number(value, TEXT_SIZE_MIN, TEXT_SIZE_MAX, 32)


def sanitize_markup(text):
    """Bound the text length and every inline [size=N] tag."""
    if not isinstance(text, str):
        return ""
    text = text[:MAX_TEXT_LENGTH]
    return _SIZE_TAG_PATTERN.sub(
        lambda match: f"[size={clamp_text_size(match.group(1))}]",
        text,
    )


def is_network_path(path):
    """True for UNC paths (\\\\server\\share). Windows authenticates to the
    host as soon as such a path is touched, which can leak the user's NTLM
    hash to whoever controls that host."""
    text = str(path).replace("/", "\\")
    return text.startswith("\\\\")


def unc_host(path):
    """Lower-case host of a UNC path, or None for local/mapped-drive paths."""
    if not is_network_path(path):
        return None
    parts = str(path).replace("/", "\\").lstrip("\\").split("\\")
    if parts and parts[0] in ("?", "."):
        # \\?\UNC\host\share is remote; \\?\C:\... is a local long path.
        if len(parts) > 2 and parts[1].upper() == "UNC":
            return parts[2].lower() or None
        return None
    return parts[0].lower() if parts and parts[0] else None


def is_supported_image(path):
    return Path(path).suffix.lower() in IMAGE_EXTENSIONS


def is_supported_video(path):
    return Path(path).suffix.lower() in VIDEO_EXTENSIONS


def is_supported_media_file(path):
    return is_supported_image(path) or is_supported_video(path)


def sanitize_url(value):
    """Return a normalized http(s) URL, or None.

    Intranet hosts are allowed. Credentials embedded in the URL are refused:
    they would be stored in plain text inside the .scr."""
    if not isinstance(value, str):
        return None
    url = value.strip()
    if not url or len(url) > MAX_URL_LENGTH:
        return None
    if any(ord(char) < 0x20 or char.isspace() for char in url):
        return None
    if "://" not in url:
        url = "https://" + url
    try:
        parts = urlsplit(url)
        hostname = parts.hostname
        port = parts.port  # raises ValueError on a malformed port
    except ValueError:
        return None
    del port
    if parts.scheme.lower() not in ("http", "https") or not hostname:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    return url


def media_item(kind, source, play_to_end=False, refresh_minutes=0):
    item = {"type": kind}
    if kind == "web":
        item["url"] = source
        item["refresh_minutes"] = refresh_minutes
    else:
        item["path"] = source
        if kind == "video":
            item["play_to_end"] = bool(play_to_end)
    return item


def media_item_from_source(source):
    """Build a media item from a dropped/typed file path or URL."""
    if isinstance(source, str) and source.strip().lower().startswith(("http://", "https://")):
        url = sanitize_url(source)
        return media_item("web", url) if url else None
    if is_supported_video(source):
        return media_item("video", source, play_to_end=True)
    if is_supported_image(source):
        return media_item("image", source)
    return None


def sanitize_media_item(entry):
    """Typed copy of one media entry from a project file, or None.

    Paths are returned as written; callers resolve and check them."""
    if isinstance(entry, str):
        return media_item("image", entry) if entry.strip() else None
    if not isinstance(entry, dict):
        return None
    kind = entry.get("type", "image")
    if kind not in MEDIA_TYPES:
        return None
    if kind == "web":
        url = sanitize_url(entry.get("url"))
        if url is None:
            return None
        return media_item(
            "web", url,
            refresh_minutes=clamp_number(
                entry.get("refresh_minutes", 0), *WEB_REFRESH_MINUTES_RANGE, 0
            ),
        )
    path = entry.get("path")
    if not isinstance(path, str) or not path.strip():
        return None
    check = is_supported_video if kind == "video" else is_supported_image
    if not check(path):
        return None
    return media_item(kind, path, play_to_end=entry.get("play_to_end", True))


def project_media_entries(config):
    """Raw media list of a project: "media" (2.1+) or legacy "images"."""
    entries = config.get("media")
    if entries is None:
        entries = config.get("images", [])
    if not isinstance(entries, list):
        raise ValueError("'media' must be a list.")
    return entries


def validate_media(media):
    """Check the media list right before building. Raises RuntimeError."""
    if not isinstance(media, list) or not media:
        raise RuntimeError("Nenhuma imagem, vídeo ou página web foi configurada.")
    if len(media) > MAX_IMAGES:
        raise RuntimeError(f"No máximo {MAX_IMAGES} itens são suportados.")
    clean = []
    for entry in media:
        item = sanitize_media_item(entry)
        if item is None:
            raise RuntimeError(f"Item de mídia inválido:\n{entry!r}")
        clean.append(item)
    if sum(item["type"] == "web" for item in clean) > MAX_WEB_PAGES:
        raise RuntimeError(f"No máximo {MAX_WEB_PAGES} páginas web são suportadas.")
    for item in clean:
        if item["type"] != "video":
            continue
        try:
            size = Path(item["path"]).stat().st_size
        except OSError:
            raise RuntimeError(f"Vídeo não encontrado:\n{item['path']}") from None
        if size > MAX_VIDEO_BYTES:
            raise RuntimeError(
                f"O vídeo excede o limite de {MAX_VIDEO_BYTES // (1024 * 1024)} MB:"
                f"\n{item['path']}"
            )
    return clean


# ------------------------------------------------------------
# General settings (name, author, how the screen saver ends)
# ------------------------------------------------------------

MAX_NAME_LENGTH = 60
MAX_AUTHOR_LENGTH = 80
MAX_DESCRIPTION_LENGTH = 300
MAX_EXIT_SEQUENCE = 32
MOUSE_THRESHOLD_RANGE = (3, 500)
INPUT_DELAY_RANGE = (0.0, 10.0)
KEYBOARD_EXIT_MODES = ("any", "sequence", "none")


def default_general():
    return {
        "name": "",
        "author": "",
        "description": "",
        "version": "1.0",
        "exit_on_mouse_move": True,
        "mouse_threshold": 15,
        "exit_on_click": True,
        "keyboard_exit": "any",
        "exit_sequence": "",
        "input_delay_seconds": 1.0,
        "show_cursor": False,
        "lock_on_exit": False,
    }


def _clean_line(value, limit, multiline=False):
    if not isinstance(value, str):
        return ""
    allowed = "\n" if multiline else ""
    text = "".join(
        char for char in value
        if char in allowed or (ord(char) >= 0x20 and ord(char) != 0x7F)
    )
    return text.strip()[:limit]


def sanitize_general(config):
    """General settings of a project; projects older than 2.1 get defaults
    (equivalent to how those versions behaved)."""
    general = config.get("general")
    if not isinstance(general, dict):
        general = {
            "exit_on_mouse_move": config.get("exit_on_mouse", True),
            "mouse_threshold": config.get("mouse_threshold", 15),
        }
    clean = default_general()
    clean["name"] = _clean_line(general.get("name"), MAX_NAME_LENGTH)
    clean["author"] = _clean_line(general.get("author"), MAX_AUTHOR_LENGTH)
    clean["description"] = _clean_line(
        general.get("description"), MAX_DESCRIPTION_LENGTH, multiline=True
    )
    version = general.get("version")
    if isinstance(version, str) and re.fullmatch(r"\d{1,5}(\.\d{1,5}){0,3}", version.strip()):
        clean["version"] = version.strip()
    clean["exit_on_mouse_move"] = bool(general.get("exit_on_mouse_move", True))
    clean["mouse_threshold"] = clamp_number(
        general.get("mouse_threshold", 15), *MOUSE_THRESHOLD_RANGE, 15
    )
    clean["exit_on_click"] = bool(general.get("exit_on_click", True))
    clean["keyboard_exit"] = sanitize_choice(
        general.get("keyboard_exit"), KEYBOARD_EXIT_MODES, "any"
    )
    clean["exit_sequence"] = _clean_line(general.get("exit_sequence"), MAX_EXIT_SEQUENCE)
    clean["input_delay_seconds"] = clamp_number(
        general.get("input_delay_seconds", 1.0), *INPUT_DELAY_RANGE, 1.0, float
    )
    clean["show_cursor"] = bool(general.get("show_cursor", False))
    clean["lock_on_exit"] = bool(general.get("lock_on_exit", False))
    if clean["keyboard_exit"] == "sequence" and not clean["exit_sequence"]:
        clean["keyboard_exit"] = "any"
    # A screen saver must always be closable: fall back to "any key".
    if not (clean["exit_on_mouse_move"] or clean["exit_on_click"]
            or clean["keyboard_exit"] != "none"):
        clean["keyboard_exit"] = "any"
    return clean


TEXT_POSITIONS = (
    "top_left", "top_center", "top_right", "center",
    "bottom_left", "bottom_center", "bottom_right",
    "center_left", "center_right",
)
MAX_TEXT_LAYERS = 32
MAX_LAYER_NAME = 80


def default_text_layer(name="Texto 1", text="", position="bottom_right"):
    return {
        "name": name,
        "enabled": True,
        "text": text,
        "position": position,
        "size": 32,
        "color": "#FFFFFF",
        "margin": {"top": 50, "right": 50, "bottom": 50, "left": 50},
        "shadow": {
            "enabled": False, "color": "#000000",
            "offset_x": 2, "offset_y": 2, "opacity": 180,
        },
    }


def sanitize_text_layer(layer, index=0):
    """Return a fully typed, bounded copy of one text layer."""
    if not isinstance(layer, dict):
        layer = {}
    clean = default_text_layer(f"Texto {index + 1}")
    name = layer.get("name")
    if isinstance(name, str) and name.strip():
        clean["name"] = name.strip()[:MAX_LAYER_NAME]
    clean["enabled"] = bool(layer.get("enabled", True))
    clean["text"] = sanitize_markup(layer.get("text", ""))
    clean["position"] = sanitize_choice(
        layer.get("position"), TEXT_POSITIONS, "bottom_right"
    )
    clean["size"] = clamp_text_size(layer.get("size", 32))
    clean["color"] = sanitize_color(layer.get("color"), "#FFFFFF")

    margins = layer.get("margin", 50)
    if not isinstance(margins, dict):
        margins = {side: margins for side in ("top", "right", "bottom", "left")}
    clean["margin"] = {
        side: clamp_number(margins.get(side, 50), 0, MARGIN_MAX, 50)
        for side in ("top", "right", "bottom", "left")
    }

    shadow = layer.get("shadow", {})
    if not isinstance(shadow, dict):
        shadow = {}
    limit = SHADOW_OFFSET_LIMIT
    clean["shadow"] = {
        "enabled": bool(shadow.get("enabled", False)),
        "color": sanitize_color(shadow.get("color"), "#000000"),
        "offset_x": clamp_number(shadow.get("offset_x", 2), -limit, limit, 2),
        "offset_y": clamp_number(shadow.get("offset_y", 2), -limit, limit, 2),
        "opacity": clamp_number(shadow.get("opacity", 180), 0, 255, 180),
    }
    return clean


def normalize_text_layers(config):
    """Read the text layers of a project.

    Projects saved before OpenSCR 2.1 have a single text described by the
    top-level text_* keys; they are converted into one layer.
    """
    layers = config.get("texts")
    if isinstance(layers, list):
        return [
            sanitize_text_layer(layer, index)
            for index, layer in enumerate(layers[:MAX_TEXT_LAYERS])
        ]

    if "text" not in config:
        return []
    shadow = config.get("text_shadow", {})
    legacy = {
        "name": "Texto 1",
        "enabled": config.get("text_enabled", True),
        "text": config.get("text", ""),
        "position": config.get("text_position", "bottom_right"),
        "size": config.get("text_size", 32),
        "color": config.get("text_color", "#FFFFFF"),
        "margin": config.get("text_margin", 50),
        # Old projects without text_shadow rendered with the shadow enabled.
        "shadow": shadow if isinstance(shadow, dict) and shadow else {"enabled": True},
    }
    return [sanitize_text_layer(legacy)]


# ------------------------------------------------------------
# Elements: texts, images and web pages drawn over the slideshow
# ------------------------------------------------------------

ELEMENT_TYPES = ("text", "image", "web")
MOTION_MODES = ("fixed", "corners", "float")
MAX_ELEMENTS = MAX_TEXT_LAYERS
MAX_WEB_ELEMENTS = 4
MAX_ELEMENT_IMAGE_BYTES = 20 * 1024 * 1024
ELEMENT_SIZE_RANGE = (0, 7680)
WEB_ELEMENT_SIZE_RANGE = (32, 3840)
WEB_ZOOM_RANGE = (25, 400)
MOTION_SPEED_RANGE = (5, 2000)
MOTION_INTERVAL_RANGE = (1, 3600)
MAX_CSS_SELECTOR = 300
MAX_CUSTOM_CSS = 5000
TRANSITION_EFFECTS = (
    "fade", "slide_left", "slide_right", "zoom", "gradient", "slide_up",
    "slide_down", "pixel", "dissolve", "glitch", "blinds",
)


def default_element(kind="text", name="Texto 1", position="bottom_right"):
    if kind == "text":
        element = default_text_layer(name, "", position)
    else:
        element = {
            "name": name,
            "enabled": True,
            "position": position,
            "margin": {"top": 50, "right": 50, "bottom": 50, "left": 50},
        }
    element.update({
        "type": kind,
        "motion": "fixed",
        "speed": 60,
        "interval_seconds": 15,
        "opacity": 100,
    })
    if kind == "image":
        element.update({"path": "", "width": 320})
    elif kind == "web":
        element.update({
            "url": "", "width": 480, "height": 270, "zoom": 100,
            "refresh_minutes": 0, "transparent": True, "selector": "", "css": "",
        })
    return element


def sanitize_selector(value):
    """A CSS selector placed inside :is(...) of the injected style sheet.
    Braces, "<", semicolons and line breaks could break out of the rule."""
    if not isinstance(value, str):
        return ""
    value = value.strip()[:MAX_CSS_SELECTOR]
    if any(char in value for char in "{}<\n\r;") or any(ord(char) < 0x20 for char in value):
        return ""
    return value


def sanitize_element(element, index=0):
    """Typed, bounded copy of one element (legacy text layers have no type)."""
    if not isinstance(element, dict):
        element = {}
    kind = sanitize_choice(element.get("type", "text"), ELEMENT_TYPES, "text")
    if kind == "text":
        clean = sanitize_text_layer(element, index)
    else:
        base = sanitize_text_layer(element, index)
        clean = {key: base[key] for key in ("name", "enabled", "position", "margin")}
    defaults = default_element(kind, clean["name"], clean["position"])
    for key, value in defaults.items():
        clean.setdefault(key, value)
    clean["type"] = kind
    clean["motion"] = sanitize_choice(element.get("motion"), MOTION_MODES, "fixed")
    clean["speed"] = clamp_number(element.get("speed", 60), *MOTION_SPEED_RANGE, 60)
    clean["interval_seconds"] = clamp_number(
        element.get("interval_seconds", 15), *MOTION_INTERVAL_RANGE, 15
    )
    clean["opacity"] = clamp_number(element.get("opacity", 100), 0, 100, 100)
    if kind == "image":
        path = element.get("path")
        clean["path"] = path if isinstance(path, str) else ""
        clean["width"] = clamp_number(element.get("width", 320), *ELEMENT_SIZE_RANGE, 320)
    elif kind == "web":
        clean["url"] = sanitize_url(element.get("url")) or ""
        clean["width"] = clamp_number(element.get("width", 480), *WEB_ELEMENT_SIZE_RANGE, 480)
        clean["height"] = clamp_number(element.get("height", 270), *WEB_ELEMENT_SIZE_RANGE, 270)
        clean["zoom"] = clamp_number(element.get("zoom", 100), *WEB_ZOOM_RANGE, 100)
        clean["refresh_minutes"] = clamp_number(
            element.get("refresh_minutes", 0), *WEB_REFRESH_MINUTES_RANGE, 0
        )
        clean["transparent"] = bool(element.get("transparent", True))
        clean["selector"] = sanitize_selector(element.get("selector"))
        css = element.get("css")
        clean["css"] = css[:MAX_CUSTOM_CSS] if isinstance(css, str) else ""
    return clean


def normalize_elements(config):
    """Elements of a project: "elements" (2.1+) or the text layers of older
    projects, converted into text elements."""
    elements = config.get("elements")
    if isinstance(elements, list):
        return [
            sanitize_element(element, index)
            for index, element in enumerate(elements[:MAX_ELEMENTS])
        ]
    return [sanitize_element(layer, index)
            for index, layer in enumerate(normalize_text_layers(config))]


def web_element_script(element):
    """JavaScript injected into the page of a web element: transparent page
    background, optionally only the part matched by a CSS selector (moved to
    the top-left corner), and extra CSS written by the user."""
    rules = ["::-webkit-scrollbar { display: none !important; }"]
    if element["transparent"]:
        rules.append(
            "html, body { background: transparent !important; "
            "background-color: transparent !important; }"
        )
    selector = element["selector"]
    if selector:
        target = f":is({selector})"
        rules.append(
            "html, body { overflow: hidden !important; } "
            "body * { visibility: hidden !important; } "
            f"{target}, {target} * {{ visibility: visible !important; }} "
            f"{target} {{ position: fixed !important; left: 0 !important; "
            "top: 0 !important; margin: 0 !important; "
            "z-index: 2147483647 !important; }"
        )
    if element["css"].strip():
        rules.append(element["css"])
    css = "\n".join(rules)
    return (
        "(() => {\n"
        f"  const css = {json.dumps(css)};\n"
        "  const apply = () => {\n"
        "    if (!document.documentElement || document.getElementById('openscr-overlay-style')) return;\n"
        "    const style = document.createElement('style');\n"
        "    style.id = 'openscr-overlay-style';\n"
        "    style.textContent = css;\n"
        "    (document.head || document.documentElement).appendChild(style);\n"
        "  };\n"
        "  apply();\n"
        "  document.addEventListener('DOMContentLoaded', apply);\n"
        "})();"
    )


def validate_elements(elements):
    """Elements ready to build: enabled, complete and within the limits."""
    ready = []
    for element in elements:
        if not element["enabled"]:
            continue
        kind = element["type"]
        if kind == "text" and not element["text"]:
            continue
        if kind == "image":
            path = element["path"]
            if not path or not is_supported_image(path):
                raise RuntimeError(f"Imagem inválida no elemento \"{element['name']}\".")
            try:
                size = Path(path).stat().st_size
            except OSError:
                raise RuntimeError(f"Imagem não encontrada:\n{path}") from None
            if size > MAX_ELEMENT_IMAGE_BYTES:
                raise RuntimeError(f"A imagem excede o limite de 20 MB:\n{path}")
        if kind == "web":
            if not element["url"]:
                raise RuntimeError(f"Informe o endereço do elemento \"{element['name']}\".")
            element = dict(element, script=web_element_script(element))
        ready.append(element)
    if sum(element["type"] == "web" for element in ready) > MAX_WEB_ELEMENTS:
        raise RuntimeError(f"No máximo {MAX_WEB_ELEMENTS} elementos web são suportados.")
    return ready


def resolve_transitions(config):
    """(effects, random) of a project.

    Projects before 2.1 chose one effect in a separate selector; that
    selector now means "only this effect"."""
    transition = config.get("transition", "random")
    effects = config.get("transition_effects")
    if not isinstance(effects, list):
        effects = list(TRANSITION_EFFECTS)
    effects = [effect for effect in effects if effect in TRANSITION_EFFECTS]
    random_order = bool(config.get("transition_random", False))
    if transition in TRANSITION_EFFECTS and not random_order:
        effects = [transition]
    elif transition == "random":
        random_order = True
    return effects or ["fade"], random_order


def build_screensaver(
    config,
    destination,
):
    # native_builder binds Win32 APIs at import time. Import it only when an
    # export is requested so the project editor can also start on Linux.
    if sys.platform != "win32":
        raise RuntimeError(
            "A geração e a visualização de arquivos .scr estão disponíveis "
            "somente no Windows. No Linux, o OpenSCR pode editar projetos."
        )
    from native_builder import build_native_screensaver

    try:
        media = validate_media(project_media_entries(config))
    except ValueError as exc:
        raise RuntimeError(str(exc)) from None

    general = sanitize_general(config)
    effects, random_order = resolve_transitions(config)
    elements = validate_elements(normalize_elements(config))

    return build_native_screensaver(
        image_paths=None,
        media=media,
        destination=destination,
        display_seconds=clamp_number(
            config.get("display_seconds", 8), *DISPLAY_SECONDS_RANGE, 8.0, float
        ),
        transition_seconds=clamp_number(
            config.get("transition_seconds", 1.5), *TRANSITION_SECONDS_RANGE, 1.5, float
        ),
        transition="random" if random_order else "sequence",
        fit=config.get("image_fit", "cover"),
        transition_effects=effects,
        transition_random=random_order,
        background_color=sanitize_color(config.get("background_color"), "#000000"),
        image_order=config.get("image_order", "forward"),
        general=general,
        version=general["version"],
        elements=elements,
    )
