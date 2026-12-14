#pragma once

// Live web pages as OpenSCR slides.
//
// Each WebPageSource hosts a Microsoft Edge WebView2 control in its own
// tool window placed *under* the screen saver window, and periodically
// captures the rendered page (CapturePreview, JPEG). The captures are drawn
// like any other slide, so transitions and text overlays keep working.
//
// The browser is locked down: isolated profile, no dev tools, context menus,
// pop-ups, downloads, permission prompts, script dialogs or audio, and only
// http/https navigation. All WebView2 callbacks run on the UI thread.

#include <windows.h>

#include <cstdint>
#include <string>
#include <vector>

#include <wrl/client.h>

struct ICoreWebView2;
struct ICoreWebView2Controller;
struct ICoreWebView2Environment;

struct WebPageOptions
{
    // Transparent page background; captures become PNG with alpha.
    bool transparent = false;
    // JavaScript injected into every document before its own scripts.
    std::wstring script;
    UINT zoomPercent = 100;
    ULONGLONG activeCaptureMs = 300;
};

class WebPageSource
{
public:
    WebPageSource(std::wstring url, UINT width, UINT height, UINT refreshSeconds,
                  WebPageOptions options = {});
    ~WebPageSource();

    WebPageSource(const WebPageSource&) = delete;
    WebPageSource& operator=(const WebPageSource&) = delete;

    // Creates the host window and starts loading (asynchronous).
    void Start(HINSTANCE instance, HWND screenSaverWindow);

    // Visible slides capture frequently; hidden ones keep the page alive.
    void SetActive(bool active);

    // Call from a UI timer: issues captures and timed reloads.
    void Tick();

    // Newest capture (JPEG, or PNG when transparent), if it changed since lastCaptureId.
    bool TakeCapture(std::vector<BYTE>& jpeg, std::uint64_t& lastCaptureId);

    UINT Width() const { return m_width; }
    UINT Height() const { return m_height; }

    // Releases every WebView2 object (call before CoUninitialize).
    void Close();

    // Shared environment (one browser process for all pages).
    static void ReleaseEnvironment();

private:
    void CreateController(ICoreWebView2Environment* environment);
    void ConfigureWebView();
    void Capture();

    std::wstring m_url;
    UINT m_width = 0;
    UINT m_height = 0;
    ULONGLONG m_refreshMs = 0;
    WebPageOptions m_options;

    HWND m_host = nullptr;
    HWND m_screenSaver = nullptr;
    Microsoft::WRL::ComPtr<ICoreWebView2Controller> m_controller;
    Microsoft::WRL::ComPtr<ICoreWebView2> m_webview;

    bool m_active = false;
    bool m_capturing = false;
    bool m_closed = false;
    ULONGLONG m_lastCaptureAt = 0;
    ULONGLONG m_lastReloadAt = 0;

    std::vector<BYTE> m_capture;
    std::uint64_t m_captureId = 0;
};
