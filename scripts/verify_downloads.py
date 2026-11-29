"""Verify what MaaFwApp's build scripts downloaded.

- SHA-256 of the MaaFramework zip and the agent-core archive against the GitHub release digest.
- The agent core's binding version matches the MaaFramework tag (the core must be built for it).
Exit code 0 when everything checks out, 1 otherwise. The record file is written either way.
"""
import argparse
import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path

GITHUB_API = 'https://api.github.com'


def sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


def release_digest(repo, tag, asset):
    """GitHub's SHA-256 digest for one release asset, or None when the API does not publish it."""
    request = urllib.request.Request(f'{GITHUB_API}/repos/{repo}/releases/tags/{tag}')
    token = os.environ.get('GITHUB_TOKEN')
    if token:
        request.add_header('Authorization', f'Bearer {token}')
    with urllib.request.urlopen(request, timeout=30) as response:
        assets = json.load(response).get('assets', [])
    return next((asset_.get('digest') for asset_ in assets if asset_.get('name') == asset), None)


def check(label, repo, tag, path):
    if not path.is_file():
        print(f'{label}: missing {path}')
        return f'{label}_sha256=missing', False
    actual = sha256(path)
    expected = release_digest(repo, tag, path.name)
    if expected is None:
        state, ok = 'unverified (no digest published)', True
    elif expected == f'sha256:{actual}':
        state, ok = 'verified', True
    else:
        state, ok = f'MISMATCH expected {expected}', False
    print(f'{label}: {actual} {state}')
    return f'{label}_sha256={actual} ({state})', ok


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--framework-zip', required=True)
    parser.add_argument('--framework-tag', required=True)
    parser.add_argument('--core-archive', required=True)
    parser.add_argument('--core-tag', required=True)
    parser.add_argument('--core-manifest', required=True)
    parser.add_argument('--out', required=True)
    args = parser.parse_args()

    lines, ok = [], True
    for label, repo, tag, path in (
            ('framework', 'MaaXYZ/MaaFramework', args.framework_tag, Path(args.framework_zip)),
            ('core', 'Aliothmoon/MaaAgentCoreAndroid', args.core_tag, Path(args.core_archive))):
        line, passed = check(label, repo, tag, path)
        lines.append(line)
        ok = ok and passed

    manifest = json.loads(Path(args.core_manifest).read_text(encoding='utf-8'))
    binding = manifest.get('provides', {}).get('maafw')
    version = args.framework_tag.lstrip('v')
    paired = binding == version
    print(f"agent core: python {manifest.get('python')} binding {binding} framework {version} "
          f"{'paired' if paired else 'MISMATCH'}")
    lines.append(f"agent_core_python={manifest.get('python')} binding={binding} framework={version} "
                 f"({'paired' if paired else 'MISMATCH'})")
    Path(args.out).write_text('\n'.join(lines) + '\n', encoding='utf-8')
    sys.exit(0 if ok and paired else 1)


if __name__ == '__main__':
    main()
