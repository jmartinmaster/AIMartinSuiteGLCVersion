#!/usr/bin/env python3
# scripts/generate_manifest.py
#
# Generates and signs manifest.json / manifest_dev.json for AIMartinSuite updates.
# Resolves the Ed25519 private signing key from --key-file, MARTIN_MANIFEST_SIGNING_KEY,
# or the local .vault file in the repository root.

import argparse
import json
import os
import sys
from pathlib import Path

# Add project root to Python search path
project_root = Path(__file__).resolve().parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from app.app_identity import load_version_from_main
from app.external_data_registry import ExternalDataRegistry
from app.models.update_manager_model import (
    discover_documentation_payload_options,
    discover_module_payload_options,
)
from app.update_integrity import (
    compute_manifest_file_sha256,
    verify_manifest_artifacts_against_source,
)
from app.utils.crypto_utils import sign_data, verify_manifest

SIGNING_KEY_ENV = "MARTIN_MANIFEST_SIGNING_KEY"
CHANNEL_DEFAULT_OUTPUTS = {
    "stable": "manifest.json",
    "dev": "manifest_dev.json",
}


def resolve_signing_key(repo_root: Path = project_root, key_file: Path | None = None) -> tuple[str | None, str]:
    """Resolve hex-encoded Ed25519 signing key without exposing its value."""
    if key_file is not None:
        resolved_key_file = Path(key_file)
        if not resolved_key_file.is_absolute():
            resolved_key_file = repo_root / resolved_key_file
        if not resolved_key_file.is_file():
            raise FileNotFoundError(f"Signing key file not found: {resolved_key_file}")
        key_hex = resolved_key_file.read_text(encoding="utf-8").strip()
        if not key_hex:
            raise ValueError(f"Signing key file is empty: {resolved_key_file}")
        return key_hex, str(resolved_key_file)

    env_key = os.environ.get(SIGNING_KEY_ENV, "").strip()
    if env_key:
        return env_key, f"${SIGNING_KEY_ENV}"

    vault_path = repo_root / ".vault"
    if vault_path.is_file():
        key_hex = vault_path.read_text(encoding="utf-8").strip()
        if key_hex:
            return key_hex, ".vault"

    return None, "none"


def discover_manifest_artifacts(repo_root: Path = project_root) -> dict[str, dict[str, str]]:
    """Discover all module and documentation artifacts and compute their normalized SHA-256 hashes."""
    registry = ExternalDataRegistry()
    modules_path = str(repo_root / "app")
    artifacts: dict[str, dict[str, str]] = {}

    module_options = discover_module_payload_options(modules_path, data_registry=registry)
    for option in module_options:
        payload_paths = option.get("payload_paths") or [option.get("relative_path")]
        for rel_path in payload_paths:
            if not rel_path:
                continue
            norm_path = str(rel_path).replace("\\", "/").lstrip("/")
            local_file = repo_root / norm_path
            if local_file.is_file():
                sha256_hash = compute_manifest_file_sha256(local_file, relative_path=norm_path)
                artifacts[norm_path] = {"sha256": sha256_hash}

    doc_options = discover_documentation_payload_options()
    for option in doc_options:
        rel_path = option.get("relative_path")
        if not rel_path:
            continue
        norm_path = str(rel_path).replace("\\", "/").lstrip("/")
        local_file = repo_root / norm_path
        if local_file.is_file():
            sha256_hash = compute_manifest_file_sha256(local_file, relative_path=norm_path)
            artifacts[norm_path] = {"sha256": sha256_hash}

    return dict(sorted(artifacts.items()))


