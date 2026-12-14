#include <windows.h>
#include <shellapi.h>
#include <numeric>

#include <d2d1.h>
#include <dwrite.h>
#include <wincodec.h>
#include <wrl/client.h>
#include <random>

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cwctype>
#include <string>
#include <vector>
#include <memory>

#include "video_player.h"
#include "web_page.h"


using Microsoft::WRL::ComPtr;


// ============================================================
// Constants
// ============================================================

constexpr UINT_PTR INPUT_TIMER_ID = 1;
constexpr UINT_PTR FRAME_TIMER_ID = 2;
constexpr UINT_PTR TEXT_TIMER_ID = 3;

constexpr DWORD INPUT_DELAY_MS = 1000;

constexpr int MOUSE_EXIT_THRESHOLD = 15;

constexpr int RESOURCE_BEHAVIOR = 905;
constexpr int RESOURCE_INFO = 906;

// "OSBH" little endian: how the screen saver ends (OpenSCR >= 2.1).
constexpr std::uint32_t BEHAVIOR_MAGIC = 0x4842534F;
constexpr std::uint32_t BEHAVIOR_VERSION = 1;
constexpr std::uint32_t BEHAVIOR_EXIT_ON_MOUSE_MOVE = 1u << 0;
constexpr std::uint32_t BEHAVIOR_EXIT_ON_CLICK = 1u << 1;
constexpr std::uint32_t BEHAVIOR_SHOW_CURSOR = 1u << 2;
constexpr std::uint32_t BEHAVIOR_LOCK_ON_EXIT = 1u << 3;
constexpr std::uint32_t KEYBOARD_ANY_KEY = 0;
constexpr std::uint32_t KEYBOARD_SEQUENCE = 1;
constexpr std::uint32_t KEYBOARD_IGNORE = 2;
constexpr std::size_t MAX_EXIT_SEQUENCE = 32;

constexpr int RESOURCE_CONFIG = 900;
constexpr int RESOURCE_TEXT = 901;
constexpr int RESOURCE_TEXT_CONFIG = 902;
constexpr int RESOURCE_TEXT_LAYERS = 903;
constexpr int RESOURCE_MEDIA_INFO = 904;
constexpr int RESOURCE_IMAGE_START = 1000;

constexpr std::uint32_t CONFIG_MAGIC = 0x5243534F;
constexpr std::uint32_t CONFIG_VERSION = 3;
constexpr float RENDER_DPI = 96.0f;

// "OSTL" little endian: independent text layers (OpenSCR >= 2.1).
constexpr std::uint32_t TEXT_LAYERS_MAGIC = 0x4C54534F;
constexpr std::uint32_t TEXT_LAYERS_VERSION = 1;
constexpr std::uint32_t MAX_TEXT_LAYERS = 32;
constexpr std::uint32_t MAX_TEXT_CHARS = 20000;

// "OSMD" little endian: type of every slide (image, video, web page).
constexpr std::uint32_t MEDIA_INFO_MAGIC = 0x444D534F;
constexpr std::uint32_t MEDIA_INFO_VERSION = 1;
constexpr std::uint32_t MEDIA_IMAGE = 0;
constexpr std::uint32_t MEDIA_VIDEO = 1;
constexpr std::uint32_t MEDIA_WEB = 2;
constexpr std::uint32_t MEDIA_FLAG_PLAY_TO_END = 1;
constexpr std::uint32_t MAX_URL_CHARS = 2048;

struct MediaRecord
{
    std::uint32_t type = MEDIA_IMAGE;
    std::uint32_t flags = 0;
    std::uint32_t refreshSeconds = 0;
    std::uint32_t reserved = 0;
    wchar_t extension[8]{};
};

static_assert(sizeof(MediaRecord) == 32);

struct RuntimeConfig
{
    std::uint32_t magic = CONFIG_MAGIC;
    std::uint32_t version = CONFIG_VERSION;
    std::uint32_t imageCount = 1;
    std::uint32_t displayMs = 8000;
    std::uint32_t transitionMs = 1500;
    std::uint32_t transitionMode = 0;
    std::uint32_t fitMode = 0;
    std::uint32_t orderMode = 0;
    std::uint32_t transitionMask = 0x1F;
    std::uint32_t backgroundColor = 0xFF000000;
};

static_assert(sizeof(RuntimeConfig) == 40);

struct TextConfig
{
    std::uint32_t enabled = 0;
    std::uint32_t fontSize = 32;
    std::uint32_t color = 0xFFFFFFFF;
    std::uint32_t position = 6;
    std::uint32_t marginTop = 50;
    std::uint32_t marginRight = 50;
    std::uint32_t marginBottom = 50;
    std::uint32_t marginLeft = 50;
    std::uint32_t shadowEnabled = 1;
    std::uint32_t shadowColor = 0xFF000000;
    std::int32_t shadowOffsetX = 2;
    std::int32_t shadowOffsetY = 2;
    std::uint32_t shadowOpacity = 180;
};

static_assert(sizeof(TextConfig) == 52);

// ============================================================
// Globals
// ============================================================

RuntimeConfig g_config{};

struct TextLayer
{
    TextConfig config{};
    std::wstring textTemplate;
    ComPtr<IDWriteTextFormat> format;
    ComPtr<ID2D1SolidColorBrush> textBrush;
    ComPtr<ID2D1SolidColorBrush> shadowBrush;
};

std::vector<TextLayer> g_textLayers;

struct MediaSlot
{
    MediaRecord record{};
    std::unique_ptr<VideoPlayer> video;
    std::unique_ptr<WebPageSource> web;
    std::uint64_t frameId = 0;
    bool visible = false;
};

std::vector<MediaSlot> g_media;
std::vector<BYTE> g_frameBuffer;
HINSTANCE g_instance = nullptr;

ComPtr<ID2D1Factory>
    g_d2dFactory;

ComPtr<ID2D1HwndRenderTarget>
    g_renderTarget;

ComPtr<IWICImagingFactory>
    g_wicFactory;

ComPtr<IDWriteFactory>
    g_writeFactory;


std::vector<
    ComPtr<ID2D1Bitmap>
> g_bitmaps;


std::vector<RECT>
    g_monitors;


std::vector<std::size_t>
    g_imageOrder;

std::vector<std::vector<std::size_t>>
    g_monitorImageOrders;

struct MonitorState
{
    std::size_t sequencePosition = 0;
    bool transitioning = false;
    std::uint32_t activeTransitionMode = 0;
    ULONGLONG slideStartedAt = 0;
    ULONGLONG transitionStartedAt = 0;
};

std::vector<MonitorState> g_monitorStates;


POINT g_initialCursor{};

ULONGLONG g_startedAt = 0;

bool g_inputEnabled = false;

struct BehaviorConfig
{
    std::uint32_t magic = BEHAVIOR_MAGIC;
    std::uint32_t version = BEHAVIOR_VERSION;
    std::uint32_t flags = BEHAVIOR_EXIT_ON_MOUSE_MOVE | BEHAVIOR_EXIT_ON_CLICK;
    std::uint32_t keyboardMode = KEYBOARD_ANY_KEY;
    std::uint32_t mouseThreshold = MOUSE_EXIT_THRESHOLD;
    std::uint32_t inputDelayMs = INPUT_DELAY_MS;
    std::uint32_t sequenceLength = 0;
    std::uint32_t reserved = 0;
    wchar_t sequence[MAX_EXIT_SEQUENCE]{};
};

static_assert(sizeof(BehaviorConfig) == 32 + MAX_EXIT_SEQUENCE * sizeof(wchar_t));

// Defaults reproduce OpenSCR <= 2.0: mouse movement, clicks and any key
// end the screen saver.
BehaviorConfig g_behavior{};
std::wstring g_exitSequence;
std::wstring g_typed;


int g_virtualX = 0;
int g_virtualY = 0;

int g_virtualWidth = 0;
int g_virtualHeight = 0;


// ============================================================
// Forward declarations
// ============================================================

LRESULT CALLBACK WindowProc(
    HWND,
    UINT,
    WPARAM,
    LPARAM
);


HRESULT CreateDeviceResources(
    HWND
);


HRESULT LoadBitmapFromResource(
    int,
    ComPtr<ID2D1Bitmap>&
);

HRESULT LoadBitmapFromMemory(
    const BYTE*,
    DWORD,
    ComPtr<ID2D1Bitmap>&
);


void LoadAllBitmaps();
std::size_t ImageIndexForMonitor(std::size_t, std::size_t);


void Render(
    HWND
);

void ReleaseDeviceResources();

void BuildImageOrder()
{
    g_imageOrder.resize(
        g_bitmaps.size()
    );


    std::iota(
        g_imageOrder.begin(),
        g_imageOrder.end(),
        0
    );

    // Skip still images that could not be decoded (video and web slides are
    // filled later, so they always stay in the sequence).
    std::vector<std::size_t> playable;
    for (std::size_t index : g_imageOrder)
    {
        const bool isImage = index >= g_media.size()
            || g_media[index].record.type == MEDIA_IMAGE;
        if (!isImage || g_bitmaps[index])
        {
            playable.push_back(index);
        }
    }
    if (!playable.empty())
    {
        g_imageOrder.swap(playable);
    }


    // Reverse
    if (
        g_config.orderMode
        ==
        1
    )
    {
        std::reverse(
            g_imageOrder.begin(),
            g_imageOrder.end()
        );
    }


    // Random
    else if (
        g_config.orderMode
        ==
        2
    )
    {
        static std::mt19937 generator(
            static_cast<std::uint32_t>(
                GetTickCount64()
            )
        );


        std::shuffle(
            g_imageOrder.begin(),
            g_imageOrder.end(),
            generator
        );
    }


    g_monitorImageOrders.assign(
        g_monitors.size(),
        g_imageOrder
    );

    if (g_config.orderMode == 2)
    {
        static std::mt19937 generator(
            static_cast<std::uint32_t>(GetTickCount64())
        );
        for (std::vector<std::size_t>& order : g_monitorImageOrders)
        {
            std::shuffle(order.begin(), order.end(), generator);
        }
    }

    g_monitorStates.assign(
        g_monitors.size(),
        MonitorState{}
    );
}


