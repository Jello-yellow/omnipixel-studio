# OmniPixel Studio 1.4.0

This release turns the editors into a content creator studio. The picture, 3D
and sound tabs stay as they were, and a new video tab joins them.

## The video studio

- **Mode > Video Mode** opens a new, empty video tab at once. It does not ask
  for a file first. Use **Add Video...** to put a clip on the timeline.
- One video track, one picture-in-picture track and one text track.
- **Add PIP...** puts a picture or video in a small box. **Send to PIP** and
  **Send to Main** move a clip between the tracks.
- Drag clips on the timeline. **Split** cuts a clip in two.
- **Fade from black** and **Dissolve** transitions, with a length in frames.
- Trim the start and the length, set opacity, size and sound level.
- Add a still picture as a 4 second clip.
- Captions: bottom captions, centre titles and lower thirds. Import and export
  SRT. The words are burned into the exported picture.
- **Auto Transcribe** makes captions with `faster-whisper` or
  `openai-whisper` when one of them is installed.
- Clip sound, a music bed at a chosen level, and auto ducking under the voice.
  **Play** plays the same mix through the speakers as the export writes.
- **Record...** opens one window for the screen or the webcam. The window
  checks screens, cameras and microphones each time it opens, and **Scan
  Again** checks them while it is open. Pick all screens or one screen, then
  full screen or a dragged area. Set the frame rate, output height, mouse
  pointer, quality, countdown and length, or stop by hand with the red bar.
  Pick a microphone for a voice-over, and Stereo Mix for computer sound when
  the driver offers it. The webcam page has the camera, capture size and
  mirror. The take goes on the timeline when it ends.
- Export presets for YouTube, Shorts / Reels / TikTok, square and 4:5 posts.
  One tick also writes 9:16 and 1:1 copies.
- **Save Thumbnail** writes a 1280 x 720 picture with the title and handle.
- **Publish** exports for a platform and opens its upload page. The app does
  not sign in to an account and does not upload for you.
- **Save Video Project** writes an `.omvp` file with clips, captions,
  transitions and the music path.

## Brand and templates

- **File > Brand Kit** keeps the studio name, handle, two colours, font and
  logo in `~/.omnipixel_brand.json`.
- **File > Template Studio** makes a new picture tab in a platform size, with
  five templates: Bold Title, Thumbnail Punch, Lower Third, Quote Card and End
  Screen. Every text line stays editable.
- **File > Export Social Pack** writes 16:9, 9:16, 1:1 and a thumbnail JPEG
  from the open picture.

## Sound for creators

- **Measure Loudness** shows the level in LUFS.
- **Normalize** brings the sound to about -14 LUFS and limits the peak.
- **Music Bed** loops a music file under the voice and ducks it while the
  voice is loud.
- **Mix Tracks** mixes several sounds with a level for each one and opens the
  result in a new tab.
- Save 16-bit or 24-bit WAV. Pick 128, 192, 256 or 320 kb/s for MP3, OGG and
  M4A.
- Stereo takes stay stereo. The import keeps 24-bit sound.

## Studio tools

- **Help > Search Tools...** (Ctrl+Shift+F) searches every menu command and
  toolbar or panel button. Choose a result and press **Open** or Enter.
- **File > Media Bin** lists pictures, sounds, videos and projects.
- Drag and drop up to eight files on the window.
- **File > Version History** keeps the last 40 saved `.omp` and `.omvp`
  copies of each project.
- **Tools > Plugins** runs a Python file from `~/.omnipixel_plugins` with a
  `run(studio)` or `main(studio)` function. This is not a VST3 or Photoshop
  plugin host.

## Known limits

- The preview plays the same clip sound and music as the export. The first
  Play can wait while ffmpeg mixes the sound.
- The preview is a smaller proxy of the export. A long video stays quick to
  scrub.
- Publish opens the upload page. It does not upload for you.
- Transitions are fade and dissolve only.
- Auto Transcribe needs an optional speech model and an internet connection on
  the first run.
- Computer sound needs a Stereo Mix device from Windows and the sound driver.
  If Windows does not offer one, record a microphone instead.
- A one-screen take puts the stop bar on a free screen when another screen is
  available. An All screens take has no free screen, so keep the bar in a corner.

## Tests

The suite passed **276 of 276 checks**:
`QT_QPA_PLATFORM=offscreen python tests/test_editor.py < /dev/null`.

The suite covers the existing editors, the one Record window and its scan
button, the Add Video button, the preview sound control, the command search,
the screen and webcam commands, and the menu wiring. Separate offscreen checks covered the video
timebase, the PIP track, captions, `.omvp` round trip, a 24 fps source in a 30
fps project, and an MP4 with sound. Real captures passed for the primary, 4K
and left screens, a custom area, the webcam, a microphone and two mixed audio
devices; fixed and manual stops added clips to the timeline. A real 2 second
clip played through the preview sound path.
