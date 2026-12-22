# Preset tools

Generators and test tools for Melange's own MilkDrop presets in `presets/`. The flatpak manifest ships those presets as the **Melange** category.

| File | What it does |
| --- | --- |
| `make_presets.py` | Generates most presets from compact specs: classics, kaleidos, the space and city fly-throughs, Tokyo, touge, … |
| `make_worlds.py` | Mountain, lava and forest flights, built on martin's "city lights v2" relief engine |
| `make_city.py` | City Lights remix, 3D and flight, also on martin's engine |
| `make_machinery.py` | Forge, steelworks and reactor, remixes of martin's "open machinery hazard" |
| `categories.py` | Puts each generated preset in `presets/<Category>/` |
| `validate.py` | Structural checks: sections, key names, numbering gaps |
| `render.sh` | Renders presets offscreen with libprojectM 4 and a synthetic beat, saves PNG frames, and prints FAIL if a shader didn't compile |
| `pmrender.c`, `build_pmrender.sh` | The offscreen renderer behind `render.sh`. The build script fetches and builds libprojectM into `~/.cache/milkdrop-test` |
| `milk-format.md` | Reference for the `.milk` format |
| `starter.milk` | A minimal, commented preset to copy from |

`make_worlds.py`, `make_city.py` and `make_machinery.py` need a Cream of the Crop checkout. They look for it at `~/Projects/presets-cream-of-the-crop`; set `CREAM_OF_THE_CROP` to use another path.

```sh
python3 tools/presets/make_presets.py      # regenerate (likewise the other make_*.py)
python3 tools/presets/validate.py presets
tools/presets/render.sh -t "5 15" presets/*/*.milk   # frames in /tmp/milkdrop-render/
```

Always look at the rendered frames. projectM falls back silently when a shader fails, and an "OK" only means the code compiled.

`skills/milkdrop-preset-authoring/SKILL.md` is a portable guide for LLMs writing presets. It covers the format, the EEL and HLSL pitfalls, and the techniques used here.
