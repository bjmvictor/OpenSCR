#include "web_page.h"

#include <shlobj.h>
#include <WebView2.h>
#include <WebView2EnvironmentOptions.h>
#include <wrl.h>

#include <algorithm>

using Microsoft::WRL::Callback;
using Microsoft::WRL::ComPtr;
using Microsoft::WRL::Make;

namespace
{
constexpr wchar_t HOST_CLASS[] = L"OpenSCRWebHost";
constexpr ULONGLONG IDLE_CAPTURE_MS = 3000;

ComPtr<ICoreWebView2Environment> g_environment;
bool g_environmentRequested = false;
bool g_environmentFailed = false;
std::vector<WebPageSource*> g_waiting;

std::wstring UserDataFolder()
{
    PWSTR base = nullptr;
    std::wstring folder;
    if (SUCCEEDED(SHGetKnownFolderPath(FOLDERID_LocalAppData, 0, nullptr, &base)))
    {
        folder = std::wstring(base) + L"\\OpenSCR\\WebView2";
    }
    CoTaskMemFree(base);
    return folder;
}

bool IsAllowedScheme(const wchar_t* uri)
{
    if (!uri)
    {
        return false;
    }
    const std::wstring value(uri);
    auto startsWith = [&](const wchar_t* prefix)
    {
        const std::size_t length = wcslen(prefix);
        return value.size() >= length && _wcsnicmp(value.c_str(), prefix, length) == 0;
    };
    return startsWith(L"https://") || startsWith(L"http://") || startsWith(L"about:");
}

void RegisterHostClass(HINSTANCE instance)
{
    static bool registered = false;
    if (registered)
    {
        return;
    }
    WNDCLASSW windowClass{};
    windowClass.lpfnWndProc = DefWindowProcW;
    windowClass.hInstance = instance;
    windowClass.lpszClassName = HOST_CLASS;
    registered = RegisterClassW(&windowClass) != 0;
}
}  // namespace

WebPageSource::WebPageSource(std::wstring url, UINT width, UINT height, UINT refreshSeconds,
                             WebPageOptions options)
    : m_url(std::move(url)),
      m_width(std::clamp<UINT>(width, 32, 3840)),
      m_height(std::clamp<UINT>(height, 32, 2160)),
      m_refreshMs(static_cast<ULONGLONG>(refreshSeconds) * 1000ULL),
      m_options(std::move(options))
{
    m_options.zoomPercent = std::clamp<UINT>(m_options.zoomPercent, 25, 400);
    m_options.activeCaptureMs = std::max<ULONGLONG>(m_options.activeCaptureMs, 100);
}

WebPageSource::~WebPageSource()
{
    Close();
}

void WebPageSource::Start(HINSTANCE instance, HWND screenSaverWindow)
{
    m_screenSaver = screenSaverWindow;
    RegisterHostClass(instance);

    // A real, visible window keeps Chromium rendering; it sits below the
    // topmost screen saver window, so the user never sees it directly.
    m_host = CreateWindowExW(
        WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
        HOST_CLASS, L"OpenSCR Web", WS_POPUP,
        0, 0, static_cast<int>(m_width), static_cast<int>(m_height),
        nullptr, nullptr, instance, nullptr);
    if (!m_host)
    {
        return;
    }
    ShowWindow(m_host, SW_SHOWNOACTIVATE);
    SetWindowPos(m_host, HWND_BOTTOM, 0, 0, 0, 0,
                 SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE);

    if (g_environment)
    {
        CreateController(g_environment.Get());
        return;
    }
    if (g_environmentFailed)
    {
        return;
    }
    g_waiting.push_back(this);
    if (g_environmentRequested)
    {
        return;
    }
    g_environmentRequested = true;

    auto options = Make<CoreWebView2EnvironmentOptions>();
    // Keep rendering while covered by the screen saver window and never
    // play sound.
    options->put_AdditionalBrowserArguments(
        L"--disable-features=CalculateNativeWinOcclusion "
        L"--disable-background-timer-throttling "
        L"--disable-backgrounding-occluded-windows "
        L"--disable-renderer-backgrounding "
        L"--autoplay-policy=no-user-gesture-required "
        L"--mute-audio");

    const std::wstring dataFolder = UserDataFolder();
    const HRESULT hr = CreateCoreWebView2EnvironmentWithOptions(
        nullptr,
        dataFolder.empty() ? nullptr : dataFolder.c_str(),
        options.Get(),
        Callback<ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler>(
            [](HRESULT result, ICoreWebView2Environment* environment) -> HRESULT
            {
                std::vector<WebPageSource*> waiting;
                waiting.swap(g_waiting);
                if (FAILED(result) || !environment)
                {
                    // WebView2 Runtime missing: the slide shows the
                    // background color instead.
                    g_environmentFailed = true;
                    return S_OK;
                }
                g_environment = environment;
                for (WebPageSource* source : waiting)
                {
                    source->CreateController(environment);
                }
                return S_OK;
            }).Get());
    if (FAILED(hr))
    {
        g_environmentFailed = true;
        g_waiting.clear();
    }
}

