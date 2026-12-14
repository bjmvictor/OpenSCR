import hashlib
import shutil
import subprocess
import urllib.request
import zipfile
from pathlib import Path


ROOT = Path(
    __file__
).resolve().parent


SOURCE_DIR = (
    ROOT
    / "native"
    / "runtime"
)


BUILD_DIR = (
    ROOT
    / "build"
    / "native-runtime"
)


RESOURCES_DIR = (
    ROOT
    / "resources"
)


OUTPUT_FILE = (
    RESOURCES_DIR
    / "OpenSCRNativeRuntime.exe"
)


# WebView2 SDK (headers + static loader), pinned. The SHA-512 is the one
# vcpkg uses for this exact package, so a tampered download is rejected.
WEBVIEW2_VERSION = "1.0.2277.86"
WEBVIEW2_SHA512 = (
    "83384c5232cc95007aca0a5557e1f42a0784fcf57360e65535b3e25421e0de39"
    "d6889ebe17f446a94e00123923da917f47fe932817c9d2cc3c3e1fff314476f5"
)
WEBVIEW2_URL = (
    "https://www.nuget.org/api/v2/package/Microsoft.Web.WebView2/"
    f"{WEBVIEW2_VERSION}"
)
DEPS_DIR = ROOT / "build" / "deps"


def fetch_webview2_sdk():
    """Download and extract the WebView2 SDK once; return its native dir."""
    target = DEPS_DIR / f"webview2-{WEBVIEW2_VERSION}"
    native = target / "build" / "native"
    if (native / "include" / "WebView2.h").exists():
        return native

    DEPS_DIR.mkdir(parents=True, exist_ok=True)
    archive = DEPS_DIR / f"microsoft.web.webview2.{WEBVIEW2_VERSION}.nupkg"
    if not archive.exists():
        print(f"Baixando WebView2 SDK {WEBVIEW2_VERSION}...")
        with urllib.request.urlopen(WEBVIEW2_URL, timeout=120) as response:
            data = response.read()
        archive.write_bytes(data)

    digest = hashlib.sha512(archive.read_bytes()).hexdigest()
    if digest != WEBVIEW2_SHA512:
        archive.unlink()
        raise RuntimeError(
            "WebView2 SDK com hash inesperado; o download foi descartado."
        )

    with zipfile.ZipFile(archive) as package:
        for member in package.namelist():
            if member.startswith("build/native/"):
                destination = (target / member).resolve()
                if target.resolve() not in destination.parents:
                    raise RuntimeError(f"Caminho inválido no pacote: {member}")
                package.extract(member, target)
    return native


def run(
    command,
):
    print()

    print(
        " ".join(
            str(item)
            for item in command
        )
    )

    print()

    subprocess.run(
        command,
        check=True,
    )


def main():
    print()
    print(
        "OpenSCR Native Runtime"
    )

    print(
        "=" * 50
    )


    RESOURCES_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )


    # --------------------------------------------------------
    # Configure
    # --------------------------------------------------------

    webview2_dir = fetch_webview2_sdk()

    run(
        [
            "cmake",

            "-S",
            str(SOURCE_DIR),

            "-B",
            str(BUILD_DIR),

            f"-DWEBVIEW2_SDK_DIR={webview2_dir.as_posix()}",
        ]
    )


    # --------------------------------------------------------
    # Build
    # --------------------------------------------------------

    run(
        [
            "cmake",

            "--build",
            str(BUILD_DIR),

            "--config",
            "Release",

            "--parallel",
        ]
    )


    # --------------------------------------------------------
    # Find generated EXE
    # --------------------------------------------------------

    candidates = list(
        BUILD_DIR.rglob(
            "OpenSCRNativeRuntime.exe"
        )
    )


    if not candidates:
        raise FileNotFoundError(
            (
                "OpenSCRNativeRuntime.exe "
                "não foi encontrado após o build."
            )
        )


    generated = candidates[0]


    shutil.copy2(
        generated,
        OUTPUT_FILE,
    )


    size_kb = (
        OUTPUT_FILE.stat().st_size
        /
        1024
    )


    print()
    print(
        "=" * 50
    )

    print(
        "Runtime nativo criado:"
    )

    print(
        OUTPUT_FILE
    )

    print(
        f"Tamanho: {size_kb:.2f} KB"
    )

    print(
        "=" * 50
    )


if __name__ == "__main__":
    main()