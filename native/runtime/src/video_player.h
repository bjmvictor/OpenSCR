#pragma once

// Embedded video playback for OpenSCR slides.
//
// A VideoPlayer decodes one video (stored in the .scr resources) on its own
// thread with the Media Foundation Source Reader, converting frames to
// 32-bit BGRX. The UI thread only copies the most recent frame into a
// Direct2D bitmap, so the existing slideshow, transitions and text overlays
// work on top of videos unchanged. Audio is never decoded: screen savers
// are silent.

#include <windows.h>

#include <condition_variable>
#include <cstdint>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

class VideoPlayer
{
public:
    VideoPlayer() = default;
    ~VideoPlayer();

    VideoPlayer(const VideoPlayer&) = delete;
    VideoPlayer& operator=(const VideoPlayer&) = delete;

    // data must stay valid for the lifetime of the player (resource memory).
    // extensionHint (e.g. L".mp4") helps Media Foundation pick the parser.
    bool Open(const BYTE* data, DWORD size, const std::wstring& extensionHint);

    // Start playing; restart rewinds to the first frame.
    void Play(bool restart);
    void Pause();

    // Copy the newest frame if it changed since lastFrameId. The size can
    // change during playback (decoders may renegotiate the format).
    bool TakeFrame(std::vector<BYTE>& pixels, UINT& width, UINT& height,
                   std::uint64_t& lastFrameId);

    ULONGLONG DurationMs() const { return m_durationMs; }
    bool IsOpen() const { return m_opened; }

private:
    void ThreadMain();
    bool Initialize();
    bool WaitUntil(ULONGLONG deadline);
    bool ReadFormat();

    const BYTE* m_data = nullptr;
    DWORD m_size = 0;
    std::wstring m_extension;

    // Visible picture of the current format; used by the worker only.
    UINT m_width = 0;
    UINT m_height = 0;
    UINT m_cropX = 0;
    UINT m_cropY = 0;
    ULONGLONG m_durationMs = 0;
    bool m_opened = false;

    std::thread m_thread;
    std::mutex m_mutex;
    std::condition_variable m_wake;
    bool m_initDone = false;
    bool m_stop = false;
    bool m_playing = false;
    bool m_restart = false;

    std::vector<BYTE> m_frame;
    UINT m_frameWidth = 0;
    UINT m_frameHeight = 0;
    std::uint64_t m_frameId = 0;

    // Opaque Media Foundation objects owned by the worker thread.
    struct Reader;
    Reader* m_reader = nullptr;
};
