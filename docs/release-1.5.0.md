# OmniPixel Studio 1.5.0

This release adds a Create menu to the image editor, three creation tools to
the 3D tab, and a music studio to the sound editor. Each tool makes a real
file: SVG, HTML, TTF, PNG, JSON, MIDI, WAV or G-code. The brand kit gained its
own menu with an on/off switch and a label that shows the state, and the
caption editor was already in 1.4.0.

## File > Create

- **Layout and Vector Studio.** Make a poster, a flyer, a page or a sign from
  a title, a small line above it, a subtitle, a paragraph, a footer and a
  handle. Seven page sizes, from A4 to an 18 x 24 inch poster. The words
  become editable text layers in a `Copy` group, and **Also save a vector SVG
  file** writes the page as real SVG rectangles and `<text>` elements with the
  picture embedded.
- **Mockup Studio.** Put the open picture on a laptop,   a phone, a browser window, a wall poster, a business card or an app screen.
  The app screen has an app bar, a picture, two buttons and a bottom bar. For
  that frame only, tick the web page box and the tool writes a matching HTML
  page with the picture inside it.
- **Comic and Storyboard.** A page of 1 to 6 rows and 1 to 6 columns, with
  gutters, panel lines, a caption in the first panel and a speech bubble in
  the second.
- **Pixel Art Studio.** Turn the open picture into a small pixel canvas, or
  start an empty one at 4 to 512 pixels. Six ready palettes (PICO-8, Game
  Boy, Game Boy Pocket, NES, 1-bit and CGA), dithering, and a pixel grid
  in the view. The grid also has a **View > Pixel Grid** switch.
- **Sprite Sheet from Layers.** Every visible layer becomes one frame, in a
  grid of cells with an optional number on each frame.
- **Tile Set from Picture.** Cut the picture into equal tiles. The tool
  writes `tileset.png`, a `tileset.json` manifest with the grid and the box
  of every tile, and one PNG for each tile.
- **Pattern Maker.** Turn a picture into a counted chart for cross-stitch,
  knitting, perler beads or diamond painting. The chart shows a symbol in
  every stitch, the nearest DMC thread number and a count for each colour.
  **Save a legend text file** also writes the plain list.
- **Pattern Lab.** Ten patterns from a rule: Truchet tiles, waves, rings,
  stripes, checker, dots, maze, clouds, arcs and scales. The same seed makes
  the same pattern again. The result goes in a new tab or on a new layer.
- **Font Maker.** Draw each letter on a 5 x 7 grid, set the letter width, and
  save a real TrueType font (`.ttf`). Windows, Word, Photoshop and browsers
  all read it. Lowercase letters use the capital shape.
- **Export Pen Paths as SVG.** The Pen tool already made paths but saved only
  pixels. This writes every path as a cubic curve in an SVG file with the
  canvas size as its page.

## The 3D tab

- **Texture Painter.** The window shows the model from the front, with a round
  brush. Pick a brush colour and size, then drag on the model to paint. The
  brush stops at the edge of the model. Erase takes paint away, and Clear
  paint starts again. Ctrl+Z undoes the last stroke, and Ctrl+Y or
  Ctrl+Shift+Z puts it back. The base colour and a pattern (plain, checker,
  stripes, grid or noise) fill the parts you did not paint. Bake writes a
  colour map from the paint, and a normal map and a height map from the model,
  at 256 to 2048 pixels. The maps save as PNG and open in the image editor.
  The paint stays on the 3D tab when the window closes, so it can be painted
  again or baked again with the same brush, colour and base. The project file
  keeps the paint too. The base colour also changes the object in the 3D view.
- **Print Prep (Slicer).** Slice the model into G-code for a filament
  printer. Set the layer height, infill, wall lines, nozzle, bed size, speed,
  heat and simple support pillars. The plan has home, heat, fan, relative
  extrusion, a perimeter and infill on every layer, and an end script. The
  window reports the layer count, filament weight and a time estimate.
- **World Builder.** Put houses, roofs, trees, towers or shapes on a ground
  plane, set the sky, the ground, the sun and the camera, then render a flat
  shaded picture in a new tab or put the same objects on the 3D tab.

## The sound editor

- **Tracks and stems in the audio editor.** An audio tab now holds more than
  one track. **New Track** adds an empty track for a recording or a paste, and
  **Add Files...** puts one or more sound files in the tab. Each track has a
  name, a level, a Mute tick and a Solo tick. The wave view draws one full
  waveform row for each track, one above the other, with the track name at
  the left. A click on a row picks that track. Effects change the active track
  only, and undo belongs to each track. **Play**
  plays the tracks that are on, **Mix Down** adds them together as one new
  track, and **Export Stems...** writes one 24-bit WAV file for each track.
  **Save As** writes the mix. All tracks in a tab share one sample rate.
