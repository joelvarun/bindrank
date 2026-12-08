# bindrank

Reproduce Windows driver binding decisions offline, exactly, by computing the same 32 bit driver rank the kernel computes.

## The problem

When Windows attaches a device, it scores every INF in the driver store against that device and binds the lowest ranked match. The score is a 32 bit value, and it decides which of your five candidate packages actually wins. Nothing outside the kernel computes it.

That leaves a gap for anyone who has to reason about drivers without booting the machine:

- You inject a multi gigabyte OEM driver pack into a deployment image and cannot say which packages will ever bind, so you ship all of them.
- A vendor package is in the store, the inbox driver is still attached, and you cannot tell whether that is correct or stale.
- `pnputil /enum-drivers` lists what is installed. `pnputil /enum-devices` lists what is attached. Neither answers "given these hardware ids and these INFs, what would Windows choose".

The usual substitute is string matching: find the INFs that mention the hardware id, keep the one with the newest `DriverVer`. That is wrong often enough to matter, because rank is decided by *where* an id sits in two lists and by a `FeatureScore` directive, not by how new the driver is.

## What it does

bindrank reads the live device tree through SetupAPI (ctypes, no dependencies, no elevation), parses every published INF, and computes the rank of every candidate match:

- **Rank model.** The exact field layout, recovered from and checked against the ranks Windows recorded on 294 real devices.
- **Decoration resolution.** For each manufacturer entry it uses the most specific `NTamd64.major.minor...build` models section that applies to the running OS, which is how Windows chooses between the Windows 7 and Windows 11 sections of one INF.
- **Honest INF parsing.** Empty hardware id slots keep their position (`Inst,, HID_DEVICE` makes `HID_DEVICE` a compatible id at position 1), `%Token%` references are expanded from `[Strings]`, and UTF-16, ANSI and UTF-8 INFs all decode.
- **Validation.** It scores itself against `DEVPKEY_Device_DriverRank`, the rank the kernel stored when it bound each device.
- **Pruning.** It computes the minimum set of packages that keeps every binding decision identical, which is the answer to "what can leave the image".
- **Frozen corpus.** One machine ships in `data/corpus.json.gz` with redacted instance ids, so every number here is reproducible on any OS without the hardware.

## Why it is interesting

The rank layout is not published as a formula anywhere, and the pieces interact in ways string matching cannot imitate:

```
 bits 16-23   FeatureScore of the install section, default 0xFF, lower is more trusted
 bits 12-15   match class  0 inf hw vs device hw      1 inf compat vs device hw
                           2 inf hw vs device compat  3 inf compat vs device compat
 bits 8-11    position of the matched id in the INF models line
 bits 0-7     position of the matched id in the device id list
```

Three consequences fall out of that layout, and all three show up in the measured results:

1. A driver matching your *second* compatible id beats a driver matching your *twelfth*, whatever the version numbers say.
2. A `FeatureScore` of `0x80` outranks every positional advantage a default `0xFF` driver can have, because it sits in higher bits. 20 of 294 devices on the test machine are bound through a non default FeatureScore.
3. Ties are real. Two NVIDIA packages can produce an identical rank, and then, and only then, `DriverVer` decides.

The pruning result has a small proof attached. Removing a package can only change a decision if that package was the winner, so the set of winners is necessary and sufficient, which makes it simultaneously the minimum cardinality and the minimum byte binding preserving subset.

## Architecture

