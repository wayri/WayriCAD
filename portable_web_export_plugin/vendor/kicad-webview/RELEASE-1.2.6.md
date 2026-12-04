# KiCad WebView 1.2.6

- Compact schematic tree rows preserve room for sheet names in narrow embeds, even for deeply nested sheets. Find a sheet searches saved names and paths without changing branch expansion.
- PCB cross-selection can switch between two occurrences of the same schematic file. Exact saved occurrence paths take precedence, and newer selections cancel pending automatic sheet switches.
- Connector arrows in the schematic block diagram use diagram-specific SVG identifiers so multiple embeds can render them independently.
