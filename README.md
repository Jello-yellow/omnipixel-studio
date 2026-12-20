# OmniPixel Studio

OmniPixel Studio is an open-source studio for pictures, video, 3D objects and
sound. The editors share one window, and each open project has its own tab.

- **Image editor:** layers, masks, selections, brushes, filters and colour
  tools.
- **Create tools:** a layout studio with SVG and text frames, screen mockups,
  comics, pixel art, sprite sheets, tile sets, craft charts, pattern rules
  and a font maker.
- **Video studio:** a clip timeline, captions, transitions and platform
  export.
- **3D tab:** a window laid out after FreeCAD, with nine SolidWorks tool rows
  and an exact solid from FreeCAD.
- **Audio editor:** a wave view, edits, effects and export.

This is version **1.5.2**, for 64-bit Windows.

![The image editor with a photo open](docs/screenshot.png)

*The image editor. The tools are on the left, the brush settings sit below
them, and the layers and colour controls are on the right.*

## Contents

1. [What is new in 1.5.2](#what-is-new-in-152)
2. [Download for Windows](#download-for-windows)
3. [Create: the studios](#create-the-studios)
4. [The image editor](#the-image-editor)
5. [The video studio](#the-video-studio)
6. [The 3D tab](#the-3d-tab)
7. [3D creation tools](#3d-creation-tools)
8. [The audio editor](#the-audio-editor)
9. [Music studio](#music-studio)
10. [Sessions and publishing](#sessions-and-publishing)
11. [Animation and keyframes](#animation-and-keyframes)
12. [Templates, brand and social pack](#templates-brand-and-social-pack)
13. [Creator studio](#creator-studio)
14. [Media bin, versions and plugins](#media-bin-versions-and-plugins)
15. [Updates](#updates)
16. [Community](#community)
17. [Run from source](#run-from-source)
18. [Graphics card](#graphics-card)
19. [Build for Windows](#build-for-windows)
20. [Speed](#speed)
21. [Tests](#tests)
22. [Where the app keeps its files](#where-the-app-keeps-its-files)

## What is new in 1.5.2

- **QR Code and Barcode Maker.** **File > Create > QR Code and Barcode
  Maker...** makes a QR code from a link or from text, from 256 x 256 to
  2048 x 2048 px, with the error correction level and the colour of the code
  and the background. It also makes EAN-13, EAN-8, UPC-A, Code 128 and
  Code 39 barcodes, with a width, a bar height, colours and the number or
  text under the bars. EAN and UPC numbers may go in without the check digit,
  and the maker adds it. The code opens in a new picture tab.
- **Music Score.** The Music Studio has a **Music Score** tab at the right of
  the track tabs. It shows the notes on a staff, with one row for each track,
  bar lines, note lengths, sharps, ledger lines and a percussion line for the
  drums. The **SCORE SETUP** box sets the title, composer, time signature,
  bars per row, clef, transpose, key signature, bar numbers and note names.
  **Save PNG...** writes a picture, **Save PDF...** writes an A4 PDF with as
  many pages as the score needs, and **Save MusicXML...** writes a MusicXML
  file that **Import Notes...** reads back. See [Music
  studio](#music-studio) below.
- **Song maps and markers.** The Music Studio controls now sit in four boxes:
  **SONG**, **MIX & MASTER**, **SAMPLE & FILES** and **CHORDS & TOOLS**. A
  strip above the grid shows the bars and the tempo, meter, key and markers.
  **Tempo Map...**, **Meter Map...** and **Key Map...** change the tempo (with
  an optional ramp), the time signature and the key at any step or bar.
  **Markers...** names parts such as Intro, Verse or Chorus. Click the strip
  to jump to a step, drag a mark to move it, double-click to add or edit a
  mark, and use **Copy...**, **Undo** and **Reset**. **Metronome** plays a
  click on each beat during Play. The maps and markers are saved in the
  sample and in the MIDI file.
- **Tracks to Audio Editor.** The **Tracks to Audio Editor** button, at the
  bottom right of the Music Studio window, opens each Music Studio track as
  its own track in a new audio editor tab, named after the track and its
  sound. Edit each track, mix them down and save the mix.
- **Sound bank.** Each of the 106 pitched sounds and 13 drum kits maps to a
  real preset of the GeneralUser GS bank, with the level set close. The
  Orchestral and SFX kits use their own GM2 drum keys, the velocity curve
  follows the SoundFont 2 rule, and the built-in fallback synth has a recipe
  for every sound.
- **Channel edits.** In the audio editor, drag on the upper **L** lane or the
  lower **R** lane of a stereo track to select and edit only one channel.
  **Both**, **Left** and **Right** pick the channel. Delete on one channel
  clears only that channel and keeps the other channel and the timing.
- **Several tracks at once.** Drag up or down across track rows to highlight
  several tracks, then apply edits, trim, paste or insert silence over all of
  them at once. One **Undo** step restores all of them. The right-click menu
  has **Highlight Tracks** with **This Track Only** and **All Tracks**.
- **Speed.** **View > Speed and Memory** has a new **Maximum** preview size,
  and the preview caps grow with the CPU core count and RAM. Four compact
  card graphs skip the hue turn and the detail blurs when a picture does not
  use them, and automatic mode picks the card only when it costs less than
  the CPU steps. Video exports use up to one worker per CPU core.
- **Docs and source copy.** The `source` folder now includes
  `omp_create_codes.py` and the card graphs. The Read me and
  `docs/card-support.md` cover the new tools, the maps and the compact card
  graphs.

The full notes are in [docs/release-1.5.2.md](docs/release-1.5.2.md).

### What was new in 1.5.1

- **Keys for each tab.** The image, sound, video and 3D tabs each have their
  own keyboard shortcuts, with the same key for the same job on every tab.
  **Workstation > Keyboard Shortcuts...** (Ctrl+Alt+K) changes any key, saves
  the changes in `shortcuts.json` in the config folder, and puts the defaults
  back with Reset This Key, Reset Tab or Reset All.
- **Workstation menu on every tab.** The **Workstation** menu shows on the
  image, sound, video and 3D tabs and holds controls for the editor in use.
- **Creator Studio.** **Brand Kit > Channel Profiles...** keeps one profile for
  each channel, and **Switch Channel** makes one active. **File > Create >
  Creator Starters** makes a Short, a Reel, a long-form video, a podcast clip,
  a thumbnail or a carousel. The video tab has a **Safe zones** tick, a
  **Caption Styles** menu and a **Talking-Head Helpers** menu. The audio
  editor has **Clean Up Voice** and **Sound Effects...**.
- **Resume workspace.** Closing the app with tabs open keeps a snapshot. The
  next start opens those tabs again. **File > Reopen Tabs at Start** turns
  this on or off, and **File > Resume Last Workspace** opens them at any time.
- **Export limits and checklist.** The **Publish...** window shows each
  platform's size, aspect, length limit and bit rate, and warns when the
  video is too long or has the wrong shape. **Video > Publish Checklist...**
  checks the title, clips, captions, sound and length.

The 1.5.1 notes are in [docs/release-1.5.1.md](docs/release-1.5.1.md).

### What was new in 1.5.0

- **File > Create.** Ten tools now make a new thing: a layout page with real
  SVG text, a screen mockup with an HTML page, a comic page, pixel art with a
  grid, a sprite sheet, a tile set with a JSON manifest, a counted craft
  chart, a pattern from a rule, a TrueType font, and SVG pen paths.
- **3D creation.** **Texture Painter** bakes colour, normal and height maps.
  **Print Prep** slices a model to G-code with supports. **World Builder**
  puts objects on a ground plane and renders a picture.
- **Music Studio.** Up to eight tracks, 119 sounds in 12 families and 13
  drum kits, with a step grid, chords, swing, reverb and delay. Make the mix
  in a sound tab, and save it as WAV or MIDI.
- **Pixel grid.** **View > Pixel Grid** shows a line for every picture pixel
  when the view is big enough.
- **Bigger windows.** The program opens in fullscreen and fills the whole
  screen. **View > Full Screen** or **F11** leaves fullscreen and returns to
  a normal window. After you leave fullscreen, the window is up to
  1920 x 1080 and fits inside the screen edges. The Music Studio window opens
  at 1400 x 940 at most.

The 1.5.0 notes are in [docs/release-1.5.0.md](docs/release-1.5.0.md).

## Download for Windows

Get a file from the latest build, v1.5.2.

https://github.com/Jello-yellow/omnipixel-studio/releases/tag/v1.5.2

The builds carry the FreeCAD engine, so the files are large. The folder build
is about 3.2 GB on disk.

| File | Size | Use it for |
| --- | --- | --- |
| `OmniPixelStudio-Setup-1.5.2.exe` | 755 MB | The installer. It holds the FreeCAD engine. |
| `OmniPixelStudio-v1.5.2-win64.zip` | 1159 MB | The folder build, as a zip. |
| `OmniPixelStudio.exe` | 476 MB | One file, no install. |

### Easiest: the installer

https://github.com/Jello-yellow/omnipixel-studio/releases/download/v1.5.2/OmniPixelStudio-Setup-1.5.2.exe

1. Download the Setup file.
2. Run it. It installs for your user account, so it needs no admin rights.
3. Start the app from the desktop shortcut or the Start menu.

The installer adds an uninstaller to the Start menu. It holds the FreeCAD
engine, so **Exact Solid** and **Open in FreeCAD** work with no other install.
Keep about 3 GB free.

### One file, no install

https://github.com/Jello-yellow/omnipixel-studio/releases/download/v1.5.2/OmniPixelStudio.exe

1. Download the single exe.
2. Double-click it.

It unpacks itself at each start, so the window takes longer to show. **Exact
Solid** in this file needs FreeCAD installed on the PC.

### Folder build

https://github.com/Jello-yellow/omnipixel-studio/releases/download/v1.5.2/OmniPixelStudio-v1.5.2-win64.zip

1. Unpack the zip.
2. Run `OmniPixelStudio.exe` from the `OmniPixelStudio` folder.

Keep the `_internal` folder beside the exe. The app needs it. The `freecad`
folder gives the 3D tab its **Exact Solid** and **Open in FreeCAD** buttons.

## Create: the studios

**File > Create** holds the tools that make something new. Each tool has its
own window, and its result opens in a normal tab that you can save or edit.

- **Layout and Vector Studio.** An A4 portrait page (1240 x 1754 px) by
  default, with a kicker, a title, a subtitle, a paragraph, a footer and a
  handle. Seven sizes from A4 to an 18 x 24 inch poster, a margin, an accent
  colour, and a picture on the top or the bottom half. **Editable text
  layers** puts the words in a `Copy` group, and **Also save a vector SVG
  file** writes the page as rectangles and real `<text>` elements for a sign
  cutter or a designer.
- **Mockup Studio.** Puts the open picture on a laptop, a phone, a browser
  window, a wall poster, a business card or an app screen. The app screen has
  an app bar, a picture, two buttons and a bottom bar. For that frame only,
  the web page box saves a matching HTML page with the picture inside it.
- **Comic and Storyboard.** One to six rows and one to six columns of panels,
  with gutters, panel lines, a caption and a speech bubble. Five page sizes:
  A4, US Letter, square, a 16:9 storyboard and a 1 x 4 strip.
- **Pixel Art Studio.** Makes a small pixel canvas from a picture, or an empty
  one from 4 to 512 pixels. Six palettes: PICO-8, Game Boy, Game Boy Pocket,
  NES, 1-bit and CGA, or keep the picture colours. It has dithering, a pixel
  grid, and a zoom that shows the pixels.
- **Sprite Sheet from Layers.** Every visible layer becomes one frame in a
  grid. Set the cell size, the number of columns and the frame numbers.
- **Tile Set from Picture.** Cuts the picture into equal tiles and writes
  `tileset.png`, `tileset.json` with the grid and every tile box, and one PNG
  for each tile.
- **Pattern Maker.** A chart for cross-stitch, knitting, perler beads or
  diamond painting. It snaps the colours to DMC threads, prints a symbol in
  every stitch, and lists the thread number and the count of each colour. The
  legend can also be saved as a text file.
- **Pattern Lab.** Ten pattern rules from a seed: Truchet tiles, waves, rings,
  diagonal stripes, checker, dots, maze, clouds, concentric arcs and scales.
  The same seed makes the same picture again. The result goes in a new tab or
  a new layer.
- **Font Maker.** Draws a 5 x 7 letter shape for each character, with a letter
  width, and saves a real TrueType font (`.ttf`). Windows, Word, Photoshop and
  browsers read it. The lowercase letters use the capital shape.
- **QR Code and Barcode Maker.** Makes a QR code from a link or text.
  Pick the size from 256 x 256 to 2048 x 2048 px, the error correction
  level, and the colour of the code and the background. It also makes
  EAN-13, EAN-8, UPC-A, Code 128 and Code 39 barcodes, with a width, a bar
  height, colours and the number or text under the bars. The result opens
  in a new picture tab. EAN and UPC numbers may go in without the check
  digit, and the maker adds it.
- **Export Pen Paths as SVG.** The Pen tool made paths but saved only pixels.
  This writes every path as a cubic curve in an SVG file.

## The image editor

- **Video studio.** **Mode > Video Mode** opens an empty video tab at once. It
  does not ask for a file first. The tab has a clip timeline, a
  picture-in-picture track, captions and platform export.
- **Captions.** Add a bottom caption, a centre title or a lower third. Import
  and export SRT, burn the words into the video, or make them from the sound
  with Whisper when it is installed.
- **Brand and templates.** The **Brand Kit: On** (or **Brand Kit: Off**) menu
  at the top, right of **Help**, shows the state of the brand kit. Its items
  turn the kit on and off (**Use Brand Kit**), change the colours, font, logo
  and handle (**Edit Brand Kit...**), make a thumbnail, a short, a square
  post or a lower third (**Template Studio...**), and write 16:9, 9:16, 1:1
  and a thumbnail in one go (**Export Social Pack...**).
- **Sound for creators.** Normalize to about -14 LUFS, put music under a voice
  with auto ducking, mix several sounds, and save a 24-bit WAV.
- **Shared media.** **File > Media Bin** lists the pictures, sounds and videos
  used in the studio. Files can also be dropped on the window.
- **Versions and plugins.** **File > Version History** brings back an older
  saved copy. **Tools > Plugins** runs small Python add-ons.
- **Adjustment layers.** Curves, Levels and Hue / Saturation sit above the
  picture as live layers. They change the layers under them and add no pixels
  of their own. Double-click one in the list to change it.
- **Curves.** A master curve and one curve for each colour, drawn in a graph
  you drag points on, with four presets.
- **Keyframe timeline.** **Mode > Animation > Keyframe Timeline** puts keys on
  the position, scale, rotation and opacity of a layer, with a playhead,
  playback and **Make Frames** for export.
- **One timeline for each tab.** Keys stay with the project that made them, and
  a new tab or a new canvas starts with an empty timeline.
- **Microphone recording.** **Record...** in the audio editor takes sound from
  the microphone and puts it at the playhead. The builds carry the
  `sounddevice` package.
- **The tabs.** **File > New Canvas** opens the picture in its own tab, every
  tab has a name of its own, and the tab style is applied, because the tabs
  were easy to miss before.

The 1.4.0 notes stay in [docs/release-1.4.0.md](docs/release-1.4.0.md).
The 1.3.0 notes stay in [docs/release-1.3.0.md](docs/release-1.3.0.md).

## The image editor

The image editor opens a new 1280 x 800 canvas at start, or a photo from
**File > Open Image / RAW**. It keeps full-resolution layers and shows a fast
preview while you work. The window size sets the preview size; **View >
Speed and Memory** changes it.

### Tools

There are 28 tools. A key in brackets is a shortcut.

| Group | Tools |
| --- | --- |
| Select | Move (V), Rectangular Marquee (M), Elliptical Marquee (Shift+M), Lasso (L), Magic Wand (W) |
| Path | Pen (P), Freeform Pen (Shift+P), Path Select (A) |
| Crop | Crop (C) |
| Paint | Brush (B), Eraser (E), Magic Eraser (Shift+E), Paint Bucket (G), Gradient (Shift+G), Line (N), Rectangle (U), Text (T) |
| Retouch | Clone Stamp (S), Healing Brush (J), Smudge, Blur, Sharpen, Dodge (O), Burn (Shift+O), Sponge |
| Colour | Eyedropper (I) |
| View | Zoom (Z), Hand (H) |

The brush has 11 presets, from Pencil 3 to Watercolor 90. Set the size, feather,
hardness, opacity, spacing, scatter and roundness, and pick a paint mode. The
Hardness slider shows only for the tools that use it: brush, eraser, clone,
heal, smudge, blur, sharpen, dodge, burn and sponge.

A brush stroke, a filter and an adjustment all go into the undo history. Use
**Ctrl+Z** and **Ctrl+Shift+Z**.

### Layers

The layer list has **26 blend modes**, from Normal and Multiply to Luminosity.
Each layer has its own opacity, visibility eye and lock. You can also:

- Put layers in groups, with a group opacity and a group blend mode.
- Add a layer mask from a selection, apply it or remove it.
- Clip one layer to the layer below.
- Add a solid colour layer, a text layer, or layer effects.
- Add a live **adjustment layer**: Curves, Levels or Hue / Saturation. It
  changes the layers under it and the pixels stay as they are. Double-click
  it in the list to change it, or use **Layer > Edit Adjustment**.
- Duplicate, move, merge down and flatten.
- Export every layer to a PSD file with **File > Export Layers as PSD**.

**Layer > Edit Text** changes the words of a text layer. **Edit > Free
Transform** scales, turns and skews the layer.

### Colour and tone

The right panel has sliders for exposure, contrast, highlights, shadows,
whites, blacks, gamma and clarity, with more on the **Color** and **Effects**
tabs. The **Image > Adjustments** menu adds:

- Auto Tone, Auto Contrast, Auto Color
- Brightness / Contrast, Hue / Saturation, Color Balance, Levels
- Curves, with a master curve and one curve for each colour, and four presets
- Posterize, Threshold
- Desaturate, Invert, Sepia

### Filters

| Group | Filters |
| --- | --- |
| Blur | Gaussian Blur, Box Blur, Motion Blur, Radial / Zoom Blur |
| Sharpen | Unsharp Mask, Sharpen, High Pass, Edge Enhance |
| Noise | Add Noise, Median, Reduce Noise, Film Grain |
| Distort | Ripple, Twirl, Pixelate / Mosaic |
| Stylize | Oil Paint, Cartoon, Pencil Sketch, Emboss, Find Edges, Soft Glow |
| Light | Vignette |

Most filters ask for an amount first. The filter works on the active layer, and **Ctrl+Z** takes it back.

### Selections

Make a selection with the marquee, the ellipse, the lasso or the magic wand.
Then feather it, grow it, fill it, stroke it, or cut it to a new layer with
**Ctrl+X**. **Select > Select Subject** finds the main subject. **Select >
Magic Cutout** and **Image > Remove Background** cut the background away.
**Edit > Content-Aware Fill** fills a hole with the pixels around it.

### Canvas and files

- **File > New Canvas** opens a new picture in its own tab, so the open
  picture stays as it is. The project tabs sit under the picture, and the **+**
  button starts another one.
- **Image > Image Size** and **Canvas Size** change the picture size.
- **Image Rotation** turns the canvas by 90, 180 or 270 degrees. The flip
  commands mirror the canvas or one layer.
- **Trim Transparent Edges** and **Crop to Selection** cut the canvas down.
- **View > Before / After Split** shows the original and the edited picture
  side by side.
- **Open Recent** lists the last files.
- **File > Save Project** writes an `.omp` project with every layer. **Open
  Project** reads it back.
- **Export As** writes PNG, JPEG, WebP, TIFF, BMP, PDF or ICO. A picture with
  clear pixels keeps them in PNG, WebP and TIFF.
- **Export Normal Map** and **Export Height Map** write a map for 3D work.
- **File > Image Converter** changes the file type of one picture.
- **File > Batch Process** runs one resize, filter, colour change and file
  type on many pictures at once.
- **Edit > Actions** records a set of edits and plays it again on another
  picture.

The app reads JPEG, PNG, WebP, TIFF, BMP, GIF and PSD. With the optional
`rawpy` package it also reads camera RAW files: CR2, CR3, NEF, ARW, DNG, RAF,
ORF and RW2.

## The video studio

**Mode > Video Mode** opens an empty video tab in one click, with no file
dialog first. **Add Video...** puts a clip on the timeline. Opening a video
file from the Media Bin or a drop also opens this tab.

- **Workstation:** the **Workstation** menu at the top of the window holds a
  **Film kind** box. It shows only on a video tab. It picks the kind of
  film. The first choice is **Normal mode**, the plain layout. After it come
  25 genres (Action, Comedy, Drama, Horror and so on) and 8 forms (Documentary,
  Music video, Ad, Trailer and so on). Each choice sets the frame size, the
  sound levels, the number of audio and PIP rows, the still-picture length and
  the first transition. It also draws a dashed cut guide on the timeline at the
  usual shot length. Each mode also names its sound rows (**HIT**, **SCARE**,
  **PLACE**, **BUTTON** and so on) so the timeline says what goes on each row,
  and it sets the style of new text: caption, title or lower third. The panel on
  the right shows the mode, its aim, its delivery facts (length, frame rate,
  sound level) and a **Check list** of steps you can tick. The ticks stay in the
  project. The mode also brings tools: **Target length** draws an amber line on
  the timeline and warns when the edit runs over it, **Make the Music Bed** asks
  the built-in sound maker for a cue that suits the mode (Epic for a trailer,
  Ambient for horror, House for a music video), **Add the Shot List** puts four
  starter shots on the TEXT row, and the forms that open on a title card get
  **Add the Title Card**. **Back to Normal mode** returns to the plain layout, the plain row
  names and the 16:9 1920 x 1080 frame. The menu item and its line hide on any
  tab that is not a video tab. The mode is saved in the project file.
- **Timeline:** rows from the top: **VIDEO**, one or more **AUDIO** rows, one
  or more **PIP** (picture-in-picture) rows, and **TEXT**. **Add Audio Row** and
  **Add PIP Row**   make as many rows as you need. **AUDIO** is the music bed;
  a click on any audio row picks its sound, or opens the linked sound tab
  when the row holds the sound of a video. Each row has its own level:
  **Music level** for the music bed, and **Audio row 2 level**, **Audio row 3
  level** and so on in the panel on the right. The level shows in % on the row.
  Every sound on an audio row shows its wave inside the clip.
  Drag a clip to move it, drag a PIP
  clip up or down to change its row, use **Split** to cut it, and set **Fade
  from black** or **Dissolve** with a length in frames.
- **Sound of a video:** when you add a video, the app takes the sound out of
  the file with ffmpeg and puts it on the first extra audio row (**AUDIO 2**),
  under the clip. The sound also opens in a linked audio tab next to the video
  tab. Change the sound in that tab (cut, trim, gain and the other tools) and
  the linked row follows at once: same length, same start under its clip, same
  sound in the mix and the export. A linked row plays the edited WAV, not the
  sound track of the source file. The tab stays linked to the video file:
  open the same video again, or click the linked row, and the app shows that
  tab instead of a second copy. **Video > Open Sound of the Video...** opens
  one at any time.
- **PIP:** **Add PIP...** puts a picture or a video in a small box over the
  main picture. **Send to PIP** and **Send to Main** move the selected clip
  between the two tracks. **Size** sets the box size.
- **Clips:** trim the start and the length, change opacity, size and sound
  level, and add a still picture as a clip.
- **Text:** captions at the bottom, titles in the centre, or lower thirds.
  Import and export SRT. **Auto Transcribe** uses `faster-whisper` or
  `openai-whisper` when one is installed, and says what to install when not.
- **Sound:** the clip sound, a music bed at a chosen level, and auto ducking
  that lowers the music while the voice is loud. **Play** plays the same mix
  through the speakers, and the export writes it to the file. The **Listen
  through** box picks the speakers or headphones for the preview. The list is
  read again each time a video tab opens, and the app keeps the chosen device.
- **Record:** **Record...** opens one window for the screen or the webcam.
  The window checks screens, cameras and microphones each time it opens;
  **Scan Again** checks them while it is open. Choose **All screens** or one
  screen, then full screen or a dragged area.
  Set the frame rate, output height, mouse pointer, quality, countdown and
  length, or stop by hand with the red bar. Pick a microphone for a voice-over;
  **Stereo Mix** adds computer sound when the sound driver offers it. For the
  webcam, pick the camera, capture size and mirror. A one-screen take puts the
  stop bar on another screen when one is free, so the picture stays clean. The
  take goes on the timeline when it ends.
- **Export:** the size list follows the platform pages: 1080p, 1440p and 4K
  YouTube, Shorts, TikTok, Reels and Stories, Instagram and Facebook feed (4:5),
  square, X landscape 1280 x 720 and portrait 720 x 1280, LinkedIn, Vimeo,
  Pinterest, and flat 1.85:1 and scope 2.39:1 for a film. A second pair of
  copies in 9:16 and 1:1 is one tick away. **Save Thumbnail** writes a
  1280 x 720 picture with the title and the handle.
- **Save As...:** sits next to **Export...** and **Publish...**, and in **Video >
  Save As (Any Format)...** (Ctrl+Alt+S). It saves to MP4, MOV, MKV, WebM, AVI
  or TS with H.264, H.265, VP9, AV1, ProRes, MPEG-4 or MJPEG. Pick a size preset
  or type your own width and height, set the ratio so the height follows the
  width, and scale the pixels by 0.5x, 1x, 1.5x or 2x. Set the frame rate, the
  sound codec (AAC, MP3, Opus, PCM, FLAC, AC-3), the sound rate, mono or stereo,
  the sound bitrate, and a loudness target (-14, -16, -23 or -24 LUFS/LKFS).
  Extras: fast start, 9:16 and 1:1 copies, a poster picture, open the folder,
  and keep the settings in the project. `docs/video-export.md` has the table and
  the sources.
- **Publish:** exports the file for a platform and opens its upload page in the
  browser, and shows the spec of that platform. The app does not sign in to an
  account and does not upload for you.
- **Projects:** **Save Video Project** writes an `.omvp` file with the clips,
  captions, transitions and the music path.
- **Preview:** the picture on screen is a smaller proxy of the export. A long
  video stays quick to scrub, and the exported file keeps the full size.

## The 3D tab

**Mode > 3D Object Editor** opens the 3D tab. The tab copies the FreeCAD
window: its menu bar, its toolbars in named groups, the model tree on the left,
the property tables below it, and a start page on an empty tab.

![The 3D tab after a click on XZ_Plane](docs/frame-3d.png)

*The 3D tab on a 3D document: FreeCAD menu bar, FreeCAD toolbar groups, and
`XZ_Plane` picked in the tree.*

![The start page of a new 3D tab](docs/start-page-3d.png)

*An empty 3D tab shows the start page, with a new file, recent files and six
examples.*

What the tab does:

- **Sketcher:** points, lines, circles and five constraints (fixed point,
  horizontal, vertical, distance, radius). A least-squares solver reports the
  degrees of freedom. **Pad** and **Pocket** extrude a closed sketch on the XY,
  XZ or YZ plane.
- **Shapes:** primitives, booleans, groups and assemblies. **Import STL / OBJ**
  and **Export STL / OBJ** move a mesh in and out.
- **Exact Solid:** sends the pads and pockets to FreeCAD, takes the exact STL
  back, and saves a STEP file.
- **Open in FreeCAD:** saves a real `.FCStd` document and starts FreeCAD on it.
- **SolidWorks rows:** nine workbenches with 185 tool buttons and one picture
  for each tool. Fifty tools work in the tab. The others hand the model to
  FreeCAD.
- **Engineering engines:** a drawing sheet with three views and a title block,
  sheet metal flanges and a flat pattern, weldment members and a cut list, a
  mold split with a core, a beam check and its first bending frequency, a pipe
  pressure drop and a box drag number, a 2.5D profile cut as G-code, and a PDM
  vault with revisions.
- **Surface bodies:** flat, extruded, revolved, offset and knitted surfaces,
  and `Thicken` to make a solid.

The simulation, flow and CAM windows print **estimate, not a solve**. Each one
offers a real FreeCAD solve as the next step. The engines write a report file
in `%USERPROFILE%\OmniPixel\engine reports`.

The tab copies the FreeCAD frame and its common tools. It is not a copy of the
FreeCAD program. [docs/3d-freecad-layout.md](docs/3d-freecad-layout.md) lists
what is the same, what is missing, and how each engine works.

## 3D creation tools

- **Texture Painter** (**Part Design > Texture Painter**) shows the model from
  the front and gives you a round brush. Pick a colour and a brush size, then
  drag on the model to paint a stroke. **Erase** takes paint away and **Clear
  paint** starts again. **Ctrl+Z** undoes the last stroke and **Ctrl+Y** puts
  it back. The base colour and a pattern (plain, checker, stripes, grid or
  noise) fill the parts you did not paint. **Bake the maps** writes a colour
  map, a normal map and a height map as PNG at 256 to 2048 px. The normal and
  height maps come from the model, and the colour map comes from your paint.
  The maps open in the image editor. Close the window and the paint stays on
  the 3D tab: open the painter again to keep painting with the same brush,
  colours and base, and save the project to keep the paint in the file. This
  is a front-view bake, not a UV unwrap.
- **Print Prep (Slicer)** (**Part Design > Print Prep**) cuts the model into a
  G-code plan for a filament printer. Set the layer height, infill, wall
  lines, nozzle, bed, speed, heat and simple support pillars. The plan has a
  home, heat and fan, relative extrusion, a wall and infill on each layer, and
  an end script. The window reports the layers, the filament weight and a time
  estimate.
- **World Builder** (**Part Design > World Builder**) puts houses, roofs,
  trees, towers or plain shapes on a ground plane. Set the sky, the ground,
  the sun and the camera, then **Make the Picture** renders it into a new tab.
  **Copy to the 3D Tab** puts the same objects on the 3D tab.

The slicer is a simple planner: there is no path preview, no retract and no
supports other than square pillars. Look at the file in a printer preview
before a print.

## The audio editor

**Mode > Audio Editor** opens an audio tab. Open a sound, or the sound track of
a video file, and edit it on the wave.

![The audio editor with a sound open](docs/audio-editor.png)

*The audio editor: transport and edits at the top, selection tools on the
left, effects on the right, and the wave in the middle.*

- **Tracks:** every track gets its own waveform row in the wave view, one
  above the other, with the name at the left of the row. A tab with one track
  keeps the old full-width wave. Click a row to work on that track. Right-click
  a track for the **Track: name** menu: **Rename Track...**, **Track
  Level...**, checkable **Mute Track** and **Solo Track**, **New Track**,
  **Add Files...**, **Duplicate Track**, **Remove Track**, **Move Track Up**,
  **Move Track Down**, **Mix Down** and **Export Stems...**. **Remove Track**
  asks before it takes a track away. The track keeps its level, mute and solo
  state in the name strip at the left of its row. The **TRACKS** buttons above
the wave give the same track commands. They fill one row when the panel is
wide, and move to the next row only when the row is full.
  Effects change only the active track. **Play** plays the tracks that are on.
  The **Listen through** box picks the speakers or headphones for playback.
  The list is read again each time an audio tab opens, and the app keeps the
  chosen device.
  **Mix Down** adds those tracks together as one new track, and **Export
  Stems...** writes one 24-bit WAV file for each track, named `01_Lead.wav`,
  `02_Bass.wav` and so on. **Save As** writes the mix. All tracks in a tab
  share one sample rate, and a file with another rate is stretched to it.
- **View:** time ruler, drag selection, playhead, wheel zoom, a level meter and
  a clip warning. A scroll bar under the wave moves the view along the sound.
- **Transport:** play, pause, stop, loop the selection, volume, and a **Speed**
  slider from 0.25x to 2x. The label beside it shows the speed.
- **Left and right channels:** on a stereo track, drag on the upper **L**
  lane of the wave to select and edit only the left channel, or on the lower
  **R** lane for only the right channel. Drag from one lane across the other,
  or press **Both** in the **EDIT** box, to edit both channels. The **Left**
  and **Right** buttons pick a channel without a drag. The picked lane is
  bright with a marked **L** or **R**, the other lane is dim, and only the
  picked   lanes of the active track get the highlight. Effects, gain, fades, silence, normalize,
  reverse, invert and delete change only the picked channel, and the status
  line says which channel changed. Delete on one channel clears that part of
  the channel and keeps the other channel and the timing. Edits that change
  the length or the channel count (trim, paste, insert silence, change speed,
  Downmix to Mono, Make Stereo) change the whole track.
- **Several tracks at once:** drag up or down across track rows to highlight
  more than one track. Each highlighted track shows the highlight on its
  picked lanes. Effects, gain, fades, silence, normalize, reverse, invert,
  delete, trim, paste and insert silence then change every highlighted track
  over the same time range. One **Undo** step restores all of them. The
  right-click menu has **Highlight Tracks** with **This Track Only** and
  **All Tracks**, and **Select All** highlights every track. A click on a
  track row highlights that track alone again.
- **Edit:** cut, copy, paste, delete, trim to selection, silence, normalize,
  reverse and invert phase. **Select the time** picks a length in seconds.
- **Right click the wave:** a menu that changes only the highlighted part. Drag
  to highlight part of the wave, right click it, then pick an edit or an
  effect. The menu is greyed out when nothing is highlighted. The same menu
  plays the highlight, zooms, and offers undo and redo.
- **Effects:** apply gain, fade in, fade out, low-pass, high-pass, bass,
  treble, noise gate, compressor, echo, reverb and change speed.
- **Record:** press **Record...** to take sound from the microphone. The take
  goes in at the playhead and replaces the selection. The builds carry the
  `sounddevice` package, which brings the PortAudio library with it.
- **More:** insert one second of silence, duplicate to mono, make stereo, undo
  and redo.
- **Files:** open MP3, WAV, FLAC, OGG, Opus, M4A, AAC, AIFF, WMA and the sound
  of MP4, MOV, MKV and WebM files with ffmpeg. **Open Sound** also reads the
  tracker modules MOD, XM and IT. **Save As** writes 16-bit, 24-bit or
  32-bit float WAV, MP3, FLAC, OGG, Opus, M4A (AAC or ALAC), AIFF, WMA, AC3,
  CAF and WavPack.   **Export Selection** writes only the selected part. The
  **Export quality** box sets the bit rate for the types that use one. When
  the tab has no sound, a click on the empty wave opens the **Open Sound**
  file box too.
- **Loudness:** **Measure Loudness** shows the level in LUFS, with the same
  meter as the Music Studio. **Normalize** brings the sound to about -14 LUFS
  and stops the peak from clipping.
- **Key and Tempo Match:** **Analyse Sound** finds the key, the tempo and the
  chord of each bar of the sound. Pick a target tempo and press **Stretch to
  Tempo** to change the speed and keep the pitch. Pick a target key and press
  **Pitch to Key** to move the sound to that key and keep the length. The key
  and the tempo came out right on all 12 samples of the Music Studio. The
  chord of each bar is a rough guess. Check the result by ear.
- **Music Bed:** puts a music file under the voice, loops it to the length of
  the sound, and ducks it while the voice is loud.
- **Mix Tracks:** mixes several sounds with a level for each one, and opens the
  result in a new audio tab.

Stereo takes stay stereo. The record window can save the take as 24-bit WAV.

The **&Audio** menu holds the same commands while an audio tab is open.

## Music studio

**Music Studio...** in the audio editor, left of **Play**, or **Audio >
Music Studio**, opens a step sequencer. It starts with four tracks, and
**Add Track** makes up to eight. The window opens tall and wide, up to
1400 x 940 pixels, and smaller on a small screen. The note grid is a full
piano roll: every MIDI note from 0 to 127 has a row, the octave control
scrolls to the octave you want, and the black keys are darker. The roll
widens to fill the window, so a wider window shows wider steps. Above the
track tabs, the controls sit in four boxes: **SONG** (tempo, bars, swing,
human feel, key and snap), **MIX & MASTER**, **SAMPLE & FILES**, and
**CHORDS & TOOLS**. Each box fills its row before it wraps, so the boxes
stay short and the grid gets most of the window.

Each track has a sound, an octave, a level, a stereo pan, a tone control,
a compressor, a reverb send, a delay send, a note length and a chord. The
sound list has 119 sounds in 12 families. The synth families are leads
(square, saw, pulse, sine, triangle, whistle and organ), basses (saw, sine,
square, sub, acid and pluck), keys and bells (electric piano, bell, music
box, marimba, harpsichord and celesta), pads and strings (warm, choir,
string ensemble, organ and glass), and plucks and guitars. The real
instrument families add pianos and organs (Grand Piano, Bright Grand Piano,
Tonewheel Organ, Pipe Organ, Accordion and more), orchestral sounds (Violin,
Viola, Cello, Double Bass, Trumpet, Trombone, French Horns, Flute, Clarinet,
Oboe, Saxophones and more), guitars and folk (Jazz Guitar, Banjo, Mandolin,
Sitar, Koto, Fiddle and more), synth and bass (Finger Bass, Slap Bass 1,
Synth Brass 1, Polysynth and more), voices and pads (Concert Choir, Synth
Voice, Crystal, Soundtrack and more), and mallets and bells (Vibraphone,
Glockenspiel, Xylophone, Dulcimer and Tinker Bell). There are 13 drum kits:
Noise drums, Acoustic kit, Electro kit, Hip hop kit, 808 kit, Room kit,
Power kit, Jazz kit, Brush kit, Orchestral kit, SFX kit, Standard 3 kit and
CM-64 kit. Each kit has eight pieces: kick, snare, closed hat, clap, open
hat, tom, rim and crash. The Orchestral and SFX kits use their own bank
keys for these pieces (see below).

Each sound plays real sampled notes from the GeneralUser GS sound bank that
comes with OmniPixel Studio, in `assets/soundfonts/GeneralUser-GS.sf2`. The
106 pitched sounds and the 13 drum kits each use a real preset of that bank
(a few related sounds share one, such as the sine lead and sub bass), so
when you pick a different sound, you hear a different instrument. Each note
follows the volume envelope of the bank: a piano, guitar or harp dies away
as it rings, while a string or pad holds its sound. Each sound also uses
the layers, filters, modulation envelopes, vibrato and tremolo of the bank,
so a layered lead, a filter sweep or a vibraphone tremolo sounds as it
should. The velocity curve follows the SoundFont 2 rule, so a softer note is
a little quieter and darker but never drops away. Each preset is set to a
close loudness, so no sound is far quieter or louder than the next one.
The **Organ pad** is the drawbar organ with a slow swell.

The drum kits use the General MIDI drum keys, except the two GM2 kits whose
notes mean something else. In the **Orchestral kit** the hi-hats are at keys
27 and 29 and the concert cymbal at 59. The **SFX kit** has no drum sounds,
so its eight pieces use the closest effects: door slam, slap, sticks,
applause, windchime, punch, square click and explosion. Some quiet GM2 kit
pieces get a level trim so they sit well next to the rest of the kit.

When you pick a sound in the Sound list, the studio plays a short riff of it
at once, so you hear the change. To find a sound, double-click the Sound list
and type part of the name. The bank is by S. Christian Collins and is
free to use under the GeneralUser GS License v2.0 (see
`assets/soundfonts/LICENSE.txt`). If the file is missing, the studio falls
back to its own synthesiser with a recipe for every one of the 106 sounds
and 13 kits, written after how the real instrument sounds: its strong
harmonics (odd harmonics for a clarinet, a bright buzz for brass, a strong
4th partial and tremolo for a vibraphone), its start and ring (a plucked
guitar dies away, a bowed string holds and has a slight vibrato, a piano has
a hammer click), and the breath or air of wind instruments. Each kit changes
the same eight drum parts, the way an 808, a brush kit and an orchestral
kit really differ.

Click or drag in the grid to draw notes, hold Shift to rub them out, and
change the tempo or the bar count. **Length** makes a new note last more
steps, and **Chord** adds the other notes of a chord: octave, power chord,
triad or seventh. **Swing** pushes every second step later, and **Human**
adds tiny changes in time and touch. **Snap new notes to the key** keeps the
notes in the chosen key and scale: major, minor, Dorian, Phrygian, Lydian,
Mixolydian, both pentatonic scales and the blues scale.

The music tools use the theory notes in `docs/music-theory.md`:

- **Key and mode.** The **Key** box picks C to B. The scale box picks the
  mode. **Snap new notes to the key** makes the piano roll snap to that
  scale.
- **Chords and loops.** **Chord loop** offers I V vi IV, vi IV I V, ii V I,
  I vi ii V, the 12-bar blues and i VI III VII in the key. **Add Loop**
  writes the loop into the chords track. The **Chord** buttons (I, ii, iii,
  IV, V, vi, vii°) put one chord of the key in the next free bar. The line
  **Chords as** names the chords with letters (C G Am F), numbers (1 5 6m 4)
  or Roman numerals (I V vi IV). Letters are the default. Edit > **Chord
  Names** changes the same choice. That menu item shows only while an audio
  tab is open. The line
  **Chords over the bars** shows the chord name of each bar.
- **Bass Lock** puts the root of each chord on the strong beats (beats 1
  and 3) of the bass track. **Walking Bass** writes quarter notes: root,
  third, fifth, then a scale note that steps to the next root.
- **Check Key** lists notes that are out of the key or that fight the chord
  on a strong beat. It can move them to the nearest chord tone. **Harmonise**
  adds smooth chords under the melody of the active track: the chord that
  fits each bar best, in the inversion that moves the least.
- **Swing feel** names three amounts: Straight, Light 55/45 and Triplet
  66/33.
- **Drum style** with **Fill Drums** writes a whole pattern into the drum
  track: Four on the floor, Backbeat, One-drop (reggae), Boom-bap and Swing
  ride.
- **Repeat Bars** doubles the bars and copies every note into the new half.
  **Add Fill** adds a drum fill on the last bar. **Build & Drop** takes the
  drums out of the middle bars so the last bar drops back in. **Layer Map**
  lists the lead, bass, chords and drums, and says which layer is missing.
- **Surprise Me** makes a new sample in the key and the mode. The melody
  lands on a chord tone on every strong beat and uses scale notes between
  the beats.

**Tempo**, **Bars**, **Master**, **Reverb** and **Delay** set the whole sample.
The **Reverb** and **Delay** controls on a track set how much of that track
goes to the room and the echo. **Sample** loads a ready-made sample: Chill,
House, Chiptune, Rock, Ballad, Epic, Lo-fi, Funk, Jazz, Ambient, Reggae or
Synthwave. **Demo Sample** fills the grid,
**Surprise Me** makes a new sample in the key and the scale, and **Clear Track**
and **Clear All** empty the grids. A new sample, or a file from **Import
Notes...** or **Open Sample...**, clears the tracks it does not use, so two
samples never play together.

**Song map strip.** The strip above the grid shows the bars and the tempo,
meter, key and markers of the song. **Tempo Map...** sets a new tempo at any
step or bar, and **Ramp** glides smoothly from the previous tempo to the new
one. **Meter Map...** changes the time signature and **Key Map...** changes the
key and scale at any step. **Markers...** names the parts of the song, such as
Intro, Verse or Chorus. Click the strip to jump to a step, drag a mark to move
it, and double-click a mark to edit it or a clear spot to add a tempo change.
**Copy...** copies the changes from one range of steps to another, **Undo**
takes back the last change, and **Reset** clears the changes and the markers.
**Metronome** plays a click on each beat during preview, with a stronger click
on beat 1. The maps and markers are saved in the `.omms` sample, and **Save
MIDI** writes the tempo map, time signatures, key signatures and markers in
its conductor track.

**Play** plays the sample at once, and the button changes to **Stop**. You can
hear the mix before you make a sound tab. The **Listen through** box picks the
speakers or headphones for the preview. The list is read again each time Music
Studio opens, and the app keeps the chosen device. The preview stops when you change a
track or a grid, so the next Play uses your new notes. A new **Sound** on a
track stops the preview and plays a short riff of that sound, so the old sound
stops at once. Tick **Loop** to hear the
sample again and again until you press **Stop**. **Make the Sound** then renders the
mix and opens it in a normal sound tab, where
all of the audio editor works on it. The meter in the master row shows the
loudness and the peak of the last tune. Opening the Music Studio stops a sound
tab that is still playing, so only the studio sound is heard.

**Mixing:** **Comp** on a track turns down its loudest notes, so the track
sits even in the mix. The reverb and the delay are sends: a track decides how
much of itself goes to the room and to the echo. The mix keeps 6 dB of
headroom for the master.

**Mastering:** **Width** sets the stereo image, 0 % is mono and 200 % is
wide. **Glue** is a gentle compressor on the whole tune that holds it
together. **Master aim** picks the loudness: Streaming (-14 LUFS), Apple
Music (-16), Loud (-11), Club (-8) or Off, which only holds the peak. A
limiter keeps the peak under -1 dB, so the sound does not clip. A streaming
service plays every tune at about -14 LUFS, so a louder master is turned down
again: more loudness is not better. **Save WAV** writes the sound, and **Save MIDI** writes a Standard MIDI File with a conductor track for the tempo and
one MIDI track for each studio track. The drums go to MIDI channel 10.
**Music Score** is the last tab of the Music Studio, at the right of the track
tabs. It shows the notes on a staff: one row for each track, with bar lines,
note lengths, sharps, ledger lines and a percussion line for the drums. The
score follows the notes and the tempo. The **SCORE SETUP** box changes the
page: **Title** and **Composer** name the score, **Time** sets the time
signature (4/4, 3/4, 2/4, 5/4, 6/4, 2/2, 3/2, 6/8, 9/8, 12/8 or 7/8) and
changes how many steps fill a bar, and **Bars per row** sets the number of
bars in each row. **Clef** picks Auto, Treble or Bass for the pitched
tracks. **Transpose** moves the score by up to 24 semitones without
changing the tune. **Key signature** shows the sharps or flats of the Key
and scale, **Bar numbers** writes the bar number above each row, and **Note
names** writes the letter of each note in its head. **Save PNG...** writes
the page as a picture, **Save PDF...** writes an A4 PDF with as many pages
as the score needs, and **Save MusicXML...** writes a MusicXML file with the
same title, composer, time signature, key signature, clef and transpose,
which **Import Notes...** reads back.

**Import Notes...** reads a MIDI or MusicXML file into the grid: the tempo,
the bars, the notes, the note lengths and the programs. The studio keeps
eight tracks; a file with more tracks imports the first eight and says how
many notes it left out. **Load SoundFont / SFZ...** adds a track that plays
the samples of an `.sf2` or `.sfz` file, so the studio can use real
instruments as well as its own sounds.

**Save Sample...** writes an `.omms` project with every track, its sound,
level, pan, effects and notes. **Open Sample...** reads it back, and a loaded
SoundFont or SFZ file is loaded again by its path. **Export Stems...** writes
one 24-bit WAV file for each track, named `01_Lead.wav`, `02_Bass.wav` and so
on, for another program or a mixing engineer. **Tracks to Audio Editor**, at
the bottom right of the Music Studio window, opens the same stems as separate
tracks in a new audio editor tab, one track for each Music Studio track that
has notes or drum hits. Each track is named
after the Music Studio track and its sound, such as `Lead (Square lead)`. In
the audio editor you can edit each track, set its level, mute or solo it, mix
the tracks down, and save the mix.

## Sessions and publishing

**Audio > Audio Session (Tracks and Clips)...**, or **Session...** in the
audio editor, opens a project of tracks and clips. A track has a name, a
level, a pan and a mute switch. A clip is a part of a sound file: its start
in the session, its length, its gain and its file. **Add Clip...** puts a
file in the picked track, and the start, the length and the gain can be typed
in the table. **Save Project...** writes an `.ompa` file with the tracks and
the clips. **Open the Mix** renders every track into one sound and opens it
in a normal sound tab. **Export Stems...** writes one WAV file for each track.

The **TIME LINE** above the tables draws each track as a row and each clip as
a box, at its place in time, with a ruler in seconds. Drag a clip left or
right to move it. Drag its right edge to make it longer or shorter. Drag its
left edge to cut the start of the sound: the start moves and the end stays.
Drag an edge back to put the cut part back. It comes back only as far as you
drag, up to the end of the sound file. The start and the length in the table
follow the drag. A drag snaps to 0.05 s. A short line on each edge shows where
to grab, and a short clip keeps an edge you can grab. A selected clip has a white edge, and a muted track shows
its clips paler. A track can be renamed: its clips keep their places and stay
with it. A name that another track already uses gets a number.

The session keeps the paths of the sound files. It does not hold copies, so
the files must stay where they are.

**Publish...** in the audio editor, or **Audio > Publish for Podcast or
Audiobook...**, writes an episode with:

- **Tags:** title, author or artist, album or show, and a description.
- **Chapters:** a time and a title for each one, with **Add at the
  Playhead**. An M4B file keeps the chapters, and audiobook apps show them.
- **A cover:** a PNG or JPEG picture. MP3, M4A, M4B and FLAC keep it in the
  file.
- **An RSS feed:** a small XML file for a podcast app, with the show title,
  the link, the author, the cover and the episode. The episode length, the
  file size and the date go in too.

The file types are **M4B audiobook**, **MP3**, **M4A** and **FLAC**. The
quality box sets the bit rate. The feed is a normal RSS 2.0 file with the
Apple podcast tags.

## Animation and keyframes

- **Mode > Animation > Open Animation** opens a GIF, an animated WebP or a
  video as frames. You can step through the frames and edit each one. This is
  the frame-by-frame editor; the clip timeline is in [the video
  studio](#the-video-studio).
- **Mode > Animation > New Animation** makes a frame animation. Export it as
  an animated GIF, an animated WebP, or a video file: MP4, MOV, AVI, MKV,
  WebM, M4V or MPG.
- **Convert > Video Style Converter** gives a video a new look.
- **Mode > Animation > Keyframe Timeline** (Ctrl+Alt+T) keys a layer's
  position, scale, rotation and opacity. Move the playhead to see the frame,
  press **Add Key**, and **Make Frames** builds every frame in a new Animation
  tab. Each tab keeps its own timeline, and the keys are saved in the `.omp`
  project. A new canvas starts with an empty timeline.
- **Convert > Image to 3D Object** builds an STL or OBJ relief from the light
  or the clear shape of a picture.

## Templates, brand and social pack

The **Brand Kit: On** menu at the top, right of **Help**, keeps the studio
name, handle, tagline, website, three colours (primary, accent and
background), font and logo in
`%USERPROFILE%\OmniPixel\config\brand.json`. The label shows the state of the
kit: **Brand Kit: On** or **Brand Kit: Off**. Its **Use Brand Kit** tick turns
the brand kit on and off, and **Edit Brand Kit...** changes the values. The
menu holds every brand kit tool: **Use Brand Kit**, **Edit Brand Kit...**,
**Make a Brand Sheet**, **Make a Logo Mark**, **Copy Brand Colours**,
**Template Studio...**, **Export Social Pack...**, **Export Brand Kit...**,
**Import Brand Kit...** and **Reset Brand Kit**. Export Social Pack stays in
the Brand Kit menu on every tab. The export commands show only when the shown
tab has something to export. Export Social Pack shows only on an image tab
with a picture, because it writes the open picture. While the kit is on, the
templates, the watermark, the thumbnail, the brand sheet and the logo mark use
the brand colours and font. The watermark can also use the logo. While it is
off, they use the plain look and leave out the handle and the logo.

**Edit Brand Kit...** opens a window with a live preview. It has fields for
the name, handle, tagline and website, a palette list, hex colour boxes next
to each colour button, and a harmony rule (**Complementary**, **Analogous**,
**Triadic**, **Split**, **Monochrome** or **Shades**) that suggests an accent
colour from the primary colour. It also shows the contrast of white or dark
text on each colour and between the primary and accent colours, with the
WCAG grade. The window can reset the fields, import a kit file and export a
kit file.

**Brand Kit > Make a Brand Sheet** puts a new picture tab with the studio
name, the three colour swatches with hex codes, a type sample and the
contrast notes. **Make a Logo Mark** makes a square logo from the studio
initials in the brand colours, with clear corners. **Copy Brand Colours**
puts the three hex codes on the clipboard.

**The Brand Kit window has more helpers.** It has starter kits, font pairs
(a heading font and a body font), a watermark preset, default voice words
(title, subtitle, call to action and hashtag) and a colour-vision preview of
the sheet. **From Picture...** takes the three colours from a picture file.

**More tools in the Brand Kit menu:**

- **Make a Brand Card**, **Make a Brand Pattern** and **Make a Brand
  Gradient** put a new picture tab in the brand colours.
- **Apply Brand Watermark** adds the watermark as its own layer on the open
  picture. **Batch Watermark...** marks every picture in a folder and saves
  the results in a `watermarked` folder.
- **Palette from Picture...** takes the three colours from a picture file or
  the open picture.
- **Colour-Blind Preview...** shows the brand sheet with Normal,
  Deuteranopia, Protanopia, Tritanopia or Achromatopsia vision.
- **Brand Check...** lists missing fields, low contrast, missing fonts and how
  much of the open picture uses the brand colours.
- **Copy Brand Voice** copies the default title, subtitle, call to action and
  hashtag.
- **Starter Kits** changes the colours, fonts and voice defaults in one step:
  Creator, Podcaster, Business, Gaming, Teacher or Minimal.
- **Make Video Intro and Outro** writes `brand-intro.png` and
  `brand-outro.png` and adds them to the open video timeline.
- **Export App Icons...** writes the logo mark as 16 to 512 pixel PNG files
  and a Windows `.ico` file.
- The video tab watermark box has the watermark preset list too, from small
  corners to **Bottom bar** and **Tiled, faint**.

**Brand Kit > Template Studio...** makes a new picture tab in a platform size:
YouTube thumbnail, YouTube video, Short, square post, X post or channel
banner. The templates are **Bold Title**, **Thumbnail Punch**, **Lower Third**,
**Quote Card** and **End Screen**. Every line of text stays a normal editable
text layer. The window shows a live preview with the brand, fills the title
and subtitle from the brand voice, and has a **Gradient background** tick.
The title uses the heading font and the small text uses the body font of the
font pair.

**Brand Kit > Export Social Pack...** writes four JPEG files from the open
picture: 16:9, 9:16, 1:1 and a 1280 x 720 thumbnail with the title and the
handle. The folder starts at the active channel's export folder.

## Creator studio

- **Channel profiles.** **Brand Kit > Channel Profiles...** stores one profile
  for each channel: name, studio name, handle, tagline, website, three
  colours, font, logo, default video size and default export folder.
  **Brand Kit > Switch Channel** makes a profile active. Templates, caption
  styles, thumbnails, the social pack and all video export windows use the
  active channel's look and export folder. Profiles stay in
  `%USERPROFILE%\OmniPixel\config\profiles.json`. Changes to the brand kit
  update the active profile too.
- **Starter templates.** **File > Create > Creator Starters** holds six
  ready-made starts: **Short**, **Reel**, **Long-form video**, **Podcast
  clip**, **Thumbnail** and **Carousel**. A video starter opens in a video
  tab with its frame size, named audio rows, target length and text on the
  timeline. The thumbnail opens as a 1280 x 720 picture, and the carousel
  opens three square slides in picture tabs. Colours, font and handle come
  from the active channel and brand kit.
- **Resume workspace.** Close the app with tabs open and it keeps a snapshot
  of them. The next start opens the same tabs again. **File > Reopen Tabs at
  Start** turns this on or off, and **File > Resume Last Workspace** brings the
  last set back at any time. The files stay in `%USERPROFILE%\OmniPixel\workspace\`.
- **Safe zones for vertical video.** The **Safe zones** tick in the video tab
  draws the areas where app buttons cover a 9:16 picture: the top, the bottom
  and the right side. It changes the preview only, not the export.
- **Caption styles.** **Video > Caption Styles** has **Bold Pop**, **Boxed** and
  **Word Highlight**. Word Highlight splits each line into short word groups,
  timed over the original caption. The box uses the active channel's accent
  colour.
- **Export limits and warnings.** The **Publish...** window shows the size, best
  aspect, length limit and bit rate of the platform. It shows a warning when
  the video is too long or has the wrong shape for that platform.
- **Publish checklist.** **Video > Publish Checklist...** checks the title,
  clips, captions, sound and length before an export.
- **Voice clean-up.** **Clean Up Voice** in the audio editor's Creator Tools
  (and the **Audio** menu) uses the editor's own high-pass filter, noise gate,
  compressor and loudness meter. It cuts rumble under 80 Hz, gates quiet
  background sound, compresses the loud parts and sets the level to about
  -14 LUFS in one pass. The loudness number matches **Measure Loudness**.
  One undo takes it back.
- **Talking-head helpers.** **Video > Talking-Head Helpers** has four tools:
  - **Jump Cuts** finds fast picture changes in the main clips and splits the
    clip at each one.
  - **Trim Silence** finds quiet gaps in the voice sound, cuts them out and
    closes the holes. Clips, captions, audio rows and PIP clips move with the
    cut.
  - **Auto Reframe to 9:16** finds the speaker in each main clip with OpenCV
    face detection first, then a colour and detail estimate. It stores a focus
    point and changes the frame to 1080 x 1920. The crop puts that point in the
    middle and clamps at the picture edges.
  - **Blur Background** puts a soft copy of the clip behind the full picture
    when the frame shape differs. A clip with the project's frame shape stays
    sharp. The clip inspector has **Focus point** and **Background blur**
    controls for each clip.
- **Sound effects.** **Sound Effects...** in the audio editor opens a built-in
  pack of eight effects: whoosh, click, pop, riser, ding, boom, swipe and a
  success chime. Insert one at the playhead or open it in a new sound tab.

## Media bin, versions and plugins

- **File > Media Bin** lists the pictures, sounds, videos and projects used in
  the studio. Open one, add it as a layer, or put it on the video timeline.
- **Drag and drop** up to eight files on the window. Each one opens in the
  editor that fits it.
- **File > Version History** keeps the last 40 copies of a saved `.omp` or
  `.omvp` project and brings an older one back.
- **Tools > Plugins** runs a small Python file from
  `%USERPROFILE%\OmniPixel\plugins`.
  The file needs a `run(studio)` or `main(studio)` function. **Make an
  Example** writes one to start from. This is not a VST3 or Photoshop plugin
  host.

## Updates

The app asks GitHub for a newer release 6 seconds after it opens. **Help >
Check for Updates** does the same on demand. **Help > Check for Updates at
Start** turns the start-up check on and off.

Every file the updater downloads must match the `sha256` checksum that GitHub
reports for the release. A file that does not match is refused and deleted,
and nothing is installed.

Set `OMNIPIXEL_NO_UPDATE=1` to stop the start-up check.

All releases: https://github.com/Jello-yellow/omnipixel-studio/releases

## Community

**Help > Discord** opens the community Discord server:

https://discord.gg/jbq9EU5cDc

The menu item has the Discord picture. **Help > Search Tools...** (Ctrl+Shift+F)
searches every menu command and every toolbar or panel button. Choose a result
and press **Open** or Enter. **Help > Shortcuts & Tool Guide** lists the keys
in use and what each tool does. **Workstation > Keyboard Shortcuts...**
(Ctrl+Alt+K) changes a key, saves it and resets the defaults. **Help > About
OmniPixel** shows the version.

## Run from source

1. Install Python 3.10 or newer. Use 64-bit Python.
2. Install the packages:

   ```bash
   pip install -r requirements.txt
   ```

   Or name the packages yourself:

   ```bash
   pip install PyQt6 numpy opencv-python pillow imageio-ffmpeg sounddevice
   ```

3. Start the app:

   ```bash
   python omnipixel-v5.py
   ```

`imageio-ffmpeg` gives the audio editor its video and sound support.
`sounddevice` gives it the microphone. `rawpy`
is optional. Install it to open camera RAW files:

```bash
pip install rawpy
```

For auto captions, install one speech model. It is optional and large:

```bash
pip install faster-whisper
```

The card package is optional too. See [Graphics card](#graphics-card).

The class code is split into its own modules:

- `omp_engine.py`: the picture engine (`PhotoshopEngine`).
- `omp_tab_3d.py`, `omp_tab_audio.py`, `omp_tab_video.py`: the 3D, audio and
  video tab classes (`ObjectEditor3D`, `AudioEditor`, `VideoWorkspace`).
- `omp_app.py`: the main window (`OmniPixelApp`).
- `omp_core/runtime.py`: the bridge that shares the app names.

`omnipixel-v5.py` loads these modules and keeps the old `omp.<name>` names.
Each module can also be imported on its own. It loads `omnipixel-v5.py` once.
If `omnipixel-v5.py` is not beside it, the import stops with a clear
`RuntimeError` that names the missing file.

## Graphics card

The app uses every CPU core by itself. **View > Speed and Memory** shows what
it found, and **View > Encoding and Rendering** shows and changes the card
choices, with a list of the cards on the computer.

For more speed, install the card package:

```bash
pip install onnxruntime-directml
```

The same line is in `requirements.txt`. With it, a graphics card does the tone,
colour and detail steps of the preview.

- It reaches AMD, Intel and NVIDIA cards on Windows 10 and Windows 11, through
  DirectML. One package covers every card that has a DirectX 12 driver.
- The package is small: about 73 MB on disk, 26 MB to download.
- PyTorch is a second card path, for NVIDIA cards on Windows and Linux and for
  Apple Silicon on macOS. Install it with `pip install torch`; the line is in
  `requirements-gpu.txt`. The build only carries it when you run
  `build_exe.ps1 -Torch`.
- Automatic mode sends a picture to the card only when the card path is
  faster. It uses compact graphs that skip the hue and detail steps when they
  are off, and keeps simple exposure or contrast changes on the CPU. Small
  previews stay on the CPU: under 120 thousand pixels, or less when the speed
  test finds a fast card.
- **View > Encoding and Rendering** has the switches for the card, in the
  picture work group.

The Windows builds in `dist\` carry ONNX Runtime, so the card speed-up works
there too. They no longer carry PyTorch, which was about 490 MB of the build.

See [docs/card-support.md](docs/card-support.md) for why the app uses ONNX
Runtime, and when it will move to Windows ML.

### Video files

The graphics card can also make the video files. This uses ffmpeg, so the
video editor exports, the **Video Style Converter** and screen recording all
run faster, and the file works on more players.

- NVIDIA, AMD, Intel and Apple cards are asked, in that order. The card is
  asked once, with a very short test file.
- A strong card asks for the better settings: a slower preset and a two pass
  quality search. The app tests those settings first, so an old driver drops
  back to the safe settings instead of failing.
- The app keeps the answer for the whole session. When no card answers, or the
  card fails, the CPU makes the file instead. An export never stops because
  of this.
### Encoding and Rendering

**View > Encoding and Rendering** shows what the app found on this computer,
and lets you change both choices.

- On a new install the app asks every card encoder once, with a very short
  test file, and keeps the answer. The next start uses the saved answer.
- **Test Again** asks the cards again, for example after a driver update.
- The video file choice is Automatic, one card by name, or CPU only.
- The picture work choice is Automatic (the card when it is faster), the card
  for every picture, or CPU only.
- The app keeps your choices in its settings file.

## Build for Windows

You need Windows, Python and PyInstaller.

1. Install PyInstaller:

   ```bash
   pip install pyinstaller
   ```

2. Run the build script from the repo folder:

   ```powershell
   powershell -NoProfile -ExecutionPolicy Bypass -File build_exe.ps1
   ```

3. Find the results in `dist\`:
   - `OmniPixelStudio\OmniPixelStudio.exe`: the folder build
   - `OmniPixelStudioOneFile.exe`: the one-file build
   - `OmniPixelStudio-Setup-<version>.exe`: the installer

The script makes `omnipixel.ico` first if the file is missing. It reads the
version from `APP_VERSION` in `omnipixel-v5.py`.

The installer needs Inno Setup 6. Get it from
https://jrsoftware.org/isdl.php. Without it the script still makes the two exe
builds and says so.

The build also copies the app source to `dist\OmniPixelStudio\source\`, next to
the exe. The installer puts it in `{app}\source`, so users can read and rebuild
the program. The copy holds the split modules too.

PyInstaller writes new `.spec` files on each build. The script puts the hidden
imports of the split modules back into `OmniPixelStudio.spec` and
`OmniPixelStudioOneFile.spec` when a build leaves any of them out.

With FreeCAD on Windows 11, the 1.5.2 build made:

| File | Size |
| --- | --- |
| `dist\OmniPixelStudio-Setup-1.5.2.exe` | 755 MB |
| `dist\OmniPixelStudio\` (folder build with source and engine) | 3.2 GB |
| `dist\OmniPixelStudioOneFile.exe` | 476 MB |

The one-file exe has no folder for the engine. **Exact Solid** in that file
needs FreeCAD installed on the PC. The Setup and the folder build have the
engine inside them.

### Check the built app

Run the exe with a self check. It opens a 3D tab in a hidden window, reads the
menu bar, clicks `XZ_Plane`, runs **Exact Solid**, writes a JSON report and
exits.

```bash
dist\OmniPixelStudio\OmniPixelStudio.exe --selfcheck report.json
```

Without a path, the report goes to `%USERPROFILE%\OmniPixel\reports\selfcheck.json`.

A good report has ten menus from `&File` to `&Help` in FreeCAD's order, with
**Workstation** between **Mode** and **Macro**, then the Brand Kit menu
(`&Brand Kit: On` or `&Brand Kit: Off`), `"plane": "xz"`,
the engine path beside the exe, and a volume in mm3.

To check the video export workers, run the export self check:

```bash
dist\OmniPixelStudio\OmniPixelStudio.exe --export-selfcheck report.json
```

It exports a large image-based video: 1280 x 720, 540 frames at 30 fps. The
report holds the worker process numbers, the time, the output size and
`"frozen": true` in a built exe. Without a path, the report goes to
`%USERPROFILE%\OmniPixel\reports\export-selfcheck.json`.

A good report has `"ok": true`, `"process_export_used": true`, and two or more
different worker process numbers that differ from the app process number.

### Carry the FreeCAD engine

Run the build with the engine folder:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File build_exe.ps1 -FreeCAD "C:\Program Files\FreeCAD 1.1"
```

The script copies FreeCAD into the build and the installer, so the 3D tab has
**Exact Solid** and **Open in FreeCAD** with no other install. Without the
parameter the buttons ask the user to install FreeCAD from
https://www.freecad.org.

## Speed

**View > Speed and Memory** has four preview sizes: Fast, Balanced, Best
quality and Maximum.

| Size | Use it for |
| --- | --- |
| Fast | A big picture or a small computer. It uses less memory. |
| Balanced | The normal choice. |
| Best quality | A sharper preview on a roomy computer. It uses more memory. |
| Maximum | The sharpest preview, up to 32 million pixels, and 64 million when you zoom in on a 16-core, 16 GB computer. A faster or roomier computer gets larger caps. It uses the most memory. |

The app picks a size for the computer on first start: Fast on a small
computer, Maximum on a strong one, Balanced otherwise. The preview caps grow
with the CPU core count and RAM, up to 8 times the base caps for a very fast
computer, so a faster PC is not held to a slower one's limits. Your choice is
kept.

Big pictures get a smaller preview and a full-resolution export. The picture
maths runs on every CPU core.

More speed comes from these parts:

- **Compiled layer blend.** `omp_blend.py` does every blend mode and the
  source-over step in one pass. Install `numba` (`pip install numba`) and the
  big pictures use a compiled kernel; without it the app uses the faster NumPy
  path. Set `OMNIPIXEL_NO_JIT=1` to turn the compiled kernel off.
- **Small updates, small work.** Layers keep exact version numbers and the
  preview compositor keeps a tile cache. A brush dab recomposites only the
  tiles under the dab, not the whole picture.
- **Preview cache.** Each layer keeps half-size and quarter-size copies, so
  a preview at a common size or a brush dab patch is cheap.
- **One pass for tone and colour.** The tone, colour and detail steps write in
  place, and curve lookups are built once and kept.
- **Faster card graphs.** Four compact graphs in `assets/` skip the hue turn
  and the detail blurs when a picture does not use them. On the test PC a
  tone and saturation drag runs about 3 times faster on the card, and the
  full tone, colour and detail set about 2 times faster. Automatic mode
  compares the cost of the active steps and keeps quick edits on the CPU.
  On first use the app measures this computer's CPU and card once in the
  background, then scales the cost numbers, so a faster or slower computer
  gets the right path. The first preview does not wait for the test.
- **Card layer blend.** `assets/omp_blend.onnx` lays a layer over the picture on
  a graphics card for the costly blend modes (Hue, Color Burn, Soft Light and
  others) on pictures over 1.5 million pixels. Simple modes stay on the CPU.
  The card takes over only when the compiled CPU kernel is not available;
  `OMNIPIXEL_CARD_BLEND=1` or `0` forces the choice. See
  [docs/card-support.md](docs/card-support.md).
- **Faster start-up.** The feature modules, `cv2`, Pillow and PyTorch load when
  they are first used, so the window opens sooner (about 0.2 s of Python work
  instead of 1.9 s on the test machine).
- **Video.** Preview uses a low-size proxy copy of each big video clip, made
  once with ffmpeg. Save As pipes the frames straight into the final encoder in
  one pass. Long image-based exports render frames in worker processes when
  the work is large enough to win, up to one worker per CPU core. The frame
  memory budget grows with the computer's RAM, and the work limit scales with
  the CPU core count. This works in
  source runs and in the built exe: the built exe starts itself again with a
  small worker flag.
- **Sound.** SoundFont notes are cached, tracks render in parallel, the
  compressor and limiter loops are vectorized, and resampled clips are kept.
- **3D.** The slicer, texture baker and world renderer use NumPy vector math,
  and repeated FreeCAD jobs share one FreeCAD process.
- **Split modules.** The picture engine (`omp_engine.py`), the 3D, audio and
  video tab classes (`omp_tab_3d.py`, `omp_tab_audio.py`, `omp_tab_video.py`)
  and the main window (`omp_app.py`) live in their own files.
  `omnipixel-v5.py` keeps the shared names and imports the classes back under
  the old `omp.<name>` names, so patches and old callers still work.
- **Crash-safe files.** Project and config saves write a temp file and rename
  it. Autosave writes on a worker thread. Worker errors go to
  `%USERPROFILE%\OmniPixel\logs\app.log`.

## Tests

The test suite covers the image editor, the video studio, the 3D tab, the
engines, the audio editor, the new creation studios, their files (SVG, HTML,
TTF, JSON, MIDI and G-code), the MIDI, MusicXML, SFZ and tracker readers, the
track-and-clip session, the publisher and its feed, the recorder options, the
Add Video button, the preview sound, the command search, the Listen through
picker, the menu wiring, the Music Score and its options, the TRACKS button
row, the Music Studio boxes, the instrument sounds and drum kits, the
per-track export to the audio editor, the channel effects, channel picking and
the per-track and multi-track highlight, and the empty-wave click. The last
run passed **666 of 668 checks**, with 2 skipped. The tests use a
1920 x 1080 offscreen screen, so window and dialog sizes match a full HD
monitor. One check confirms that the app window opens in fullscreen on it.

The suite counts every check in the test file. A check that this machine
cannot use, because it needs PyTorch, a ready graphics card or FreeCAD, shows
as SKIP and still counts. So the number of checks stays the same from run to
run, and a check that never runs is printed, not lost.

The tests open real windows, so they need a display. On a machine with no
screen, or over a remote shell, run the suite from the repository folder with
an offscreen Qt display. `QT_QPA_PLATFORM=offscreen` gives Qt a virtual screen,
and `< /dev/null` stops the test runner from waiting for typed input. This is
the command that gives the check count above:

```bash
QT_QPA_PLATFORM=offscreen python tests/test_editor.py < /dev/null
```

In PowerShell:

```powershell
$env:QT_QPA_PLATFORM="offscreen"; python tests/test_editor.py
```

## Where the app keeps its files

All of the app's own files stay in one folder: `%USERPROFILE%\OmniPixel`.

| File or folder | What it holds |
| --- | --- |
| `OmniPixel\config\recent.json` | The list in **Open Recent** |
| `OmniPixel\config\tools.json` | The tool order, hidden tools and tool panel place |
| `OmniPixel\config\brand.json` | The studio name, handle, colours, font, logo and the on/off switch |
| `OmniPixel\config\profiles.json` | Channel profiles: names, handles, looks, sizes and export folders |
| `OmniPixel\config\workspace.json` | The list of tabs kept for **Resume Last Workspace** |
| `OmniPixel\workspace\` | The tab snapshots for **Resume Last Workspace** |
| `OmniPixel\config\media.json` | The list in the Media Bin |
| `OmniPixel\versions\` | The saved copies for Version History |
| `OmniPixel\plugins\` | The Python plugins |
| `OmniPixel\autosave\autosave.omp` | The autosave copy. The app offers it after a crash. |
| `OmniPixel\PDM vault\` | The PDM revisions and history |
| `OmniPixel\exports\` | The first name the export and thumbnail dialogs offer |
| `OmniPixel\recordings\` | The first name the screen and webcam dialogs offer |
| `OmniPixel\projects\` | The first name the video project dialog offers |
| `OmniPixel\engine reports\` | The reports and the files of the 3D engines |
| `OmniPixel\logs\` | The app log `app.log` and the log of a screen or webcam recording |
| `OmniPixel\cache\video proxies\` | Low-size preview copies of video clips, made with ffmpeg |
| `OmniPixel\reports\` | The self check report, when no path is given |
| `OmniPixel\updates\` | The update download and the swap script |
| `OmniPixel\temp\` | A short working file, such as the silent video copy |
| `OmniPixel\video sound\` | The sound taken from a video, for its linked tab |
| `OmniPixel\config\video.json` | Video settings (older versions saved the sound tab answer here) |

Older versions wrote `~/.omnipixel_*` files into the home folder. The first
start of a new version moves them into `OmniPixel\`. When a file of the same
name is already there, the older copy stays next to it as `name.old1.json`.
The app deletes those copies after 30 days. You can delete them sooner: the app
never reads them.

Your own projects, pictures, sounds and videos go where you save them.
