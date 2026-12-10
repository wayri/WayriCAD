# QuickTherm native Marble 3D validation, 10 December 2026

Windows, KiCad 10.0.6, Python 3.11.5, Matplotlib 3.10.8 and native wx/Agg.
The smoke run created a hidden QuickTherm frame and dispatched orbit events
through its registered canvas callbacks at 960 × 700 pixels. A saved study
supplied the steady field. A fresh native solver run supplied 11 transient
frames. These timings apply to the local software renderer and scripted
events, without a live PCB Editor or physical input device.

| Check | Result |
| --- | --- |
| Original full-detail first draw on Marble | Still running after 101 process CPU seconds, when the owned benchmark was stopped |
| Accept the archived study and paint the first fast 3D view | 0.474 s |
| Orbit and repaint, 10 steps | 46.7 ms median (about 21 FPS) |
| Fresh saved-board transient solve, 11 retained frames | 24.446 s |
| Recolor a solved frame and refresh a pinned probe, seven changes | 83.2 ms median, with axes and camera preserved |

The archived study matched the [public Marble PCB](https://github.com/BerkeleyLab/Marble/tree/a426777d92c0f22a546d4740b419a3937e0c1f90).
The exact saved copy used for the run contained 1,006 footprints. The archive
supplied 995 component display targets and 3,871 drill contours. PCB SHA-256
4317235e5bfb8e7808cd4f05d938e0ce5472d107e8bd9035b9b3bbd2e3a633eb
matched before and after both checks.

The fast overview projects a single compound board clip per exterior field.
It batches footprint outlines and marker styles, keeps the Edge.Cuts contour,
and includes up to 32 of the largest saved drills with minor dimension at
least 1 mm. The detailed 3D path and individual layer views remain available.
Frame reuse requires an identical temperature scale, layer identities, cell
support, geometry references, and probe positions. It updates colors and labels
on the existing artists. A change to any of those inputs builds a fresh scene.

The fresh [Marble transient setup](../../quick_therm_plugin/studies/marble-transient.json)
uses illustrative power, cooling and material inputs. Its U1-position board
probe rose from 25.000 to 26.178 °C at 0.4 s. With U1 power set to 0 W at
0.5 s, the sample had fallen to 25.752 °C at 1.0 s. Revisiting frame 4
returned the same temperature and power. All eight tested steps preserved the
camera angles and limits, and the pinned probe followed the active frame.
These results characterize the saved-board thermal study and display. The source power and board-surface probe are study assumptions and results.

The focused native suite passed 23 tests. It includes projected retained-drill
coverage from both sides, exact full-detail layer restoration, support-change
fallback, pinned-probe refresh, and existing camera and selection workflows.
