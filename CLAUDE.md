# Storymorph: instructions for AI agents

This repo builds conformational morphs between two structures of a molecule
using the Jmol macro library `StorymorphV3.spt` (rigid-body domain motion +
connectivity-preserving anchors + linear interpolation). You may have a
headless Jmol MCP server (`jmol_mcp_server.py`) available. Use it to run,
measure and look at your work instead of writing scripts blind.

Use **V3** only. Earlier versions are in the repo for reference.
`StorymorphV3.spt` is CC-BY-SA (Karsten Theis): do not modify it unless the
user asks. If a doc in this repo disagrees with the V3 source, trust the source
and tell the user about the discrepancy.

## Read first (in this order)
1. `storymorph_best_practices.md` (Jmol syntax gotchas, domain and anchor rules)
2. `examples/SYNOPSIS.txt` (pick the closest example; then read only that
   example's `.spt`; open its `.md` transcript only when you need the reasoning,
   since transcripts are long)
3. The function list in the header comments of `StorymorphV3.spt`

## Tools (MCP server `jmol`)
- `run_jmol_script`, `run_jmol_file`: real validation. Use `print` to inspect.
  Raise `timeout_seconds` for large structures or PDB downloads (default 60 s).
- `check_jmol_syntax`: coarse syntax check only. It does not catch unknown
  commands, bad atom expressions or runtime errors.
- `render_jmol_image`: returns an image inline. Use JPG (headless PNG can be
  rejected by strict decoders). Look at the image; do not just assume it is fine.

If the MCP tools are not available, run `JmolData.jar` (scripts, measurements)
and `Jmol.jar -n` (rendering) from the shell using the same flags as in
`jmol_mcp_server.py`, and view the image files. Check Java and the
`JMOL_DATA_JAR` / `JMOL_JAR` environment variables first.

## Workflow
1. **Smoke test:** run `print "ok"` through `run_jmol_script`. Fix the setup
   before doing anything else.
2. **Load and probe:** `load files "=XXXX" "=YYYY"`, `delete water`, then
   `script "StorymorphV3.spt"`. Report chains, atom counts, altlocs, ligands,
   missing residues and sequence differences between the structures.
   Loading V3 does not run the demo; only `storymorph_demo()` does.
3. **Make atom sets correspond:** use `common_atoms(sel1, sel2)` for mutations,
   missing side chains, altlocs. It matches by (chain, resno, atom name), but the
   pairing used later is positional, so check `atom_order()` on one small
   domain. Use `matched_residues()` to find gaps.
4. **Propose domains and anchors to the user in plain language** before writing
   the full script: which parts are rigid, where the hinges are, what is
   superimposed. Superimpose on the rigid core, *excluding* the region that
   moves.
5. **Test with `morph_frame(p, structures, domains, timing)`** at p = 0, 0.5, 1:
   hinge bond lengths, inter-domain clashes, ligand clearance. For rotations
   near 180 degrees, compare `flag = 0` and `flag = 1` in `timing`.
6. **Render** frames 0, 0.5 and 1 and look at them. Check orientation, framing,
   what is displayed, and whether anything is frozen or flying off.
7. **Write the final script** to `my_morphs/` (create it if needed). Do not edit
   or overwrite anything in `examples/`.

## Domain and anchor rules
- Each domain is `[move_selection, anchor_selection, superposition_selection]`.
  `[move]` and `[move, anchor]` are also accepted (missing parts default to the
  move selection).
- Move selections must not overlap across domains. Only atoms in some domain
  move; anything displayed but not in a domain stays frozen.
- An anchor must be wholly inside or wholly outside its move selection.
  External anchor: the domain follows the other domain's atoms (keeps hinge
  connectivity). Internal anchor: the anchor point interpolates linearly
  between its two original positions.
- **Order the `domains` list so a domain containing another domain's external
  anchor atoms comes BEFORE that dependent domain.** Domains are placed in list
  order, and the anchor's current position is read at that moment.
- The superposition set needs at least 3 atoms, with identical count and
  order in both structures.
- For peptide flips and other local motions, partition at the **atom** level
  (e.g. the 3-atom peptide plane with Calpha anchors), not whole residues.
- For multi-state or very large rearrangements, a direct rigid-body path may
  clash; consider routing through an intermediate structure and staggering
  domain timing (`[start, end, flag]`).

## Gotchas
- **`morph_frame()` does not restore coordinates, and calling it again on
  already-morphed coordinates gives wrong results.** Save and restore:
  ```jmol
  orig = {all}.xyz.all
  morph_frame(0.5, structures, domains, timing)
  // measure / render
  {all}.xyz = @orig
  ```
  Restore the same way before calling `morph()` or `morph_bake()` after
  `morph_frame()`.
- **Headless runs:** `morph()` delays and holds for several seconds by default.
  For testing use `morph_frame()`, or pass
  `{"delay":0, "hold_start":0, "hold_turn":0, "hold_end":0}`.
- `show_domains(s, d)` without a third argument calls `pause`; headless, use
  `show_domains(s, d, 0)`. The static form leaves the structures superimposed
  and offset; restore coordinates before morphing.
- **`morph_bake()`** writes the *visible* atoms of both structures. Set
  `display` first, and check the atom count in the first MODEL.
- For seamless 1 -> 2 -> 1 loops use `model 0`, then `display` atoms of `1.1`
  (plus any ligands from `2.1`), and `{"palindrome": 1}`.
- Options go in a hash (`{"easing": "cosine", "palindrome": 1, "delay": 0.06}`).
  The old `morph_<key>` globals still work as a fallback.

## Jmol syntax pitfalls
- Keep the entire atom expression inside one `{...}`:
  `{(17-40 or 51-89) and chain=A and alpha}`. Do not put `:A` or `and` outside
  the braces.
- `structures = [{1.1}, {2.1}]` (or `[{1.1 and protein}, {2.1 and protein}]`).
  Not `({1.1} and protein)`.
- `compare(a, b, "STDDEV")` is valid; `"RMSD"` is not.
- Inside `for` loops, avoid `{1.1 and resno=r and *.CA}` (can throw a
  NullPointerException). Use `s = {resno=@r}; a = (s & {1.1 and *.CA})`.
- Select all labeled atoms together before `font label` / `color label`.

## Scientific discipline
- A smooth morph is an interpolation, not evidence of a real pathway. Check and
  report resolution, B-factors, missing or disordered regions, torsions
  (phi, psi, omega) and steric contacts before saying a change is biological
  rather than a modeling or crystal-packing difference.
- State your assumptions (domain boundaries, hinge choice, anchor choice) so the
  user can challenge them.
