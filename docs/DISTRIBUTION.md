# Cadence for Mac · 0.6.7 beta 1

**Built with Fish Audio** · Research and noncommercial use only for this configuration.

## Install the beta

Use a clean user account on Apple silicon with macOS 15 or later. The reference machine has 128 GB unified memory. Allow at least 55 GiB free for roughly 40 GiB of models, Python and temporary files. Quit any Cadence server first.

**Existing installations** · This installer is for clean installs. For a source checkout, update the checkout and rebuild as described in the [quick start](../README.md#quick-start). For a previous DMG installation, use a separate macOS account to try this beta without disturbing the installed version. The old engine cannot open the new memory schema.

1. Mount the downloaded `Cadence.dmg` and open **Install Cadence**.
2. Choose **Review Licenses**. If you accept the terms, choose **Install**. Keep the disk mounted until Cadence opens. **Show Log** displays setup progress.
3. Start a call and grant microphone access. Eject the disk after setup.

The installer uses your account without an administrator password. It downloads uv from PyPI, managed Python, Python dependencies, two pinned GitHub source archives and four model snapshots from Hugging Face. It verifies the uv wheel, source archives and model files against SHA-256 digests. Python package dependencies are not fully locked. Calls run locally after setup.

The app lives in `~/Applications/Cadence.app` and the runtime in `~/Library/Application Support/Cadence/Runtime`. The installer refuses to replace an existing app or completed runtime. Run Install again after a failed download. Check `~/Library/Application Support/Cadence/installation.log` if it fails. Logs may contain local paths. For removal, quit Cadence and move only the app and Runtime folder to Trash. **Keep the parent Cadence folder** to preserve memory.

## Build and verify

From a source checkout on a Mac with Xcode and Swift 6, run the following.

```bash
./apps/macos/package.sh
./apps/macos/installer/test.sh
```

The output is `apps/macos/build/Cadence.dmg`. The second command is an integration test for developers with the pinned models already present on APFS. It mounts the image read-only, tests collision handling, clones model files into an isolated test home under the build directory, installs fresh dependencies online, verifies signatures and launches the engine help command. It leaves the test directory for inspection. It skips the consent UI, live calls and fresh model downloads. Refresh the reviewed checksum manifest and license files whenever model revisions change.

## Distribution review

| Component | Terms and obligations |
| --- | --- |
| [ATD](licenses/atd-LICENSE), [Thinker MLX](licenses/thinker-LICENSE), [Fish Realtime](licenses/realtime-LICENSE) | Fish Audio Community v1.1. Include the applicable agreements, [Notice](../Notice) and [upstream notices](licenses/). Keep the attribution visible. Hosted inference requires separate written permission. Limited commercial use is subject to section III, including combined affiliate revenue below USD 500,000 over the preceding 12 months and conditions for third-party deployments. |
| [S2-Pro BF16](licenses/s2-pro-LICENSE.md) | [Fish Audio Research License](https://huggingface.co/mlx-community/fish-audio-s2-pro-bf16/blob/main/LICENSE.md). Commercial use requires a separate license, even below the Community threshold. Product distribution still requires the license, Notice and prominent attribution when users download the weights separately. |
| [Fish Speech MLX](https://github.com/gafiatulin/fish-speech-mlx) | Retain the [MIT notice](licenses/speech-mlx-LICENSE) for the patched inference code. The weights have separate terms. |
| [MiniLM MLX](https://huggingface.co/mlx-community/all-MiniLM-L6-v2-4bit) | Model card declares [Apache 2.0](licenses/Apache-2.0.txt). Preserve applicable notices and identify modifications when redistributing. |

The exact download revisions are in [setup.sh](../setup.sh). The disk includes the app, local engine, voice references, acknowledgments and notices. It excludes model weights, private tokens, databases and recordings of calls.

### Before a stable release

- Verify provenance and redistribution rights for each voice reference, acknowledgment, demo and preview. Obtain consent or establish another valid right for any identifiable voice. Review section IV of the Fish agreements and confirm the current Fish Audio Acceptable Use Policy directly with Fish Audio. The S2-Pro license incorporates it by reference.
- Decide the license for original Cadence code and review all dependency terms. No project-wide open-source license has been granted by this document. Obtain written commercial permissions before any commercial launch.
- The current build is ad hoc signed. For a notarized release, sign the app before archiving it and sign the installer with Developer ID Application, then [notarize and staple](https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution) the disk image. Test Gatekeeper, a fresh online install and offline calls on a clean Mac. Do not bypass macOS security checks.
