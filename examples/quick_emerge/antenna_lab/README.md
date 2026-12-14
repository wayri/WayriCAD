# Quick EMerge antenna lab

[Explore all three boards in KiCad WebView and watch the walkthrough](https://wayri.github.io/wayricad/antenna/) · [Download the KiCad projects](https://wayri.github.io/assets/demos/quick-emerge/antenna-lab.zip) · [Study data](https://wayri.github.io/assets/demos/quick-emerge/Quick-EMerge-studies.zip)

![Coupled array radiation and XZ cut](https://wayri.github.io/assets/demos/quick-emerge/Quick-EMerge-cover.jpg)

## Open a study

1. Extract the project ZIP. Open a folder's .kicad_pro in KiCad 10 and open PCB Editor. These are board-only demonstrations. Inspect the front copper and switch to B.Cu for ground.
2. Open Quick EMerge (beta). Choose Files, load a setup from the same folder and preview the geometry. The EM solver builds the parametric template in the JSON. Editing a PCB polygon does not update that template.
3. Run with the supported EMerge environment. The example used EMerge 3.0.4 and SuperLU. Switch on Show results and inspect 3D fields, 2D probes or the combined radiation views. Runs can take several minutes and substantial memory. The video omits solve time.

| Folder | Setup | Try this |
| --- | --- | --- |
| dual-feed | paper-setup.json | Rotate the 2.45 GHz E-field plane 2 mm above the 27 mm square. Use the 2D probe to read the sampled field. |
| inset | tune-setup.json | Sweep five lengths from 19 to 25 mm for 10 dB return loss at 3 GHz. The board shows the selected 22 mm element. The setup starts at 23 mm. |
| array | 0-setup.json and 35-setup.json | Run the two 2×2 excitations separately. Compare the XZ cuts. On this coarse mesh the strongest sampled directions were 0° and 22°. |

## Geometry and limits

[Rezaeipour and Sadeghzadeh (2021)](https://arxiv.org/abs/2106.07291) provide the square patch dimensions. Two ideal orthogonal feeds replace the switching network. The 70 mm board is an assumption. This model did not reproduce the published impedance match.

[Verho et al. (2023)](https://doi.org/10.3390/s23031324) provide the 3 GHz frequency, 40 mm pitch and substrate properties. The coupled example uses four inset-fed patches and omits the active electronics. The [interactive ideal 4×4 steering example](https://github.com/wayri/WayriCAD/tree/develop/examples/quick_emerge/research_antennas) is a separate array-factor calculation. The sampled return loss rose from 7.84 to 12.15 dB for the isolated element. Mesh convergence and hardware performance remain unverified.

Each template has ideal zero-thickness conductors and full ground. The PCB representations use 35 µm copper and a 0.51 mm ground setback. P markers sit 0.31 mm inside the feed edges, and REF1 marks ground. These copper-only markers identify ports for inspection. They do not implement coaxial launches, matching networks or connectors. The array's P1 and P2 are on the lower row, left to right, then P3 and P4 above. These models are for study only.

KiCad 10.0.6 native DRC on each board reported zero violations and zero unconnected items. That check covers saved board geometry only.
