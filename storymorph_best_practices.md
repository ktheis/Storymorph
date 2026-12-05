# Best Practices & Gotchas for Jmol `Storymorph.spt`

A practical guide for humans and AI assistants writing Jmol morph scripts with [Storymorph.spt](Storymorph.spt), distilled from real debugging sessions (both with and without a headless Jmol MCP server).

---

## 1. Loading & Hosting `Storymorph.spt`

- **Load structures *before* `script "Storymorph.spt"`:**
  Lines 464–484 of `Storymorph.spt` check `if ({all}.length == 0)` and automatically download and run the `1prw`/`1cll` calmodulin demo if no atoms are loaded yet. Always run `load files ...` first, then `script "Storymorph.spt"`.
- **Proteopedia URLs are blocked outside Proteopedia (AWS WAF / CORS):**
  - Inside a Proteopedia page (JSmol in a browser that already holds the site's WAF cookie), `script "/images/a/a2/Storymorph.spt"` works.
  - From desktop/headless Jmol or external JSmol pages (e.g., St. Olaf `simple.htm`), fetching `https://proteopedia.org/images/a/a2/Storymorph.spt` or `https://proteopedia.org/wiki/images/a/a2/Storymorph.spt` returns an **AWS WAF JavaScript challenge HTML page**, causing a `script compiler ERROR` or leaving all Storymorph functions undefined (`matched_residues` → `command expected`).
  - **Workaround:** Either keep a local copy of `Storymorph.spt`, host it on a direct raw CORS-friendly URL (e.g., GitHub raw), or **embed lines 1–443 of `Storymorph.spt`** (omitting the auto-running demo block) at the top of a single self-contained `.spt` script.

---

## 2. Jmol Atom-Expression & Scripting Gotchas

These are the most frequent syntax mistakes GenAI makes when generating Jmol Math for Storymorph:

| Mistake | Why it fails | Correct Jmol syntax |
| :--- | :--- | :--- |
| `align = {17-40,51-89}:A and alpha` | Comma-separated ranges + `:A` outside braces throws `script ERROR: invalid argument` | `align = {(17-40 or 51-89) and chain=A and alpha}` |
| `align = ({17-40} or {51-89}) and :A and alpha` | Mixing `and :A` outside `{...}` fails in Jmol Math | Keep the entire atom expression inside **one** `{...}` block |
| `structures = [({1.1} and protein), ({2.1} and protein)]` | `({1.1} and protein)` is not a valid atom-set expression; lengths evaluate to `-1` | `structures = [{1.1}, {2.1}]` (or `[{1.1 and protein}, {2.1 and protein}]`) |
| `compare(a, b, "RMSD")` | `"RMSD"` is not a valid option (`eval ERROR`) | `compare(a, b, "STDDEV")` |
| `{1.1 and resno=r and *.CA}` inside `for (var r FROM [...])` | Triggers `java.lang.NullPointerException` in Jmol | `s = {resno=@r}; a = (s & {1.1 and *.CA})` |
| Setting `font label` after selecting only one atom | Label font/color/offset only apply to the **currently selected** atoms | Select **all** labeled atoms together before `font label`, `color label`, `set labelFront true` |

---

## 3. Superposition & Alignment Strategy

- **Exclude the moving region from the alignment selection:**
  When morphing a local conformational change (such as a P-loop), superimpose on the rigid structural core *excluding* the loop (e.g., `{(17-40 or 51-89 or 116-150) and alpha}` instead of `{15-150 and alpha}`), so the alignment does not artificially minimize the very motion you want to inspect.
- **Two calling conventions for `superimpose()`:**
  - `superimpose(structures, single_domain)` — takes a single atom set (e.g., `superimpose(structures, {15-150 and alpha})`).
  - `superimpose(structures, domains, nr)` — takes the 2D `domains` array and a 1-based domain index `nr`, aligning on `domains[nr][3]`.
- **Check atom correspondence before morphing:**
  Use `matched_residues(sel1, sel2)` and `atom_order(sel1, sel2)` to catch missing N/C-terminal residues, missing sidechain atoms, or alternate locations (`altloc`). If altlocs differ, filter with `(altloc="" or altloc="A")`.

---

## 4. Designing Domains, Anchors, and Timing

- **Storymorph's 3-element domain entry:**
  Each entry in `domains` is `[move_selection, anchor_selection, superposition_selection]`:
  1. `move_selection` (`domains[j][1]`): Atoms that actually move. Must be **strictly non-overlapping** across domains.
  2. `anchor_selection` (`domains[j][2]`): Must be **wholly inside** or **wholly outside** `move_selection` (never partially overlapping). An external anchor keeps a moving domain connected to an adjacent domain; an internal anchor keeps it anchored in place.
  3. `superposition_selection` (`domains[j][3]`): Must contain **≥ 3 atoms** with **identical atom count and atom order** in `structures[1]` and `structures[2]`. (If omitted, `validate()` copies `domains[j][1]`.)
- **Only atoms inside `domains` move:**
  If your display shows sidechains or flanking residues that are *not* included in any `domains[j][1]`, those atoms will stay frozen while the morphed atoms move away from them.
- **Use atom-level partitioning for peptide flips (not whole residues):**
  Splitting at whole residues can distort flanking bonds or collapse the `C=O` group during linear interpolation. Partitioning the flipping peptide plane at the **atom level** lets `rigid()` rotate it cleanly as a rigid body:
  - **3-atom peptide plane + external Cα anchor:**
    ```jmol
    pep = {(43 and (*.C, *.O)) or (44 and *.N)};
    domains = [
      [{15-150 and not pep}, {15-150 and *.CA}, {15-150 and *.CA}],
      [pep, {(43 or 44) and *.CA}, pep]
    ];
    ```
  - **5-atom peptide unit (including both Cα atoms):**
    ```jmol
    dom = {(43 and (*.CA, *.C, *.O)) or (44 and (*.CA, *.N))};
    ```
- **Always test both `flag = 0` and `flag = 1` for near-180° rotations:**
  In `timing = [[start, end, flag], ...]`, `flag = 0` takes the shortest quaternion rotation ($\theta$) and `flag = 1` rotates the opposite way ($360^\circ - \theta$). For a ~177° peptide flip, both paths have nearly identical rotation magnitude (`177.2°` vs `182.8°`) but sweep **opposite sides** of the `CA–CA` axis:
  - In UvrB (`1D9X` → `1D9Z`), `flag = 0` swings `Thr43 O` into a **1.82 Å clash** with `Thr43 OG1`, whereas `flag = 1` rotates cleanly with **2.74 Å** clearance to protein and **2.95 Å** to ATP.
  - Check midpoint (`p = 0.5`) interatomic distances and bond lengths in Jmol before finalizing `timing`.

---

## 5. Smooth Playback & Visual Display

- **Display `structures[1]` (`model 1.1`) for seamless `1 → 2 → 1` palindromes:**
  `morph()` interpolates from `0` (state 1) to `1` (state 2), returns to `0` when `morph_palindrome = 1`, and then restores `{all}.xyz = @original`. If you display `model 2.1`, the structure jumps `2 → 1` at the start and snaps `1 → 2` at the end.
  - **Seamless pattern (keeping ligands from `2.1` visible):**
    ```jmol
    model 0;
    display (1.1 and 15-150) or (2.1 and (ATP or MG));
    morph_palindrome = 1;
    morph_delay = 0.08;
    morph(20, structures, domains, timing);
    ```
- **Hide cartoon on the wireframe focus region:**
  When showing the surrounding domain as a translucent cartoon and the active loop as wireframe/sticks, explicitly turn `cartoon off` on the loop residues so the ribbon does not obscure the backbone sticks.

---

## 6. Minor Quirks in `Storymorph.spt` & Headless Execution

- **`Storymorph.spt` line 302 typo:** `if (structures[1] & model[2])` references `model[2]` instead of `structures[2]` (harmless in practice because `morph_actual` re-checks `structures[1] & structures[2]` at line 194).
- **`pause` statements in `Storymorph.spt`:** `show_domains()` (line 98) and `validate()` (line 327, when `< 3` atoms) call `pause`, which can stall headless `JmolData.jar` runs unless bounded by `-T <timeout>`.
- **Headless Jmol PNG checksum quirk:** In Jmol 16.3.31, `-w PNG:...` can produce PNG files rejected by strict PNG decoders (`invalid checksum`); use `-w JPG:...` for reliable headless image rendering.

---

## 7. Scientific & Workflow Discipline

- **Test incrementally against real Jmol:** Verify structure loading, atom counts, and superposition *before* writing complex domain/display/morph logic.
- **Separate animation from mechanism:** A smooth morph shows a geometrically clean interpolation between two coordinate sets — always check resolution differences, B-factors, torsion angles ($\phi, \psi, \omega$), and steric contacts when interpreting whether a conformational change is biologically real or a lower-resolution modeling difference.
