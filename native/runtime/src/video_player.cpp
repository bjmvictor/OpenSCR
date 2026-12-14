#include "video_player.h"

#include <mfapi.h>
#include <mferror.h>
#include <mfidl.h>
#include <mfreadwrite.h>
#include <propvarutil.h>
#include <shlwapi.h>
#include <wrl/client.h>

#include <algorithm>
#include <chrono>
#include <cstdlib>
#include <cstring>

using Microsoft::WRL::ComPtr;

struct VideoPlayer::Reader
{
    ComPtr<IMFSourceReader> reader;
    LONG stride = 0;
    UINT32 frameWidth = 0;
    UINT32 frameHeight = 0;
};

VideoPlayer::~VideoPlayer()
{
    {
        std::lock_guard<std::mutex> lock(m_mutex);
        m_stop = true;
    }
    m_wake.notify_all();
    if (m_thread.joinable())
    {
        m_thread.join();
    }
}

bool VideoPlayer::Open(const BYTE* data, DWORD size, const std::wstring& extensionHint)
{
    if (!data || size == 0 || m_thread.joinable())
    {
        return false;
    }
    m_data = data;
    m_size = size;
    m_extension = extensionHint.empty() ? L".mp4" : extensionHint;

    m_thread = std::thread(&VideoPlayer::ThreadMain, this);

    std::unique_lock<std::mutex> lock(m_mutex);
    m_wake.wait(lock, [this] { return m_initDone; });
    return m_opened;
}

void VideoPlayer::Play(bool restart)
{
    {
        std::lock_guard<std::mutex> lock(m_mutex);
        if (restart)
        {
            m_restart = true;
        }
        m_playing = true;
    }
    m_wake.notify_all();
}

void VideoPlayer::Pause()
{
    std::lock_guard<std::mutex> lock(m_mutex);
    m_playing = false;
}

bool VideoPlayer::TakeFrame(std::vector<BYTE>& pixels, UINT& width, UINT& height,
                            std::uint64_t& lastFrameId)
{
    std::lock_guard<std::mutex> lock(m_mutex);
    if (m_frameId == lastFrameId || m_frame.empty())
    {
        return false;
    }
    pixels = m_frame;
    width = m_frameWidth;
    height = m_frameHeight;
    lastFrameId = m_frameId;
    return true;
}

bool VideoPlayer::Initialize()
{
    // The resource is copied into a memory stream (videos are limited to
    // 30 MB by the editor) so Media Foundation can seek freely.
    ComPtr<IStream> stream;
    stream.Attach(SHCreateMemStream(m_data, m_size));
    if (!stream)
    {
        return false;
    }

    ComPtr<IMFByteStream> byteStream;
    if (FAILED(MFCreateMFByteStreamOnStream(stream.Get(), byteStream.GetAddressOf())))
    {
        return false;
    }

    // A file name hint lets the source resolver choose the right container.
    ComPtr<IMFAttributes> streamAttributes;
    if (SUCCEEDED(byteStream.As(&streamAttributes)))
    {
        const std::wstring name = L"video" + m_extension;
        streamAttributes->SetString(MF_BYTESTREAM_ORIGIN_NAME, name.c_str());
    }

    ComPtr<IMFAttributes> attributes;
    if (FAILED(MFCreateAttributes(attributes.GetAddressOf(), 2)))
    {
        return false;
    }
    // Let the reader convert any decoded format to RGB32 for us.
    attributes->SetUINT32(MF_SOURCE_READER_ENABLE_VIDEO_PROCESSING, TRUE);

    auto reader = new Reader();
    m_reader = reader;
    if (FAILED(MFCreateSourceReaderFromByteStream(
            byteStream.Get(), attributes.Get(), reader->reader.GetAddressOf())))
    {
        return false;
    }

    IMFSourceReader* source = reader->reader.Get();
    source->SetStreamSelection(static_cast<DWORD>(MF_SOURCE_READER_ALL_STREAMS), FALSE);
    if (FAILED(source->SetStreamSelection(
            static_cast<DWORD>(MF_SOURCE_READER_FIRST_VIDEO_STREAM), TRUE)))
    {
        return false;
    }

    ComPtr<IMFMediaType> requested;
    MFCreateMediaType(requested.GetAddressOf());
    requested->SetGUID(MF_MT_MAJOR_TYPE, MFMediaType_Video);
    requested->SetGUID(MF_MT_SUBTYPE, MFVideoFormat_RGB32);
    if (FAILED(source->SetCurrentMediaType(
            static_cast<DWORD>(MF_SOURCE_READER_FIRST_VIDEO_STREAM), nullptr, requested.Get())))
    {
        return false;
    }

    if (!ReadFormat())
    {
        return false;
    }

    PROPVARIANT duration;
    PropVariantInit(&duration);
    if (SUCCEEDED(source->GetPresentationAttribute(
            static_cast<DWORD>(MF_SOURCE_READER_MEDIASOURCE), MF_PD_DURATION, &duration)))
    {
        m_durationMs = duration.uhVal.QuadPart / 10000ULL;
    }
    PropVariantClear(&duration);
    return true;
}

