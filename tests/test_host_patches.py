"""The host UI this app shows is the pinned MaaFwApp plus the patches under host-overlay/patches. The second patch is
the user's simplification (2026-11-29): no Schedule tab, no add-task button and no configuration picker on the Tasks
tab, no update source / MirrorChyan CDK / channel / check on Home, no Update and no Backup & Restore section in
Settings (nor in the settings search), and no update check on start. The third patch is the second round (v0.2.10):
no list of the active configuration's tasks under the scripts (a checkbox a task), no server card on Home, and the
background display's resolution not selectable (always 720P). The fifth (v0.3.0) wired the EpicCoach tab into
the host; v0.3.10 takes it out of the stack on the user's word ("에픽코치 탭을 일단 없애고"), see EpicCoachTabTakenOff.
The sixth (v0.3.1) resizes a virtual display that is up where it stands instead of rebuilding it, so a resolution
switch no longer sends the game back to its title screen. The seventh (v0.3.4) lets the privileged side be asked for
the virtual display's keyboard policy, so that the phone's keyboard can type into the game (rewritten in v0.3.5: the
keyboard comes up only for the window on the top-focused display, so the display is made able to hold the top focus,
put back on top before every tap and handed the keyboard when the full-screen preview opens). The eighth (v0.3.10)
adds the "장비" tab (the gear optimizer's page, its Koin view model) between Tasks and Settings. The ninth (v0.3.14)
declares in the manifest the VPN service through which EAB's gear extraction reads what the game's server answers,
and gives the tab the extraction's door by Koin. Pure text checks, and when the host checkout is present the patches
are applied to a copy of it in order, as the build does."""
import os, re, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATCHES = ROOT / 'host-overlay' / 'patches'
FIRST = PATCHES / '0001-eab-ui.patch'
SECOND = PATCHES / '0002-eab-ui-simplify.patch'
THIRD = PATCHES / '0003-eab-ui-simplify-more.patch'
FOURTH = PATCHES / '0004-eab-ui-no-reinstall.patch'
SIXTH = PATCHES / '0006-eab-vd-resize-in-place.patch'
SEVENTH = PATCHES / '0007-eab-vd-ime-policy.patch'
EIGHTH = PATCHES / '0008-eab-gear-optimizer.patch'
NINTH = PATCHES / '0009-eab-gear-extract.patch'
LAUNCHER = ROOT / 'host-overlay' / 'app' / 'src' / 'main' / 'java' / 'com' / 'aliothmoon' / 'maafw' / 'ui' / 'tasks' / 'EabScriptLauncher.kt'
HOST = Path(os.environ.get('EAB_HOST_CHECKOUT', Path.home() / '.cache' / 'eab-mobile' / 'MaaFwApp'))
A = 'app/src/main/java/com/aliothmoon/maafw/'


def hunk(patch, path):
    """The + and - lines of the hunk(s) for `path` in `patch`."""
    text = patch.read_text(encoding='utf-8')
    match = re.search(r'^diff --git a/' + re.escape(path) + r' b/.*?(?=^diff --git |\Z)', text, re.S | re.M)
    added = [line[1:] for line in match.group(0).splitlines() if line.startswith('+') and not line.startswith('+++')]
    removed = [line[1:] for line in match.group(0).splitlines() if line.startswith('-') and not line.startswith('---')]
    return added, removed


class SimplificationPatch(unittest.TestCase):
    def test_the_build_checks_and_applies_the_patches_one_after_another(self):
        """A later patch may touch what an earlier one did, so each is checked against what the ones before it left,
        not against the bare checkout (the third patch edits the line next to one the second removes)."""
        script = (ROOT / 'scripts' / 'build_android.sh').read_text(encoding='utf-8')
        loops = [line for line in script.splitlines() if line.startswith('for patch in ') and 'host-overlay/patches/*.patch' in line]
        self.assertEqual(len(loops), 1, loops)
        body = script[script.index(loops[0]):].split('\ndone', 1)[0]
        self.assertIn('git apply --check "$patch"', body)
        self.assertIn('git apply "$patch"', body)

    def test_the_patches_are_in_order(self):
        """Numbered, because each is applied after the ones before it. The fifth (the EpicCoach tab) is out since
        v0.3.10 and its number stays free, so the patches after it keep their names."""
        self.assertEqual([path.name for path in sorted(PATCHES.glob('*.patch'))],
                         ['0001-eab-ui.patch', '0002-eab-ui-simplify.patch', '0003-eab-ui-simplify-more.patch',
                          '0004-eab-ui-no-reinstall.patch', '0006-eab-vd-resize-in-place.patch',
                          '0007-eab-vd-ime-policy.patch', '0008-eab-gear-optimizer.patch',
                          '0009-eab-gear-extract.patch'])

    def test_no_schedule_tab(self):
        added, removed = hunk(SECOND, A + 'ui/AppRoot.kt')
        self.assertTrue(any('Schedule(R.string.nav_schedule' in line for line in removed), removed)
        self.assertTrue(any('TopDestination.Schedule -> ScheduleScreen(' in line for line in removed), removed)
        self.assertFalse([line for line in added if 'Schedule(' in line or 'TopDestination.Schedule' in line], added)

    def test_tasks_tab_keeps_the_log_button_only(self):
        added, removed = hunk(SECOND, A + 'ui/tasks/TasksContentComponents.kt')
        self.assertTrue(any('ConfigurationSelectorCard(' in line for line in removed), removed)
        self.assertEqual([line for line in removed if 'R.string.tasks_add_task' in line].__len__(), 2, removed)   # the row and the empty list
        self.assertTrue(any('R.string.tasks_log' in line for line in added), added)
        self.assertFalse([line for line in added if 'tasks_add_task' in line or 'ConfigurationSelectorCard(' in line], added)

    def test_task_rows_offer_no_rename_duplicate_remove_or_reorder(self):
        """With the picker gone a configuration can neither be made nor replaced again, so these could only break a
        script's one task. The checkbox and the row itself (its options) stay."""
        added, removed = hunk(SECOND, A + 'ui/tasks/TaskRow.kt')
        self.assertEqual(len([line for line in removed if 'CompactActionIcon(' in line]), 4, removed)
        for name in ('tasks_rename', 'tasks_duplicate', 'tasks_remove', 'tasks_drag_reorder'):
            self.assertTrue(any('R.string.' + name + ')' in line for line in removed), name)
        self.assertFalse([line for line in added if 'CompactActionIcon(' in line], added)

    def test_home_has_no_update_items(self):
        added, removed = hunk(SECOND, A + 'ui/home/HomeScreen.kt')
        self.assertIn('        UpdateSection(update, onSettingsIntent)', removed)
        self.assertFalse([line for line in added if 'UpdateSection(' in line], added)

    def test_settings_have_no_update_or_backup_section_and_the_search_does_not_list_them(self):
        added, removed = hunk(SECOND, A + 'ui/settings/SettingsScreen.kt')
        self.assertIn('                UpdateSection(settingsState, onSettingsIntent)', removed)
        self.assertIn('                BackupSection(onConfigBackup)', removed)
        added, removed = hunk(SECOND, A + 'settings/search/SettingSearch.kt')
        removed_text = '\n'.join(removed)
        for name in ('settings_update_auto_check', 'settings_update_auto_download', 'config_export_title',
                     'config_import_title', 'config_import_share_code_title'):
            self.assertIn('entry(R.string.' + name + ',', removed_text)
        self.assertFalse([line for line in added if 'entry(R.string.' in line], added)

    def test_the_startup_update_check_is_off_by_default_and_off_whatever_was_stored(self):
        _, removed = hunk(SECOND, A + 'settings/AppSettings.kt')
        added, _ = hunk(SECOND, A + 'settings/AppSettings.kt')
        self.assertIn('    val autoCheckUpdate: String = "true",', removed)
        self.assertTrue(any('val autoCheckUpdate: String = "false"' in line for line in added), added)
        added, _ = hunk(SECOND, A + 'settings/AppSettingsManager.kt')
        self.assertTrue(any('_autoCheckUpdate.value = false' in line for line in added), added)
        added, _ = hunk(SECOND, A + 'settings/SettingsContracts.kt')
        self.assertTrue(any('val autoCheckUpdate: Boolean = false' in line for line in added), added)


