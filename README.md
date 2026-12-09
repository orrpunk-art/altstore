# orrpunk-art AltStore Classic source

MPC Mix is a free beta mixer and effects processor for the Akai MPC Sample on iPhone and iPad.

- [MPC Mix and installation guide](https://orrpunk-art.github.io/altstore/#install)
- [AltStore Classic source JSON](https://orrpunk-art.github.io/altstore/source.json)
- [GitHub Releases](https://github.com/orrpunk-art/altstore/releases)

After installing AltStore Classic 2.2 or later, open the installation page in Safari on your iPhone or iPad and tap **Add to AltStore** to add the orrpunk-art source. You can also paste the source URL under **Browse → Sources → +**. AltStore Classic 2.0 and later can add third-party sources. The IPA is intended for AltStore Classic to sign with your Apple Account.

MPC Mix requires iOS or iPadOS 16.4 or later. Live MPC processing also needs a data-capable USB connection and the MPC Mix companion SD package for firmware 1.3.0.12 or 1.4.0.8. App updates arrive through AltStore Classic once the source has been added.

## Install the bridge on microSD

Use the package for the firmware already installed on your MPC Sample. Extract the ZIP to the root of an exFAT microSD card. Save your project and back up existing startup files and `ChopFX/` before copying.

- [Firmware 1.3.0.12](https://github.com/orrpunk-art/altstore/releases/download/mpc-mix-0.2.0-96/MPC-Mix-SD-1.3.0.12.zip) uses `autorun/` and `ChopFX/`. Insert the card and choose **Start**.
- [Firmware 1.4.0.8](https://github.com/orrpunk-art/altstore/releases/download/mpc-mix-0.2.0-96/MPC-Mix-SD-1.4.0.8.zip) uses `autorun.sh` and `ChopFX/`. Turn on **Developer Mode** under **SHIFT + PAD 8 → MIDI CONFIG → Dev Enhancements**, reinsert the card, and choose **Yes**. If the prompt repeats after the bridge starts, choose **No**.

The MPC application restarts when the bridge starts. Connect the iPhone or iPad with a USB data cable and allow local network access in MPC Mix. [Full installation guide](https://orrpunk-art.github.io/altstore/#sd-bridge)

## Publish from macOS

You need Xcode, GitHub CLI authenticated with release and push access, Python 3.10 or later, and a private MPC Mix checkout. Place that checkout next to this one as `MPC-Mix` or set `APP_WORKSPACE` to the private workspace. Install the project's CocoaPods dependencies with `pod install --deployment` from its `mobile/ios` folder. This repository contains distribution files.

1. Choose a new build number and write public release notes. Commit any updates to `apps/mpc-mix.json` or the screenshots in this distribution repository.
2. Build locally. Inspect the IPA and smoke-test through AltStore Classic before publishing when an installation device is available.

   ```sh
   scripts/publish.sh prepare mpc-mix 97 "$HOME/Downloads/mpc-mix-release"
   ```

3. Publish the exact IPA you tested. This creates a versioned GitHub Release, compares the public download with the local IPA, prepends its version to the source, then commits and pushes the catalog. Omit the final path to build and publish in one command.

   ```sh
   scripts/publish.sh publish mpc-mix 97 "$HOME/Downloads/mpc-mix-release" \
     /path/to/release-notes.md "$HOME/Downloads/mpc-mix-release/mpc-mix-0.2.0-97.ipa"
   ```

4. After the GitHub Pages deployment completes, verify the live metadata and downloads.

   ```sh
   python3 scripts/validate.py check source.json --online
   ```

GitHub Pages serves the root of `main`. If a push or Pages deployment fails after the release upload, retry using the same build, notes and IPA. Use a new build number for changed binaries. Run publication once per source checkout.

To add another app, add its own `apps/<slug>.json` card and assets. Set `APP_WORKSPACE`, `APP_SCHEME` and, when needed, `APP_ENTITLEMENTS`. For embedded extensions, set `APP_EXTENSION_ENTITLEMENTS_DIR` to a directory containing each extension’s entitlement plist named by bundle ID. The same source keeps every app and its version history. The site at the root is the MPC Mix landing page.

The catalog follows [AltStore’s source documentation](https://faq.altstore.io/developers/make-a-source).
