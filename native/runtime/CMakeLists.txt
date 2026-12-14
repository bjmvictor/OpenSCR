cmake_minimum_required(VERSION 3.24)

project(
    OpenSCRNativeRuntime
    VERSION 2.0.2
    LANGUAGES CXX
)

add_executable(
    OpenSCRNativeRuntime
    WIN32
    src/main.cpp
    src/video_player.cpp
    src/web_page.cpp
    src/OpenSCRNativeRuntime.rc
)

# WebView2 SDK (headers + static loader) fetched by build_native_runtime.py.
if(NOT WEBVIEW2_SDK_DIR)
    message(FATAL_ERROR
        "WEBVIEW2_SDK_DIR not set. Build with: python build_native_runtime.py")
endif()

target_include_directories(
    OpenSCRNativeRuntime
    PRIVATE
    "${WEBVIEW2_SDK_DIR}/include"
)

target_compile_features(
    OpenSCRNativeRuntime
    PRIVATE
    cxx_std_20
)

target_compile_definitions(
    OpenSCRNativeRuntime
    PRIVATE

    UNICODE
    _UNICODE

    WIN32_LEAN_AND_MEAN
    NOMINMAX
)

if(MSVC)

    target_compile_options(
        OpenSCRNativeRuntime
        PRIVATE

        /W4
        /O2
        /EHsc
    )

    # Runtime C/C++ estático.
    #
    # Evita depender do Visual C++ Redistributable
    # instalado na máquina destino.

    set_property(
        TARGET OpenSCRNativeRuntime
        PROPERTY
        MSVC_RUNTIME_LIBRARY
        "MultiThreaded$<$<CONFIG:Debug>:Debug>"
    )

    target_link_options(
        OpenSCRNativeRuntime
        PRIVATE
        "/MANIFEST:EMBED"
        "/MANIFESTINPUT:${CMAKE_CURRENT_SOURCE_DIR}/src/OpenSCRNativeRuntime.manifest"
    )

endif()

target_link_libraries(
    OpenSCRNativeRuntime
    PRIVATE

    d2d1
    dwrite
    windowscodecs
    ole32
    shell32
    user32
    gdi32
    advapi32
    shlwapi
    version
    mfplat
    mfreadwrite
    mfuuid
    propsys
    "${WEBVIEW2_SDK_DIR}/x64/WebView2LoaderStatic.lib"
)