class SecondSimplificationPatch(unittest.TestCase):
    def test_the_configuration_s_task_list_with_its_checkboxes_is_not_shown(self):
        """Each script row on the panel above runs its one task with its own button. The host's list of the active
        configuration's tasks (a checkbox a task) said nothing new, and its checkbox could switch a task off."""
        added, removed = hunk(THIRD, A + 'ui/tasks/TaskWorkspace.kt')
        self.assertIn('        else -> TaskList(', removed)
        self.assertFalse([line for line in added if 'TaskList(' in line], added)

    def test_home_has_no_server_card(self):
        """The project has one resource ("Prototype"): the card only repeated its name."""
        added, removed = hunk(THIRD, A + 'ui/home/HomeScreen.kt')
        self.assertIn('            SettingSearchTarget(SettingAnchors.RESOURCE) { ResourceCard(state, onIntent) }', removed)
        self.assertFalse([line for line in added if 'ResourceCard(state' in line], added)
        _, removed = hunk(THIRD, A + 'settings/search/SettingSearch.kt')
        self.assertTrue(any('entry(R.string.settings_resource,' in line for line in removed), removed)

    def test_the_background_resolution_cannot_be_chosen_and_is_always_720p(self):
        """The scripts read a 1280x720 screen. The row that chose the virtual display's size is gone with its search
        entry; whatever was stored is set to 720P when the settings load; the setter stores nothing else."""
        added, removed = hunk(THIRD, A + 'ui/settings/SettingsScreen.kt')
        self.assertIn('                title = stringResource(R.string.settings_resolution),', removed)
        self.assertTrue(any('SessionIntent.SetResolutionPreset(it)' in line for line in removed), removed)
        self.assertFalse([line for line in added if 'settings_resolution' in line or 'SetResolutionPreset' in line], added)
        _, removed = hunk(THIRD, A + 'settings/search/SettingSearch.kt')
        self.assertTrue(any('entry(R.string.settings_resolution,' in line for line in removed), removed)
        added, removed = hunk(THIRD, A + 'settings/AppSettings.kt')
        self.assertIn('    val resolutionPreset: String = "",', removed)
        self.assertIn('    val resolutionPreset: String = "720P",', added)
        added, _ = hunk(THIRD, A + 'settings/AppSettingsManager.kt')
        self.assertIn('                _resolutionPreset.value = ResolutionPresets.resolve(FIXED_RESOLUTION_PRESET)', added)
        self.assertIn('        context.dataStore.edit { it[resolutionPreset] = FIXED_RESOLUTION_PRESET }', added)
        self.assertIn('private const val FIXED_RESOLUTION_PRESET = "720P"', added)

    def test_the_script_button_switches_a_switched_off_task_back_on_before_it_starts(self):
        """With the checkboxes gone nothing else can, and a task switched off earlier would leave its script with
        "no executable tasks" for good."""
        launcher = LAUNCHER.read_text(encoding='utf-8')
        primary = launcher[launcher.index('onPrimary = {'):launcher.index('private fun EabScriptRow')]
        self.assertLess(primary.index('SessionIntent.ToggleTask('), primary.rindex('SessionIntent.Start()'))
        self.assertIn('!it.enabled', primary)


class NoReinstallPatch(unittest.TestCase):
    """The user (2026-11-29, v0.2.12): "설정에서 프로젝트 리소스 - 리소스다시풀기 이것도 없애놓자". The section held
    that one row; the project is unpacked again by itself whenever its archive changes (v0.1.5)."""

    def test_the_project_resources_section_is_gone_with_its_search_entry(self):
        added, removed = hunk(FOURTH, A + 'ui/settings/SettingsScreen.kt')
        self.assertIn('                PiSection(onIntent)', removed)
        self.assertFalse([line for line in added if 'PiSection(' in line], added)
        _, removed = hunk(FOURTH, A + 'settings/search/SettingSearch.kt')
        self.assertTrue(any('entry(R.string.pi_reinstall_title,' in line for line in removed), removed)
        self.assertFalse([line for line in hunk(FOURTH, A + 'settings/search/SettingSearch.kt')[0] if 'pi_reinstall' in line], 'added')