// ============================================================
// Command-line mode
// ============================================================

bool IsMode(
    const std::wstring& argument,
    wchar_t mode
)
{
    if (
        argument.size()
        <
        2
    )
    {
        return false;
    }

    if (
        argument[0] != L'/'
        &&
        argument[0] != L'-'
    )
    {
        return false;
    }

    return (
        std::towlower(
            argument[1]
        )
        ==
        std::towlower(
            mode
        )
    );
}


// ============================================================
// Resource helpers
// ============================================================

bool GetResourceData(
    int resourceId,
    const BYTE*& data,
    DWORD& size
)
{
    HRSRC resource =
        FindResourceW(
            nullptr,

            MAKEINTRESOURCEW(
                resourceId
            ),

            RT_RCDATA
        );


    if (!resource)
    {
        return false;
    }


    size =
        SizeofResource(
            nullptr,
            resource
        );


    if (size == 0)
    {
        return false;
    }


    HGLOBAL handle =
        LoadResource(
            nullptr,
            resource
        );


    if (!handle)
    {
        return false;
    }


    data =
        reinterpret_cast<const BYTE*>(
            LockResource(
                handle
            )
        );


    return (
        data
        !=
        nullptr
    );
}


// ============================================================
// Config resource
// ============================================================

void LoadBehaviorConfig()
{
    const BYTE* data = nullptr;
    DWORD size = 0;
    if (!GetResourceData(RESOURCE_BEHAVIOR, data, size) || size < sizeof(BehaviorConfig))
    {
        return;
    }
    BehaviorConfig embedded{};
    CopyMemory(&embedded, data, sizeof(embedded));
    if (embedded.magic != BEHAVIOR_MAGIC || embedded.version != BEHAVIOR_VERSION)
    {
        return;
    }

    embedded.mouseThreshold = std::clamp(embedded.mouseThreshold, 3u, 2000u);
    embedded.inputDelayMs = std::min(embedded.inputDelayMs, 30000u);
    embedded.sequenceLength = std::min<std::uint32_t>(
        embedded.sequenceLength, static_cast<std::uint32_t>(MAX_EXIT_SEQUENCE));
    if (embedded.keyboardMode > KEYBOARD_IGNORE)
    {
        embedded.keyboardMode = KEYBOARD_ANY_KEY;
    }

    std::wstring sequence(embedded.sequence, embedded.sequenceLength);
    for (wchar_t& character : sequence)
    {
        character = static_cast<wchar_t>(std::towlower(character));
    }
    if (embedded.keyboardMode == KEYBOARD_SEQUENCE && sequence.empty())
    {
        embedded.keyboardMode = KEYBOARD_ANY_KEY;
    }

    // Never build a screen saver that cannot be closed by any input.
    const bool anyExit = (embedded.flags & (BEHAVIOR_EXIT_ON_MOUSE_MOVE | BEHAVIOR_EXIT_ON_CLICK))
        || embedded.keyboardMode != KEYBOARD_IGNORE;
    if (!anyExit)
    {
        embedded.keyboardMode = KEYBOARD_ANY_KEY;
    }

    g_behavior = embedded;
    g_exitSequence = sequence;
}


void ExitScreenSaver(HWND hwnd)
{
    if (g_behavior.flags & BEHAVIOR_LOCK_ON_EXIT)
    {
        LockWorkStation();
    }
    DestroyWindow(hwnd);
}


// Name, author and description written by the editor (shown by /c).
std::wstring LoadInfoText()
{
    const BYTE* data = nullptr;
    DWORD size = 0;
    if (!GetResourceData(RESOURCE_INFO, data, size) || size % sizeof(wchar_t) != 0)
    {
        return {};
    }
    const std::size_t chars = std::min<std::size_t>(size / sizeof(wchar_t), 4096);
    const wchar_t* text = reinterpret_cast<const wchar_t*>(data);
    std::wstring parts[3];
    std::size_t part = 0;
    for (std::size_t index = 0; index < chars && part < 3; ++index)
    {
        if (text[index] == L'\0')
        {
            ++part;
        }
        else
        {
            parts[part] += text[index];
        }
    }

    std::wstring result;
    if (!parts[0].empty())
    {
        result += parts[0] + L"\n";
    }
    if (!parts[1].empty())
    {
        result += parts[1] + L"\n";
    }
    if (!parts[2].empty())
    {
        result += L"\n" + parts[2] + L"\n";
    }
    return result;
}


void LoadRuntimeConfig()
{
    const BYTE* data = nullptr;

    DWORD size = 0;


    if (
        !GetResourceData(
            RESOURCE_CONFIG,
            data,
            size
        )
    )
    {
        return;
    }


    if (
        size
        <
        sizeof(RuntimeConfig)
    )
    {
        return;
    }


    RuntimeConfig embedded{};


    CopyMemory(
        &embedded,
        data,
        sizeof(RuntimeConfig)
    );


    if (
        embedded.magic
        !=
        CONFIG_MAGIC
    )
    {
        return;
    }


    if (
        embedded.version
        !=
        CONFIG_VERSION
    )
    {
        return;
    }


    g_config =
        embedded;


    // Segurança contra valores inválidos.

    g_config.imageCount =
        std::clamp(
            g_config.imageCount,
            1u,
            1000u
        );


    g_config.displayMs =
        std::clamp(
            g_config.displayMs,
            500u,
            3600000u
        );


    g_config.transitionMs =
        std::clamp(
            g_config.transitionMs,
            50u,
            60000u
        );

    g_config.orderMode =
    std::clamp(
        g_config.orderMode,
        0u,
        2u
    );

    g_config.transitionMode = std::clamp(
        g_config.transitionMode,
        0u,
        11u
    );

    g_config.transitionMask &= 0x7FFu;
}

// ============================================================
// Text resources
// ============================================================

// ============================================================
// Media (images, videos and web pages)
// ============================================================

void LoadMediaInfo()
{
    g_media.clear();
    g_media.resize(g_config.imageCount);

    const BYTE* data = nullptr;
    DWORD size = 0;
    if (!GetResourceData(RESOURCE_MEDIA_INFO, data, size) || size < 12)
    {
        return;  // Older screen savers: every slide is an image.
    }

    std::uint32_t header[3]{};
    CopyMemory(header, data, sizeof(header));
    if (header[0] != MEDIA_INFO_MAGIC || header[1] != MEDIA_INFO_VERSION)
    {
        return;
    }

    const std::size_t available = (size - sizeof(header)) / sizeof(MediaRecord);
    const std::size_t count = std::min<std::size_t>(
        {static_cast<std::size_t>(header[2]), available, g_media.size()});
    for (std::size_t index = 0; index < count; ++index)
    {
        MediaRecord record{};
        CopyMemory(&record, data + sizeof(header) + index * sizeof(MediaRecord),
                   sizeof(MediaRecord));
        if (record.type > MEDIA_WEB)
        {
            record.type = MEDIA_IMAGE;
        }
        record.extension[7] = L'\0';
        record.refreshSeconds = std::min(record.refreshSeconds, 7u * 24u * 3600u);
        g_media[index].record = record;
    }
}


std::wstring ReadUrlResource(int resourceId)
{
    const BYTE* data = nullptr;
    DWORD size = 0;
    if (!GetResourceData(resourceId, data, size) || size % sizeof(wchar_t) != 0)
    {
        return {};
    }
    const std::size_t chars = std::min<std::size_t>(size / sizeof(wchar_t), MAX_URL_CHARS);
    std::wstring url(reinterpret_cast<const wchar_t*>(data), chars);
    const std::size_t end = url.find(L'\0');
    if (end != std::wstring::npos)
    {
        url.resize(end);
    }
    const bool web = _wcsnicmp(url.c_str(), L"https://", 8) == 0
        || _wcsnicmp(url.c_str(), L"http://", 7) == 0;
    return web ? url : std::wstring{};
}


// Starts video decoders and web pages. Needs COM (STA) and the main window.
void StartMediaSources(HWND hwnd)
{
    UINT pageWidth = 1920;
    UINT pageHeight = 1080;
    LONG largestArea = 0;
    for (const RECT& monitor : g_monitors)
    {
        const LONG width = monitor.right - monitor.left;
        const LONG height = monitor.bottom - monitor.top;
        if (width * height > largestArea)
        {
            largestArea = width * height;
            pageWidth = static_cast<UINT>(width);
            pageHeight = static_cast<UINT>(height);
        }
    }

    for (std::size_t index = 0; index < g_media.size(); ++index)
    {
        MediaSlot& slot = g_media[index];
        const int resourceId = RESOURCE_IMAGE_START + static_cast<int>(index);
        if (slot.record.type == MEDIA_VIDEO)
        {
            const BYTE* data = nullptr;
            DWORD size = 0;
            if (GetResourceData(resourceId, data, size))
            {
                auto player = std::make_unique<VideoPlayer>();
                if (player->Open(data, size, slot.record.extension))
                {
                    slot.video = std::move(player);
                }
            }
        }
        else if (slot.record.type == MEDIA_WEB)
        {
            const std::wstring url = ReadUrlResource(resourceId);
            if (!url.empty())
            {
                slot.web = std::make_unique<WebPageSource>(
                    url, pageWidth, pageHeight, slot.record.refreshSeconds);
                slot.web->Start(g_instance, hwnd);
            }
        }
    }
}