- **Music Studio.** The window opens tall and wide, up to 1400 x 940 pixels,
  and the note grid widens to fill it. Four tracks with a step grid for each
  one. Eight sounds:
  square, saw and pulse leads, sine, triangle, saw and sine bass, and noise
  drums. Set the octave, level and pan of each track. Click or drag to draw
  notes, hold Shift to rub them out, and load a demo tune.
- **Make the Sound** opens the mix in a normal sound tab, where every audio
  tool works: cut, effects, loudness and save.
- **Save WAV** and **Save MIDI** write the tune for other programs. The MIDI
  file has the tempo, the programs and the drum channel.

## Tab shortcuts

Each tab now has its own keyboard shortcuts. The keys for the same job stay
the same on every tab where the tab has that job: Ctrl+N makes a new canvas,
track, video project or 3D object; Ctrl+O opens; Ctrl+Shift+O imports;
Ctrl+S saves; Ctrl+Shift+S saves as; Ctrl+Shift+E exports; Ctrl+Shift+N makes
a new layer or audio row; Ctrl+R records; Space plays or pauses; Shift+Space
stops; Ctrl+0 fits; Ctrl+Z undoes; Ctrl+Shift+Z or Ctrl+Y redoes; F11 opens
or leaves fullscreen.

- **Sound tab.** Ctrl+N new empty track, Ctrl+O open a sound, Ctrl+R record
  from the microphone, Ctrl+Shift+O add tracks, Ctrl+Shift+S save the sound
  as, Ctrl+Shift+E export the selection, Ctrl+Shift+M export stems, Ctrl+A
  select all, Ctrl+D clear the selection, Ctrl+T trim, Ctrl+L silence,
  Ctrl+Shift+R reverse, Ctrl+Alt+N normalize, Ctrl+Shift+I invert the phase,
  Ctrl+Alt+M Music Studio, Ctrl+Alt+P publish, Space play or pause,
  Shift+Space stop.
- **Video tab.** Ctrl+N new video project, Ctrl+O open a video project,
  Ctrl+Shift+S save the video as, Ctrl+Shift+E export the video, Ctrl+K
  split at the playhead, Delete delete the clip, Space play or pause,
  Shift+Space stop, Ctrl+R record, Ctrl+Alt+V add a video, Ctrl+I add a picture, Ctrl+M add music,
  Ctrl+T add text or a caption, Ctrl+Shift+T transcribe, Ctrl+Shift+O import
  captions, Ctrl+Shift+C export captions, Ctrl+Shift+N add an audio row,
  Ctrl+Shift+P add a PIP row, Ctrl+Alt+S save as any format, Ctrl+Alt+P
  publish.
- **3D tab.** Ctrl+N new 3D object, Ctrl+O open a 3D object, Ctrl+Shift+O
  import STL or OBJ, Ctrl+Shift+E export STL, Ctrl+Shift+S export OBJ,
  Ctrl+0 fit all, 0 to 3 set the isometric, front, top and right views,
  S create a sketch, L line, Delete delete a sketch constraint, B create a
  body, A and Shift+A add a box or cylinder, P and Shift+P pad or pocket,
  Shift+B boolean, E exact solid, F open in FreeCAD, G check geometry,
  T Texture Painter, Ctrl+P print prep, W World Builder.

The keys show in the menus and in **Help > Shortcuts & Tool Guide**.
- **Workstation menu on every tab.** The **Workstation** menu shows on the
  image, sound, video and 3D tabs. Image and video tabs hold **Arrange
  Tools...**, **Put the Tool Panel** and **Reset Tool Layout**; a sound tab
  holds **Listen Through**, **Show Tool Panel** and **Show Effects Panel**;
  a 3D tab holds **Workbench**, **CAD Units** and **Decimals**.
- **Keyboard Shortcuts window.** **Workstation > Keyboard Shortcuts...**
  (Ctrl+Alt+K) opens the editor. Pick a tab or **All tabs**, then pick a
  command and press the new keys in the box. **Apply Key** sets the key and
  **Clear Key** removes
  it. If another command on the same tab uses the key, **Swap Keys** gives the
  other command your old key, or **Replace** clears the other command. The
  search box finds a command by name, menu, tab or key, and **Only changed
  keys** shows just the edits. **Reset This Key**, **Reset Tab** and **Reset
  All** put the defaults back. **Apply** saves the changed keys in
  `shortcuts.json` in the OmniPixel config folder; they load at the next start.
  **Export...** and **Import...** share the keys as a JSON file.