class EpicCoachTabTakenOff(unittest.TestCase):
    """The user (2026-12-13, v0.3.10): "에픽코치 탭을 일단 없애고". The fifth patch (v0.3.0) wired the helper into the
    host: the tab and its page, a singleton Koin made, and the stop before every run. It is out of the stack, so the
    three host files are the pinned commit's own again where it had touched them, and nothing of the helper is made or
    run. The helper's code and its tests stay under host-overlay for the day the tab comes back; the patch itself is
    in the history of this repository (v0.3.0 to v0.3.9)."""

    def test_no_patch_that_is_left_names_the_helper(self):
        for path in sorted(PATCHES.glob('*.patch')):
            text = path.read_text(encoding='utf-8')
            for name in ('EpicCoach', 'epiccoach', 'AutoAwesome'):
                self.assertNotIn(name, text, f'{path.name}: {name}')

    def test_the_helper_s_code_and_tests_stay(self):
        overlay = ROOT / 'host-overlay' / 'app' / 'src'
        package = Path('com') / 'aliothmoon' / 'maafw' / 'epiccoach'
        self.assertTrue((overlay / 'main' / 'java' / package / 'EpicCoachController.kt').is_file())
        self.assertTrue((overlay / 'main' / 'java' / package / 'EpicCoachScreen.kt').is_file())
        self.assertGreaterEqual(len(list((overlay / 'test' / 'java' / package).glob('*Test.kt'))), 4)
        strings = (overlay / 'main' / 'res' / 'values' / 'eab_epiccoach_strings.xml').read_text(encoding='utf-8')
        self.assertIn('nav_epiccoach', strings)

    def test_the_build_still_takes_the_overlay_out_of_the_checkout(self):
        """The overlay is copied over the host for a build, helper or no helper; it is the build that puts the
        checkout back."""
        script = (ROOT / 'scripts' / 'build_android.sh').read_text(encoding='utf-8')
        restore = script[script.index('restore_host() {'):script.index('trap restore_host EXIT')]
        self.assertIn('"$HOST/app/src/main/res/values/eab_epiccoach_strings.xml"', restore)
        self.assertIn('"$HOST/app/src/main/java/com/aliothmoon/maafw/epiccoach"', restore)


class ResizeInPlacePatch(unittest.TestCase):
    """The user (2026-12-03, after v0.3.0): "처음부터 다시뜨는 문제는 좋은 해결방법 없어?" Every switch between 720p and
    the phone's resolution rebuilt the virtual display, and the rebuild ends what ran on it, so the game came back
    from its title screen. A display that is up is now resized where it stands (same display id): what runs on it and
    takes a size change itself (Unity's default manifest does) simply keeps running. The rebuild is what a failed
    resize falls back to."""

    def test_a_display_in_use_is_resized_where_it_stands_and_only_rebuilt_when_that_fails(self):
        added, removed = hunk(SIXTH, A + 'remote/internal/VirtualDisplayManager.kt')
        text = '\n'.join(added)
        self.assertIn('changeSizeInUse(resizeInPlace = { resizeInPlace(newConfig) }, recreate = { restart() })', text)
        # the one way it was done until now: rebuild whatever is up
        self.assertIn('            restart()', removed)
        self.assertNotIn('            restart()\n', text)
        # the new capture surface goes to the display before the display is told its new size
        self.assertIn('NativeBridgeLib.setupNativeCapturer(newConfig.width, newConfig.height)', text)
        self.assertLess(text.index('NativeBridgeLib.setupNativeCapturer(newConfig.width, newConfig.height)'),
                        text.index('vd.surface = surface'))
        self.assertLess(text.index('vd.surface = surface'),
                        text.index('vd.resize(newConfig.width, newConfig.height, newConfig.dpi)'))
        # a device whose size was forced at creation is told again
        self.assertIn('forcedDisplaySize = true', text)
        self.assertIn('.setForcedDisplaySize(displayId.get(), newConfig.width, newConfig.height)', text)

    def test_the_choice_is_unit_tested_in_the_host(self):
        added, _ = hunk(SIXTH, 'app/src/test/java/com/aliothmoon/maafw/remote/internal/VirtualDisplayManagerTest.kt')
        text = '\n'.join(added)
        self.assertIn('fun `a display in use is resized where it stands`()', text)
        self.assertIn('fun `a display that would not resize is recreated`()', text)
        self.assertIn('fun `a resize that throws is recreated too`()', text)