[FigJam board: bindrank architecture](https://www.figma.com/board/fkcDpaZNMv9oIJ7Sw4M5Vm)

The diagram shows the two inputs (the published INF directory and the live device tree) meeting at match enumeration, the rank model turning each match into a 32 bit value, and the two outputs that fall out of the winner: validation against the kernel's recorded rank, and the minimum binding preserving package set sized from the real driver store.

```mermaid
graph TD
  A["device id lists"] --> C["match enumeration"]
  B["INF models entries"] --> C
  C --> D["rank = FeatureScore, class, inf pos, device pos"]
  D --> E["lowest rank wins"]
  E --> F["compare to DEVPKEY_Device_DriverRank"]
  E --> G["keep winners only"]
```

## Results

![Before vs After](docs/before_after.png)

**Left panel, the value claim.** For each of 294 present devices, every published INF is offered as a candidate and each strategy picks a winner; the score is how often that is the package the kernel actually bound. Picking the newest `DriverVer` among matching INFs gets 84.7 percent. Preferring the longest matched id, then the newest version, gets 89.1 percent. The rank model gets 94.2 percent.

**The residual is explained, not hand waved.** All 17 disagreements split into two groups. For 16 of them the model found a *strictly lower ranked* package than the one bound: 16 processor cores bound to inbox `cpu.inf` at rank `0x00ff0004` while `oem108.inf` sits in the store at `0x00ff0000`, which is the stale binding case a device rescan re-evaluates. The last one is a genuine rank tie between two NVIDIA audio packages at `0x00ff2005`, broken the other way. In zero cases did the model rank the kernel's choice *below* its own pick, and the test suite asserts that property over the whole corpus.

**The stricter test is the headline above the chart.** Ask only "what rank does this model give the binding the kernel already made" and the answer is 294 of 294, bit for bit, zero mismatches. That is the claim everything else rests on.

**Right panel, the application.** The driver store on the test machine is 5656 MB across 887 packages. Keep every package that matches any present device, which is the best a string matcher can justify, and that is 1359 MB across 152 packages. Keep only the packages that actually win, and every binding on the machine is unchanged at 811.7 MB across 120 packages: 547.6 MB and 32 packages that can leave with a proof attached rather than a guess.

Sizes are measured by walking the real `FileRepository` directories, not estimated. Accuracy is measured against values Windows wrote, not against a model of Windows.

## How to run it

Requires Python 3.8 or newer. Only the chart needs a third party package.

```
pip install -r requirements.txt
```

Everything below runs off the shipped corpus, on any OS:

```
python scripts/run_demo.py                                  # the guided walkthrough
python scripts/validate.py --json-out docs/results.json     # the scorecard
python scripts/make_chart.py                                # regenerate docs/before_after.png
python -m unittest discover -s tests                        # 24 tests
```

On a Windows machine you can replace the corpus with your own hardware and re-score against your own kernel:

```
python scripts/collect_corpus.py                            # writes data/corpus.json.gz
python scripts/validate.py --live                           # skip the corpus, read the machine
```

`collect_corpus.py` redacts device instance ids by default, because they can carry serial numbers. Pass `--keep-instance-ids` if the file is staying local.

Using it as a library:

```python
from bindrank import DriverIndex, OsContext, bind, load

corpus = load("data/corpus.json.gz")
device = corpus.devices[0]
result = bind(corpus.index, device, "rank")
print(result.inf, hex(result.rank))

# or against the machine you are on
index = DriverIndex.from_dir(os_ctx=OsContext.current())
```

## Example output

One binding decision, with every candidate ranked, from `python scripts/run_demo.py`:

```
device      : Realtek PCIe GbE Family Controller
class       : Net
hardware ids:
  [0] PCI\VEN_10EC&DEV_8168&SUBSYS_208F1043&REV_15
  [1] PCI\VEN_10EC&DEV_8168&SUBSYS_208F1043
  [2] PCI\VEN_10EC&DEV_8168&CC_020000
  [3] PCI\VEN_10EC&DEV_8168&CC_0200
compatible ids:
  [0] PCI\VEN_10EC&DEV_8168&REV_15
  [1] PCI\VEN_10EC&DEV_8168
  [2] PCI\VEN_10EC&CC_020000
  ...

candidates, best first:
  oem96.inf        0x00ff0000 feature_score=0xff inf hardware id vs device hardware id inf_compat_pos=0 device_pos=0
      matched pci\ven_10ec&dev_8168&subsys_208f1043&rev_15 via hardware id, section RTL8168HS5WOLHideDisable.ndi, provider Realtek
  rtcx21x64.inf    0x00ff1000 feature_score=0xff inf compatible id vs device hardware id inf_compat_pos=0 device_pos=0
      matched pci\ven_10ec&dev_8168&subsys_208f1043&rev_15 via hardware id, section RTL8168HS5WOLHideDisable.ndi, provider Microsoft
  rt640x64.inf     0x00ff3001 feature_score=0xff inf compatible id vs device compatible id inf_compat_pos=0 device_pos=1
      matched pci\ven_10ec&dev_8168 via compatible id, section RTL8168Series.ndi, provider Microsoft

bindrank picks : oem96.inf  rank 0x00ff0000
windows bound  : oem96.inf  rank 0x00ff0000
agreement      : yes
```

All three candidates are the same Realtek driver family, so "newest version wins" has nothing useful to say. Rank separates them immediately: the OEM package matches the subsystem specific hardware id at position 0 of the device's own hardware id list, inbox `rtcx21x64.inf` reaches that same id only as a compatible id of its models line, and `rt640x64.inf` matches the generic id one position further down.

The scorecard, from `python scripts/validate.py`:

```
rank reproduction (same inf, same matched id)
  exact 32 bit match : 294 of 294
  pair not in index  : 0
  value mismatch     : 0

winner selection over all published infs
  rank      inf correct 277/294 ( 94.2%)
  newest    inf correct 249/294 ( 84.7%)
  specific  inf correct 262/294 ( 89.1%)

recorded match classes
  0  inf hardware id vs device hardware id        179
  1  inf compatible id vs device hardware id       21
  2  inf hardware id vs device compatible id       81
  3  inf compatible id vs device compatible id     13

feature scores in play: 0x00 x8, 0x80 x6, 0xcf x2, 0xfb x2, 0xfc x2, 0xff x274

driver payload
  whole store            : 5655.7 MB across 887 packages
  matches any device     : 1359.4 MB across 152 infs
  binding preserving set :  811.7 MB across 120 infs
```

## Scope and limits

- The corpus is one machine: Windows 11 build 10.0.26300, amd64, 294 of 300 present devices carrying a recorded rank. Headline percentages will differ on other hardware; the rank layout should not.
- Candidates come from the published INF directory. A driver sitting in a vendor's zip but not in the store is not a candidate, by design.
- Signature and trust live above the FeatureScore byte. Every device on the test machine is bound through a signed package, so bits 24 to 31 are zero throughout and the model treats them as zero.
- bindrank reads. It never installs, deletes, or rebinds anything.

## Layout

```
bindrank/      inf.py osver.py index.py rank.py bind.py devices.py store.py corpus.py
scripts/       collect_corpus.py validate.py run_demo.py make_chart.py
tests/         test_bindrank.py
data/          corpus.json.gz
docs/          before_after.png results.json demo_output.txt
```

## License

MIT