void StopMediaSources()
{
    for (MediaSlot& slot : g_media)
    {
        slot.video.reset();  // joins the decoder thread
        if (slot.web)
        {
            slot.web->Close();
            slot.web.reset();
        }
    }
    WebPageSource::ReleaseEnvironment();
}


bool IsDynamicSlide(std::size_t index)
{
    return index < g_media.size()
        && (g_media[index].video || g_media[index].web);
}


// How long a slide stays on screen before the next transition starts.
ULONGLONG SlideDisplayMs(std::size_t index)
{
    if (index < g_media.size())
    {
        const MediaSlot& slot = g_media[index];
        if (slot.video
            && (slot.record.flags & MEDIA_FLAG_PLAY_TO_END)
            && slot.video->DurationMs() > 0)
        {
            // The video already started during the incoming transition.
            const ULONGLONG duration = slot.video->DurationMs();
            const ULONGLONG remaining = duration > g_config.transitionMs
                ? duration - g_config.transitionMs
                : 0;
            return std::clamp<ULONGLONG>(remaining, 500, 3600000);
        }
    }
    return g_config.displayMs;
}


void ClampTextConfig(TextConfig& config)
{
    config.fontSize = std::clamp(config.fontSize, 8u, 300u);
    config.position = std::clamp(config.position, 0u, 6u);
    config.marginTop = std::clamp(config.marginTop, 0u, 500u);
    config.marginRight = std::clamp(config.marginRight, 0u, 500u);
    config.marginBottom = std::clamp(config.marginBottom, 0u, 500u);
    config.marginLeft = std::clamp(config.marginLeft, 0u, 500u);
    config.shadowEnabled = config.shadowEnabled ? 1u : 0u;
    config.shadowOpacity = std::clamp(config.shadowOpacity, 0u, 255u);
    config.shadowOffsetX = std::clamp(config.shadowOffsetX, -100, 100);
    config.shadowOffsetY = std::clamp(config.shadowOffsetY, -100, 100);
}


// Layout of RESOURCE_TEXT_LAYERS (all little endian):
//   u32 magic, u32 version, u32 count
//   count x { TextConfig (52 bytes), u32 byteLength, UTF-16LE text }
// Every read is bounds-checked against the resource size.
bool LoadTextLayersResource()
{
    const BYTE* data = nullptr;
    DWORD size = 0;

    if (!GetResourceData(RESOURCE_TEXT_LAYERS, data, size))
    {
        return false;
    }

    std::size_t offset = 0;
    auto read = [&](void* target, std::size_t length) -> bool
    {
        if (length > size || offset > size - length)
        {
            return false;
        }
        CopyMemory(target, data + offset, length);
        offset += length;
        return true;
    };

    std::uint32_t header[3]{};
    if (!read(header, sizeof(header))
        || header[0] != TEXT_LAYERS_MAGIC
        || header[1] != TEXT_LAYERS_VERSION)
    {
        return false;
    }

    const std::uint32_t count = std::min(header[2], MAX_TEXT_LAYERS);
    for (std::uint32_t index = 0; index < count; ++index)
    {
        TextLayer layer;
        std::uint32_t byteLength = 0;
        if (!read(&layer.config, sizeof(TextConfig)) || !read(&byteLength, sizeof(byteLength)))
        {
            break;
        }
        if (byteLength % sizeof(wchar_t) != 0
            || byteLength / sizeof(wchar_t) > MAX_TEXT_CHARS)
        {
            break;
        }
        layer.textTemplate.resize(byteLength / sizeof(wchar_t));
        if (byteLength > 0 && !read(layer.textTemplate.data(), byteLength))
        {
            break;
        }
        ClampTextConfig(layer.config);
        if (layer.config.enabled && !layer.textTemplate.empty())
        {
            g_textLayers.push_back(std::move(layer));
        }
    }
    return true;
}


void LoadTextResources()
{
    if (LoadTextLayersResource())
    {
        return;
    }

    // Legacy single text (screen savers built before text layers existed).
    TextLayer layer;
    const BYTE* configData = nullptr;
    DWORD configSize = 0;

    if (!GetResourceData(RESOURCE_TEXT_CONFIG, configData, configSize)
        || configSize < sizeof(TextConfig))
    {
        return;
    }
    CopyMemory(&layer.config, configData, sizeof(TextConfig));
    ClampTextConfig(layer.config);

    const BYTE* textData = nullptr;
    DWORD textSize = 0;
    if (!GetResourceData(RESOURCE_TEXT, textData, textSize)
        || textSize == 0
        || textSize % sizeof(wchar_t) != 0)
    {
        return;
    }

    const std::size_t charCount = std::min<std::size_t>(
        textSize / sizeof(wchar_t), MAX_TEXT_CHARS);
    layer.textTemplate.resize(charCount);
    CopyMemory(layer.textTemplate.data(), textData, charCount * sizeof(wchar_t));

    if (layer.config.enabled)
    {
        g_textLayers.push_back(std::move(layer));
    }
}

// ============================================================
// Dynamic variables
// ============================================================

std::wstring ReplaceAll(
    std::wstring text,
    const std::wstring& search,
    const std::wstring& replacement
)
{
    if (search.empty())
    {
        return text;
    }

    std::size_t position = 0;

    while (
        (
            position =
                text.find(
                    search,
                    position
                )
        )
        !=
        std::wstring::npos
    )
    {
        text.replace(
            position,
            search.length(),
            replacement
        );

        position +=
            replacement.length();
    }

    return text;
}


std::wstring FormatTwoDigits(
    int value
)
{
    wchar_t buffer[16]{};

    swprintf_s(
        buffer,
        L"%02d",
        value
    );

    return buffer;
}


std::wstring FormatLocalizedDate(
    const SYSTEMTIME& value,
    DWORD flags = 0,
    const wchar_t* format = nullptr
)
{
    const int length = GetDateFormatEx(
        LOCALE_NAME_USER_DEFAULT,
        flags,
        &value,
        format,
        nullptr,
        0,
        nullptr
    );

    if (length <= 1)
    {
        return {};
    }

    std::vector<wchar_t> buffer(
        static_cast<std::size_t>(length)
    );

    if (!GetDateFormatEx(
        LOCALE_NAME_USER_DEFAULT,
        flags,
        &value,
        format,
        buffer.data(),
        length,
        nullptr
    ))
    {
        return {};
    }

    return buffer.data();
}


std::wstring FormatLocalizedTime(
    const SYSTEMTIME& value,
    DWORD flags
)
{
    const int length = GetTimeFormatEx(
        LOCALE_NAME_USER_DEFAULT,
        flags,
        &value,
        nullptr,
        nullptr,
        0
    );

    if (length <= 1)
    {
        return {};
    }

    std::vector<wchar_t> buffer(
        static_cast<std::size_t>(length)
    );

    if (!GetTimeFormatEx(
        LOCALE_NAME_USER_DEFAULT,
        flags,
        &value,
        nullptr,
        buffer.data(),
        length
    ))
    {
        return {};
    }

    return buffer.data();
}


std::wstring RenderVariables(
    std::wstring text
)
{
    SYSTEMTIME now{};

    GetLocalTime(
        &now
    );


    const std::wstring day =
        FormatTwoDigits(
            now.wDay
        );

    const std::wstring month =
        FormatTwoDigits(
            now.wMonth
        );

    const std::wstring year =
        std::to_wstring(
            now.wYear
        );

    std::wstring date = FormatLocalizedDate(
        now,
        DATE_SHORTDATE
    );

    std::wstring time = FormatLocalizedTime(
        now,
        TIME_NOSECONDS
    );

    std::wstring timeSeconds = FormatLocalizedTime(
        now,
        0
    );

    std::wstring weekday = FormatLocalizedDate(
        now,
        0,
        L"dddd"
    );

    std::wstring monthName = FormatLocalizedDate(
        now,
        0,
        L"MMMM"
    );

    // These fallbacks are only used if Windows cannot query the current user
    // locale. Normally all values above come from Regional Settings.
    if (date.empty())
    {
        date = year + L"-" + month + L"-" + day;
    }
    if (time.empty())
    {
        time = FormatTwoDigits(now.wHour) + L":" + FormatTwoDigits(now.wMinute);
    }
    if (timeSeconds.empty())
    {
        timeSeconds = time + L":" + FormatTwoDigits(now.wSecond);
    }
    if (weekday.empty())
    {
        weekday = std::to_wstring(now.wDayOfWeek);
    }
    if (monthName.empty())
    {
        monthName = month;
    }


    text =
        ReplaceAll(
            text,
            L"{date}",
            date
        );

    text =
        ReplaceAll(
            text,
            L"{time}",
            time
        );

    text =
        ReplaceAll(
            text,
            L"{time_seconds}",
            timeSeconds
        );

    text =
        ReplaceAll(
            text,
            L"{date_time}",
            date + L" " + time
        );

    text =
        ReplaceAll(
            text,
            L"{day}",
            day
        );

    text =
        ReplaceAll(
            text,
            L"{weekday}",
            weekday
        );

    text =
        ReplaceAll(
            text,
            L"{month}",
            month
        );

    text =
        ReplaceAll(
            text,
            L"{month_name}",
            monthName
        );

    text =
        ReplaceAll(
            text,
            L"{year}",
            year
        );


    // --------------------------------------------------------
    // Computer name
    // --------------------------------------------------------

    wchar_t computerName[
        MAX_COMPUTERNAME_LENGTH + 1
    ]{};

    DWORD computerSize =
        MAX_COMPUTERNAME_LENGTH + 1;


    if (
        GetComputerNameW(
            computerName,
            &computerSize
        )
    )
    {
        text =
            ReplaceAll(
                text,
                L"{computer}",
                computerName
            );
    }


    // --------------------------------------------------------
    // Windows user
    // --------------------------------------------------------

    wchar_t userName[256]{};

    DWORD userSize = 256;


    if (
        GetUserNameW(
            userName,
            &userSize
        )
    )
    {
        text =
            ReplaceAll(
                text,
                L"{user}",
                userName
            );
    }


    return text;
}

