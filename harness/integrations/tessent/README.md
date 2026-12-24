# Local Tessent 2025.4 RTL DRC check

Run this opt-in lab only where you have permission to use Tessent and the
cell library. It starts two licensed Tessent Shell processes directly.
It accepts only the synthetic RTL defined in `rtl_drc.py`. It does not
contact a model, request a site grant, or exercise production dispatch.

From a checkout, supply absolute paths to the installed programs and
a compatible local Tessent cell library. Use a fresh output directory
outside the repository. No vendor library, tool or log ships here.

```sh
python3.9 -IB harness/integrations/tessent/rtl_drc.py \
  --dft "$(command -v dft)" --tessent "$(command -v tessent)" \
  --library /approved/library/stdcells.tcelllib \
  --out /private/scratch/drc-check-01
```

The lab builds a manifest, prepares one job, runs the generated dofile
and calls `dft flow audit` and `dft debug --session` for each attempt.

| Attempt | Design change | Expected evidence |
| --- | --- | --- |
| `before` | The instance of `data_path` lacks its definition | Nonzero exit, first error `UNDEFINED_MODULE`, audit `FAIL`, debug `BLOCKED` |
| `after` | Add the missing RTL definition | Exit 0, normal completion, no reported errors or warnings, audit and debug `REVIEW` |

Open `summary.json` for the hashes and comparison. Each attempt retains
`job/native.log`, `job/native.exit`, `audit.json` and `debug.json`.
The script and library must match across attempts. The input RTL,
manifest, job profile and log must change. Treat the output as private
because it contains copies of the library and tool logs. If either
attempt fails unexpectedly, inspect its files and select a new output
directory for the next run.

This check covers input completeness during `check_design_rules`.
Scan insertion, C3/C4 closure, multi-die access, production approval
and signoff require separate evidence.