// Reads frame size, stride and visible area of the current output type.
// Called at start and whenever the decoder renegotiates the format.
bool VideoPlayer::ReadFormat()
{
    ComPtr<IMFMediaType> actual;
    if (FAILED(m_reader->reader->GetCurrentMediaType(
            static_cast<DWORD>(MF_SOURCE_READER_FIRST_VIDEO_STREAM), actual.GetAddressOf())))
    {
        return false;
    }

    UINT32 frameWidth = 0;
    UINT32 frameHeight = 0;
    if (FAILED(MFGetAttributeSize(actual.Get(), MF_MT_FRAME_SIZE, &frameWidth, &frameHeight))
        || frameWidth == 0 || frameHeight == 0 || frameWidth > 8192 || frameHeight > 8192)
    {
        return false;
    }
    m_reader->frameWidth = frameWidth;
    m_reader->frameHeight = frameHeight;

    UINT32 stride = 0;
    m_reader->stride = SUCCEEDED(actual->GetUINT32(MF_MT_DEFAULT_STRIDE, &stride))
        ? static_cast<LONG>(stride)
        : static_cast<LONG>(frameWidth * 4);

    // Decoders pad heights to multiples of 16 (1080 -> 1088); the minimum
    // display aperture is the visible picture.
    m_cropX = 0;
    m_cropY = 0;
    m_width = frameWidth;
    m_height = frameHeight;
    MFVideoArea area{};
    if (SUCCEEDED(actual->GetBlob(MF_MT_MINIMUM_DISPLAY_APERTURE,
                                  reinterpret_cast<UINT8*>(&area), sizeof(area), nullptr)))
    {
        const LONG x = area.OffsetX.value;
        const LONG y = area.OffsetY.value;
        if (x >= 0 && y >= 0 && area.Area.cx > 0 && area.Area.cy > 0
            && static_cast<UINT32>(x + area.Area.cx) <= frameWidth
            && static_cast<UINT32>(y + area.Area.cy) <= frameHeight)
        {
            m_cropX = static_cast<UINT>(x);
            m_cropY = static_cast<UINT>(y);
            m_width = static_cast<UINT>(area.Area.cx);
            m_height = static_cast<UINT>(area.Area.cy);
        }
    }
    return true;
}

bool VideoPlayer::WaitUntil(ULONGLONG deadline)
{
    // Sleep until the frame is due; returns false when stopping, pausing or
    // restarting interrupts the wait.
    std::unique_lock<std::mutex> lock(m_mutex);
    while (!m_stop && m_playing && !m_restart)
    {
        const ULONGLONG now = GetTickCount64();
        if (now >= deadline)
        {
            return true;
        }
        m_wake.wait_for(lock, std::chrono::milliseconds(std::min<ULONGLONG>(deadline - now, 50)));
    }
    return false;
}

