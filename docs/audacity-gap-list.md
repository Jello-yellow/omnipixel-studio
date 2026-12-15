# Audacity compared with the OmniPixel audio editor

This list comes from reading our source (`omnipixel-v5.py`, the `AudioEditor`
class and its helpers) and the Audacity manual, not from running the app.

## Added since this list

- MIDI import into the Music Studio, and a piano roll over the full range.
- MusicXML import, and SoundFont 2 and SFZ instruments in the Music Studio.
- Tracker modules (MOD, XM and IT) open in the audio editor.
- A session project of tracks and clips, saved as `.ompa`, with stems export.
- More save types: AIFF, WMA, AC3, Opus, ALAC, CAF, WavPack and 32-bit
  float WAV.
- Tags, chapters, an M4B audiobook, a podcast RSS feed and a cover.
- A Music Studio song file (`.omms`) with the tracks and the notes.

What our editor has: one sound per tab, a wave view with a time ruler, drag
selection, playhead, zoom, level numbers, a spectrum view of the part on screen,
play/pause/stop, loop, 0.5x to 2x play speed, volume, cut, copy, paste, delete,
trim, silence, normalize, reverse, invert, insert 1 s, downmix, make stereo,
gain, fades, low-pass, high-pass, bass, treble, noise gate, compressor, echo,
reverb, change speed, undo/redo, record from the microphone, and open/save many
sound types through ffmpeg. The creator tools add loudness normalization in
LUFS, a music bed with auto ducking, a multitrack mix into a new tab, 24-bit
WAV save, export bit rates from 128 to 320 kb/s, and stereo takes that stay
stereo.

Audacity has all of that plus the items below. They are grouped by area and
ordered by how much work they are to miss.

## 1. The editing model (largest gap)

Audacity holds a project of tracks, each track a list of clips. We hold one
array. This one difference causes most of the missing tools.

- **Several tracks in one project**, with a mix of all of them on playback.
- **Clips inside a track**: move, trim, split and join them without cutting the
  sound by hand.
- **Track controls**: mute, solo, gain, pan, name, colour, height.
- **Mix and Render**, **Mix Stereo Down to Mono**, **Resample** per track.
- **Align Tracks** (to zero, to cursor, to each other) and **Sort Tracks**.
- **Sync-Lock Tracks**: keep sound and labels together when you insert or
  delete.
- **Split Stereo to Mono** and **Split Stereo Track**.
- **Label tracks**: named marks on a track, and labels created at the playhead.
- **Time Track**: a tempo curve across the project.
- **Time Shift tool**: drag a part of the sound to another time.
- **Envelope tool**: draw the volume over time instead of one number.
- **Draw tool**: change single samples.
- **Multi-tool**: one tool that selects, moves and changes, by where you click.
- **Edit > Clip Boundaries**: Split, Split New, Join, Detach at Silences.
- **Remove Special**: Split Cut, Split Delete, Trim Audio, Silence Audio.
- **Duplicate** a selection in place, and **Repeat** it N times.
- **Zero-crossing selection**: move the selection edges to a zero crossing, so a
  cut makes no click.
- **Region Save / Region Restore**: name a selection and get it back later.
- **Undo history window**: see the whole list and jump to a step.
- **Save the project as a file** (Audacity uses `.aup3`) with the tracks, clips,
  labels, effects and undo history. We can only write the final sound, so the
  edit cannot be continued later.

## 2. Recording

- **Pick the input device** and the host (WASAPI, MME, ASIO, loopback). We
  always use the default input.
- **More than two channels** at once.
- **Overdub**: hear the old tracks while you record a new one.
- **Append Record**: record onto the end of the same track.
- **Punch and Roll**: drop in over a mistake and keep rolling.
- **Timer Record**: start and stop at set times.
- **Recording meter with a scale and a peak hold**, shown while you record.
- **Sound-Activated Recording**: start on sound, stop after quiet.
- **A 600 s cap and a 10-minute limit** on a take (`MAX_SECONDS = 600`).

## 3. Effects we do not have

Pitch and tempo:

- **Change Pitch** (pitch only, tempo stays).
- **Change Tempo** (tempo only, pitch stays).
- **Sliding Stretch** (a change from one value to another over the selection).
- **Paulstretch** (extreme stretch).

Volume:

- **Amplify with clipping detection** (shows the most you can add safely). Our
  Apply Gain is a fixed dB box with no check.
- **Normalize options**: peak level, both channels together or separate, and DC
  offset removal. Ours always uses 0.98 of full scale.
- **Limiter**.
- **Compressor with attack, release, knee, make-up gain and peak/RMS choice**.
  Ours has threshold and ratio only.
- **Adjustable Fade** (curve shape, partial fades).
- **Studio Fade Out**.
- **Crossfade Tracks** and **Crossfade Clips**.

Repair and noise:

- **Noise Reduction with a noise profile** (Select a quiet part, Get Noise
  Profile, then reduce). Ours has a gate only, which mutes quiet parts.
- **Click Removal** for vinyl and old recordings.
- **Clip Fix** to rebuild clipped peaks.
- **Repair** for one short click.
- **Truncate Silence**: find and shorten quiet gaps.

EQ and filters:

- **Filter Curve EQ**: draw the curve.
- **Graphic EQ**: one slider for each band.
- **Notch Filter** (remove one hum or whistle).
- **Shelf Filter** as a separate effect with its own settings.
- **Classic Filters** (analog-style low/high/band).
- **Bass and Treble with separate corner frequencies.**

Delay, space and modulation:

- **Delay** with a changeable time and pitch-shifted repeats. Our Echo has a
  fixed mix and 5 repeats.