class ImePolicyPatch(unittest.TestCase):
    """The user (2026-12-05, after v0.3.3): "가상화면에서는 키보드 입력 근데 안되더라? 그게 에픽코치할때 불편해". The host hides the
    keyboard of its virtual display (a keyboard that pops onto the phone's own screen for an input box a script tapped
    is never put away), so nothing could be typed into the game while EpicCoach runs. The privileged service can now be
    asked for the display's keyboard policy. A display built later is given the policy last asked for; one built after
    the display was stopped on purpose gets the host's default, hidden, again. The policy alone did not bring the
    keyboard up on the phone: what v0.3.5 adds to it is in [KeyboardFocusPatch]."""

    def test_the_service_takes_a_keyboard_policy_under_a_number_of_its_own(self):
        added, removed = hunk(SEVENTH, 'app/src/main/aidl/com/aliothmoon/maafw/RemoteService.aidl')
        self.assertIn('boolean setVirtualDisplayImePolicy(int policy) = 94;', '\n'.join(added))
        # transaction ids are only ever added: a privileged process from before an update may still be alive
        self.assertEqual(removed, [])

    def test_the_display_remembers_the_policy_and_hides_the_keyboard_unless_asked_otherwise(self):
        added, removed = hunk(SEVENTH, A + 'remote/internal/VirtualDisplayManager.kt')
        text = '\n'.join(added)
        self.assertIn('private const val VD_IME_POLICY = WindowManager.DISPLAY_IME_POLICY_HIDE', text)
        self.assertIn('fun setImePolicy(policy: Int): Boolean = synchronized(DisplayLifecycle.lock)', text)
        # asked for while there is no display: kept for the next one
        self.assertIn('if (id == DISPLAY_NONE) return true', text)
        self.assertIn('imePolicyChoice.displayStopped()', text)
        # taken as kept when the system reads back the same policy, not merely because it was asked
        self.assertIn('val now = wm.getDisplayImePolicy(vdId)', text)
        self.assertIn('if (now != policy) {', text)
        # the way it was, hidden at creation and never asked again
        self.assertIn('wm.setDisplayImePolicy(vdId, WindowManager.DISPLAY_IME_POLICY_HIDE)', '\n'.join(removed))
        self.assertNotIn('setDisplayImePolicy(vdId, WindowManager.DISPLAY_IME_POLICY_HIDE)', text)

    def test_the_choice_is_unit_tested_in_the_host(self):
        added, _ = hunk(SEVENTH, 'app/src/test/java/com/aliothmoon/maafw/remote/internal/VirtualDisplayManagerTest.kt')
        text = '\n'.join(added)
        self.assertIn('fun `a keyboard policy asked for is what the next display gets`()', text)
        self.assertIn('fun `a display stopped on purpose takes the keyboard back to hidden`()', text)
        self.assertIn('fun `only the three keyboard policies can be asked`()', text)

    def test_the_test_double_knows_the_call(self):
        added, _ = hunk(SEVENTH, 'app/src/test/java/com/aliothmoon/maafw/privileged/FakePrivilegedService.kt')
        self.assertIn('override fun setVirtualDisplayImePolicy(policy: Int): Boolean {', '\n'.join(added))


class KeyboardFocusPatch(unittest.TestCase):
    """The user (2026-12-05, on v0.3.4): "키보드 안뜸". The seventh patch had the display ask for the keyboard policy
    alone, which cannot work: the input method takes a keyboard request only from the window that last reported to it
    on the display that holds the top focus, and the display was built unable to hold it (STEAL_TOP_FOCUS_DISABLED),
    while every finger touch on the app's own full-screen preview moves the top focus to the phone's screen. v0.3.5
    makes the display able to hold the top focus when the keyboard is wanted, puts it back on top before every tap
    the app forwards, and hands the keyboard to the game's window when the full-screen preview opens."""

    def test_the_service_is_asked_to_note_the_app_window_s_focus_and_to_hand_the_keyboard_over(self):
        added, removed = hunk(SEVENTH, 'app/src/main/aidl/com/aliothmoon/maafw/RemoteService.aidl')
        text = '\n'.join(added)
        self.assertIn('boolean setVirtualDisplayImePolicy(int policy) = 94;', text)
        self.assertIn('oneway void noteHostWindowFocus() = 95;', text)
        self.assertIn('oneway void prepareKeyboardHandOver() = 96;', text)
        # transaction ids are only ever added: a privileged process from before an update may still be alive
        self.assertEqual(removed, [])

    def test_a_display_made_for_the_keyboard_can_hold_the_top_focus_and_one_made_before_is_made_anew(self):
        added, _ = hunk(SEVENTH, A + 'remote/internal/VirtualDisplayManager.kt')
        text = '\n'.join(added)
        # with the keyboard wanted the display is built without the flag that keeps it from the top focus
        self.assertIn('.let { if (keyboard) it else it + VIRTUAL_DISPLAY_FLAG_STEAL_TOP_FOCUS_DISABLED }', text)
        self.assertIn('takesFocus.set(flags and VIRTUAL_DISPLAY_FLAG_STEAL_TOP_FOCUS_DISABLED == 0)', text)
        self.assertIn('internal fun needsNewDisplayForKeyboard(displayUp: Boolean, takesFocus: Boolean, keyboardWanted: Boolean): Boolean =', text)
        self.assertIn('displayUp && keyboardWanted && !takesFocus', text)
        # asked for the keyboard on a display that cannot hold the top focus (Android 13 and below, the fallback tier):
        # not reported as working
        self.assertIn('return keyboardWorksOn(applyImePolicy(id), takesFocus.get(), imePolicyChoice.keyboardWanted())', text)
        self.assertIn('internal fun keyboardWorksOn(accepted: Boolean, takesFocus: Boolean, keyboardWanted: Boolean): Boolean =', text)
        self.assertIn('accepted && (takesFocus || !keyboardWanted)', text)
        # while the keyboard is off a display that could take the top focus still does not take it from the app
        self.assertIn('InputControlUtils.setFocusChangeAllowed(!quiet)', text)

    def test_every_tap_the_app_forwards_puts_the_display_back_on_top_first(self):
        added, _ = hunk(SEVENTH, A + 'remote/RemoteServiceImpl.kt')
        text = '\n'.join(added)
        before = text.index('VirtualDisplayManager.focusBeforeTouch(it)')
        self.assertLess(before, text.index('InputControlUtils.down(x, y, contact, it)'))
        self.assertIn('VirtualDisplayManager.focusBeforeTouch(it)', text)

    def test_waiting_for_the_top_focus_is_polled_and_bounded_never_a_fixed_sleep(self):
        added, _ = hunk(SEVENTH, A + 'remote/internal/ActivityUtils.kt')
        text = '\n'.join(added)
        self.assertIn('fun focusDisplay(displayId: Int): Boolean', text)
        # only waited for while the flip the finger caused is still on its way; done at once when the display is top
        self.assertIn('while (topFocusedDisplay() == displayId && SystemClock.uptimeMillis() < deadline) {', text)
        self.assertIn('if (topFocusedDisplay() == displayId) return true', text)
        self.assertIn('private const val TOP_FOCUS_FLIP_WAIT_MS = 60L', text)
        self.assertIn('private const val TOP_FOCUS_FLIP_POLL_MS = 4L', text)
        # the game is brought forward, never started over
        self.assertIn('return startApp(packageName, displayId, forceStop = false)', text)
        self.assertIn('fun handOverKeyboard(displayId: Int): Boolean', text)
        self.assertIn('private const val HAND_OVER_TIMEOUT_MS = 2_000L', text)
        self.assertNotIn('Thread.sleep', text)

    def test_the_hand_over_screen_is_invisible_untouchable_and_leaves_at_once(self):
        added, _ = hunk(SEVENTH, A + 'remote/internal/KeyboardHandoverActivity.kt')
        text = '\n'.join(added)
        self.assertIn('class KeyboardHandoverActivity : Activity() {', text)
        self.assertIn('window.addFlags(WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE)', text)
        self.assertIn('override fun onWindowFocusChanged(hasFocus: Boolean)', text)
        self.assertIn('finish()', text)
        # nothing is drawn: the game's screen stays what the user sees
        self.assertNotIn('setContentView', text)
        manifest, _ = hunk(SEVENTH, 'app/src/main/AndroidManifest.xml')
        declared = '\n'.join(manifest)
        self.assertIn('android:name=".remote.internal.KeyboardHandoverActivity"', declared)
        self.assertIn('android:excludeFromRecents="true"', declared)
        self.assertIn('android:noHistory="true"', declared)
        self.assertIn('android:taskAffinity=""', declared)
        self.assertIn('android:permission="android.permission.INTERNAL_SYSTEM_WINDOW"', declared)

    def test_the_app_window_s_focus_is_noted_and_the_full_screen_preview_asks_for_the_hand_over(self):
        activity, _ = hunk(SEVENTH, A + 'MainActivity.kt')
        activity_text = '\n'.join(activity)
        self.assertIn('override fun onWindowFocusChanged(hasFocus: Boolean)', activity_text)
        self.assertIn('RemoteServiceManager.serviceOrNull()?.noteHostWindowFocus()', activity_text)
        preview, _ = hunk(SEVENTH, A + 'ui/tasks/TasksPreviewSection.kt')
        preview_text = '\n'.join(preview)
        self.assertIn('RemoteServiceManager.serviceOrNull()?.prepareKeyboardHandOver()', preview_text)
        self.assertIn('DisposableEffect(activity)', preview_text)

    def test_the_choices_are_unit_tested_in_the_host_and_the_test_double_knows_the_calls(self):
        added, _ = hunk(SEVENTH, 'app/src/test/java/com/aliothmoon/maafw/remote/internal/VirtualDisplayManagerTest.kt')
        text = '\n'.join(added)
        for name in ('a display made for the keyboard can hold the top focus',
                     'a display made without the keyboard in mind still cannot steal the top focus',
                     'the keyboard is wanted by every policy but hidden',
                     'only a display up that cannot hold the top focus is made anew for the keyboard',
                     'the keyboard is handed over only while the game does not have it',
                     'the keyboard is not reported as working on a display that cannot hold the top focus'):
            self.assertIn('fun `%s`()' % name, text)
        double, _ = hunk(SEVENTH, 'app/src/test/java/com/aliothmoon/maafw/privileged/FakePrivilegedService.kt')
        double_text = '\n'.join(double)
        self.assertIn('override fun noteHostWindowFocus()', double_text)
        self.assertIn('override fun prepareKeyboardHandOver()', double_text)

    def test_the_build_takes_the_hand_over_screen_out_of_the_checkout_again(self):
        script = (ROOT / 'scripts' / 'build_android.sh').read_text(encoding='utf-8')
        restore = script[script.index('restore_host() {'):script.index('trap restore_host EXIT')]
        self.assertIn('"$HOST/app/src/main/java/com/aliothmoon/maafw/remote/internal/KeyboardHandoverActivity.kt"', restore)