void WebPageSource::CreateController(ICoreWebView2Environment* environment)
{
    if (m_closed || !m_host)
    {
        return;
    }
    environment->CreateCoreWebView2Controller(
        m_host,
        Callback<ICoreWebView2CreateCoreWebView2ControllerCompletedHandler>(
            [this](HRESULT result, ICoreWebView2Controller* controller) -> HRESULT
            {
                if (m_closed || FAILED(result) || !controller)
                {
                    if (controller)
                    {
                        controller->Close();
                    }
                    return S_OK;
                }
                m_controller = controller;
                m_controller->get_CoreWebView2(m_webview.GetAddressOf());
                ConfigureWebView();
                return S_OK;
            }).Get());
}

void WebPageSource::ConfigureWebView()
{
    if (!m_webview)
    {
        return;
    }

    RECT bounds{0, 0, static_cast<LONG>(m_width), static_cast<LONG>(m_height)};
    m_controller->put_Bounds(bounds);
    m_controller->put_IsVisible(TRUE);
    if (m_options.zoomPercent != 100)
    {
        m_controller->put_ZoomFactor(static_cast<double>(m_options.zoomPercent) / 100.0);
    }
    if (m_options.transparent)
    {
        ComPtr<ICoreWebView2Controller2> controller2;
        if (SUCCEEDED(m_controller.As(&controller2)))
        {
            COREWEBVIEW2_COLOR transparent{0, 255, 255, 255};  // A, R, G, B
            controller2->put_DefaultBackgroundColor(transparent);
        }
    }
    if (!m_options.script.empty())
    {
        m_webview->AddScriptToExecuteOnDocumentCreated(m_options.script.c_str(), nullptr);
    }

    ComPtr<ICoreWebView2Settings> settings;
    if (SUCCEEDED(m_webview->get_Settings(settings.GetAddressOf())))
    {
        settings->put_AreDevToolsEnabled(FALSE);
        settings->put_AreDefaultContextMenusEnabled(FALSE);
        settings->put_AreDefaultScriptDialogsEnabled(FALSE);
        settings->put_AreHostObjectsAllowed(FALSE);
        settings->put_IsWebMessageEnabled(FALSE);
        settings->put_IsStatusBarEnabled(FALSE);
        settings->put_IsZoomControlEnabled(FALSE);
    }

    EventRegistrationToken token{};

    // No pop-up windows.
    m_webview->add_NewWindowRequested(
        Callback<ICoreWebView2NewWindowRequestedEventHandler>(
            [](ICoreWebView2*, ICoreWebView2NewWindowRequestedEventArgs* args) -> HRESULT
            {
                args->put_Handled(TRUE);
                return S_OK;
            }).Get(),
        &token);

    // Camera, microphone, location, notifications...: always denied.
    m_webview->add_PermissionRequested(
        Callback<ICoreWebView2PermissionRequestedEventHandler>(
            [](ICoreWebView2*, ICoreWebView2PermissionRequestedEventArgs* args) -> HRESULT
            {
                args->put_State(COREWEBVIEW2_PERMISSION_STATE_DENY);
                return S_OK;
            }).Get(),
        &token);

    // Only web navigation (blocks file:, custom protocol handlers, etc.).
    m_webview->add_NavigationStarting(
        Callback<ICoreWebView2NavigationStartingEventHandler>(
            [](ICoreWebView2*, ICoreWebView2NavigationStartingEventArgs* args) -> HRESULT
            {
                LPWSTR uri = nullptr;
                if (SUCCEEDED(args->get_Uri(&uri)) && !IsAllowedScheme(uri))
                {
                    args->put_Cancel(TRUE);
                }
                CoTaskMemFree(uri);
                return S_OK;
            }).Get(),
        &token);

    ComPtr<ICoreWebView2_4> webview4;
    if (SUCCEEDED(m_webview.As(&webview4)))
    {
        webview4->add_DownloadStarting(
            Callback<ICoreWebView2DownloadStartingEventHandler>(
                [](ICoreWebView2*, ICoreWebView2DownloadStartingEventArgs* args) -> HRESULT
                {
                    args->put_Cancel(TRUE);
                    return S_OK;
                }).Get(),
            &token);
    }

    ComPtr<ICoreWebView2_8> webview8;
    if (SUCCEEDED(m_webview.As(&webview8)))
    {
        webview8->put_IsMuted(TRUE);
    }

    m_webview->Navigate(m_url.c_str());
    m_lastReloadAt = GetTickCount64();

    // Creating the browser must not take keyboard focus from the screen
    // saver, or key presses would no longer close it.
    if (m_screenSaver)
    {
        SetForegroundWindow(m_screenSaver);
        SetFocus(m_screenSaver);
    }
}