- **Reverb with room size, damping, wet/dry, stereo width and presets.** Ours
  has a mix number only.
- **Distortion** (several shapes).
- **Phaser**, **Tremolo**, **Wahwah**, **Vocoder**.

Special:

- **Repeat** the selection.
- **Effect preview** on a short part before you apply it.
- **Effect presets**, save and load, and **Repeat Last Effect**.
- **Realtime effects stack** on each track, so an effect can stay live and be
  changed later. Every change in our editor is destructive.

## 4. Generators (we have only "Insert 1 s Silence")

- **Tone** (sine, square, sawtooth) with a frequency and a length.
- **Chirp** (a tone that moves from one frequency to another).
- **Noise** (white, pink, brown).
- **Silence** with a chosen length.
- **DTMF Tones** (phone keypad tones).
- **Rhythm Track** (a click or drum pattern at a tempo).
- **Pluck** (a synthesized plucked note).
- **Risset Drum**.
- **Sample Data Import** (make sound from numbers in a text file).

## 5. Analysis

- **Plot Spectrum** window: a frequency graph of the selection, with FFT size,
  window type, log or linear axis and a peak readout. Our Analyzer is a small
  live bar view with no numbers and no window.
- **Contrast Analyzer** (speech against background level).
- **Measure RMS** as a dialog with numbers on the selection.
- **Beat Finder**.
- **Label Sounds** (find each sound between silences and label it).
- **Regular Interval Labels**.
- **Find Clipping** and **Show Clipping** in the wave. Our README says the
  editor has "a clip warning"; the code has no such warning.
- **Sample Data Export** (write the samples as a text file).
- **Analyze on a frequency selection**, and **Spectral Delete**,
  **Spectral Edit Multi Tool**, **Parametric EQ** and **Shelves**.

## 6. View and screen tools

- **Spectrogram view** for each track, and a **spectral selection** you can
  drag on the frequency axis. We have a small FFT bar view, not a spectrogram
  you can edit.
- **Waveform (dB) view** and **Waveform (dB) with clipping**.
- **Vertical zoom** per track (we have one wave-size slider for all).
- **Time ruler formats**: hh:mm:ss, seconds, samples, film frames, and a
  selection readout below the ruler.
- **Snap to a chosen point** (zero crossing, clip edge, label).
- **Play-at-Speed with pitch change**, and **scrubbing** with the mouse or a
  jog control. Our play speed changes tempo only.
- **Loop region on the ruler, loop play** across tracks.
- **Mixer window**, **Playback and Recording meters**, **Karaoke view**,
  **Timeline**.
- **Track colour and theme choice**, and a dark/light theme for the wave area.
- **Keyboard shortcut editor** for every command.
- **Drag and drop a sound file onto the audio tab.** Only the audio converter
  list accepts drops today.
- **Open Recent** for sound files (the image side has it, the sound side does
  not).

## 7. Files and sound quality

- **A real sample rate for every step.** A copy with another rate is refused on
  paste instead of being resampled. Audacity resamples.
- **32-bit float project files and dither.** We save 16-bit and 24-bit WAV,
  but not a 32-bit float project.
- **Import keeps 24-bit.** `read_audio_file()` asks ffmpeg for `pcm_s24le` now,
  so the first edit keeps more of the source than the old 16-bit import did.
- **More export types**: AIFF, AC3, WMA, Opus, CAF, AMR, WAV 32-bit float,
  FLAC 24-bit, and OGG/MP3 quality settings. Our Save As offers WAV, MP3, FLAC,
  OGG and M4A at one fixed quality (192 kb/s).
- **Export Multiple** (one file per track or per label).
- **Export Labels** and **Import Labels**.
- **Import MIDI**, **Import Raw Data**.
- **Metadata tags** (title, artist, album, comments) written into MP3, M4A,
  FLAC and OGG.
- **Save Project / Save Project As** with an undo history on disk.
- **Share Audio** (upload to a service). Audacity has this; we have none.

## 8. Plugins and automation

- **Plugin Manager**: turn effects and analyzers on and off.
- **Third-party effects**: VST3, VST2, LV2, LADSPA, AU and Nyquist.
- **Nyquist Prompt**: write an effect in a small language.
- **Macro Manager**: a named chain of commands, run on one file or on many.
  Our audio converter does batch file conversion only, not edits.
- **Scripting** from another program (Audacity has a pipe and a mod-script
  interface).
- **Effects chain** saved and reused across projects.

## 9. Small defects found while reading

- `write_wav()` writes 16-bit by default, so the playback temp file is still
  16-bit. A save can ask for 24-bit now.
- `paste()` refuses a copy from a sound with another rate, but the same sound
  can be opened at another rate with no warning.
- Recording stops adding samples after 600 s with no message to the user.
- Undo keeps 60 full copies of the sound in memory (`_begin_change`), so a long
  stereo file uses a lot of RAM. Audacity keeps a change list on disk.
- The README lists "a clip warning" in the audio view; the code has none.

## Suggested order of work

1. Finish the data work: 32-bit float save, rate conversion on paste, the
   600 s cap message, and the missing clip warning. Stereo record, 24-bit
   save and 24-bit import are done.
2. Add the cheap and often-used effects: Change Pitch, Change Tempo, Limiter,
   Noise Reduction with a noise profile, Repeat, Tone and Noise generators,
   Plot Spectrum.
3. Add a clip and track layer to the model, with a project file. This unlocks
   multitrack, labels, crossfade, mix and render, and realtime effects.
4. Add the plugin path (VST3 and LV2 through a host, or a small internal plugin
   format) and a macro chain for batch edits.
