# OmniPixel Studio 1.5.1

This release adds a shortcut editor, a Creator Studio for channel work, and a
Workstation menu on every tab. The image, sound, video and 3D tools from
1.5.0 stay the same. The full 1.5.0 notes are in
[docs/release-1.5.0.md](release-1.5.0.md).

## Tab shortcuts

Each tab now has its own keyboard shortcuts. The keys for the same job stay
the same on every tab where the tab has that job: Ctrl+N makes a new canvas,
track, video project or 3D object; Ctrl+O opens; Ctrl+Shift+O imports;
Ctrl+S saves; Ctrl+Shift+S saves as; Ctrl+Shift+E exports; Ctrl+Shift+N makes
a new layer or audio row; Ctrl+R records; Space plays or pauses; Shift+Space
stops; Ctrl+0 fits; Ctrl+Z undoes; Ctrl+Shift+Z or Ctrl+Y redoes; F11 opens
or leaves fullscreen. The keys show in the menus and in **Help > Shortcuts &
Tool Guide**.

- **Sound tab.** Ctrl+N new empty track, Ctrl+O open a sound, Ctrl+R record
  from the microphone, Ctrl+Shift+O add tracks, Ctrl+Shift+S save the sound
  as, Ctrl+Shift+E export the selection, Ctrl+Shift+M export stems, Ctrl+A
  select all, Ctrl+D clear the selection, Ctrl+T trim, Ctrl+L silence,
  Ctrl+Shift+R reverse, Ctrl+Alt+N normalize, Ctrl+Shift+I invert the phase,
  Ctrl+Alt+M Music Studio, Ctrl+Alt+P publish, Space play or pause,
  Shift+Space stop.
- **Video tab.** Ctrl+N new video project, Ctrl+O open a video project,
  Ctrl+Shift+S save the video as, Ctrl+Shift+E export the video, Ctrl+K split
  at the playhead, Delete delete the clip, Space play or pause, Shift+Space
  stop, Ctrl+R record, Ctrl+Alt+V add a video, Ctrl+I add a picture, Ctrl+M
  add music, Ctrl+T add text or a caption, Ctrl+Shift+T transcribe,
  Ctrl+Shift+O import captions, Ctrl+Shift+C export captions, Ctrl+Shift+N
  add an audio row, Ctrl+Shift+P add a PIP row, Ctrl+Alt+S save as any
  format, Ctrl+Alt+P publish.
- **3D tab.** Ctrl+O open, Ctrl+I import STL or OBJ, Ctrl+Shift+E export STL,
  Ctrl+Shift+S export OBJ, Ctrl+0 fit all, 0 to 3 set the isometric, front,
  top and right views, S create a sketch, L line, Delete delete a sketch
  constraint, B create a body, A and Shift+A add a box or cylinder, P and
  Shift+P pad or pocket, Shift+B boolean, E exact solid, F open in FreeCAD,
  G check geometry, T Texture Painter, Ctrl+P print prep, W World Builder.

**Workstation > Keyboard Shortcuts...** (Ctrl+Alt+K) opens the editor. Pick a
tab or **All tabs**, then pick a command and press the new keys in the box.
**Apply Key** sets the key and **Clear Key** removes it. If another command
on the same tab uses the key, **Swap Keys** gives the other command your old
key, or **Replace** clears the other command. The search box finds a command
by name, menu, tab or key, and **Only changed keys** shows just the edits.
**Reset This Key**, **Reset Tab** and **Reset All** put the defaults back.
**Apply** saves the changed keys in `shortcuts.json` in the OmniPixel config
folder; they load at the next start. **Export...** and **Import...** share
the keys as a JSON file. **Help > Shortcuts & Tool Guide** lists the current
keys for the image, sound, video and 3D tabs and has a **Change Shortcuts...**
button.

## Workstation menu on every tab

The **Workstation** menu shows on the image, sound, video and 3D tabs and
holds controls for the editor in use. Image and video tabs hold **Arrange
Tools...**, **Put the Tool Panel** and **Reset Tool Layout**; a sound tab
holds **Listen Through**, **Show Tool Panel** and **Show Effects Panel**; a
3D tab holds **Workbench**, **CAD Units** and **Decimals**. **Keyboard
Shortcuts...** is at the bottom of the menu on every tab. On a 3D tab the
menu bar now reads File, Edit, View, Mode, Workstation, Macro, Sketch, Part
Design, Windows, Help.