void WebPageSource::SetActive(bool active)
{
    if (active && !m_active)
    {
        m_lastCaptureAt = 0;  // capture right away
    }
    m_active = active;
}

void WebPageSource::Tick()
{
    if (m_closed || !m_webview)
    {
        return;
    }
    const ULONGLONG now = GetTickCount64();

    if (m_refreshMs > 0 && now - m_lastReloadAt >= m_refreshMs)
    {
        m_lastReloadAt = now;
        m_webview->Reload();
    }

    const ULONGLONG interval = m_active ? m_options.activeCaptureMs : IDLE_CAPTURE_MS;
    if (!m_capturing && now - m_lastCaptureAt >= interval)
    {
        m_lastCaptureAt = now;
        Capture();
    }

    if (m_screenSaver && GetForegroundWindow() == m_host)
    {
        SetForegroundWindow(m_screenSaver);
    }
}

void WebPageSource::Capture()
{
    ComPtr<IStream> stream;
    if (FAILED(CreateStreamOnHGlobal(nullptr, TRUE, stream.GetAddressOf())))
    {
        return;
    }
    m_capturing = true;
    const HRESULT hr = m_webview->CapturePreview(
        m_options.transparent ? COREWEBVIEW2_CAPTURE_PREVIEW_IMAGE_FORMAT_PNG
                              : COREWEBVIEW2_CAPTURE_PREVIEW_IMAGE_FORMAT_JPEG,
        stream.Get(),
        Callback<ICoreWebView2CapturePreviewCompletedHandler>(
            [this, stream](HRESULT result) -> HRESULT
            {
                m_capturing = false;
                if (m_closed || FAILED(result))
                {
                    return S_OK;
                }
                STATSTG stat{};
                HGLOBAL memory = nullptr;
                if (FAILED(stream->Stat(&stat, STATFLAG_NONAME))
                    || FAILED(GetHGlobalFromStream(stream.Get(), &memory))
                    || stat.cbSize.QuadPart == 0
                    || stat.cbSize.QuadPart > 64ULL * 1024 * 1024)
                {
                    return S_OK;
                }
                const auto size = static_cast<std::size_t>(stat.cbSize.QuadPart);
                const BYTE* bytes = static_cast<const BYTE*>(GlobalLock(memory));
                if (bytes)
                {
                    m_capture.assign(bytes, bytes + size);
                    ++m_captureId;
                    GlobalUnlock(memory);
                }
                return S_OK;
            }).Get());
    if (FAILED(hr))
    {
        m_capturing = false;
    }
}

bool WebPageSource::TakeCapture(std::vector<BYTE>& jpeg, std::uint64_t& lastCaptureId)
{
    if (m_captureId == lastCaptureId || m_capture.empty())
    {
        return false;
    }
    jpeg = m_capture;
    lastCaptureId = m_captureId;
    return true;
}

void WebPageSource::Close()
{
    if (m_closed)
    {
        return;
    }
    m_closed = true;
    g_waiting.erase(std::remove(g_waiting.begin(), g_waiting.end(), this), g_waiting.end());
    if (m_controller)
    {
        m_controller->Close();
    }
    m_webview.Reset();
    m_controller.Reset();
    if (m_host)
    {
        DestroyWindow(m_host);
        m_host = nullptr;
    }
}

void WebPageSource::ReleaseEnvironment()
{
    g_waiting.clear();
    g_environment.Reset();
}
