# WayriCAD 5.3.2

Install all 27 plugins without refreshing a repository. [Download the offline kit](https://github.com/wayri/WayriCAD/releases/download/v5.3.2/WayriCAD-offline-5.3.2.zip), extract it completely and close KiCad. In the extracted folder with Python 3.10 or newer, run `python tools/install_suite.py` to preview, then `python tools/install_suite.py --apply` to install. Use `python3` on macOS or Linux. Restart KiCad.

The installer checks every bundled archive before writing, backs up existing plugin directories and leaves PCM registration unchanged. PCM may still display an older registered version. Optional solver environments are separate. For one plugin, use **Install from File** with its individual PCM ZIP, never the outer kit.

## If PCM says “Download is too large”

KiCad 10.0.6 limits repository descriptors to 20,480 bytes, package lists to 10 MiB and repository icons to 100 MiB. This release checks those limits on WayriCAD feed files. A server or proxy can also return an oversized HTML error page in place of JSON. Inspect the URL of each configured repository, including the official one, and retry when service resumes. The offline installer bypasses catalogue downloads but cannot repair a remote outage.

[KiCad downloader](https://gitlab.com/kicad/code/kicad/-/blob/10.0.6/kicad/pcm/pcm.cpp) · [WayriCAD feed](https://raw.githubusercontent.com/wayri/WayriCAD/develop/pcm/repo.json) · [Help for all plugins](https://github.com/wayri/WayriCAD/blob/v5.3.2/docs/HELP_INDEX.md)
