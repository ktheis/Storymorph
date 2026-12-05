Disclaimer: Files in this repository, including readme and synopsis, were written and assembled by Gemini 4 Neon medium in an Antigravity harness, based on my instructions given in a three-day span of developing and testing the jmol mcp server in 2026. Some of the conversations are documented in the example directory. The original version of storymorph was hand-coded by Karsten Theis in 2021 and is documented on Proteopedia in the jmol/storymorph page.

# Storymorph

**Storymorph** is a Jmol macro suite for creating smooth, chemically sensible conformational morphs between two structures of a macromolecule by combining **rigid-body domain rotation/translation**, **connectivity-preserving anchors**, and **linear interpolation**.

This repository packages:
- **`StorymorphV3.spt`** — The Jmol macro library (V3).
- **`jmol_mcp_server.py`** — A zero-dependency Python stdio MCP (Model Context Protocol) server for headless Jmol script execution, syntax checking, and image rendering.
- **`storymorph_best_practices.md`** — Practical Jmol scripting gotchas, domain-design patterns, and debugging rules distilled from real sessions.
- **`examples/`** — Worked morph scripts (UvrB P-loop, Citrate Synthase, Mfd/TRCF, and Cyclohexane), a synopsis file (`examples/SYNOPSIS.txt`), and the paired AI conversation transcripts (`.md`) that produced them.

---

## Using Storymorph (Humans)

1. Open **Jmol** (desktop or JSmol) with `StorymorphV3.spt` in your working directory.
2. Load two conformations of your molecule, then load the macros:
   ```jmol
   load files "=1cts" "=2cts"
   delete water
   script "StorymorphV3.spt"
   ```
3. Define the two structures and a list of rigid domains `[move_selection, anchor_selection, superposition_selection]`:
   ```jmol
   structures = [{1.1}, {2.1}]
   large_dom = common_atoms({1.1 and (1-274 or 381-437)}, {2.1 and (1-274 or 381-437)})
   domains = [
     [large_dom,  {(10-274 or 381-425) and *.CA}, {(10-274 or 381-425) and *.CA}],
     [{275-380},  {(274 or 381) and *.CA},        {275-380 and *.CA}],
     [{CIT},      {238 and *.CA},                 {CIT}]
   ]
   superimpose(structures, domains, 1)
   ```
4. Display `model 1.1` (for seamless loops) and run the morph:
   ```jmol
   model 0
   display 1.1 and (5-434 or CIT)
   morph(20, structures, domains, {"palindrome": 1, "easing": "cosine", "delay": 0.06})
   ```

### Key V3 Functions
- `morph(steps, structures, domains, [timing], [opts])` — Live morph playback. Supports an options hash (`delay`, `palindrome`, `easing` (`"linear"` | `"cosine"`), `hold_start`, `hold_turn`, `hold_end`, `restore`, `pause`, `skiplinear`, `skiprigid`, `savefiles`, `prefix`) with backward-compatible `morph_<key>` global fallbacks.
- `morph_frame(progress, structures, domains, [timing], [opts])` — Jump directly to any `progress` in `[0, 1]` without restoring coordinates (for inspecting midpoints, measuring contacts, or rendering stills).
- `morph_bake(steps, structures, domains, [timing], [opts])` — Bake frames into a single multi-model PDB file (`"filename": "morph_trajectory.pdb"`) for native Jmol `animation` playback, scrubbing, or `capture`.
- `common_atoms(sel1, sel2)` — Automatically intersect two selections by `(chain, resno, atomName)` (filtering altlocs) to handle point mutations or missing sidechain atoms.
- `show_domains(structures, domains, [delay_sec])` — Visualize domains and anchor icons interactively (default), as a static color-coded overview (`delay_sec = 0`), or timed (`delay_sec > 0`).
- `superimpose()`, `matched_residues()`, `atom_order()`, `storymorph_demo()` — Alignment and atom-correspondence helpers.

See [Proteopedia: Jmol/Storymorph](https://proteopedia.org/w/Jmol/Storymorph#Worked_examples) for additional background and worked examples.

---

## Using the Full Package with GenAI

LLMs frequently struggle with Jmol Math syntax and 3D steric geometry when writing morph scripts blind. Combining **`StorymorphV3.spt`**, **`storymorph_best_practices.md`**, and **`jmol_mcp_server.py`** lets an AI coding assistant write, execute, measure, visually inspect, and refine Jmol scripts in a tight feedback loop.

### 1. Configure the Local Jmol MCP Server
`jmol_mcp_server.py` requires only Python 3.8+ and a local Jmol installation (`JmolData.jar` and `Jmol.jar`). Register it in your MCP client configuration (e.g., `mcp_config.json`):

```json
{
  "mcpServers": {
    "jmol": {
      "command": "python",
      "args": ["/path/to/storymorph/jmol_mcp_server.py"],
      "env": {
        "JMOL_DATA_JAR": "/path/to/jmol/JmolData.jar",
        "JMOL_JAR": "/path/to/jmol/Jmol.jar",
        "JMOL_WORKDIR": "/path/to/storymorph"
      }
    }
  }
}
```

The server exposes four tools over stdio JSON-RPC:
- `run_jmol_script` — Execute Jmol scripts headlessly via `JmolData.jar` and return `stdout`, `stderr`, and structured Jmol compiler/runtime errors.
- `run_jmol_file` — Run an existing `.spt` file with optional arguments.
- `check_jmol_syntax` — Fast syntax check (`JmolData.jar -c`) without downloading PDB files.
- `render_jmol_image` — Render a scene headlessly via `Jmol.jar -n` (prefer `JPG` format) so multimodal models can visually inspect framing, clashes, and styling.

### 2. Recommended GenAI Workflow
1. Point the assistant to `StorymorphV3.spt` and `storymorph_best_practices.md`.
2. Let the assistant probe the PDB structures with `run_jmol_script` (checking chains, atom counts, altlocs, ligands, and domain RMSDs) before writing the full script.
3. Use `morph_frame(0.5, ...)` in headless Jmol to test `flag = 0` vs `flag = 1` quaternion paths, check hinge bond lengths, and measure inter-domain clashes.
4. Use `render_jmol_image` on start, midpoint, and end frames to verify camera orientation and visual clarity.

---

## Examples

See [`examples/SYNOPSIS.txt`](examples/SYNOPSIS.txt) for a summary of all included morphs:
- **UvrB P-loop peptide flip (`1D9X` → `1D9Z`)**: `examples/uvrb_ploop_morph.spt` + `examples/uvrb_ploop_morph.md`
- **Citrate Synthase domain closure (`1CTS` → `2CTS`)**: `examples/citrate_synthase_morph.spt`, `examples/citrate_synthase_spacefill.spt` + `examples/citrate_synthase_morph.md`
- **Mfd (TRCF) 4-state rearrangement (`2EYQ` → `6X26` → `6X2F` → `6X2N`)**: `examples/mfd_morph.spt`, `examples/mfd_morph_ca_spacefill.spt` + `examples/mfd_morph.md`
- **Cyclohexane chair–boat–chair ring flip**: `examples/cyclohexane_chair_boat_chair.spt` + `examples/cyclohexane_chair_boat_chair.md`

---

## License

`StorymorphV3.spt` is licensed under **CC-BY-SA** (Karsten Theis).
