# WayriCAD 5.3.4

## Component Arranger

- Hold preplaced components without changing KiCad lock flags. Move a completed block around fixed neighbours while retaining its relative spacing, sides and rotations.
- Screen pads, routing, vias, holes, board edges and keepouts before applying. The preview uses conservative envelopes. Native DRC on a detached copy remains required for custom rules and refilled zones.
- Keep unrelated duplicate placeholders as obstacles. Reject ambiguous selected references. Split large board snapshots at safe boundaries so KiCad can read them back.

## Planar Magnetics

- Design Rogowski windings, inductive pickups and speaker drivers. Inspect the winding, frequency sweep, phase and per-axis response, export JSON and place grouped copper.
- X, Y and Z represent independent orientations. Each placement generates one planar winding with open terminals. Provide the remaining leads, aperture and return as applicable. The linear models exclude cross-axis coupling, parasitic resonance and acoustic SPL.

## Installation

Refresh the WayriCAD PCM repository or use the [offline kit](https://github.com/wayri/WayriCAD/releases/download/v5.3.4/WayriCAD-offline-5.3.4.zip). Close KiCad before running the offline installer. Restart the editor after installation.
