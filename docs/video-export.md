# Video Export: Sizes, Formats and Sound

This file lists the export and publish sizes in the video tab, the file types
and sound settings of **Save As...**, and the sources behind the numbers.

## 1. Export and Publish sizes

The **Export...** window offers these sizes. The **Publish...** window offers
the same sizes by platform name, opens the upload page, and shows the note for
that platform.

| Platform | Size | Ratio | The source says |
| --- | --- | --- | --- |
| YouTube | 1920 x 1080 | 16:9 | Up to 12 hours or 256 GB. H.264, AAC 48 kHz stereo. |
| YouTube Shorts | 1080 x 1920 | 9:16 | Up to 3 minutes. |
| TikTok | 1080 x 1920 | 9:16 | MP4 with H.264 is safest. App uploads have no published limit. |
| Instagram Reels | 1080 x 1920 | 9:16 | Up to 25 Mbps, AAC 48 kHz, 300 MB. |
| Instagram Post | 1080 x 1350 | 4:5 | A single video post now shows as a Reel. |
| X (Twitter) | 1280 x 720 | 16:9 | 30 or 60 fps, about 5 Mbps. Portrait is 720 x 1280. |
| Facebook Reels | 1080 x 1920 | 9:16 | 24 to 60 fps, AAC stereo, 44.1 or 48 kHz. |
| LinkedIn | 1920 x 1080 | 16:9 | 256 x 144 to 4096 x 2304, up to 15 minutes, under 5 GB. |
| Vimeo | 1920 x 1080 | 16:9 | 10 to 20 Mbps, AAC 320 kbps 48 kHz. |
| Pinterest | 1080 x 1920 | 9:16 | 4 seconds to 5 minutes. |
| Flat cinema | 1920 x 1038 | 1.85:1 | The flat DCP frame. |
| Scope cinema | 1920 x 804 | 2.39:1 | The scope DCP frame. |

A 4K YouTube size (3840 x 2160) and a 1440p size (2560 x 1440) are in the
**Export...** list too.

Sources:

- YouTube encoding and bitrates: https://support.google.com/youtube/answer/1722171
- YouTube upload limits: https://support.google.com/youtube/answer/71673
- YouTube Shorts: https://support.google.com/youtube/answer/15424877
- TikTok posting API limits: https://developers.tiktok.com/docs/en/content-posting-api-media-transfer-guide
- Instagram media specs: https://developers.facebook.com/docs/instagram-api/reference/ig-user/media
- Facebook Reels: https://www.facebook.com/business/help/1197310377458196
- X media best practices: https://docs.x.com/x-api/media/quickstart/best-practices
- LinkedIn video: https://www.linkedin.com/help/linkedin/answer/a7174587
- Vimeo compression: https://help.vimeo.com/hc/en-us/articles/12426043233169-Video-and-audio-compression-guidelines
- Pinterest video Pins: https://help.pinterest.com/en/article/review-pin-specs

Two facts worth keeping in mind:

- **YouTube publishes no loudness target.** -14 LUFS is the level that Spotify
  and many social apps play at. Do not call -14 LUFS a YouTube rule.
- **A tall file is not always the answer.** X asks for 720 x 1280, not
  1080 x 1920, because 1080p playback needs a paid account.

## 2. Save As...

**Save As...** sits next to **Export...** and **Publish...** in the video tab,
and in **Video > Save As (Any Format)...** (Ctrl+Alt+S).

### File type

| File type | Good for |
| --- | --- |
| MP4 | Almost every player, phone and platform |
| MOV | Apple tools and editing software |
| MKV | An open box that holds any codec |
| WebM | The web and small files |
| AVI | Old players and tools |
| TS | A broadcast stream |

### Picture codec

| Codec | Note |
| --- | --- |
| H.264 | Plays everywhere. The safe choice. |
| H.265 / HEVC | About half the size at the same look. Slower to encode. |
| VP9 | Free and open. Good for WebM. |
| AV1 | The newest and smallest. Slow to encode. |
| ProRes 422 | An editing master, 10 bit. Large files. |
| MPEG-4 | Old players only. |
| MJPEG | Every frame is a picture. Large, and easy to cut. |

The window greys nothing out but marks a codec that your ffmpeg does not have.

### Quality

Master (best picture, largest file), High, Balanced, Small, Smallest. The
quality sets the encoder value (CRF 14 to 32) and the encoder speed.

### Size, ratio and pixel scale

- A size preset sets the width and the height: 1080p, 1440p, 4K, vertical,
  4:5, 1:1, X portrait, flat and scope cinema, 4:3, and a small test size.
- A ratio sets the height from the width, to the nearest even number.
- A pixel scale of 0.5x, 1x, 1.5x or 2x multiplies the pixels. 1080 x 1920 at
  2x is 2160 x 3840.
- The window shows the final picture size before you save.

### Frame rate

Project rate, 23.976, 24, 25, 29.97, 30, 50, 59.94 or 60.

### Sound

- On or off.
- Codec: AAC, MP3, Opus, PCM 16 bit, FLAC, AC-3.
- Rate: 32, 44.1, 48 or 96 kHz.
- Channels: stereo or mono.
- Bitrate: 96 to 320 kbps.
- Loudness: leave it, -14 LUFS (Spotify and most social), -16 LUFS (podcast),
  -23 LUFS (EBU, Europe TV), -24 LKFS (ATSC, US TV).

### Extras

- **Fast start** so the file plays before it is fully loaded.
- **Also write 9:16 and 1:1 copies** beside the file.
- **Also write a poster picture (PNG)** at 1280 x 720.
- **Open the folder after the save.**
- **Keep these settings in the project** so the next save starts there.

## 3. How the save works

1. The app renders the picture frame by frame into a temporary file.
2. It mixes the sound: the clip sound, the music bed and every audio row.
3. One last ffmpeg pass writes the file with the codec, quality, frame rate,
   sound settings and loudness you chose.

If ffmpeg is missing, the save cannot do the last pass. Install
`imageio-ffmpeg` or put ffmpeg on the PATH.
