# Stillroom

The name brings together still photography and a room of your own for keeping prints. The identity pairs a curl of photographic paper with a quiet, readable desktop interface.

![Silverprint signature, symbol and Windows icon](identity.png)

## The mark: Silverprint

The S is the curl of a photographic print. A fine channel through its centre lets the background show through as light along the second edge. The name is set in Instrument Serif Regular and supplied as outlines in every SVG, so the artwork renders the same on a computer without the font.

| Use | Light background | Dark background |
| --- | --- | --- |
| Horizontal signature, from 112 px wide | `lockup-light.svg` | `lockup-dark.svg` |
| Stacked signature | `stacked-light.svg` | `stacked-dark.svg` |
| Name only | `wordmark-light.svg` | `wordmark-dark.svg` |
| Symbol | `symbol-light.svg` | `symbol-dark.svg` |
| Symbol at 16–32 px (wider channel) | `symbol-small-light.svg` | `symbol-small-dark.svg` |
| One colour | `symbol-ink.svg` · `symbol-black.svg` | `symbol-white.svg` |

The Windows icon is the paper symbol on a forest tile (`tile.svg`), in both themes. Its 16–32 px frames are drawn from `tile-small.svg`, which opens the channel so it survives at taskbar size; 40–256 px frames come from `tile.svg`. `app-icon.png` and the files in `src-tauri/icons` are generated from these two masters.

Leave clear space around the artwork equal to the thickness of the S's upper stroke. Scale the whole signature together. On photography, place the mark on an area of even tone or use the tile.

The masters come from the approved kit in `Design originals/Silverprint`. In this copy the lettering of every signature and wordmark has been re-spaced so each letter pair has the same gap: the serifs of *i*, *l*, *l*, *r* and *o* no longer touch along the baseline. The symbols and tiles are unchanged.

## Colour and type

| Colour | Hex | Use |
| --- | --- | --- |
| Forest | #315749 | Primary actions, the light-mode symbol and the Windows tile |
| Ink | #202723 | Headings, reading text and light-mode lettering |
| Paper | #FAF9F6 | Application canvas and the dark-mode signature |
| Sage | #DFE7D8 | Selected navigation and grouped controls |
| Muted ink | #626B64 | Secondary text |

The interface's full palette, including dark mode, is defined as tokens in `src/tokens.css`.

Instrument Serif Regular sets the name and page titles. DM Sans sets navigation, controls and photo metadata. The bundled fonts carry the SIL Open Font License (see `licences/`). Use system monospace for physical file paths. Leave photographs in their original colours.