void VideoPlayer::ThreadMain()
{
    const HRESULT com = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
    const HRESULT mf = MFStartup(MF_VERSION, MFSTARTUP_LITE);

    const bool ok = SUCCEEDED(mf) && Initialize();
    {
        std::lock_guard<std::mutex> lock(m_mutex);
        m_opened = ok;
        m_initDone = true;
    }
    m_wake.notify_all();

    ULONGLONG clockStart = 0;      // tick at which timestamp `baseTime` is due
    LONGLONG baseTime = -1;        // first timestamp after a (re)start, 100 ns
    ULONGLONG pausedAt = 0;
    std::vector<BYTE> pixels;

    while (ok)
    {
        {
            std::unique_lock<std::mutex> lock(m_mutex);
            if (!m_playing && !m_stop)
            {
                pausedAt = GetTickCount64();
                m_wake.wait(lock, [this] { return m_playing || m_stop; });
                // Resume where we were: shift the clock by the pause length.
                if (clockStart != 0)
                {
                    clockStart += GetTickCount64() - pausedAt;
                }
            }
            if (m_stop)
            {
                break;
            }
            if (m_restart)
            {
                m_restart = false;
                lock.unlock();
                PROPVARIANT position;
                InitPropVariantFromInt64(0, &position);
                m_reader->reader->SetCurrentPosition(GUID_NULL, position);
                PropVariantClear(&position);
                baseTime = -1;
            }
        }

        DWORD streamIndex = 0;
        DWORD flags = 0;
        LONGLONG timestamp = 0;
        ComPtr<IMFSample> sample;
        const HRESULT hr = m_reader->reader->ReadSample(
            static_cast<DWORD>(MF_SOURCE_READER_FIRST_VIDEO_STREAM), 0,
            &streamIndex, &flags, &timestamp, sample.GetAddressOf());
        if (FAILED(hr) || (flags & MF_SOURCE_READERF_ERROR))
        {
            break;
        }
        if (flags & MF_SOURCE_READERF_ENDOFSTREAM)
        {
            // Loop the video until the slide changes.
            PROPVARIANT position;
            InitPropVariantFromInt64(0, &position);
            m_reader->reader->SetCurrentPosition(GUID_NULL, position);
            PropVariantClear(&position);
            baseTime = -1;
            continue;
        }
        if ((flags & MF_SOURCE_READERF_CURRENTMEDIATYPECHANGED) && !ReadFormat())
        {
            break;
        }
        if (!sample)
        {
            continue;
        }

        if (baseTime < 0)
        {
            baseTime = timestamp;
            clockStart = GetTickCount64();
        }
        const LONGLONG elapsed = std::max<LONGLONG>(0, timestamp - baseTime) / 10000;
        if (!WaitUntil(clockStart + static_cast<ULONGLONG>(elapsed)))
        {
            continue;
        }

        ComPtr<IMFMediaBuffer> buffer;
        if (FAILED(sample->ConvertToContiguousBuffer(buffer.GetAddressOf())))
        {
            continue;
        }

        BYTE* scan0 = nullptr;
        LONG pitch = 0;
        ComPtr<IMF2DBuffer> buffer2d;
        BYTE* locked = nullptr;
        DWORD length = 0;
        bool locked2d = false;
        if (SUCCEEDED(buffer.As(&buffer2d)) && SUCCEEDED(buffer2d->Lock2D(&scan0, &pitch)))
        {
            locked2d = true;
        }
        else if (SUCCEEDED(buffer->Lock(&locked, nullptr, &length)))
        {
            pitch = m_reader->stride;
            scan0 = pitch < 0
                ? locked + static_cast<std::size_t>(-pitch) * (m_reader->frameHeight - 1)
                : locked;
            if (static_cast<std::uint64_t>(std::abs(pitch)) * m_reader->frameHeight > length
                || static_cast<std::uint64_t>(std::abs(pitch)) < m_reader->frameWidth * 4ULL)
            {
                buffer->Unlock();
                continue;
            }
        }
        else
        {
            continue;
        }

        const std::size_t rowBytes = static_cast<std::size_t>(m_width) * 4;
        pixels.resize(rowBytes * m_height);
        for (UINT row = 0; row < m_height; ++row)
        {
            const BYTE* source = scan0
                + static_cast<std::ptrdiff_t>(pitch) * static_cast<std::ptrdiff_t>(row + m_cropY)
                + static_cast<std::ptrdiff_t>(m_cropX) * 4;
            std::memcpy(pixels.data() + rowBytes * row, source, rowBytes);
        }

        if (locked2d)
        {
            buffer2d->Unlock2D();
        }
        else
        {
            buffer->Unlock();
        }

        {
            std::lock_guard<std::mutex> lock(m_mutex);
            m_frame.swap(pixels);
            m_frameWidth = m_width;
            m_frameHeight = m_height;
            ++m_frameId;
        }
    }

    if (m_reader)
    {
        delete m_reader;
        m_reader = nullptr;
    }
    if (SUCCEEDED(mf))
    {
        MFShutdown();
    }
    if (SUCCEEDED(com))
    {
        CoUninitialize();
    }

    std::lock_guard<std::mutex> lock(m_mutex);
    m_initDone = true;
}