// ============================================================
// DirectWrite
// ============================================================

D2D1_COLOR_F ColorFromArgb(
    std::uint32_t argb
)
{
    const float alpha =
        static_cast<float>(
            (argb >> 24)
            &
            0xFF
        )
        /
        255.0f;


    const float red =
        static_cast<float>(
            (argb >> 16)
            &
            0xFF
        )
        /
        255.0f;


    const float green =
        static_cast<float>(
            (argb >> 8)
            &
            0xFF
        )
        /
        255.0f;


    const float blue =
        static_cast<float>(
            argb
            &
            0xFF
        )
        /
        255.0f;


    return D2D1::ColorF(
        red,
        green,
        blue,
        alpha
    );
}


HRESULT CreateTextResources()
{
    if (g_textLayers.empty())
    {
        return S_OK;
    }

    HRESULT hr = S_OK;

    if (!g_writeFactory)
    {
        hr = DWriteCreateFactory(
            DWRITE_FACTORY_TYPE_SHARED,
            __uuidof(IDWriteFactory),
            reinterpret_cast<IUnknown**>(g_writeFactory.GetAddressOf())
        );
        if (FAILED(hr))
        {
            return hr;
        }
    }

    for (TextLayer& layer : g_textLayers)
    {
        if (!layer.format)
        {
            hr = g_writeFactory->CreateTextFormat(
                L"Segoe UI",
                nullptr,
                DWRITE_FONT_WEIGHT_NORMAL,
                DWRITE_FONT_STYLE_NORMAL,
                DWRITE_FONT_STRETCH_NORMAL,
                static_cast<float>(layer.config.fontSize),
                L"",
                layer.format.GetAddressOf()
            );
            if (FAILED(hr))
            {
                return hr;
            }
            layer.format->SetWordWrapping(DWRITE_WORD_WRAPPING_WRAP);
        }

        if (!layer.textBrush)
        {
            hr = g_renderTarget->CreateSolidColorBrush(
                ColorFromArgb(layer.config.color),
                layer.textBrush.GetAddressOf()
            );
            if (FAILED(hr))
            {
                return hr;
            }
        }

        if (layer.config.shadowEnabled && !layer.shadowBrush)
        {
            D2D1_COLOR_F shadowColor = ColorFromArgb(layer.config.shadowColor);
            shadowColor.a *= static_cast<float>(layer.config.shadowOpacity) / 255.0f;
            hr = g_renderTarget->CreateSolidColorBrush(
                shadowColor,
                layer.shadowBrush.GetAddressOf()
            );
            if (FAILED(hr))
            {
                return hr;
            }
        }
    }

    return S_OK;
}

// ============================================================
// Monitor enumeration
// ============================================================

BOOL CALLBACK MonitorEnumProc(
    HMONITOR,
    HDC,
    LPRECT monitorRect,
    LPARAM
)
{
    if (!monitorRect)
    {
        return TRUE;
    }


    RECT rect =
        *monitorRect;


    // Converte coordenadas do desktop virtual
    // para coordenadas do nosso HWND.

    OffsetRect(
        &rect,
        -g_virtualX,
        -g_virtualY
    );


    g_monitors.push_back(
        rect
    );


    return TRUE;
}


void LoadMonitors()
{
    g_monitors.clear();


    EnumDisplayMonitors(
        nullptr,
        nullptr,
        MonitorEnumProc,
        0
    );


    if (
        g_monitors.empty()
    )
    {
        RECT fallback{
            0,
            0,
            g_virtualWidth,
            g_virtualHeight
        };


        g_monitors.push_back(
            fallback
        );
    }
}


void RefreshDisplayLayout(
    HWND hwnd
)
{
    g_virtualX = GetSystemMetrics(SM_XVIRTUALSCREEN);
    g_virtualY = GetSystemMetrics(SM_YVIRTUALSCREEN);
    g_virtualWidth = GetSystemMetrics(SM_CXVIRTUALSCREEN);
    g_virtualHeight = GetSystemMetrics(SM_CYVIRTUALSCREEN);

    LoadMonitors();
    BuildImageOrder();

    SetWindowPos(
        hwnd,
        HWND_TOPMOST,
        g_virtualX,
        g_virtualY,
        g_virtualWidth,
        g_virtualHeight,
        SWP_NOACTIVATE | SWP_SHOWWINDOW
    );

    if (g_renderTarget)
    {
        RECT client{};
        if (GetClientRect(hwnd, &client))
        {
            g_renderTarget->SetDpi(RENDER_DPI, RENDER_DPI);
            g_renderTarget->Resize(
                D2D1::SizeU(
                    static_cast<UINT>(client.right - client.left),
                    static_cast<UINT>(client.bottom - client.top)
                )
            );
        }
    }

    InvalidateRect(hwnd, nullptr, FALSE);
}


// ============================================================
// Device resources
// ============================================================

HRESULT CreateDeviceResources(
    HWND hwnd
)
{
    HRESULT hr = S_OK;


    if (!g_d2dFactory)
    {
        hr =
            D2D1CreateFactory(
                D2D1_FACTORY_TYPE_SINGLE_THREADED,
                g_d2dFactory.GetAddressOf()
            );


        if (FAILED(hr))
        {
            return hr;
        }
    }


    if (!g_wicFactory)
    {
        hr =
            CoCreateInstance(
                CLSID_WICImagingFactory,
                nullptr,
                CLSCTX_INPROC_SERVER,
                IID_PPV_ARGS(
                    g_wicFactory.GetAddressOf()
                )
            );


        if (FAILED(hr))
        {
            return hr;
        }
    }


    if (!g_renderTarget)
    {
        RECT rect{};


        GetClientRect(
            hwnd,
            &rect
        );


        const D2D1_SIZE_U size =
            D2D1::SizeU(
                rect.right - rect.left,
                rect.bottom - rect.top
            );


        hr =
            g_d2dFactory
            ->CreateHwndRenderTarget(

                D2D1::RenderTargetProperties(),

                D2D1::HwndRenderTargetProperties(
                    hwnd,
                    size
                ),

                g_renderTarget.GetAddressOf()
            );


        if (FAILED(hr))
        {
            return hr;
        }

        // Monitor rectangles and the HWND client area are expressed in
        // physical pixels. Force Direct2D to use the same coordinate space;
        // otherwise Windows display scaling (common on 4K TVs) converts our
        // pixel coordinates as DIPs and crops the rendered image.
        g_renderTarget->SetDpi(
            RENDER_DPI,
            RENDER_DPI
        );


        LoadAllBitmaps();
        hr =
            CreateTextResources();


        if (FAILED(hr))
        {
            return hr;
        }

    }


    return hr;
}


// ============================================================
// Image decoding
// ============================================================

HRESULT LoadBitmapFromResource(
    int resourceId,
    ComPtr<ID2D1Bitmap>& bitmap
)
{
    const BYTE* data = nullptr;

    DWORD size = 0;


    if (
        !GetResourceData(
            resourceId,
            data,
            size
        )
    )
    {
        return E_FAIL;
    }

    return LoadBitmapFromMemory(data, size, bitmap);
}


HRESULT LoadBitmapFromMemory(
    const BYTE* data,
    DWORD size,
    ComPtr<ID2D1Bitmap>& bitmap
)
{
    if (!data || size == 0 || !g_wicFactory || !g_renderTarget)
    {
        return E_FAIL;
    }

    ComPtr<IWICStream> stream;


    HRESULT hr =
        g_wicFactory
        ->CreateStream(
            stream.GetAddressOf()
        );


    if (FAILED(hr))
    {
        return hr;
    }


    hr =
        stream
        ->InitializeFromMemory(
            const_cast<BYTE*>(
                data
            ),
            size
        );


    if (FAILED(hr))
    {
        return hr;
    }


    ComPtr<IWICBitmapDecoder>
        decoder;


    hr =
        g_wicFactory
        ->CreateDecoderFromStream(
            stream.Get(),

            nullptr,

            WICDecodeMetadataCacheOnLoad,

            decoder.GetAddressOf()
        );


    if (FAILED(hr))
    {
        return hr;
    }


    ComPtr<IWICBitmapFrameDecode>
        frame;


    hr =
        decoder
        ->GetFrame(
            0,
            frame.GetAddressOf()
        );


    if (FAILED(hr))
    {
        return hr;
    }


    ComPtr<IWICFormatConverter>
        converter;


    hr =
        g_wicFactory
        ->CreateFormatConverter(
            converter.GetAddressOf()
        );


    if (FAILED(hr))
    {
        return hr;
    }


    hr =
        converter
        ->Initialize(

            frame.Get(),

            GUID_WICPixelFormat32bppPBGRA,

            WICBitmapDitherTypeNone,

            nullptr,

            0.0,

            WICBitmapPaletteTypeMedianCut
        );


    if (FAILED(hr))
    {
        return hr;
    }


    hr =
        g_renderTarget
        ->CreateBitmapFromWicBitmap(

            converter.Get(),

            nullptr,

            bitmap.GetAddressOf()
        );


    return hr;
}