def generate_manifest(
    channel: str,
    output_path: Path,
    private_key_hex: str,
    repo_root: Path = project_root,
    public_key_hex: str | None = None,
    quiet: bool = False,
) -> dict:
    if not quiet:
        print(f"Generating signed manifest for channel '{channel}' -> {output_path.name}...")

    artifacts = discover_manifest_artifacts(repo_root=repo_root)
    version = load_version_from_main()

    manifest_data = {
        "version": version,
        "release_channel": channel,
        "artifacts": artifacts,
    }

    canonical_data = json.dumps(manifest_data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    signature = sign_data(private_key_hex, canonical_data)
    manifest_data["signature"] = signature

    # Self-verify before writing to disk
    verify_kwargs = {"public_key_hex": public_key_hex} if public_key_hex else {}
    if not verify_manifest(manifest_data, **verify_kwargs):
        raise RuntimeError(
            f"Generated signature for {output_path.name} failed verification against the publisher public key."
        )
    verify_manifest_artifacts_against_source(manifest_data, repo_root, module_only=False)

    temp_path = output_path.with_name(f"{output_path.name}.tmp")
    with open(temp_path, "w", encoding="utf-8") as handle:
        json.dump(manifest_data, handle, indent=4)
        handle.write("\n")
    os.replace(temp_path, output_path)

    if not quiet:
        print(
            f"  Wrote {output_path.name}: version={version}, "
            f"artifacts={len(artifacts)}, signature verified."
        )
    return manifest_data


def verify_existing_manifest(manifest_path: Path, repo_root: Path = project_root, public_key_hex: str | None = None) -> int:
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Manifest file not found: {manifest_path}")
    with manifest_path.open("r", encoding="utf-8") as handle:
        manifest_data = json.load(handle)
    verify_kwargs = {"public_key_hex": public_key_hex} if public_key_hex else {}
    if not verify_manifest(manifest_data, **verify_kwargs):
        raise RuntimeError(f"Ed25519 signature verification failed for {manifest_path.name}.")
    return verify_manifest_artifacts_against_source(manifest_data, repo_root, module_only=False)


def generate_all_manifests(
    private_key_hex: str,
    repo_root: Path = project_root,
    public_key_hex: str | None = None,
    quiet: bool = False,
) -> dict[str, dict]:
    results = {}
    for channel, filename in CHANNEL_DEFAULT_OUTPUTS.items():
        results[channel] = generate_manifest(
            channel=channel,
            output_path=repo_root / filename,
            private_key_hex=private_key_hex,
            repo_root=repo_root,
            public_key_hex=public_key_hex,
            quiet=quiet,
        )
    return results


def main():
    parser = argparse.ArgumentParser(
        description="Generate, sign, and verify manifest.json / manifest_dev.json for AIMartinSuite updates."
    )
    parser.add_argument(
        "--channel",
        choices=["stable", "dev"],
        default=None,
        help="Generate only a single channel manifest (stable or dev). Omit or pass --all for both.",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Output file path when generating a single channel manifest.",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Generate and sign both manifest.json (stable) and manifest_dev.json (dev).",
    )
    parser.add_argument(
        "--key-file",
        default=None,
        help="Optional path to a hex-encoded Ed25519 private key file (overrides env and .vault).",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Verify existing manifest signatures and artifact hashes without rewriting files.",
    )
    args = parser.parse_args()

    if args.verify_only:
        targets = (
            [Path(args.output) if args.output else project_root / CHANNEL_DEFAULT_OUTPUTS[args.channel]]
            if args.channel or args.output
            else [project_root / filename for filename in CHANNEL_DEFAULT_OUTPUTS.values()]
        )
        for target in targets:
            resolved = target if target.is_absolute() else project_root / target
            count = verify_existing_manifest(resolved, repo_root=project_root)
            print(f"Verified {resolved.name}: signature valid, {count} artifacts matched.")
        return

    try:
        private_key_hex, key_source = resolve_signing_key(
            repo_root=project_root,
            key_file=Path(args.key_file) if args.key_file else None,
        )
    except Exception as exc:
        print(f"Error resolving signing key: {exc}", file=sys.stderr)
        sys.exit(1)

    if not private_key_hex:
        print(
            f"Error: No signing key found. Set {SIGNING_KEY_ENV}, pass --key-file, or place .vault in the repo root.",
            file=sys.stderr,
        )
        sys.exit(1)

    print(f"Using signing key from {key_source}.")

    if args.all or (args.channel is None and args.output is None):
        generate_all_manifests(private_key_hex, repo_root=project_root)
        return

    channel = args.channel or "stable"
    output_path = Path(args.output or CHANNEL_DEFAULT_OUTPUTS[channel])
    if not output_path.is_absolute():
        output_path = project_root / output_path
    generate_manifest(channel, output_path, private_key_hex, repo_root=project_root)


if __name__ == "__main__":
    main()