- **Help windows show the keys in use.** **Help > Search Tools...** shows the
  current key in the Key column and has a **Keyboard Shortcuts...** button.
  **Help > Shortcuts & Tool Guide** lists the current keys for the image,
  sound, video and 3D tabs and has a **Change Shortcuts...** button.

## Window size

- **The program opens in fullscreen.** The window fills the whole screen at
  start. **View > Full Screen** or **F11** leaves fullscreen and returns to a
  normal window. After you leave fullscreen, the window is up to
  1920 x 1080 and fits inside the screen edges. The Music Studio window opens
  tall and wide, up to 1400 x 940 pixels.

## Brand Kit

- **The brand kit has its own menu at the top, right of Help, and the label
  shows its state: Brand Kit: On or Brand Kit: Off.** **Use Brand Kit** turns
  the brand kit on and off, and **Edit Brand Kit...** changes the name,
  handle, tagline, website, three colours (primary, accent and background),
  font and logo. The switch stays in `brand.json`. **Template Studio...** and
  **Export Social Pack...** moved from the File menu into this menu, so every
  brand kit tool sits in one place. Export Social Pack stays in the Brand Kit
  menu on every tab. The export commands show only when the shown tab has
  something to export. Export Social Pack shows only on an image tab with a
  picture, because it writes the open picture. While the kit is off, the templates, the
  thumbnail, the social pack and the video watermark use the plain look and
  leave out the brand handle and logo.
- **The Brand Kit window has a live preview.** It shows the brand sheet while
  you type. Twelve palettes fill the three colours. Hex boxes sit next to the
  colour buttons. A harmony rule (Complementary, Analogous, Triadic, Split,
  Monochrome, Shades) suggests the accent colour from the primary colour. The
  window shows the WCAG contrast grade for each colour and between the primary
  and accent colours. It can reset the fields, import a kit file and export a
  kit file.
- **More Brand Kit tools in the menu.** **Make a Brand Sheet** puts a new
  picture tab with the name, the colour swatches and their hex codes, a type
  sample and the contrast notes. **Make a Logo Mark** makes a square logo from
  the studio initials in the brand colours. **Copy Brand Colours** puts the
  three hex codes on the clipboard. **Export Brand Kit...**,
  **Import Brand Kit...** and **Reset Brand Kit** keep kits in JSON files and
  put the starting kit back.
- **Fifteen more Brand Kit tools.** **Starter Kits** fills the colours, fonts
  and voice defaults from one of six ready kits. Font pairs set a heading
  font and a body font. The window has a watermark preset, default voice words
  and a colour-vision preview. **Make a Brand Card**, **Make a Brand
  Pattern** and **Make a Brand Gradient** make new picture tabs. **Apply
  Brand Watermark** adds a watermark layer to the open picture, and **Batch
  Watermark...** marks every picture in a folder. **Palette from Picture...**
  takes the colours from a picture. **Colour-Blind Preview...** shows the
  sheet under four colour vision types. **Brand Check...** lists missing
  fields, low contrast and colour use. **Copy Brand Voice** copies the default
  words. **Make Video Intro and Outro** adds brand cards to a video timeline.
  **Export App Icons...** writes PNG sizes and a `.ico` file. Template Studio
  shows a live preview, fills the voice words and has a gradient background
  tick. The video watermark box has the preset list too.

## Creator studio

- **Channel profiles.** **Brand Kit > Channel Profiles...** saves a profile for
  each channel: name, studio name, handle, tagline, website, three colours,
  font, logo, default video size and default export folder. **Switch Channel**
  makes one active. Templates, captions, thumbnails, the social pack and every
  video export window use the active channel's look and export folder.
  Profiles are kept in `config/profiles.json`; editing the brand kit updates
  the active profile.
- **Creator Starter templates.** **File > Create > Creator Starters** makes a
  Short, a Reel, a long-form video, a podcast clip, a thumbnail or a carousel.
  Video starters open with their frame, named audio rows, target length and
  text already on the timeline. The thumbnail opens as a 1280 x 720 picture,
  and the carousel opens three square slides in picture tabs.
- **Resume workspace.** Closing the app keeps a snapshot of the open tabs.
  The next start opens them again. **File > Resume Last Workspace** opens them
  at any time; **File > Reopen Tabs at Start** turns the start-up restore on
  or off. The snapshots stay in `workspace/` beside `config/workspace.json`.
- **Vertical safe zones.** The video tab has a **Safe zones** tick. On a
  9:16 preview it marks the top, bottom and right areas where app buttons
  cover the picture. It never changes the exported file.
- **Caption styles.** **Video > Caption Styles** adds **Bold Pop**, **Boxed**
  and **Word Highlight**. Word Highlight times short word groups across the
  original caption. Box colour comes from the active channel accent.