// ============================================================
// Text rendering
// ============================================================

void ConfigureTextAlignment(TextLayer& layer)
{
    const std::uint32_t position = layer.config.position;
    DWRITE_TEXT_ALIGNMENT horizontal = DWRITE_TEXT_ALIGNMENT_TRAILING;
    if (position == 0 || position == 4)
        horizontal = DWRITE_TEXT_ALIGNMENT_LEADING;
    else if (position == 1 || position == 3 || position == 5)
        horizontal = DWRITE_TEXT_ALIGNMENT_CENTER;

    DWRITE_PARAGRAPH_ALIGNMENT vertical = DWRITE_PARAGRAPH_ALIGNMENT_FAR;
    if (position <= 2)
        vertical = DWRITE_PARAGRAPH_ALIGNMENT_NEAR;
    else if (position == 3)
        vertical = DWRITE_PARAGRAPH_ALIGNMENT_CENTER;

    layer.format->SetTextAlignment(horizontal);
    layer.format->SetParagraphAlignment(vertical);
}


void DrawTextInMonitor(
    const RECT& monitor,
    TextLayer& layer
)
{
    const TextConfig& config = layer.config;
    if (
        !config.enabled
        || layer.textTemplate.empty()
        || !layer.format
        || !layer.textBrush
        || (config.shadowEnabled && !layer.shadowBrush)
    )
    {
        return;
    }


    const std::wstring text =
        RenderVariables(
            layer.textTemplate
        );


    if (text.empty())
    {
        return;
    }


    ConfigureTextAlignment(layer);


    const D2D1_RECT_F textRect =
        D2D1::RectF(

            static_cast<float>(
                monitor.left
            )
            + static_cast<float>(config.marginLeft),

            static_cast<float>(
                monitor.top
            )
            + static_cast<float>(config.marginTop),

            static_cast<float>(
                monitor.right
            )
            - static_cast<float>(config.marginRight),

            static_cast<float>(
                monitor.bottom
            )
            - static_cast<float>(config.marginBottom)
        );


    auto drawText = [&](ID2D1SolidColorBrush* brush, float offsetX, float offsetY)
    {
        std::wstring plain;
        struct FormatRange
        {
            std::size_t start;
            std::size_t length;
            bool bold;
            bool italic;
            float size;
        };
        std::vector<FormatRange> ranges;
        bool bold = false;
        bool italic = false;
        float size = static_cast<float>(config.fontSize);
        std::size_t rangeStart = 0;
        bool rangeBold = bold;
        bool rangeItalic = italic;
        float rangeSize = size;

        auto flush = [&]()
        {
            if (rangeStart < plain.size())
            {
                ranges.push_back({
                    rangeStart,
                    plain.size() - rangeStart,
                    rangeBold,
                    rangeItalic,
                    rangeSize,
                });
            }
            rangeStart = plain.size();
            rangeBold = bold;
            rangeItalic = italic;
            rangeSize = size;
        };

        auto startFormattedRange = [&]()
        {
            rangeStart = plain.size();
            rangeBold = bold;
            rangeItalic = italic;
            rangeSize = size;
        };

        for (std::size_t index = 0; index < text.size();)
        {
            if (text[index] == L'[')
            {
                const std::size_t end = text.find(L']', index);
                if (end != std::wstring::npos)
                {
                    const std::wstring tag = text.substr(index, end - index + 1);
                    bool recognized = true;
                    if (tag == L"[b]") bold = true;
                    else if (tag == L"[/b]") bold = false;
                    else if (tag == L"[i]") italic = true;
                    else if (tag == L"[/i]") italic = false;
                    else if (tag.rfind(L"[size=", 0) == 0 && tag.back() == L']')
                    {
                        try
                        {
                            const float parsed = std::stof(tag.substr(6, tag.size() - 7));
                            // Reject NaN/inf and bound the size like fontSize,
                            // so a crafted tag cannot request a huge GDI font.
                            if (std::isfinite(parsed))
                                size = std::clamp(parsed, 8.0f, 300.0f);
                            else
                                recognized = false;
                        }
                        catch (...) { recognized = false; }
                    }
                    else if (tag == L"[/size]") size = static_cast<float>(config.fontSize);
                    else recognized = false;
                    if (recognized)
                    {
                        flush();
                        startFormattedRange();
                        index = end + 1;
                        continue;
                    }
                }
            }
            plain.push_back(text[index++]);
        }
        flush();

        ComPtr<IDWriteTextLayout> layout;
        const float width = textRect.right - textRect.left;
        const float height = textRect.bottom - textRect.top;
        if (FAILED(g_writeFactory->CreateTextLayout(
            plain.c_str(), static_cast<UINT32>(plain.size()), layer.format.Get(),
            width, height, layout.GetAddressOf())) )
        {
            return;
        }

        for (const FormatRange& range : ranges)
        {
            const DWRITE_TEXT_RANGE textRange{
                static_cast<UINT32>(range.start),
                static_cast<UINT32>(range.length),
            };
            layout->SetFontWeight(
                range.bold ? DWRITE_FONT_WEIGHT_BOLD : DWRITE_FONT_WEIGHT_NORMAL,
                textRange
            );
            layout->SetFontStyle(
                range.italic ? DWRITE_FONT_STYLE_ITALIC : DWRITE_FONT_STYLE_NORMAL,
                textRange
            );
            layout->SetFontSize(range.size, textRange);
        }

        g_renderTarget->DrawTextLayout(
            D2D1::Point2F(textRect.left + offsetX, textRect.top + offsetY),
            layout.Get(),
            brush,
            D2D1_DRAW_TEXT_OPTIONS_CLIP
        );
    };

    if (config.shadowEnabled && layer.shadowBrush)
    {
        drawText(
            layer.shadowBrush.Get(),
            static_cast<float>(config.shadowOffsetX),
            static_cast<float>(config.shadowOffsetY)
        );
    }
    drawText(layer.textBrush.Get(), 0.0f, 0.0f);
}


// ============================================================
// Load images
// ============================================================

void LoadAllBitmaps()
{
    // One entry per slide, so indices always match the media table. Video
    // and web slides start empty and are filled by UpdateMediaFrames.
    g_bitmaps.assign(g_config.imageCount, nullptr);

    for (std::uint32_t index = 0; index < g_config.imageCount; ++index)
    {
        MediaSlot* slot = index < g_media.size() ? &g_media[index] : nullptr;
        if (slot && slot->record.type != MEDIA_IMAGE)
        {
            // Created on demand by UpdateMediaFrames (the decoders start
            // after the window, and device loss recreates everything).
            slot->frameId = 0;
            continue;
        }

        LoadBitmapFromResource(
            RESOURCE_IMAGE_START + static_cast<int>(index),
            g_bitmaps[index]
        );
    }


    BuildImageOrder();

    const ULONGLONG now = GetTickCount64();
    for (MonitorState& state : g_monitorStates)
    {
        state = MonitorState{};
        state.slideStartedAt = now;
    }
}


// Plays/pauses videos and web pages according to what is on screen and
// copies their newest frames into the slide bitmaps. Returns true while a
// dynamic slide is visible (the window must keep repainting).
bool UpdateMediaFrames()
{
    if (g_media.empty())
    {
        return false;
    }

    std::vector<bool> visible(g_media.size(), false);
    for (std::size_t monitor = 0; monitor < g_monitorStates.size(); ++monitor)
    {
        const std::size_t current = ImageIndexForMonitor(monitor, 0);
        if (current < visible.size())
        {
            visible[current] = true;
        }
        if (g_monitorStates[monitor].transitioning)
        {
            const std::size_t next = ImageIndexForMonitor(monitor, 1);
            if (next < visible.size())
            {
                visible[next] = true;
            }
        }
    }

    bool anyDynamic = false;
    for (std::size_t index = 0; index < g_media.size(); ++index)
    {
        MediaSlot& slot = g_media[index];
        const bool nowVisible = visible[index];

        if (slot.video)
        {
            if (nowVisible && !slot.visible)
            {
                slot.video->Play(true);  // every appearance starts at 0:00
            }
            else if (!nowVisible && slot.visible)
            {
                slot.video->Pause();
            }
            UINT width = 0;
            UINT height = 0;
            if (nowVisible && g_renderTarget && index < g_bitmaps.size()
                && slot.video->TakeFrame(g_frameBuffer, width, height, slot.frameId))
            {
                ComPtr<ID2D1Bitmap>& bitmap = g_bitmaps[index];
                if (bitmap)
                {
                    const D2D1_SIZE_U size = bitmap->GetPixelSize();
                    if (size.width != width || size.height != height)
                    {
                        bitmap.Reset();
                    }
                }
                if (!bitmap)
                {
                    const D2D1_BITMAP_PROPERTIES properties = D2D1::BitmapProperties(
                        D2D1::PixelFormat(DXGI_FORMAT_B8G8R8A8_UNORM, D2D1_ALPHA_MODE_IGNORE));
                    g_renderTarget->CreateBitmap(
                        D2D1::SizeU(width, height), properties, bitmap.GetAddressOf());
                }
                if (bitmap)
                {
                    bitmap->CopyFromMemory(nullptr, g_frameBuffer.data(), width * 4);
                }
            }
        }

        if (slot.web)
        {
            slot.web->SetActive(nowVisible);
            slot.web->Tick();
            if (g_renderTarget && index < g_bitmaps.size()
                && slot.web->TakeCapture(g_frameBuffer, slot.frameId))
            {
                ComPtr<ID2D1Bitmap> capture;
                if (SUCCEEDED(LoadBitmapFromMemory(
                        g_frameBuffer.data(), static_cast<DWORD>(g_frameBuffer.size()),
                        capture)))
                {
                    g_bitmaps[index] = capture;
                }
            }
        }

        slot.visible = nowVisible;
        anyDynamic = anyDynamic || (nowVisible && IsDynamicSlide(index));
    }
    return anyDynamic;
}


