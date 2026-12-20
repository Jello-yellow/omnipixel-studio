# OmniPixel Studio 1.5.2

This release adds a QR code and barcode maker, a Music Score page in the Music
Studio, song maps and markers, channel and multi-track edits in the audio
editor, and faster previews on a graphics card. The tools from 1.5.0 and 1.5.1
stay the same. The full 1.5.1 notes are in
[docs/release-1.5.1.md](release-1.5.1.md).

## QR Code and Barcode Maker

**File > Create > QR Code and Barcode Maker...** makes a QR code from a link or
from text. Pick the size from 256 x 256 to 2048 x 2048 px, the error
correction level (Low, Medium, Quartile or High), and the colour of the code
and the background. A clear edge of four modules goes around the code, so a
phone camera finds it.

The same window makes **EAN-13**, **EAN-8**, **UPC-A**, **Code 128** and
**Code 39** barcodes. Set the width, the bar height, the colour of the bars
and the background, and tick the box to print the number or the text under
the bars. EAN and UPC numbers may go in without the check digit, and the maker
adds it. A wrong check digit is refused with a message that gives the right
digit. The code opens in a new picture tab, where all of the image tools work
on it and **File > Export As** saves it.

The tool uses two pure Python packages, `segno` and `python-barcode`, which
are in `requirements.txt` and in the builds.

## Music Score

The Music Studio has a **Music Score** tab at the right of the track tabs. It
shows the notes on a staff: one row for each track, with bar lines, note
lengths, sharps, ledger lines and a percussion line for the drums. The score
follows the notes and the tempo.

The **SCORE SETUP** box changes the page:

- **Title** and **Composer** name the score.
- **Time** sets the time signature: 4/4, 3/4, 2/4, 5/4, 6/4, 2/2, 3/2, 6/8,
  9/8, 12/8 or 7/8. It also changes how many steps fill a bar.
- **Bars per row** sets the number of bars in each row.
- **Clef** picks Auto, Treble or Bass for the pitched tracks.
- **Transpose** moves the score by up to 24 semitones without changing the
  tune.
- **Key signature** shows the sharps or flats of the Key and scale.
- **Bar numbers** writes the bar number above each row, and **Note names**
  writes the letter of each note in its head.

**Save PNG...** writes the page as a picture. **Save PDF...** writes an A4 PDF
with as many pages as the score needs. **Save MusicXML...** writes a MusicXML
file with the same title, composer, time signature, key signature, clef and
transpose, and **Import Notes...** reads it back.

## Song maps and markers

The Music Studio controls now sit in four boxes above the track tabs: **SONG**
(tempo, bars, swing, human feel, key and snap), **MIX & MASTER**, **SAMPLE &
FILES**, and **CHORDS & TOOLS**. Each box fills its row before it wraps, so
the boxes stay short and the grid gets most of the window.

A map strip sits above the grid and shows the bars and the tempo, meter, key
and markers of the song. It draws the meter and time signature of each bar, a
tempo line, and a coloured mark for each change.

- **Tempo Map...** sets a new tempo at any step or bar. **Ramp** glides smoothly
  from the previous tempo to the new one. **Snap changes to bar starts** keeps
  the changes on the first step of a bar.
- **Meter Map...** changes the time signature at any step. A bar uses the
  meter that starts it.
- **Key Map...** changes the key and scale at any step. New notes can snap to
  the key of their bar.
- **Markers...** names the parts of the song, such as Intro, Verse or Chorus.
- **Copy...** copies the tempo, meter and key changes and the markers from one
  range of steps to another.
- **Undo** takes back the last map change, and **Reset** clears the changes and
  the markers.
- **Metronome** plays a click on each beat during preview, with a stronger
  click on beat 1.

Click the strip to jump to a step. Drag a mark to move it. Double-click a mark
to edit it, or double-click a clear spot to add a tempo change. The maps and
markers are saved in the `.omms` sample. **Save MIDI** writes the tempo map,
time signatures, key signatures and markers in its conductor track, and
**Import Notes...** reads a MIDI file with them.

## Music Studio sound and tracks

- **Tracks to Audio Editor.** The **Tracks to Audio Editor** button, at the
  bottom right of the Music Studio window, opens the stems as separate tracks
  in a new audio editor tab. There is one track for each Music Studio track
  that has notes or drum hits, named after the track and its sound, such as
  `Lead (Square lead)`. Each stem is dry: it keeps the track's sound, level,
  pan and sends, but has no loudness aim, glue or width.
- **Sound bank.** Each of the 106 pitched sounds and 13 drum kits maps to a
  real preset of the GeneralUser GS bank. A few related sounds share one
  preset, such as Sine lead and Sub bass. Each preset is set to a close
  loudness. The **Organ pad** is the drawbar organ with a slow swell.
