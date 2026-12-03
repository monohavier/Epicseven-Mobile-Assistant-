"""The host UI this app shows is the pinned MaaFwApp plus the patches under host-overlay/patches. The second patch is
the user's simplification (2026-11-29): no Schedule tab, no add-task button and no configuration picker on the Tasks
tab, no update source / MirrorChyan CDK / channel / check on Home, no Update and no Backup & Restore section in
Settings (nor in the settings search), and no update check on start. The third patch is the second round (v0.2.10):
no list of the active configuration's tasks under the scripts (a checkbox a task), no server card on Home, and the
background display's resolution not selectable (always 720P). The sixth (v0.3.1) resizes a virtual display that is up
where it stands instead of rebuilding it, so EpicCoach's resolution switch no longer sends the game back to its
title screen. Pure text checks, and when the host checkout is present the patches are applied to a copy of it in
order, as the build does."""
import os, re, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATCHES = ROOT / 'host-overlay' / 'patches'
FIRST = PATCHES / '0001-eab-ui.patch'
SECOND = PATCHES / '0002-eab-ui-simplify.patch'
THIRD = PATCHES / '0003-eab-ui-simplify-more.patch'
FOURTH = PATCHES / '0004-eab-ui-no-reinstall.patch'
FIFTH = PATCHES / '0005-eab-epiccoach.patch'
SIXTH = PATCHES / '0006-eab-vd-resize-in-place.patch'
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

    def test_there_are_six_patches_in_order(self):
        self.assertEqual([path.name for path in sorted(PATCHES.glob('*.patch'))],
                         ['0001-eab-ui.patch', '0002-eab-ui-simplify.patch', '0003-eab-ui-simplify-more.patch',
                          '0004-eab-ui-no-reinstall.patch', '0005-eab-epiccoach.patch', '0006-eab-vd-resize-in-place.patch'])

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


class EpicCoachPatch(unittest.TestCase):
    """v0.3.0 (user: 에픽코치 bottom tab + native resolution on start, 720p on stop)."""

    def test_adds_the_tab_and_the_root_collects_only_the_display_size(self):
        added, _ = hunk(FIFTH, A + 'ui/AppRoot.kt')
        text = '\n'.join(added)
        self.assertIn('EpicCoach(R.string.nav_epiccoach,', text)
        self.assertIn('TopDestination.EpicCoach -> EpicCoachScreen(', text)
        self.assertIn('epicCoachController.uiState.map { it.activeResolution }.distinctUntilChanged()', text)
        self.assertIn('effectivePreviewResolution = epicCoachResolution ?: state.previewResolution', text)
        # The whole helper state would recompose the root on every recommendation, recognition and spinner change
        self.assertNotIn('epicCoachController.uiState.collectAsStateWithLifecycle()', text)
        vm_added, _ = hunk(FIFTH, A + 'di/ViewModelModule.kt')
        vm_text = '\n'.join(vm_added)
        self.assertIn('EpicCoachController(', vm_text)
        # The runner's phase is how the helper learns of a run that starts by a path of its own
        self.assertIn('runnerPort = get(),', vm_text)

    def test_every_run_start_stops_the_helper_before_the_scripts_get_their_720p_screen(self):
        """The scripts read a 1280x720 screen. A run can begin from the tasks tab, the floating window and the
        start-anyway dialog; the one place they all pass is the view model's start(), so that is where the helper is
        stopped (2026-12-03: it used to be wrapped around the tasks tab alone)."""
        added, _ = hunk(FIFTH, A + 'session/SessionViewModel.kt')
        text = '\n'.join(added)
        self.assertIn('private val epicCoachController: EpicCoachController? = null,', text)
        guard = text.index('epicCoachController?.takeIf { it.isActive }')
        self.assertIn('helper.stopAndRestore720p()', text[guard:])
        # (where the guard sits in start() is checked on the applied file below: a hunk has no context lines here)
        root_added, _ = hunk(FIFTH, A + 'ui/AppRoot.kt')
        self.assertNotIn('stopAndRestore720p', '\n'.join(root_added))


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


@unittest.skipUnless((HOST / '.git').is_dir(), 'the pinned MaaFwApp checkout is not on this machine')
class PatchesApplyInOrder(unittest.TestCase):
    def test_both_patches_apply_to_a_copy_of_the_pinned_checkout_and_the_screens_lose_what_was_asked(self):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(['git', '-C', str(HOST), 'worktree', 'add', '--detach', tmp, 'HEAD'],
                           check=True, capture_output=True)
            try:
                for patch in (FIRST, SECOND, THIRD, FOURTH, FIFTH, SIXTH):
                    subprocess.run(['git', '-C', tmp, 'apply', '--check', str(patch)], check=True, capture_output=True)
                    subprocess.run(['git', '-C', tmp, 'apply', str(patch)], check=True, capture_output=True)
                root = Path(tmp)
                app_root = (root / A / 'ui/AppRoot.kt').read_text(encoding='utf-8')
                self.assertNotIn('Schedule(R.string.nav_schedule', app_root)
                self.assertNotIn('TopDestination.Schedule', app_root)
                self.assertIn('EpicCoach(R.string.nav_epiccoach', app_root)
                self.assertIn('TopDestination.EpicCoach -> EpicCoachScreen(', app_root)
                # a display that is up is resized where it stands; where the patch put that, setResolution is the only caller
                display_manager = (root / A / 'remote/internal/VirtualDisplayManager.kt').read_text(encoding='utf-8')
                set_resolution = display_manager[display_manager.index('    fun setResolution('):display_manager.index('    internal fun changeSizeInUse(')]
                self.assertIn('changeSizeInUse(resizeInPlace = { resizeInPlace(newConfig) }, recreate = { restart() })', set_resolution)
                self.assertIn('internal fun changeSizeInUse(resizeInPlace: () -> Boolean, recreate: () -> Unit)', display_manager)
                self.assertIn('private fun resizeInPlace(newConfig: DisplayConfig): Boolean', display_manager)
                self.assertEqual(display_manager.count('restart()'), 2, display_manager.count('restart()'))   # its definition, and the fallback that is now its only caller
                # the run-start guard sits inside the view model's start(), between its first check and the launch
                session_vm = (root / A / 'session/SessionViewModel.kt').read_text(encoding='utf-8')
                guard = session_vm.index('epicCoachController?.takeIf { it.isActive }')
                self.assertLess(session_vm.index('private suspend fun start('), guard)
                self.assertLess(guard, session_vm.index('runLauncher.launch(trigger, acknowledged'))
                self.assertIn('helper.stopAndRestore720p()', session_vm[guard:session_vm.index('runLauncher.launch(trigger, acknowledged')])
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
        self.assertIn('SCRIPTS_WITH_OPTIONS = setOf("ScriptSecretShop", "ScriptPenguin", "ScriptExploration")',text)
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