std::size_t ImageIndexForMonitor(
    std::size_t monitorIndex,
    std::size_t offset
)
{
    if (
        g_imageOrder.empty()
    )
    {
        return 0;
    }


    const std::size_t sequencePosition =
        monitorIndex < g_monitorStates.size()
        ? g_monitorStates[monitorIndex].sequencePosition
        : 0;

    const std::vector<std::size_t>& monitorOrder =
        monitorIndex < g_monitorImageOrders.size()
        ? g_monitorImageOrders[monitorIndex]
        : g_imageOrder;

    const std::size_t monitorOffset =
        g_config.orderMode == 2 ? 0 : monitorIndex;

    const std::size_t position =
        (sequencePosition + monitorOffset + offset)
        %
        monitorOrder.size();


    return monitorOrder[
        position
    ];
}


// ============================================================
// Drawing helper
// ============================================================

void DrawBitmapInMonitor(
    ID2D1Bitmap* bitmap,
    const RECT& monitor,
    float opacity,
    float offsetX = 0.0f,
    float offsetY = 0.0f,
    float scaleMultiplier = 1.0f
)
{
    if (
        !bitmap
        ||
        !g_renderTarget
    )
    {
        return;
    }


    const float monitorWidth =
        static_cast<float>(
            monitor.right
            -
            monitor.left
        );


    const float monitorHeight =
        static_cast<float>(
            monitor.bottom
            -
            monitor.top
        );


    // Use actual bitmap pixels instead of its metadata-dependent DIP size.
    // Camera and design files may declare 72, 96, or 300 DPI while having the
    // same pixel dimensions; that metadata must not affect screen fitting.
    const D2D1_SIZE_U imagePixelSize =
        bitmap->GetPixelSize();

    const D2D1_SIZE_F imageSize = D2D1::SizeF(
        static_cast<float>(imagePixelSize.width),
        static_cast<float>(imagePixelSize.height)
    );


    if (
        imageSize.width <= 0
        ||
        imageSize.height <= 0
    )
    {
        return;
    }


    const float scaleX =
        monitorWidth
        /
        imageSize.width;


    const float scaleY =
        monitorHeight
        /
        imageSize.height;


    float scale;


    if (
        g_config.fitMode
        ==
        1
    )
    {
        scale =
            std::min(
                scaleX,
                scaleY
            );
    }
    else
    {
        scale =
            std::max(
                scaleX,
                scaleY
            );
    }


    scale *=
        scaleMultiplier;


    const float width =
        imageSize.width
        *
        scale;


    const float height =
        imageSize.height
        *
        scale;


    const float left =
        static_cast<float>(
            monitor.left
        )
        +
        (
            monitorWidth
            -
            width
        )
        /
        2.0f
        +
        offsetX;


    const float top =
        static_cast<float>(
            monitor.top
        )
        +
        (
            monitorHeight
            -
            height
        )
        /
        2.0f
        +
        offsetY;


    const D2D1_RECT_F destination =
        D2D1::RectF(
            left,
            top,
            left + width,
            top + height
        );


    const D2D1_RECT_F clip =
        D2D1::RectF(
            static_cast<float>(
                monitor.left
            ),

            static_cast<float>(
                monitor.top
            ),

            static_cast<float>(
                monitor.right
            ),

            static_cast<float>(
                monitor.bottom
            )
        );


    g_renderTarget
        ->PushAxisAlignedClip(
            clip,
            D2D1_ANTIALIAS_MODE_ALIASED
        );


    g_renderTarget
        ->DrawBitmap(
            bitmap,
            destination,
            std::clamp(
                opacity,
                0.0f,
                1.0f
            ),
            D2D1_BITMAP_INTERPOLATION_MODE_LINEAR
        );


    g_renderTarget
        ->PopAxisAlignedClip();
}

std::uint32_t ResolveTransitionMode()
{
    if (
        g_config.transitionMode
        !=
        11
    )
    {
        return g_config.transitionMode;
    }


    static std::mt19937 generator(
        static_cast<std::uint32_t>(
            GetTickCount64()
        )
    );


    std::vector<std::uint32_t> available;
    for (std::uint32_t mode = 0; mode < 11; ++mode)
    {
        if (g_config.transitionMask & (1u << mode))
        {
            available.push_back(mode);
        }
    }

    if (available.empty())
    {
        return 6;
    }

    std::uniform_int_distribution<std::size_t> distribution(
        0,
        available.size() - 1
    );

    return available[distribution(generator)];
}


void DrawGradientTransition(
    ID2D1Bitmap* current,
    ID2D1Bitmap* next,
    const RECT& monitor,
    float progress
)
{
    DrawBitmapInMonitor(
        current,
        monitor,
        1.0f
    );


    constexpr int stripCount =
        64;


    const float monitorWidth =
        static_cast<float>(
            monitor.right
            -
            monitor.left
        );


    const float edge =
        progress * 1.2f
        -
        0.1f;


    constexpr float softness =
        0.18f;


    for (
        int index = 0;
        index < stripCount;
        ++index
    )
    {
        const float normalized =
            (
                static_cast<float>(
                    index
                )
                +
                0.5f
            )
            /
            static_cast<float>(
                stripCount
            );


        const float opacity =
            std::clamp(
                (
                    edge
                    -
                    normalized
                    +
                    softness
                )
                /
                softness,
                0.0f,
                1.0f
            );


        if (
            opacity
            <=
            0.0f
        )
        {
            continue;
        }


        const float left =
            static_cast<float>(
                monitor.left
            )
            +
            monitorWidth
            *
            (
                static_cast<float>(
                    index
                )
                /
                stripCount
            );


        const float right =
            static_cast<float>(
                monitor.left
            )
            +
            monitorWidth
            *
            (
                static_cast<float>(
                    index + 1
                )
                /
                stripCount
            );


        const D2D1_RECT_F strip =
            D2D1::RectF(
                left,

                static_cast<float>(
                    monitor.top
                ),

                right,

                static_cast<float>(
                    monitor.bottom
                )
            );


        g_renderTarget
            ->PushAxisAlignedClip(
                strip,
                D2D1_ANTIALIAS_MODE_ALIASED
            );


        DrawBitmapInMonitor(
            next,
            monitor,
            opacity
        );


        g_renderTarget
            ->PopAxisAlignedClip();
    }
}