- **Drum keys.** The drum kits use the General MIDI drum keys, except the two
  GM2 kits whose notes mean something else. In the **Orchestral kit** the
  hi-hats are at keys 27 and 29 and the concert cymbal at 59. The **SFX kit**
  has no drum sounds, so its eight pieces use the closest effects.
- **Velocity.** The velocity curve follows the SoundFont 2 rule, so a softer
  note is a little quieter and darker but never drops away.
- **Built-in synthesiser.** When the sound bank file is missing, the studio
  falls back to its own synthesiser with a recipe for every one of the 106
  sounds and 13 kits, written after how the real instrument sounds.
- **Sound search.** Double-click the Sound list to turn it into a search box,
  and type part of a name to find a sound.

## Audio editor

- **Left and right channels.** On a stereo track, drag on the upper **L** lane
  of the wave to select and edit only the left channel, or on the lower **R**
  lane for only the right channel. Drag from one lane across the other, or
  press **Both** in the **EDIT** box, to edit both channels. The **Left** and
  **Right** buttons pick a channel without a drag. The picked lane is bright
  and marked **L** or **R**, and the other lane is dim. Effects, gain, fades,
  silence, normalize, reverse, invert and delete change only the picked
  channel, and the status line says which channel changed. Delete on one
  channel clears that part of the channel and keeps the other channel and the
  timing. Edits that change the length or the channel count (trim, paste,
  insert silence, change speed, Downmix to Mono, Make Stereo) change the whole
  track.
- **Several tracks at once.** Drag up or down across track rows to highlight
  more than one track. Each highlighted track shows the highlight on its
  picked lanes. Effects, gain, fades, silence, normalize, reverse, invert,
  delete, trim, paste and insert silence then change every highlighted track
  over the same time range. One **Undo** step restores all of them. The
  right-click menu has **Highlight Tracks** with **This Track Only** and
  **All Tracks**, and **Select All** highlights every track. A click on a
  track row highlights that track alone again.
- **TRACKS button row.** The **TRACKS** buttons above the wave fill one row
  when the panel is wide, and move to the next row only when the row is full.
- **Empty wave.** When the tab has no sound, a click on the empty wave opens
  the **Open Sound** file box.

## Speed

- **Maximum preview size.** **View > Speed and Memory** has four preview
  sizes now: Fast, Balanced, Best quality and Maximum. Maximum shows up to
  32 million pixels, and 64 million when you zoom in on a 16-core, 16 GB
  computer. The preview caps grow with the CPU core count and RAM, up to 8
  times the base caps for a very fast computer. The app picks a size for the
  computer on first start: Fast on a small computer, Maximum on a strong one,
  Balanced otherwise. Your choice is kept.
- **Compact card graphs.** Four smaller graphs in `assets/` are picked for the
  steps a picture uses:
  `omp_tone_colour_light.onnx` (tone and colour only),
  `omp_tone_colour_hue.onnx` (with the hue turn),
  `omp_tone_colour_detail.onnx` (with clarity, sharpness and deblur) and
  `omp_tone_colour_hue_detail.onnx` (all of those steps). The full graph stays
  as the fallback. On the test PC a tone and saturation drag runs about 3
  times faster on the card, and the full tone, colour and detail set about 2
  times faster.
- **Card routing by cost.** Automatic mode sends work to the card only when
  the active CPU steps cost more than the card path. Simple exposure or
  contrast changes stay on the CPU. On first use the app measures this
  computer's CPU and card once in the background, then scales the cost
  numbers, so a faster or slower computer gets the right path. The first
  preview does not wait for the test.
- **Video export workers.** Long image-based exports render frames in worker
  processes up to one worker per CPU core. The frame memory budget grows with
  the computer's RAM, and the work limit scales with the CPU core count.

## Docs, requirements and source copy

- The Read me covers the code maker, the channel and multi-track edits, the
  Music Score, the song maps and markers, and the new speed features.
- `docs/card-support.md` describes the four compact graphs and the cost-based
  routing.
- `requirements.txt` adds `segno` and `python-barcode`.
- The `source` folder in the installer and the zip includes
  `omp_create_codes.py` and the card graphs in `assets/`.

## Tests

The suite passed **666 of 668 checks** on the last run, with 2 skipped (they
need PyTorch or a ready graphics card). The new checks cover the speed sizes
and the preview caps, the cost model and the background speed test, the QR
code and barcode maker, the Music Score and its options, the MusicXML and the
PDF output, the TRACKS button row, the Music Studio boxes, the instrument
sounds and drum kits, the per-track export to the audio editor, the channel
effects, channel picking, the per-track and multi-track highlight, and the
empty-wave click.
