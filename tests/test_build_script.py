"""scripts/build_android.sh builds a debug APK by default and a signed release APK with `--release` (v0.2.14).
The release keystore is made on first use outside the project — in the build root next to the host checkout —
with a random password, so that it can never be committed; the app shows this project's version, not the host's.
Text checks on the script (the build itself is docs/BUILD.md and docs/TEST_REPORT.md)."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / 'scripts' / 'build_android.sh').read_text(encoding='utf-8')


class ReleaseBuild(unittest.TestCase):
    def test_the_first_argument_chooses_the_variant_and_debug_is_the_default(self):
        self.assertIn('--release)', SCRIPT)
        self.assertIn('VARIANT=debug', SCRIPT)
        self.assertIn('":app:assemble$TASK"', SCRIPT)

    def test_the_release_keystore_is_made_on_first_use_outside_the_project(self):
        """Inside the project it could be committed, and whoever holds it could sign an update."""
        self.assertIn('KEYSTORE_DIR="$BUILD_ROOT/keystore"', SCRIPT)
        self.assertIn('keytool', SCRIPT)
        self.assertIn('-genkeypair', SCRIPT)
        self.assertIn('secrets.token_urlsafe', SCRIPT)   # the password is nobody's to guess or reuse
        self.assertNotIn('$ROOT/keystore', SCRIPT)

    def test_the_release_is_signed_through_the_host_s_own_signing_settings(self):
        for name in ('KEYSTORE_PATH', 'KEYSTORE_PASSWORD', 'KEY_ALIAS', 'KEY_PASSWORD'):
            self.assertIn(name, SCRIPT)

    def test_the_app_shows_this_project_s_version(self):
        self.assertIn('build.versionName=', SCRIPT)   # the host reads it from local.properties
        self.assertIn('interface.json', SCRIPT)

    def test_the_build_record_names_the_variant_and_the_signing_certificate(self):
        self.assertIn('variant=$VARIANT', SCRIPT)
        self.assertIn('signing_cert_sha256=', SCRIPT)
        self.assertIn('version_name=$VERSION_NAME', SCRIPT)
        self.assertIn('build-versions-$VARIANT.txt', SCRIPT)   # one record per kind: a debug build after a release must not erase the release's


if __name__ == '__main__':
    unittest.main()