@unittest.skipUnless((HOST / '.git').is_dir(), 'the pinned MaaFwApp checkout is not on this machine')
class GearOptimizerTabPatch(unittest.TestCase):
    """The user (2026-12-13, v0.3.10): "장비 옵티마이저 기능을 그냥 넣으려고해". The eighth patch gives the optimizer a
    tab of its own, "장비", between 작업 and 설정; the page itself, its engine and its tests are overlay files, so the
    patch only names them: the tab in the host's list of tabs and its page in the pager, and the Koin definitions
    (the app's files the box is kept in, the view model, and — v0.3.12 — the door of e7gear's judgment). The page
    never touches the game."""

    def test_the_tab_is_added_between_tasks_and_settings_and_nothing_is_taken_out(self):
        added, removed = hunk(EIGHTH, A + 'ui/AppRoot.kt')
        self.assertEqual(removed, [])
        self.assertTrue(any('Gear(R.string.nav_gear, Icons.Outlined.Shield, Icons.Filled.Shield),' in line for line in added), added)
        self.assertTrue(any('TopDestination.Gear -> GearOptimizerScreen(' in line for line in added), added)
        text = EIGHTH.read_text(encoding='utf-8')
        after_tasks = text.index('Tasks(R.string.nav_tasks')
        self.assertLess(after_tasks, text.index('Gear(R.string.nav_gear'))
        self.assertLess(text.index('Gear(R.string.nav_gear'), text.index('Settings(R.string.nav_settings'))
        # its page comes before 설정's in what the patch shows (작업's page is above the hunk: that order is checked on
        # the applied tree in PatchesApplyInOrder)
        self.assertLess(text.index('TopDestination.Gear -> GearOptimizerScreen('), text.index('TopDestination.Settings -> SettingsScreen('))

    def test_the_page_is_given_its_files_and_its_view_model_by_koin(self):
        added, removed = hunk(EIGHTH, A + 'di/ViewModelModule.kt')
        self.assertEqual(removed, [])
        # keyed by the interface the view model asks for. Declared by the class that implements it, the definition is
        # not found: the first build of v0.3.10 stopped the app when 작업 was opened (the pager makes the next page,
        # 장비, as well). GearKoinWiringTest makes the view model through this module for the same reason
        self.assertTrue(any('single<GearFiles> { AndroidGearFiles(context = androidContext()) }' in line for line in added), added)
        self.assertFalse(any('single { AndroidGearFiles(' in line for line in added), added)
        self.assertTrue(any('import com.aliothmoon.maafw.gearopt.GearFiles' in line for line in added), added)
        self.assertTrue(any('viewModel { GearOptimizerViewModel(files = get(), judge = get<GearJudgeDoors>()::open) }' in line for line in added), added)
        # v0.3.12: the judgment's door — the agent's folder and the run session — is made the first time the tab asks
        # for it, not as the tab opens: the run session is not made for the opening of the 장비 tab, and a test of the
        # tab makes the view model through this module without any of the session's (GearKoinWiringTest)
        self.assertTrue(any('single { GearJudgeDoors(koin = getKoin(), context = androidContext(), files = get()) }' in line for line in added), added)
        self.assertTrue(any('import com.aliothmoon.maafw.gearopt.GearJudgeDoors' in line for line in added), added)
        self.assertFalse(any('viewModel { GearOptimizerViewModel(files = get()) }' in line for line in added), added)   # the view model is defined once

    def test_the_patch_names_the_helper_of_the_tab_that_was_taken_off_nowhere(self):
        text = EIGHTH.read_text(encoding='utf-8')
        for name in ('EpicCoach', 'epiccoach', 'AutoAwesome'):
            self.assertNotIn(name, text, name)

    def test_the_overlay_has_the_page_the_engine_and_their_tests(self):
        overlay = ROOT / 'host-overlay' / 'app' / 'src'
        package = Path('com') / 'aliothmoon' / 'maafw' / 'gearopt'
        main = overlay / 'main' / 'java' / package
        for name in ('GearOptimizerScreen.kt', 'GearOptimizerViewModel.kt', 'Optimizer.kt', 'StatCalculator.kt', 'FribbelsFormat.kt',
                     # v0.3.12: the judgment of e7gear's engine — the request and the results, the list, the door and its making
                     'GearJudge.kt', 'GearJudgeList.kt', 'GearJudgeDoor.kt', 'GearJudgeHost.kt', 'GearJudgeScreen.kt'):
            self.assertTrue((main / name).is_file(), name)
        self.assertGreaterEqual(len(list((overlay / 'test' / 'java' / package).glob('*Test.kt'))), 4)
        strings = (overlay / 'main' / 'res' / 'values' / 'eab_gear_strings.xml').read_text(encoding='utf-8')
        self.assertIn('<string name="nav_gear">장비</string>', strings)

    def test_the_build_takes_the_overlay_out_of_the_checkout_again(self):
        script = (ROOT / 'scripts' / 'build_android.sh').read_text(encoding='utf-8')
        restore = script[script.index('restore_host() {'):script.index('trap restore_host EXIT')]
        for path in ('"$HOST/app/src/main/res/values/eab_gear_strings.xml"', '"$HOST/app/src/main/java/com/aliothmoon/maafw/gearopt"',
                     '"$HOST/app/src/test/java/com/aliothmoon/maafw/gearopt"'):
            self.assertIn(path, restore, path)