- **Export presets and limits.** The **Publish...** window lists each
  platform's best size, aspect, length limit and bit rate, and shows a warning
  when the video is too long or has the wrong shape. **Video > Publish
  Checklist...** checks the title, clips, captions, sound and length.
- **Voice clean-up.** **Clean Up Voice** in the audio editor uses the editor's
  high-pass filter, noise gate, compressor and loudness meter, so its result
  matches **Measure Loudness**. It cuts rumble under 80 Hz, gates quiet
  background sound, compresses the loud parts and sets the level to about
  -14 LUFS in one pass, with one undo step.
- **Talking-head helpers.** **Video > Talking-Head Helpers** adds **Jump
  Cuts**, **Trim Silence**, **Auto Reframe to 9:16** and **Blur Background**.
  Jump Cuts splits main clips at fast picture changes. Trim Silence cuts long
  quiet gaps from the voice track and moves clips, captions, audio rows and
  PIP clips with the cut. Auto Reframe finds the speaker in each main clip,
  trying OpenCV face detection before a colour and detail estimate, and makes
  a 1080 x 1920 frame. The crop keeps the chosen focus point in the middle and
  clamps at the picture edges. Blur Background fills the
  sides with a soft copy of the clip when the frame shape differs; a clip
  with the project's frame shape stays sharp. The clip inspector has **Focus
  point** and **Background blur** controls for each clip.
- **Sound effects library.** **Sound Effects...** offers eight built-in
  sounds: whoosh, click, pop, riser, ding, boom, swipe and success chime.
  Insert one at the playhead, or open it in a new sound tab.

## Still here from 1.4.0

- **Brand Kit** keeps the name, handle, two colours, font and logo.
  **Template Studio** and **Export Social Pack** use it.
- **Captions.** Add a caption, title or lower third, import or export SRT, and
  make captions from the sound with Whisper when it is installed.

## Known limits

- The slicer is a simple planner. It has no preview of the path, no retract
  and no tree support. Look at the G-code in a printer preview first.
- Support pillars are square and go straight down. They can touch the model
  below an overhang, so they are a starting point, not a finished print.
- The font maker draws pixel letters only. It does not trace a photo of a
  letter or read an OTF file.
- The music studio has four tracks and a two bar grid by default. The grid
  grows to eight bars, but the view shows one octave at a time, and the studio
  does not record from the microphone.
- The audio editor keeps its tracks in the tab while the tab is open. A mute,
  a solo or a level change is heard on the next Play. The project file does
  not store the sound of an audio tab: **Save As** writes the mix, and
  **Export Stems...** writes one file for each track.
- The pattern chart works up to 240 stitches wide. Very large charts are big
  pictures.
- The texture painter paints on the front view. It has no UV unwrap and no
  view to turn while you paint, so the paint stays with the front view. The
  paint is kept with the 3D tab and in the project file. The brush works on a
  384-pixel view and the paint scales to the map size you pick. The maps match
  that view, not another program's UV map.
- The world renderer uses flat shading and a painter's sort. It is a picture
  tool, not a ray tracer.
- The mockup HTML page is a starting page that matches the app-screen frame.
  It is not a full web design program.

## Tests

The suite passed **620 of 622 checks** on the last run, with 2 skipped (they
need PyTorch or the FreeCAD engine). The tests run on a 1920 x 1080 offscreen
screen, and two checks confirm that size and that the program window opens
in fullscreen on it.

To repeat the run, start `tests/test_editor.py` from the repository folder.
The tests open real windows, so they need a display. On a machine with no
screen, the command below gives Qt an offscreen display
(`QT_QPA_PLATFORM=offscreen`) and stops the runner from waiting for typed
input (`< /dev/null`):

```bash
QT_QPA_PLATFORM=offscreen python tests/test_editor.py < /dev/null
```

In PowerShell, run:

```powershell
$env:QT_QPA_PLATFORM="offscreen"; python tests/test_editor.py
```

The new checks cover each studio's output, the SVG, HTML, TTF, JSON, MIDI and
G-code files, the palette limits, the slicer layers and supports, the texture
maps, the world picture, the music mix and the Listen through speaker picker
in the audio, music and video editors. The audio editor checks add a
second track, edit one track, mute, solo and mix them, export the stems, click
a row in the wave, and copy the tab with all of its tracks. The brand kit
checks find its menu right of Help, see the On and Off label, switch the kit
off and on, confirm that the brand tools moved from File to the Brand Kit menu,
and confirm that templates and videos drop the handle and logo while it is off. They also open
every new window and read its settings, so a broken window fails the suite.
Three of the tools are run through the app itself, and one of them paints on
the model, checks the baked colour map, closes and opens the window again,
and saves and loads the project with the paint.
