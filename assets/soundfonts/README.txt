GeneralUser GS - the real instrument samples of the Music Studio.

File:    GeneralUser-GS.sf2 (32,319,396 bytes, unmodified)
Version: GeneralUser GS v2.0.3
Author:  S. Christian Collins - https://www.schristiancollins.com/generaluser
Source:  https://github.com/mrbumpy409/GeneralUser-GS
SHA-256: 9575028c7a1f589f5770fccc8cff2734566af40cd26ed836944e9a5152688cfe
License: GeneralUser GS License v2.0 (see LICENSE.txt in this folder).
         Free to use in software projects, and free to modify.

omp_create_audio.py reads this file with omp_audio_formats.read_soundfont and
plays its sampled notes for the studio sounds:
INSTRUMENT_SOUNDFONTS and KIT_SOUNDFONTS in omp_create_audio.py hold the
mapping from each studio sound to its General MIDI preset. The 106 pitched
sounds and the 13 drum kits each map to a preset of this bank. A few related
sounds share one preset: Sine lead and Sub bass use Sine Wave, and Organ pad
is Tonewheel Organ with a slow swell. KIT_DRUM_NOTES holds the bank keys for
the Orchestral and SFX kits, whose GM2 drum notes differ from the standard
map.