@unittest.skipUnless((HOST / '.git').is_dir(), 'the pinned MaaFwApp checkout is not on this machine')
class GearExtractPatch(unittest.TestCase):
    """The user (2026-12-30, v0.3.14): EAB's gear extraction ported whole, and of its two ways "아냐 패킷방식을 원해" — the
    packets'. The ninth patch declares the service that holds the connection (only the game goes through it; the system
    alone may bind it; up only while a capture lasts) and gives the tab the extraction's door by Koin. The capture, the
    relay, the course and their tests are overlay files, so the patch only names them."""

    def test_the_capture_s_service_is_declared_for_the_system_alone_to_bind(self):
        added, removed = hunk(NINTH, 'app/src/main/AndroidManifest.xml')
        self.assertEqual(removed, [])
        joined = '\n'.join(added)
        self.assertIn('android:name=".gearopt.extract.GearCaptureService"', joined)
        self.assertIn('android:permission="android.permission.BIND_VPN_SERVICE"', joined)          # only the system binds a VPN service
        self.assertIn('<action android:name="android.net.VpnService" />', joined)
        self.assertIn('android:exported="false"', joined)
        # a foreground service of the 34+ kind needs its type in the manifest and a word of what it is for
        self.assertIn('android:foregroundServiceType="specialUse"', joined)
        self.assertIn('android:name="android.app.PROPERTY_SPECIAL_USE_FGS_SUBTYPE"', joined)
        # no permission is asked of the user beyond what the host has: the connection's leave is the system's dialog
        self.assertFalse(any(line.strip().startswith('<uses-permission') for line in added), added)

    def test_plain_http_is_allowed_to_the_loopback_alone(self):
        """The platform blocks plain HTTP for an app of this target; EAB's server is HTTPS anyway, and the loopback is
        where a debug build's test plays it (the rule GearApi keeps on its side of the wire). Nothing else opens."""
        added, _ = hunk(NINTH, 'app/src/main/AndroidManifest.xml')
        self.assertTrue(any('android:networkSecurityConfig="@xml/eab_gear_network_security"' in line for line in added), added)
        self.assertFalse(any('usesCleartextTraffic' in line for line in added), added)
        config = (ROOT / 'host-overlay' / 'app' / 'src' / 'main' / 'res' / 'xml' / 'eab_gear_network_security.xml').read_text(encoding='utf-8')
        body = re.sub(r'<!--.*?-->', '', config, flags=re.S)
        self.assertEqual(re.findall(r'<domain [^>]*>([^<]+)</domain>', body), ['127.0.0.1', 'localhost'])
        self.assertNotIn('base-config', body)
        self.assertEqual(body.count('cleartextTrafficPermitted="true"'), 1)
        script = (ROOT / 'scripts' / 'build_android.sh').read_text(encoding='utf-8')
        restore = script[script.index('restore_host() {'):script.index('trap restore_host EXIT')]
        self.assertIn('"$HOST/app/src/main/res/xml/eab_gear_network_security.xml"', restore)

    def test_the_tab_is_given_the_extraction_s_door_by_koin(self):
        added, removed = hunk(NINTH, A + 'di/ViewModelModule.kt')
        self.assertEqual(removed, ['    viewModel { GearOptimizerViewModel(files = get(), judge = get<GearJudgeDoors>()::open) }'])
        self.assertTrue(any('single<GearExtractDoors> { AndroidExtractDoors(context = androidContext(), filesDir = androidContext().filesDir) }' in line for line in added), added)
        self.assertFalse(any('single { AndroidExtractDoors(' in line for line in added), added)          # keyed by the interface, as above
        self.assertTrue(any('import com.aliothmoon.maafw.gearopt.GearExtractDoors' in line for line in added), added)
        self.assertTrue(any('import com.aliothmoon.maafw.gearopt.extract.AndroidExtractDoors' in line for line in added), added)
        views = [line for line in added if 'viewModel { GearOptimizerViewModel(' in line]
        self.assertEqual(views, ['    viewModel { GearOptimizerViewModel(files = get(), judge = get<GearJudgeDoors>()::open, extract = get()) }'])
        # the definition comes before its use
        text = NINTH.read_text(encoding='utf-8')
        self.assertLess(text.index('single<GearExtractDoors>'), text.index('extract = get()) }'))

    def test_the_overlay_has_the_capture_the_course_and_their_tests(self):
        package = Path('com') / 'aliothmoon' / 'maafw' / 'gearopt'
        extract = ROOT / 'host-overlay' / 'app' / 'src' / 'main' / 'java' / package / 'extract'
        for name in ('GearCaptureService.kt', 'GearAndroid.kt', 'GearExtract.kt', 'TunRelay.kt', 'TcpConnection.kt', 'ResponseRecorder.kt',
                     'Ip4.kt', 'Upstream.kt', 'GearDevice.kt', 'GearApi.kt', 'GearSigning.kt', 'GearProofOfWork.kt', 'GearBlocks.kt',
                     'GearCatalog.kt', 'GearExportFormat.kt'):
            self.assertTrue((extract / name).is_file(), name)
        tests = ROOT / 'host-overlay' / 'app' / 'src' / 'test' / 'java' / package / 'extract'
        for name in ('GearExtractTest.kt', 'TunRelayTest.kt', 'TcpConnectionTest.kt', 'ResponseRecorderTest.kt', 'GearGameRestartTest.kt',
                     'GearApiTest.kt', 'GearSigningTest.kt', 'GearProofOfWorkTest.kt', 'GearBlocksTest.kt', 'GearCatalogTest.kt',
                     'GearExportFormatTest.kt', 'Ip4Test.kt', 'FakeGearServer.kt'):
            self.assertTrue((tests / name).is_file(), name)
        self.assertTrue((ROOT / 'host-overlay' / 'app' / 'src' / 'test' / 'java' / package / 'GearExtractViewModelTest.kt').is_file())

    def test_nothing_of_the_extraction_speaks_to_the_real_server_in_a_test(self):
        """The decode server's operator has not been asked yet: every test plays the server, and the only place its
        address is written is the door's default."""
        package = Path('com') / 'aliothmoon' / 'maafw' / 'gearopt'
        tests = ROOT / 'host-overlay' / 'app' / 'src' / 'test' / 'java' / package / 'extract'
        # a GearApi is made in a test only over the fake server's address: never with the real one spelled out, nor
        # with no address (which is the real one by default)
        lines = [line.strip() for path in tests.glob('*.kt') for line in path.read_text(encoding='utf-8').splitlines()]
        made = [line for line in lines if re.search(r'\bGearApi\(', line)]
        self.assertTrue(made)
        for line in made:
            self.assertNotIn('dpadpa', line, line[:90])
            self.assertNotRegex(line, r'GearApi\(\s*\)', line[:90])
        for path in (ROOT / 'host-overlay' / 'app' / 'src' / 'test' / 'java' / package).glob('*.kt'):
            self.assertNotIn('gear.dpadpa.com', path.read_text(encoding='utf-8'), path.name)