void DrawTransitionInMonitor(
    const RECT& monitor,
    float progress,
    std::size_t monitorIndex,
    std::uint32_t transitionMode
)
{
    const std::size_t currentIndex =
        ImageIndexForMonitor(
            monitorIndex,
            0
        );


    const std::size_t nextIndex =
        ImageIndexForMonitor(
            monitorIndex,
            1
        );


    ID2D1Bitmap* current =
        g_bitmaps[
            currentIndex
        ].Get();


    ID2D1Bitmap* next =
        g_bitmaps[
            nextIndex
        ].Get();


    const float width =
        static_cast<float>(
            monitor.right
            -
            monitor.left
        );


    switch (transitionMode)
    {
        // Fade
        case 0:
        {
            DrawBitmapInMonitor(
                current,
                monitor,
                1.0f
                -
                progress
            );


            DrawBitmapInMonitor(
                next,
                monitor,
                progress
            );

            break;
        }


        // Slide left
        case 1:
        {
            DrawBitmapInMonitor(
                current,
                monitor,
                1.0f,
                -width
                *
                progress
            );


            DrawBitmapInMonitor(
                next,
                monitor,
                1.0f,
                width
                *
                (
                    1.0f
                    -
                    progress
                )
            );

            break;
        }


        // Slide right
        case 2:
        {
            DrawBitmapInMonitor(
                current,
                monitor,
                1.0f,
                width
                *
                progress
            );


            DrawBitmapInMonitor(
                next,
                monitor,
                1.0f,
                -width
                *
                (
                    1.0f
                    -
                    progress
                )
            );

            break;
        }


        // Zoom
        case 3:
        {
            DrawBitmapInMonitor(
                current,
                monitor,
                1.0f
                -
                (
                    progress
                    *
                    0.35f
                )
            );


            const float scale =
                1.12f
                -
                (
                    progress
                    *
                    0.12f
                );


            DrawBitmapInMonitor(
                next,
                monitor,
                progress,
                0.0f,
                0.0f,
                scale
            );

            break;
        }


        // Gradient
        case 4:
        {
            DrawGradientTransition(
                current,
                next,
                monitor,
                progress
            );

            break;
        }

        // Slide up
        case 5:
        {
            const float height = static_cast<float>(
                monitor.bottom - monitor.top
            );
            DrawBitmapInMonitor(current, monitor, 1.0f, 0.0f, -height * progress);
            DrawBitmapInMonitor(next, monitor, 1.0f, 0.0f, height * (1.0f - progress));
            break;
        }

        // Slide down
        case 6:
        {
            const float height = static_cast<float>(
                monitor.bottom - monitor.top
            );
            DrawBitmapInMonitor(current, monitor, 1.0f, 0.0f, height * progress);
            DrawBitmapInMonitor(next, monitor, 1.0f, 0.0f, -height * (1.0f - progress));
            break;
        }

        // Pixel blocks
        case 7:
        // Dissolve blocks
        case 8:
        {
            DrawBitmapInMonitor(current, monitor, 1.0f);
            const float cell = transitionMode == 7 ? 72.0f : 36.0f;
            const float height = static_cast<float>(monitor.bottom - monitor.top);
            const int columns = static_cast<int>(std::ceil(width / cell));
            const int rows = static_cast<int>(std::ceil(height / cell));
            for (int row = 0; row < rows; ++row)
            {
                for (int column = 0; column < columns; ++column)
                {
                    float threshold = static_cast<float>((row + column) % 9) / 9.0f;
                    if (transitionMode == 8)
                    {
                        const std::uint32_t hash = static_cast<std::uint32_t>(column * 73856093u) ^ static_cast<std::uint32_t>(row * 19349663u);
                        threshold = static_cast<float>(hash % 1000u) / 1000.0f;
                    }
                    if (progress < threshold) continue;
                    D2D1_RECT_F clip = D2D1::RectF(
                        static_cast<float>(monitor.left) + column * cell,
                        static_cast<float>(monitor.top) + row * cell,
                        std::min(static_cast<float>(monitor.right), static_cast<float>(monitor.left) + (column + 1) * cell),
                        std::min(static_cast<float>(monitor.bottom), static_cast<float>(monitor.top) + (row + 1) * cell));
                    g_renderTarget->PushAxisAlignedClip(clip, D2D1_ANTIALIAS_MODE_ALIASED);
                    DrawBitmapInMonitor(next, monitor, 1.0f);
                    g_renderTarget->PopAxisAlignedClip();
                }
            }
            break;
        }

        // Horizontal glitch strips
        case 9:
        {
            DrawBitmapInMonitor(current, monitor, 1.0f - progress);
            constexpr float stripHeight = 32.0f;
            const int strips = static_cast<int>(std::ceil((monitor.bottom - monitor.top) / stripHeight));
            for (int strip = 0; strip < strips; ++strip)
            {
                const float top = static_cast<float>(monitor.top) + strip * stripHeight;
                D2D1_RECT_F clip = D2D1::RectF(static_cast<float>(monitor.left), top, static_cast<float>(monitor.right), std::min(static_cast<float>(monitor.bottom), top + stripHeight));
                g_renderTarget->PushAxisAlignedClip(clip, D2D1_ANTIALIAS_MODE_ALIASED);
                DrawBitmapInMonitor(next, monitor, progress, ((strip % 3) - 1) * (1.0f - progress) * 42.0f);
                g_renderTarget->PopAxisAlignedClip();
            }
            break;
        }

        // Venetian blinds
        case 10:
        {
            DrawBitmapInMonitor(current, monitor, 1.0f);
            constexpr float stripHeight = 48.0f;
            const int strips = static_cast<int>(std::ceil((monitor.bottom - monitor.top) / stripHeight));
            for (int strip = 0; strip < strips; ++strip)
            {
                const float top = static_cast<float>(monitor.top) + strip * stripHeight;
                D2D1_RECT_F clip = D2D1::RectF(static_cast<float>(monitor.left), top, static_cast<float>(monitor.left) + width * progress, std::min(static_cast<float>(monitor.bottom), top + stripHeight));
                g_renderTarget->PushAxisAlignedClip(clip, D2D1_ANTIALIAS_MODE_ALIASED);
                DrawBitmapInMonitor(next, monitor, 1.0f);
                g_renderTarget->PopAxisAlignedClip();
            }
            break;
        }


        default:
        {
            DrawBitmapInMonitor(
                next,
                monitor,
                progress
            );

            break;
        }
    }
}


// ============================================================
// Render
// ============================================================

void Render(
    HWND hwnd
)
{
    if (
        FAILED(
            CreateDeviceResources(
                hwnd
            )
        )
    )
    {
        return;
    }


    g_renderTarget
        ->BeginDraw();


    g_renderTarget
        ->Clear(
            ColorFromArgb(
                g_config.backgroundColor
            )
        );


    if (
        !g_bitmaps.empty()
    )
    {
        for (
            std::size_t monitorIndex = 0;
            monitorIndex < g_monitors.size();
            ++monitorIndex
        )
        {
            const RECT& monitor =
                g_monitors[
                    monitorIndex
                ];


            MonitorState& state = g_monitorStates[monitorIndex];
            float progress = 0.0f;
            if (state.transitioning && g_config.transitionMs > 0)
            {
                progress = std::clamp(
                    static_cast<float>(GetTickCount64() - state.transitionStartedAt)
                    / static_cast<float>(g_config.transitionMs),
                    0.0f,
                    1.0f
                );
            }

            if (!state.transitioning)
            {
                const std::size_t imageIndex =
                    ImageIndexForMonitor(
                        monitorIndex,
                        0
                    );


                if (imageIndex < g_bitmaps.size())
                {
                    DrawBitmapInMonitor(
                        g_bitmaps[imageIndex].Get(),
                        monitor,
                        1.0f
                    );
                }
            }

            else
            {
                DrawTransitionInMonitor(
                    monitor,
                    progress,
                    monitorIndex,
                    state.activeTransitionMode
                );
            }
        }
    }

    // ========================================================
    // Text overlays
    // ========================================================

    for (const RECT& monitor : g_monitors)
    {
        for (TextLayer& layer : g_textLayers)
        {
            DrawTextInMonitor(monitor, layer);
        }
    }


    const HRESULT hr =
        g_renderTarget
        ->EndDraw();


    if (
        hr
        ==
        D2DERR_RECREATE_TARGET
    )
    {
        ReleaseDeviceResources();


        InvalidateRect(
            hwnd,
            nullptr,
            FALSE
        );
    }
}


// ============================================================
// Slideshow
// ============================================================

void UpdateSlideshow(
    HWND hwnd
)
{
    const bool dynamicVisible = UpdateMediaFrames();

    if (g_imageOrder.size() <= 1 || g_monitorStates.empty())
    {
        if (dynamicVisible)
        {
            InvalidateRect(hwnd, nullptr, FALSE);
        }
        return;
    }

    const ULONGLONG now = GetTickCount64();

    for (std::size_t monitorIndex = 0; monitorIndex < g_monitorStates.size(); ++monitorIndex)
    {
        MonitorState& state = g_monitorStates[monitorIndex];
        if (!state.transitioning)
        {
            if (now - state.slideStartedAt
                < SlideDisplayMs(ImageIndexForMonitor(monitorIndex, 0)))
            {
                continue;
            }

            state.activeTransitionMode = ResolveTransitionMode();
            state.transitioning = true;
            state.transitionStartedAt = now;
        }
        else if (now - state.transitionStartedAt >= g_config.transitionMs)
        {
            state.sequencePosition =
                (state.sequencePosition + 1) % g_imageOrder.size();
            state.transitioning = false;
            state.slideStartedAt = now;
        }
    }

    InvalidateRect(hwnd, nullptr, FALSE);
}


// ============================================================
// Cleanup
// ============================================================

void ReleaseDeviceResources()
{
    g_bitmaps.clear();


    for (TextLayer& layer : g_textLayers)
    {
        layer.textBrush.Reset();
        layer.shadowBrush.Reset();
        layer.format.Reset();
    }


    g_renderTarget.Reset();

    // Release every COM object before CoUninitialize. Leaving factories and
    // text objects to global destruction can produce an access violation on
    // older Windows versions after an otherwise normal screen-saver exit.
    g_writeFactory.Reset();
    g_wicFactory.Reset();
    g_d2dFactory.Reset();
}


// ============================================================
// Window procedure
// ============================================================

