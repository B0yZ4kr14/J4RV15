# The J4RV15 rebrand, as a patch

This fork renamed the program, from Mark LX to J4RV15. This folder holds
that rename in a form that can be used again, when the next version of the
upstream arrives.

| File | What it is |
|---|---|
| `0001-rebrand-jarvis-marklx-to-j4rv15.patch` | The rename of the program itself — `git format-patch` output, with all 24 file renames in it. This is the record of exactly what changed, and it is what to read. |
| `0002-readme-the-lineage-under-the-forks-name.patch` | The readme's final form: the product says J4RV15 everywhere, and the upstream's version names stay as they are, with a note saying why. |
| `rebrand.py` | The rename as a script — it works from the PATTERN, not from context lines, so it does not care what else changed in a file. This is the tool to use on a tree that has moved on. |

The two patches are a **series**: the second applies on top of the first,
and together they are the whole rename.

## Why both

A patch carries **context**. Apply it to a tree that upstream has moved on
from and it conflicts in every file upstream also touched — and upstream
touches most of the files the rename touches.

So:

* the **patch** is the record: what to read, what to audit, and what to
  replay onto a tree that still matches this fork's state before the
  rename;
* the **script** is the tool: it renames a tree that has moved, because it
  works from the pattern.

The script is idempotent — run it twice and the second run changes nothing.

### What the script renames, and what it leaves

The script renames **the upstream's text**: every place where the upstream
calls its own product "Mark LX" becomes "J4RV15", and every place where
the product appears on disk — the id, the command, the install prefix, the
packages, the icons — changes with it.

It does **not** rewrite the fork's own writing about the upstream. The
readme's section about the fork is skipped on purpose: there, "Mark LX" is
the upstream's name, not the product's, and the rules would turn *"J4RV15
is a fork of [Mark LX](...)"* into *"J4RV15 is a fork of [J4RV15](...)"*.
The same goes for the version names in the lineage sections — Mark LIX,
Mark LVIII, Mark LVII, Mark LVI, Mark LV — which say what those releases
did, and are the upstream's history to keep.

That writing is not the script's job. It lives in this fork's commits, and
a merge carries it; what the script is for is the part that **came from
upstream**, including files nobody has seen before.

## How to apply the patch

```bash
git apply --index patches/0001-*.patch patches/0002-*.patch
git commit
```

`--index` matters: it stages the result, and with it the **24 file
renames** — a rename in a diff is a delete plus an add, and without the
index the new file appears while the old one stays where it was.

**`git am` is the wrong tool for these patches, and it is worth knowing
why.** `git am` needs the pre-image to match the index exactly. This
project's `.gitattributes` says `* text=auto`, and about fifty files are
stored with CRLF while the others are stored with LF — so the patch's
context and the index disagree on exactly those files, and `git am` stops
at the first one (`requirements.txt`). `git apply --index` does not have
that problem: it applies against the working tree, where the bytes are
the same ones the patch was made from.

Checked, on the tree this fork had before the rename: `git apply --index`
for both patches followed by `git add -A` leaves an index **byte-for-byte
identical** to the commits that did the rename — same blobs, same names,
the same 24 renames.

## When a new upstream version arrives

The usual path is a merge, and the rename comes with it, because the
rename is a commit in this fork's history:

```bash
git fetch upstream
git merge upstream/main
```

A conflict in a renamed file is resolved by keeping **this fork's names**:
`j4rv15`, `~/.local/share/J4RV15/`, `j4rv15 --start`. The upstream's tree
has the old names, and its side of the conflict is the one that loses.

When upstream ships a **release archive** rather than commits — a folder
with the program in it and no history — the script is the way in:

```bash
python patches/rebrand.py --check /path/to/the/new/folder   # what would change
python patches/rebrand.py /path/to/the/new/folder            # do it
```

The script reports every file it changed and every file it renamed, it
refuses to touch the upstream's authorship or the other assistant on the
machine, and it **fails** if any of the old name is left anywhere in the
tree. That last part is the point: a new upstream release may well use the
old name in a file nobody has seen before, and a rename that quietly
misses one place leaves a program with two names.

## What the script refuses to touch

Three things must survive the rename, and none of them is reached by the
substitutions:

* **"JARVIS CyberBot"** — the other assistant on the machine, with its own
  folder and its own process tree. A rename that reached it would point
  this project's installer at somebody else's program.
* **"FatihMakes"** and **"github.com/FatihMakes/Mark-LVII"** — the
  upstream's authorship and the repository this fork came from. The credit
  is the author's, and a fork that hides it is not a fork.
* **The lineage names** — Mark LIX, Mark LVIII, Mark LVII, Mark LVI,
  Mark LV. Those are the upstream's own versions, and rewriting them would
  rewrite the history this fork is built on.

The script does not merely believe that. It counts those strings before
and after, and says so if any of them moved.

## The three things a rename gets wrong

These are the reasons this folder exists. Each one cost a real mistake
once, and each one is invisible to a plain search-and-replace.

### 1. The keyring scope is a different identity

`core/paths.py:APP_ID` is the scope the OS keyring holds the settings key
under, and the entry holding the user's API key was made under the id the
program had **before** the rename — `Jarvis`. Changing `APP_ID` without
keeping the old id in `LEGACY_APP_IDS` orphans that entry, and the app
asks the user for a key it already has. So:

```python
APP_ID = "J4RV15"
LEGACY_APP_IDS: tuple[str, ...] = ("Jarvis",)
```

A key stored under an older id still opens (`core/oskey.py`,
`core/secretstore.py`).

### 2. The install prefix is inside the bytecode

Every compiled module of an installed app carries the install prefix as
the absolute path of its own source — `.../J4RV15/app/ui.py`. That is not
cosmetic: `shutil.copy2` preserves the mtime, so a `.pyc` carried over
from the previous prefix can still pass Python's freshness check and **run
the old code**.

Measured with the REA over the installed copy: the old prefix was in all
214 compiled modules. The installer's copy step excludes `__pycache__`
(the project's own `.gitignore` decides), so a fresh install starts with
none — but an install that **moves** the prefix has to take the old
folder's bytecode with it.

The same trap waits for the **user's own data**. It lives inside the app
folder, and carrying it from one prefix to another with `rsync -a` or
`shutil.copy2` preserves the mtime — so the `__pycache__` that came along
keeps passing Python's freshness check, pointing at the old prefix. Six
files were caught that way here, and the REA showed the old path inside
them. The installer's own carry-over does not have the problem: it copies
only what the `.gitignore` calls private, and `__pycache__/` is on that
list. A hand-made copy has to do the same.

### 3. The product's name in a sentence about the upstream

The substitution reaches "Mark LX" wherever it is, including in the text
that talks about the upstream — and then the readme says *"J4RV15 is a
fork of J4RV15"* and *"J4RV15 was engineered by FatihMakes"*. The
upstream's name has to be put back where the text means the upstream.

## After a rename: what to check

```bash
# 1. nothing of the old name is left
git grep -in "jarvis-mark\|marklx" -- .        # nothing

# 2. the script agrees
python patches/rebrand.py --check .            # "nothing of the old name is left"

# 3. the program still runs
python core/_mark60_tests.py                   # and the rest of the suites

# 4. the install is consistent
python tools/install_j4rv15.py --check
```

And on the machine, after installing: `j4rv15 --status` answers, the
window shows up as **j4rv15** in the compositor's own list, and the
desktop entry's `StartupWMClass` says the same name as the executable —
the compositor reads the application id from the executable's file name,
which is why the installer hard-links the interpreter under it.