class PatchesApplyInOrder(unittest.TestCase):
    def test_both_patches_apply_to_a_copy_of_the_pinned_checkout_and_the_screens_lose_what_was_asked(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(['git', '-C', str(HOST), 'worktree', 'add', '--detach', tmp, 'HEAD'],
                           check=True, capture_output=True)
            try:
                for patch in sorted(PATCHES.glob('*.patch')):
                    subprocess.run(['git', '-C', tmp, 'apply', '--check', str(patch)], check=True, capture_output=True)
                    subprocess.run(['git', '-C', tmp, 'apply', str(patch)], check=True, capture_output=True)
                root = Path(tmp)
                app_root = (root / A / 'ui/AppRoot.kt').read_text(encoding='utf-8')
                self.assertNotIn('Schedule(R.string.nav_schedule', app_root)
                self.assertNotIn('TopDestination.Schedule', app_root)
                # the EpicCoach tab is gone (v0.3.10): no page, and the preview is the session's own again
                self.assertNotIn('EpicCoach', app_root)
                self.assertNotIn('epiccoach', app_root)
                self.assertIn('previewContent = previewContent.takeUnless { previewFullscreen },', app_root)
                # v0.3.10: the gear optimizer's tab, between 작업 and 설정, and nothing else of a tab
                for first, second in (('Tasks(R.string.nav_tasks', 'Gear(R.string.nav_gear'), ('Gear(R.string.nav_gear', 'Settings(R.string.nav_settings'),
                                      ('TopDestination.Tasks -> TasksScreen(', 'TopDestination.Gear -> GearOptimizerScreen('),
                                      ('TopDestination.Gear -> GearOptimizerScreen(', 'TopDestination.Settings -> SettingsScreen(')):
                    self.assertLess(app_root.index(first), app_root.index(second), (first, second))
                # the three tabs and their pages, two scrolls (to 홈 and to 작업), and the list the pager pages through: nothing more
                self.assertEqual(re.findall(r'TopDestination\.(\w+)', app_root), ['entries', 'entries', 'entries', 'Home', 'Tasks', 'Gear', 'Settings', 'Home', 'Tasks'])
                self.assertEqual((root / A / 'di/ViewModelModule.kt').read_text(encoding='utf-8').count('GearOptimizerViewModel('), 1)
                # a display that is up is resized where it stands; where the patch put that, setResolution is the only caller
                display_manager = (root / A / 'remote/internal/VirtualDisplayManager.kt').read_text(encoding='utf-8')
                set_resolution = display_manager[display_manager.index('    fun setResolution('):display_manager.index('    internal fun changeSizeInUse(')]
                self.assertIn('changeSizeInUse(resizeInPlace = { resizeInPlace(newConfig) }, recreate = { restart() })', set_resolution)
                self.assertIn('internal fun changeSizeInUse(resizeInPlace: () -> Boolean, recreate: () -> Unit)', display_manager)
                self.assertIn('private fun resizeInPlace(newConfig: DisplayConfig): Boolean', display_manager)
                self.assertEqual(display_manager.count('restart()'), 2, display_manager.count('restart()'))   # its definition, and the fallback that is now its only caller
                # the privileged service takes a keyboard policy for the virtual display, and hands it to the display
                service = (root / A / 'remote/RemoteServiceImpl.kt').read_text(encoding='utf-8')
                self.assertIn('override fun setVirtualDisplayImePolicy(policy: Int): Boolean = synchronized(DisplayLifecycle.lock) {',
                              service)
                self.assertIn('VirtualDisplayManager.setImePolicy(policy)', service)
                self.assertIn('private fun applyImePolicy(vdId: Int): Boolean', display_manager)
                # the keyboard hand-over screen is a file of its own, declared so that only the shell can start it
                self.assertTrue((root / A / 'remote/internal/KeyboardHandoverActivity.kt').is_file())
                self.assertIn('android:name=".remote.internal.KeyboardHandoverActivity"',
                              (root / 'app/src/main/AndroidManifest.xml').read_text(encoding='utf-8'))
                # asked when the full-screen preview opens, before its own back handling
                preview = (root / A / 'ui/tasks/TasksPreviewSection.kt').read_text(encoding='utf-8')
                self.assertLess(preview.index('prepareKeyboardHandOver()'), preview.index('BackHandler(onBack = onExit)'))
                self.assertIn('RemoteServiceManager.serviceOrNull()?.noteHostWindowFocus()', (root / (A + 'MainActivity.kt')).read_text(encoding='utf-8'))
                # nothing of the helper is made: the view model's start() has no stop of it, Koin no singleton
                session_vm = (root / A / 'session/SessionViewModel.kt').read_text(encoding='utf-8')
                self.assertNotIn('epicCoachController', session_vm)
                self.assertNotIn('EpicCoach', (root / A / 'di/ViewModelModule.kt').read_text(encoding='utf-8'))
                tasks = (root / A / 'ui/tasks/TasksContentComponents.kt').read_text(encoding='utf-8')
                self.assertNotIn('tasks_add_task', tasks); self.assertIn('tasks_log', tasks)
                row = (root / A / 'ui/tasks/TaskRow.kt').read_text(encoding='utf-8')
                self.assertNotIn('tasks_remove', row); self.assertNotIn('tasks_drag_reorder', row)
                self.assertIn('MaaCheckbox(', row)
                home = (root / A / 'ui/home/HomeScreen.kt').read_text(encoding='utf-8')
                self.assertNotIn('UpdateSection(update', home)
                settings = (root / A / 'ui/settings/SettingsScreen.kt').read_text(encoding='utf-8')
                self.assertNotIn('                UpdateSection(settingsState', settings)
                self.assertNotIn('                BackupSection(onConfigBackup)', settings)
                self.assertIn('    val autoCheckUpdate: String = "false"', (root / A / 'settings/AppSettings.kt').read_text(encoding='utf-8'))
                self.assertNotIn('-> TaskList(', (root / A / 'ui/tasks/TaskWorkspace.kt').read_text(encoding='utf-8'))
                self.assertNotIn('{ ResourceCard(state, onIntent) }', home)
                self.assertNotIn('SetResolutionPreset', (root / A / 'ui/settings/SettingsScreen.kt').read_text(encoding='utf-8'))
                self.assertEqual((root / A / 'ui/settings/SettingsScreen.kt').read_text(encoding='utf-8').count('PiSection('), 1)   # its definition only
                self.assertIn('    val resolutionPreset: String = "720P",', (root / A / 'settings/AppSettings.kt').read_text(encoding='utf-8'))
                self.assertIn('_resolutionPreset.value = ResolutionPresets.resolve(FIXED_RESOLUTION_PRESET)',
                              (root / A / 'settings/AppSettingsManager.kt').read_text(encoding='utf-8'))
            finally:
                subprocess.run(['git', '-C', str(HOST), 'worktree', 'remove', '--force', tmp], check=True, capture_output=True)




class ScriptLauncher(unittest.TestCase):
    def test_the_exploration_row_opens_its_options_first_and_says_where_to_press(self):
        """v0.2.21 (user: pressing 실행 opens the options first; people mistake the hero option and where to press). The
        exploration's 실행 creates or picks its configuration and opens the options sheet, whose "여기서부터 실행" starts
        the run; the row of such a script has no separate 옵션 button, and under its name it says where to press."""
        text=LAUNCHER.read_text(encoding='utf-8')
        self.assertIn('SCRIPTS_WITH_OPTIONS = setOf("ScriptSecretShop", "ScriptPenguin", "ScriptExploration", "ScriptEvent")',text)
        # v0.3.10: the event's row says where to press, as the exploration's does
        self.assertRegex(text,r'"ScriptEvent" to "[^"]*미니게임 메인 화면[^"]*"')
        self.assertRegex(text,r'SCRIPTS_OPTIONS_FIRST = setOf\("ScriptExploration"\)')
        self.assertRegex(text,r'"ScriptExploration" to "[^"]*탐사 시작[^"]*옵션 창[^"]*"')
        self.assertIn('SCRIPT_NOTES[template.name]',text)
        # such a row has no options button of its own: its 실행 is the way to the options
        self.assertIn('template.name in SCRIPTS_WITH_OPTIONS && template.name !in SCRIPTS_OPTIONS_FIRST',text)
        # and after the configuration is made or picked, 실행 asks for the options instead of starting
        self.assertIn('if (optionsFirst) {',text)
        after=text[text.index('if (optionsFirst) {'):]
        self.assertIn('onOptions(template.label)',after[:after.index('}')+1])
        self.assertNotIn('차원탐사v2',text)


if __name__ == '__main__':
    unittest.main()