LRESULT CALLBACK WindowProc(
    HWND hwnd,
    UINT message,
    WPARAM wParam,
    LPARAM lParam
)
{
    switch (message)
    {
        case WM_CREATE:
        {
            g_startedAt =
                GetTickCount64();


            for (MonitorState& state : g_monitorStates)
            {
                state.slideStartedAt = g_startedAt;
            }


            GetCursorPos(
                &g_initialCursor
            );


            SetTimer(
                hwnd,
                INPUT_TIMER_ID,
                100,
                nullptr
            );


            SetTimer(
                hwnd,
                FRAME_TIMER_ID,
                16,
                nullptr
            );

            SetTimer(
                hwnd,
                TEXT_TIMER_ID,
                250,
                nullptr
            );


            return 0;
        }


        case WM_SETCURSOR:
        {
            SetCursor(
                (g_behavior.flags & BEHAVIOR_SHOW_CURSOR)
                    ? LoadCursorW(nullptr, IDC_ARROW)
                    : nullptr
            );


            return TRUE;
        }


        case WM_SIZE:
        {
            if (g_renderTarget)
            {
                const UINT width =
                    LOWORD(
                        lParam
                    );


                const UINT height =
                    HIWORD(
                        lParam
                    );


                if (
                    width > 0
                    &&
                    height > 0
                )
                {
                    g_renderTarget
                        ->Resize(
                            D2D1::SizeU(
                                width,
                                height
                            )
                        );
                }
            }


            return 0;
        }


        case WM_DISPLAYCHANGE:
        case WM_DPICHANGED:
        {
            RefreshDisplayLayout(hwnd);
            return 0;
        }


        case WM_PAINT:
        {
            PAINTSTRUCT paint{};


            BeginPaint(
                hwnd,
                &paint
            );


            Render(
                hwnd
            );


            EndPaint(
                hwnd,
                &paint
            );


            return 0;
        }


        case WM_TIMER:
        {
            // ----------------------------------------------
            // Input
            // ----------------------------------------------

            if (
                wParam
                ==
                INPUT_TIMER_ID
            )
            {
                if (!g_inputEnabled)
                {
                    if (
                        GetTickCount64()
                        -
                        g_startedAt
                        >=
                        g_behavior.inputDelayMs
                    )
                    {
                        GetCursorPos(
                            &g_initialCursor
                        );


                        g_inputEnabled =
                            true;
                    }


                    return 0;
                }


                if (!(g_behavior.flags & BEHAVIOR_EXIT_ON_MOUSE_MOVE))
                {
                    return 0;
                }

                POINT current{};


                GetCursorPos(
                    &current
                );


                const LONG dx =
                    current.x
                    -
                    g_initialCursor.x;


                const LONG dy =
                    current.y
                    -
                    g_initialCursor.y;


                const LONG distanceSquared =
                    (
                        dx * dx
                    )
                    +
                    (
                        dy * dy
                    );


                const LONG threshold =
                    static_cast<LONG>(g_behavior.mouseThreshold);

                if (
                    distanceSquared
                    >=
                    threshold * threshold
                )
                {
                    ExitScreenSaver(
                        hwnd
                    );
                }


                return 0;
            }


            // ----------------------------------------------
            // Animation / slideshow
            // ----------------------------------------------

            if (
                wParam
                ==
                FRAME_TIMER_ID
            )
            {
                UpdateSlideshow(
                    hwnd
                );


                return 0;
            }

            if (
                wParam
                ==
                TEXT_TIMER_ID
            )
            {
                if (!g_textLayers.empty())
                {
                    InvalidateRect(
                        hwnd,
                        nullptr,
                        FALSE
                    );
                }


                return 0;
            }


            break;
        }


        case WM_KEYDOWN:
        case WM_SYSKEYDOWN:
        {
            // Returning 0 for system keys also blocks Alt+F4.
            if (g_inputEnabled && g_behavior.keyboardMode == KEYBOARD_ANY_KEY)
            {
                ExitScreenSaver(
                    hwnd
                );
                return 0;
            }

            // In sequence mode the message loop's TranslateMessage turns
            // the key into WM_CHAR, handled below.
            return 0;
        }


        case WM_CHAR:
        {
            if (g_inputEnabled && g_behavior.keyboardMode == KEYBOARD_SEQUENCE)
            {
                g_typed += static_cast<wchar_t>(std::towlower(static_cast<wint_t>(wParam)));
                if (g_typed.size() > g_exitSequence.size())
                {
                    g_typed.erase(0, g_typed.size() - g_exitSequence.size());
                }
                if (g_typed == g_exitSequence)
                {
                    ExitScreenSaver(hwnd);
                }
            }
            return 0;
        }


        case WM_LBUTTONDOWN:
        case WM_RBUTTONDOWN:
        case WM_MBUTTONDOWN:
        case WM_XBUTTONDOWN:
        {
            if (g_inputEnabled && (g_behavior.flags & BEHAVIOR_EXIT_ON_CLICK))
            {
                ExitScreenSaver(
                    hwnd
                );
            }


            return 0;
        }


        case WM_DESTROY:
        {
            KillTimer(
                hwnd,
                INPUT_TIMER_ID
            );


            KillTimer(
                hwnd,
                FRAME_TIMER_ID
            );

            KillTimer(
                hwnd,
                TEXT_TIMER_ID
            );


            StopMediaSources();
            ReleaseDeviceResources();


            PostQuitMessage(
                0
            );


            return 0;
        }
    }


    return DefWindowProcW(
        hwnd,
        message,
        wParam,
        lParam
    );
}


// ============================================================
// Entry point
// ============================================================

int WINAPI wWinMain(
    HINSTANCE instance,
    HINSTANCE,
    PWSTR,
    int
)
{
    // Melhor comportamento com monitores
    // usando escalas DPI diferentes.

    if (!SetProcessDpiAwarenessContext(
        DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
    ))
    {
        // The manifest normally establishes DPI awareness before entry. This
        // fallback covers older supported Windows builds and unusual hosts.
        SetProcessDPIAware();
    }


    // --------------------------------------------------------
    // Arguments
    // --------------------------------------------------------

    int argc = 0;


    LPWSTR* argv =
        CommandLineToArgvW(
            GetCommandLineW(),
            &argc
        );


    bool configurationMode =
        false;


    bool previewMode =
        false;


    if (argv)
    {
        for (
            int index = 1;
            index < argc;
            ++index
        )
        {
            const std::wstring argument =
                argv[index];


            if (
                IsMode(
                    argument,
                    L'c'
                )
            )
            {
                configurationMode =
                    true;
            }


            if (
                IsMode(
                    argument,
                    L'p'
                )
            )
            {
                previewMode =
                    true;
            }
        }


        LocalFree(
            argv
        );
    }


    // --------------------------------------------------------
    // /c
    // --------------------------------------------------------

    if (configurationMode)
    {
        const std::wstring message =
            LoadInfoText()
            + L"\nEste protetor de tela foi criado "
              L"com o OpenSCR.\n\n"
              L"Open-source Windows Screensaver Creator";

        MessageBoxW(
            nullptr,

            message.c_str(),

            L"OpenSCR",

            MB_OK
            |
            MB_ICONINFORMATION
            |
            MB_TOPMOST
            |
            MB_SETFOREGROUND
        );


        return 0;
    }


    // --------------------------------------------------------
    // /p
    // --------------------------------------------------------

    if (previewMode)
    {
        return 0;
    }


    // --------------------------------------------------------
    // Config
    // --------------------------------------------------------

    g_instance = instance;

    LoadRuntimeConfig();

    LoadBehaviorConfig();

    LoadMediaInfo();

    LoadTextResources();


    // --------------------------------------------------------
    // COM
    // --------------------------------------------------------

    const HRESULT comResult =
        CoInitializeEx(
            nullptr,
            COINIT_APARTMENTTHREADED
        );


    if (FAILED(comResult))
    {
        return 1;
    }


    // --------------------------------------------------------
    // Virtual desktop
    // --------------------------------------------------------

    g_virtualX =
        GetSystemMetrics(
            SM_XVIRTUALSCREEN
        );


    g_virtualY =
        GetSystemMetrics(
            SM_YVIRTUALSCREEN
        );


    g_virtualWidth =
        GetSystemMetrics(
            SM_CXVIRTUALSCREEN
        );


    g_virtualHeight =
        GetSystemMetrics(
            SM_CYVIRTUALSCREEN
        );


    LoadMonitors();


    // --------------------------------------------------------
    // Window class
    // --------------------------------------------------------

    constexpr wchar_t CLASS_NAME[] =
        L"OpenSCRNativeRuntimeWindow";


    WNDCLASSW windowClass{};


    windowClass.lpfnWndProc =
        WindowProc;


    windowClass.hInstance =
        instance;


    windowClass.lpszClassName =
        CLASS_NAME;


    windowClass.hCursor =
        nullptr;


    if (
        !RegisterClassW(
            &windowClass
        )
    )
    {
        CoUninitialize();

        return 1;
    }


    // --------------------------------------------------------
    // One window over entire virtual desktop
    // --------------------------------------------------------

    HWND hwnd =
        CreateWindowExW(

            WS_EX_TOPMOST
            |
            WS_EX_TOOLWINDOW,

            CLASS_NAME,

            L"OpenSCR",

            WS_POPUP,

            g_virtualX,
            g_virtualY,

            g_virtualWidth,
            g_virtualHeight,

            nullptr,
            nullptr,

            instance,
            nullptr
        );


    if (!hwnd)
    {
        CoUninitialize();

        return 1;
    }


    SetWindowPos(
        hwnd,

        HWND_TOPMOST,

        g_virtualX,
        g_virtualY,

        g_virtualWidth,
        g_virtualHeight,

        SWP_SHOWWINDOW
    );


    ShowWindow(
        hwnd,
        SW_SHOW
    );


    UpdateWindow(
        hwnd
    );


    SetForegroundWindow(
        hwnd
    );

    StartMediaSources(hwnd);


    // --------------------------------------------------------
    // Message loop
    // --------------------------------------------------------

    MSG message{};


    while (
        GetMessageW(
            &message,
            nullptr,
            0,
            0
        )
        >
        0
    )
    {
        TranslateMessage(
            &message
        );


        DispatchMessageW(
            &message
        );
    }


    CoUninitialize();


    return static_cast<int>(
        message.wParam
    );
}
