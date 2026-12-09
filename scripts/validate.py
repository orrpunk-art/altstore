#!/usr/bin/env python3
"""Check an AltStore Classic catalog and inspect the packages it advertises."""

import argparse
import hashlib
import json
import plistlib
import re
import stat
import struct
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit
from urllib.request import urlopen
from zipfile import ZipFile

IGNORED_ENTITLEMENTS = {"application-identifier", "com.apple.developer.team-identifier"}
ASSET_PREFIX = "https://orrpunk-art.github.io/altstore/"
RELEASE_PREFIX = "https://github.com/orrpunk-art/altstore/releases/download/"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def command(*args):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout


def entitlements(bundle):
    raw = command("codesign", "-d", "--entitlements", ":-", str(bundle))
    return set(plistlib.loads(raw)) - IGNORED_ENTITLEMENTS if raw else set()


def inspect_ipa(ipa):
    with ipa.open("rb") as stream:
        digest = hashlib.sha256()
        while block := stream.read(1024 * 1024):
            digest.update(block)
        checksum = digest.hexdigest()
    with ZipFile(ipa) as archive, tempfile.TemporaryDirectory() as work:
        members = archive.infolist()
        names = {member.filename for member in members}
        require(len(names) == len(members), "IPA contains duplicate ZIP entries")
        for member in members:
            path = PurePosixPath(member.filename)
            require(path.parts and path.parts[0] == "Payload" and ".." not in path.parts,
                    f"Unexpected IPA member {path}")
            require(not stat.S_ISLNK(member.external_attr >> 16), f"Symlink in IPA: {path}")
            require(not any(
                part.startswith(".") or part.endswith(
                    (".mobileprovision", ".dSYM", ".pem", ".p12", ".p8", ".map", ".xctest")
                ) for part in path.parts
            ), f"Private or debug artifact in IPA: {path}")
        roots = {PurePosixPath(name).parts[1] for name in names if len(PurePosixPath(name).parts) > 1}
        require(len(roots) == 1, "IPA must contain one Payload app")
        root = roots.pop()
        require(root.endswith(".app"), "Payload does not contain an app bundle")
        # ditto preserves executable modes for codesign and the Mach-O checks.
        command("ditto", "-x", "-k", str(ipa), work)
        app = Path(work, "Payload", root)
        command("codesign", "--verify", "--deep", "--strict", str(app))
        info = plistlib.loads((app / "Info.plist").read_bytes())
        require(info["CFBundlePackageType"] == "APPL", "Expected an iOS application")
        require(info.get("CFBundleSupportedPlatforms") == ["iPhoneOS"], "Expected an iOS device build")
        require(not any(info.get("MPCBridgeAddresses", [])), "Private MPC bridge addresses in IPA")
        extensions = sorted(app.rglob("*.appex"))
        frameworks = sorted(app.rglob("*.framework"))
        privacy = {}
        permissions = set()
        for bundle in [app, *extensions, *frameworks]:
            plist = plistlib.loads((bundle / "Info.plist").read_bytes())
            executable = bundle / plist["CFBundleExecutable"]
            require(command("xcrun", "lipo", "-archs", str(executable)).strip() == b"arm64",
                    f"{executable.name} is not arm64")
            build = command("xcrun", "vtool", "-show-build", str(executable)).decode()
            require(re.search(r"^\s*platform IOS\s*$", build, re.MULTILINE),
                    f"{executable.name} is not built for physical iOS")
            if bundle in frameworks:
                continue
            permissions.update(entitlements(bundle))
            for key, value in plist.items():
                if re.fullmatch(r"NS.+UsageDescription.*", key):
                    require(isinstance(value, str) and value.strip(), f"Empty usage description: {key}")
                    require(key not in privacy or privacy[key] == value, f"Conflicting usage description: {key}")
                    privacy[key] = value
        require("get-task-allow" not in permissions, "Debug entitlement get-task-allow in IPA")
        require("MinimumOSVersion" in info, "IPA is missing MinimumOSVersion")
    return {
        "bundleIdentifier": info["CFBundleIdentifier"],
        "version": info["CFBundleShortVersionString"],
        "buildVersion": info["CFBundleVersion"],
        "minOSVersion": info["MinimumOSVersion"],
        "size": ipa.stat().st_size,
        "sha256": checksum,
        "appPermissions": {"entitlements": sorted(permissions), "privacy": privacy},
        "deviceFamilies": info.get("UIDeviceFamily", []),
        "backgroundModes": info.get("UIBackgroundModes", []),
        "extensions": [bundle.name for bundle in extensions],
        "frameworks": [bundle.name for bundle in frameworks],
    }


