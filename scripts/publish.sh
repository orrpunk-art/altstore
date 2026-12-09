#!/bin/bash
set -euo pipefail

usage() {
  cat >&2 <<'EOF'
Usage: scripts/publish.sh prepare APP BUILD OUTPUT_DIR
       scripts/publish.sh publish APP BUILD OUTPUT_DIR RELEASE_NOTES.md [EXISTING_IPA]

APP is the slug of an apps/ card. BUILD is a CFBundleVersion.
Set APP_WORKSPACE, APP_SCHEME and APP_ENTITLEMENTS to build another app.
Set APP_EXTENSION_ENTITLEMENTS_DIR for builds with .appex entitlements.
Set APP_DERIVED_DATA to reuse a local Xcode build.
EOF
  exit 2
}

[[ $# -ge 4 ]] || usage
action=$1
slug=$2
build=$3
output=$(mkdir -p "$4" && cd "$4" && pwd)
[[ "$slug" =~ ^[a-z][a-z0-9-]*$ && "$build" =~ ^[0-9]+(\.[0-9]+){0,2}$ ]] || usage
case "$action" in
  prepare) [[ $# == 4 ]] || usage ;;
  publish)
    [[ $# == 5 || $# == 6 ]] || usage
    notes="$(cd "$(dirname "$5")" && pwd)/$(basename "$5")"
    [[ -s "$notes" ]] || usage
    if [[ $# == 6 ]]; then
      ipa="$(cd "$(dirname "$6")" && pwd)/$(basename "$6")"
    fi
    ;;
  *) usage ;;
esac

repo=$(cd "$(dirname "$0")/.." && pwd)
cd "$repo"
card="apps/$slug.json"
[[ -f "$card" ]] || { echo "Missing card $card" >&2; exit 1; }
if [[ "$action" == publish ]]; then
  [[ "$(git branch --show-current)" == main && -z "$(git status --porcelain)" ]] ||
    { echo "Use a clean main branch of the public distribution checkout." >&2; exit 1; }
  git fetch origin main
  # Allows an ordinary retry after a transient push failure.
  git merge --ff-only origin/main
fi

work=$(mktemp -d "$output/.pack.XXXXXX")
trap 'rm -rf "$work"' EXIT
if [[ -z "${ipa:-}" ]]; then
  if [[ "$slug" == mpc-mix ]]; then
    APP_WORKSPACE=${APP_WORKSPACE:-"$repo/../MPC-Mix/mobile/ios/MPCChop.xcworkspace"}
    APP_SCHEME=${APP_SCHEME:-MPCChop}
    APP_ENTITLEMENTS=${APP_ENTITLEMENTS:-"$(dirname "$APP_WORKSPACE")/MPCChop/MPCChop.entitlements"}
  fi
  : "${APP_WORKSPACE:?Set the path to the app workspace}"
  : "${APP_SCHEME:?Set the app scheme}"
  derived=${APP_DERIVED_DATA:-"$work/derived"}
  xcodebuild -workspace "$APP_WORKSPACE" -scheme "$APP_SCHEME" \
    -configuration Release -destination 'generic/platform=iOS' -derivedDataPath "$derived" \
    ARCHS=arm64 ONLY_ACTIVE_ARCH=NO CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO \
    "CURRENT_PROJECT_VERSION=$build" 'MPC_BRIDGE_URL=' 'MPC_USB_PROXY_URL=' \
    DEBUG_INFORMATION_FORMAT=dwarf build >"$output/$slug-build-$build.log" 2>&1 ||
    { tail -60 "$output/$slug-build-$build.log" >&2; exit 1; }
  apps=("$derived"/Build/Products/Release-iphoneos/*.app)
  [[ ${#apps[@]} == 1 && -d "${apps[0]}" ]] ||
    { echo "Expected a single Release .app in $derived" >&2; exit 1; }
  mkdir -p "$work/package/Payload"
  app="$work/package/Payload/$(basename "${apps[0]}")"
  ditto --norsrc --noextattr --noqtn "${apps[0]}" "$app"
  # Preserve real capabilities in the ad hoc package for AltStore to inspect and re-sign.
  sign=(codesign --force --sign - --timestamp=none --generate-entitlement-der)
  while IFS= read -r -d '' component; do
    case "$component" in
      *.appex)
        extension_id=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$component/Info.plist")
        extension_entitlements="${APP_EXTENSION_ENTITLEMENTS_DIR:-}/$extension_id.plist"
        [[ -f "$extension_entitlements" ]] ||
          { echo "Supply $extension_id.plist (or an empty entitlement plist) for the extension." >&2; exit 1; }
        "${sign[@]}" --entitlements "$extension_entitlements" "$component"
        ;;
      *) "${sign[@]}" "$component" ;;
    esac
  done < <(find "$app" -depth \( -name '*.framework' -o -name '*.dylib' -o -name '*.appex' \) -print0)
  if [[ -n "${APP_ENTITLEMENTS:-}" ]]; then
    sign+=(--entitlements "$APP_ENTITLEMENTS")
  fi
  "${sign[@]}" "$app"
  version=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$app/Info.plist")
  [[ "$version" =~ ^[0-9]+(\.[0-9]+){0,2}$ ]] || { echo "Invalid app version" >&2; exit 1; }
  ipa="$output/$slug-$version-$build.ipa"
  (cd "$work/package"; zip -q -X -r "$work/package.ipa" Payload)
  python3 scripts/validate.py inspect "$work/package.ipa" > "$work/package.json"
  if [[ -e "$ipa" ]] && ! cmp -s "$ipa" "$work/package.ipa"; then
    echo "$ipa already exists. Reuse it for publish, or prepare in an empty output directory." >&2
    exit 1
  fi
  mv "$work/package.ipa" "$ipa"
else
  python3 scripts/validate.py inspect "$ipa" > "$work/package.json"
fi

version=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$work/package.json")
observed_build=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["buildVersion"])' "$work/package.json")
[[ "$observed_build" == "$build" ]] || { echo "IPA has build $observed_build, expected $build." >&2; exit 1; }
cp "$work/package.json" "$output/$slug-$version-$build.json"
echo "$ipa"
if [[ "$action" == prepare ]]; then
  exit 0
fi

remote=orrpunk-art/altstore
tag="$slug-$version-$build"
asset="$tag.ipa"
[[ "$(basename "$ipa")" == "$asset" ]] || { echo "Use filename $asset for the release asset." >&2; exit 1; }
download="https://github.com/$remote/releases/download/$tag/$asset"
python3 scripts/validate.py update source.json "$card" "$work/package.json" "$notes" \
  "$(TZ=Europe/Moscow date +%F)" "$download" "$work/source.json"
if gh release view "$tag" --repo "$remote" --json isDraft,assets > "$work/release.json" 2>/dev/null; then
  existing_asset=$(python3 -c 'import json,sys; print(any(a["name"] == sys.argv[2] for a in json.load(open(sys.argv[1]))["assets"]))'     "$work/release.json" "$asset")
  if [[ "$existing_asset" == False ]]; then
    gh release upload "$tag" "$ipa" --repo "$remote"
  fi
  draft=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["isDraft"])' "$work/release.json")
  if [[ "$draft" == True ]]; then
    gh release download "$tag" --repo "$remote" --pattern "$asset" --dir "$work"
    cmp -s "$ipa" "$work/$asset" ||
      { echo "Draft release contains a different IPA." >&2; exit 1; }
    gh release edit "$tag" --repo "$remote" --draft=false
  fi
else
  title=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["name"])' "$card")
  gh release create "$tag" "$ipa" --repo "$remote" --target main --title "$title $version (build $build)" \
    --notes-file "$notes"
fi
# Check the anonymously served bytes before the catalog points at them.
curl --fail --silent --show-error --location --retry 4 --max-time 180 --output "$work/public.ipa" "$download"
cmp -s "$ipa" "$work/public.ipa" ||
  { echo "Published asset differs. Release assets are immutable in this workflow." >&2; exit 1; }
if ! cmp -s source.json "$work/source.json"; then
  cp "$work/source.json" source.json
  git add source.json
  git commit -m "Publish $tag"
fi
git push origin main
