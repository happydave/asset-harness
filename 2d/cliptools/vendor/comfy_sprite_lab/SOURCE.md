# Source of the vendored files

- **Repository:** <https://github.com/themessie/comfy-sprite-lab>
- **Commit:** `d08fffd50c6203956ca2a3e04ad11d1d6e438cd9` (2026-11-17)
- **Read:** 2026-11-26
- **Licence:** MIT, [LICENSE](LICENSE) (copied unchanged). It covers the code only; none of the repository's images are taken.

## Verbatim files

| File | sha256 |
|---|---|
| `LICENSE` | `92b0f07a4ba02a62b05d5cad2b1f18504ba1c5e486cf110971c39ada5d5e0aa3` |
| `palette.py` | `a7dc6b38c00d03fe863bdb27dad5c21ffb6fab515f23e918a347a5d24a959c26` |
| `pixelops.py` | `c5d21cdb9efaecb577c5aca9f117fdee5268d1f66a2c3352430e7fbf0728f027` |

`test_cliptools.py` recomputes these and fails on any difference. Edit nothing here; wrap it in `cliptools` instead.

## Adapted file

`gait.py` is modified from `forge.py` (`select`) and `gen_wan_walk.py` (`foot_lift`, `leg_spread`) at the same commit, under
the same licence. Its header lists the changes.