def asset(url, root, size=None, online=False):
    require(url.startswith(ASSET_PREFIX + "assets/"), f"Unexpected asset URL: {url}")
    relative = PurePosixPath(unquote(url.removeprefix(ASSET_PREFIX)))
    require(".." not in relative.parts and not relative.is_absolute(), f"Invalid asset path: {url}")
    with (root / relative).open("rb") as image:
        header = image.read(24)
    require(header[:16] == bytes.fromhex("89504e470d0a1a0a0000000d49484452"), f"Invalid PNG: {url}")
    if size:
        require(struct.unpack(">II", header[16:24]) == size, f"Screenshot dimensions differ: {url}")
    if online:
        with urlopen(url, timeout=30) as response:
            require(response.read(24) == header, f"Hosted PNG differs: {url}")


def check(source, root, ipa_info=None, online=False):
    for field in ("name", "iconURL", "website"):
        require(isinstance(source[field], str) and source[field].strip(), f"Missing source {field}")
    require(source["website"] == ASSET_PREFIX, "Unexpected Pages URL")
    require(isinstance(source["news"], list) and isinstance(source["apps"], list), "Invalid source lists")
    asset(source["iconURL"], root, online=online)
    seen = set()
    for app in source["apps"]:
        identifier = app["bundleIdentifier"]
        require(re.fullmatch(r"[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+", identifier)
                and identifier not in seen, f"Invalid or duplicate bundle ID: {identifier}")
        seen.add(identifier)
        for field in ("name", "developerName", "localizedDescription"):
            require(isinstance(app[field], str) and app[field].strip(), f"{identifier}: missing {field}")
        asset(app["iconURL"], root, online=online)
        for device, shots in app["screenshots"].items():
            require(device in ("iphone", "ipad") and shots, f"{identifier}: invalid {device} screenshots")
            for shot in shots:
                asset(shot["imageURL"], root, (shot["width"], shot["height"]), online)
        permissions = app["appPermissions"]
        keys, descriptions = permissions["entitlements"], permissions["privacy"]
        require(isinstance(keys, list) and len(set(keys)) == len(keys)
                and all(isinstance(key, str) and key for key in keys), f"{identifier}: invalid entitlement list")
        require(isinstance(descriptions, dict) and all(
            re.fullmatch(r"NS.+UsageDescription.*", key) and isinstance(value, str) and value.strip()
            for key, value in descriptions.items()
        ), f"{identifier}: invalid privacy descriptions")
        versions = app["versions"]
        require(isinstance(versions, list) and versions, f"{identifier}: no versions")
        pairs = set()
        for version in versions:
            for field in ("version", "buildVersion", "minOSVersion"):
                require(re.fullmatch(r"\d+(?:\.\d+){0,2}", version[field]), f"{identifier}: invalid {field}")
            pair = (version["version"], version["buildVersion"])
            require(pair not in pairs, f"{identifier}: duplicate version and build {pair}")
            pairs.add(pair)
            datetime.fromisoformat(version["date"].replace("Z", "+00:00"))
            url = version["downloadURL"]
            require(url.startswith(RELEASE_PREFIX) and urlsplit(url).path.endswith(".ipa"),
                    f"{identifier}: invalid downloadURL")
            require(type(version["size"]) is int and version["size"] > 0, f"{identifier}: invalid size")
            require(re.fullmatch(r"[a-f0-9]{64}", version["sha256"]), f"{identifier}: invalid SHA-256")
            if online:
                with urlopen(url, timeout=60) as response:
                    checksum = hashlib.sha256()
                    count = 0
                    while block := response.read(1024 * 1024):
                        count += len(block)
                        checksum.update(block)
                require(count == version["size"] and checksum.hexdigest() == version["sha256"],
                        f"{identifier}: hosted IPA size or SHA-256 differs")
    if ipa_info:
        app = next((entry for entry in source["apps"]
                    if entry["bundleIdentifier"] == ipa_info["bundleIdentifier"]), None)
        require(app is not None, "IPA bundle ID is absent from the source")
        latest = app["versions"][0]
        for field in ("version", "buildVersion", "minOSVersion", "size", "sha256"):
            require(latest[field] == ipa_info[field], f"Source {field} differs from the IPA")
        require(set(ipa_info["appPermissions"]["entitlements"]) <= set(app["appPermissions"]["entitlements"])
                and all(app["appPermissions"]["privacy"].get(key) == value
                        for key, value in ipa_info["appPermissions"]["privacy"].items()),
                "Source permissions differ from the IPA")
        require({field for family, field in ((1, "iphone"), (2, "ipad"))
                 if family in ipa_info["deviceFamilies"]} <= app["screenshots"].keys(),
                "Missing screenshots for a supported device family")