## Creator studio

- **Channel profiles.** **Brand Kit > Channel Profiles...** stores one
  profile for each channel: name, studio name, handle, tagline, website,
  three colours, font, logo, default video size and default export folder.
  **Brand Kit > Switch Channel** makes one active. Templates, caption
  styles, thumbnails, the social pack and every video export window use the
  active channel's look and export folder. Profiles are kept in
  `%USERPROFILE%\OmniPixel\config\profiles.json`; editing the brand kit
  updates the active profile.
- **Starter templates.** **File > Create > Creator Starters** holds six
  ready-made starts: **Short**, **Reel**, **Long-form video**, **Podcast
  clip**, **Thumbnail** and **Carousel**. A video starter opens in a video
  tab with its frame size, named audio rows, target length and text on the
  timeline. The thumbnail opens as a 1280 x 720 picture, and the carousel
  opens three square slides in picture tabs. Colours, font and handle come
  from the active channel and brand kit.
- **Resume workspace.** Close the app with tabs open and it keeps a snapshot
  of them. The next start opens the same tabs again. **File > Reopen Tabs at
  Start** turns this on or off, and **File > Resume Last Workspace** brings
  the last set back at any time. The files stay in
  `%USERPROFILE%\OmniPixel\workspace\`, beside `config/workspace.json`.
- **Safe zones for vertical video.** The **Safe zones** tick in the video tab
  draws the areas where app buttons cover a 9:16 picture: the top, the bottom
  and the right side. It changes the preview only, not the export.
- **Caption styles.** **Video > Caption Styles** has **Bold Pop**, **Boxed**
  and **Word Highlight**. Word Highlight splits each line into short word
  groups, timed over the original caption. The box uses the active channel's
  accent colour.
- **Export limits and warnings.** The **Publish...** window shows the size,
  best aspect, length limit and bit rate of the platform. It shows a warning
  when the video is too long or has the wrong shape for that platform.
- **Publish checklist.** **Video > Publish Checklist...** checks the title,
  clips, captions, sound and length before an export.
- **Voice clean-up.** **Clean Up Voice** in the audio editor's Creator Tools
  (and the **Audio** menu) uses the editor's own high-pass filter, noise
  gate, compressor and loudness meter. It cuts rumble under 80 Hz, gates
  quiet background sound, compresses the loud parts and sets the level to
  about -14 LUFS in one pass. The loudness number matches **Measure
  Loudness**. One undo takes it back.
- **Talking-head helpers.** **Video > Talking-Head Helpers** has four tools:
  - **Jump Cuts** finds fast picture changes in the main clips and splits
    the clip at each one.
  - **Trim Silence** finds quiet gaps in the voice sound, cuts them out and
    closes the holes. Clips, captions, audio rows and PIP clips move with
    the cut.
  - **Auto Reframe to 9:16** finds the speaker in each main clip with OpenCV
    face detection first, then a colour and detail estimate. It stores a
    focus point and changes the frame to 1080 x 1920. The crop puts that
    point in the middle and clamps at the picture edges.
  - **Blur Background** puts a soft copy of the clip behind the full picture
    when the frame shape differs. A clip with the project's frame shape
    stays sharp. The clip inspector has **Focus point** and **Background
    blur** controls for each clip.
- **Sound effects.** **Sound Effects...** in the audio editor opens a
  built-in pack of eight effects: whoosh, click, pop, riser, ding, boom,
  swipe and a success chime. Insert one at the playhead or open it in a new
  sound tab.

## Brand Kit menu

Export Social Pack stays in the Brand Kit menu on every tab. The export
commands show only when the shown tab has something to export. Export Social
Pack shows only on an image tab with a picture, because it writes the open
picture. The folder starts at the active channel's export folder.

## Docs and source copy

- The Read me now puts **Download for Windows** right under **What is new**.
- The **Tests** section explains why the test command uses an offscreen
  display and shows the PowerShell form too.
- The `source` folder in the installer and the zip matches the repo, with the
  current Read me, release notes and all modules, now including
  `omp_creator.py`.

## Tests

The suite passed **626 of 628 checks** on the last run, with 2 skipped (they
need PyTorch or a ready graphics card). The new checks cover the shortcut
editor, the Creator Studio tools, channel profiles, starter templates, the
workspace snapshot, safe zones, caption styles, export warnings, the publish
checklist, voice clean-up, the talking-head helpers and the sound effects.