def update(args):
    source = read_json(args.source)
    info = read_json(args.package_info)
    card = read_json(args.card)
    identifier = info["bundleIdentifier"]
    require(card["bundleIdentifier"] == identifier, "App card bundle ID differs from the IPA")
    existing = next((app for app in source["apps"] if app["bundleIdentifier"] == identifier), None)
    card["versions"] = existing["versions"].copy() if existing else []
    previous_permissions = existing["appPermissions"] if existing else {"entitlements": [], "privacy": {}}
    card["appPermissions"] = {
        "entitlements": sorted(set(previous_permissions["entitlements"]) | set(info["appPermissions"]["entitlements"])),
        "privacy": previous_permissions["privacy"] | info["appPermissions"]["privacy"],
    }
    version = {key: info[key] for key in ("version", "buildVersion", "minOSVersion", "size", "sha256")}
    version.update(date=args.date, localizedDescription=args.notes.read_text().strip(), downloadURL=args.url)
    same = next((entry for entry in card["versions"]
                 if (entry["version"], entry["buildVersion"]) == (version["version"], version["buildVersion"])), None)
    if same:
        require(card["versions"][0] == same and all(same[key] == version[key]
                for key in ("downloadURL", "size", "sha256", "localizedDescription")),
                "This version and build already refer to a different release or are no longer latest")
    else:
        card["versions"].insert(0, version)
    if existing:
        source["apps"][source["apps"].index(existing)] = card
    else:
        source["apps"].append(card)
    if identifier not in source.get("featuredApps", []) and len(source.get("featuredApps", [])) < 5:
        source.setdefault("featuredApps", []).append(identifier)
    check(source, args.source.parent, ipa_info=info)
    write_json(args.output, source)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="action", required=True)
    inspect = modes.add_parser("inspect")
    inspect.add_argument("ipa", type=Path)
    verify = modes.add_parser("check")
    verify.add_argument("source", type=Path)
    verify.add_argument("--ipa", type=Path)
    verify.add_argument("--online", action="store_true")
    edit = modes.add_parser("update")
    for name in ("source", "card", "package_info", "notes"):
        edit.add_argument(name, type=Path)
    for name in ("date", "url"):
        edit.add_argument(name)
    edit.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.action == "inspect":
        print(json.dumps(inspect_ipa(args.ipa), indent=2, ensure_ascii=False))
    elif args.action == "check":
        info = inspect_ipa(args.ipa) if args.ipa else None
        check(read_json(args.source), args.source.parent, info, args.online)
        print("AltStore Classic source validated.")
    else:
        update(args)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError, subprocess.CalledProcessError) as error:
        print(f"Validation failed: {error}", file=sys.stderr)
        if isinstance(error, subprocess.CalledProcessError) and error.stderr:
            print(error.stderr.decode(errors="replace").strip(), file=sys.stderr)
        sys.exit(1)
