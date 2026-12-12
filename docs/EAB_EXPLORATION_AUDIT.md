<!--
EAB v1.7.8 `src/chaos/` 읽기 전용 감사 보고서 (2026-11-28). 차원탐사 이식의 입력 자료다.
사용한 약어 · 좌표 · 줄 번호 규칙은 보고서 서두에 있다. 코드를 실행하지 않고 읽기만 했다.
줄 번호는 EAB 커밋 `2dff89ccbf78ba8c9bb49fddc33f55f0a98cad85` (v1.7.8) 기준이다.
원본은 영어로 작성했다. 번역하지 않고 그대로 둔다(구현 때 원문 코드와 대조하는 문서라서).
-->

# EAB v1.7.8 — "차원 탐사" (dimensional exploration, package `src/chaos/`) port inventory

Read-only audit of the checkout at `/tmp/eab-audit/EAB` (GitHub pelierze/EAB, tag v1.7.8, commit `2dff89c`, 2026-11-16;
`src/version.py:1` `APP_VERSION = "1.7.8"`). Nothing in the tree was imported, executed or modified. The only files read as
data are the two layout JSON files, the `.npz` fixtures (headers/arrays via `numpy.load` from outside the tree) and file
listings. **No image file was opened** (per the audit rules), so PNG pixel dimensions are unknown unless a test asserts them.

Conventions used below:
- Coordinates are `[x, y, w, h]` in a 1280x720 frame, pixels, origin top-left. Frames are BGR (`cv2.imdecode(..., IMREAD_COLOR)`).
- "thr" = marker `threshold`, "err" = marker `max_color_error`. "mask" = the marker has an `exclude` list in its JSON entry
  (implemented by `src/chaos/template_masks.py`, not by `image_matcher._load_template`/`template_masks.json`, which the chaos
  package never uses).
- File abbreviations for images (all under `images/chaos/`): `X/` = `raw/`; `R/` = `node_progression/raw/`;
  `T/` = `node_progression/templates/`; `Hr/` = `hero_selection/raw/`; `Ht/` = `hero_selection/templates/`. For recruitment
  markers (whose `file` is relative to `images/chaos/hero_selection/`) `r/` = `raw/`, `t/` = `templates/`.
- Line references are `file:line` relative to the repo root unless a short name is used (`bot.py`, `exploration.py`,
  `node_observer.py`, `observer.py`, `gui.py` all live in `src/` or `src/chaos/`).

---

## 1. Module map

**`src/chaos/__init__.py`** (1 line): docstring only.

**`src/chaos/errors.py`** (2 lines): `RecognitionPending(RuntimeError)` (`errors.py:1`). Raised inside `_wait` predicates to mean
"a fresh frame may resolve this observation"; `KnightRecruitmentBot._wait` converts it to "no result yet" and keeps polling
(`bot.py:99-103`). Raised outside a predicate (pre-input re-checks) it is an ordinary failure.

**`src/chaos/pause.py`** (18 lines): `ResumeExploration(BaseException)` (`pause.py:5`) — bypasses every `except Exception` in
the bots — and `ExplorationPause` (`pause.py:9-18`), two `threading.Event`s (`requested`, `acknowledged`) with
`pause()`/`resume()`. Consumed by `KnightRecruitmentBot._check_stop` (`bot.py:57-71`) and the facade
(`exploration.py:1535-1536, 1547-1563`).

**`src/chaos/ui_values.py`** (24 lines): language-neutral GUI values. `RANK_PRIORITIES = (1, 2, 3, 4, None)` (3),
`DEFAULT_PRIORITIES = {'warrior': 1, 'thief': 2, 'knight': 3, 'soul_weaver': None}` (4), `LEGACY_RANK_PRIORITIES` (5),
`priority_index(value)` (8-16: None→4, int 1..4→value-1, legacy Korean label accepted, else `ValueError`),
`selected_priority(combo)` (19-24: reads a combobox by index). Used only by `src/gui.py`.

**`src/chaos/template_masks.py`** (42 lines): `apply_exclusions(template, rectangles, name)` (5-16) stacks a 0/255 mask as a
4th channel (excluded rectangles = 0; invalid or all-zero mask raises `ValueError`); `color_error(sample, template)` (19-23)
= mean absolute BGR difference / 255 over kept pixels; `matches_fixed_mask(sample, template, threshold, max_error)` (26-42)
= fixed-position comparison used when the search region has exactly the template size (see section 8.1).

**`src/chaos/theme_selection.py`** (69 lines): `ThemeSelectionDetector` (20-69). Loads `Ht/themes/select_supply_1.png`
(unselected) and `select_supply_2.png` (selected) (28-35; missing file → `ValueError`); `observe(screen)` (40-69) runs a
full-screen `TM_CCOEFF_NORMED` for each, picks the state with the smaller colour error and returns
`ThemeSelectionObservation(state, bounds, shape_scores, color_errors)`; `state` is `unselected`/`selected` only when both
hits are the same card (centres within 20 px), `min(score) >= 0.90`, winner error `<= 0.06` and margin `>= 0.04`, else
`unknown`. Constructed and called by `RecruitmentObserver` (`observer.py:31`) and `KnightRecruitmentBot` (`bot.py:154, 162, 166`).

**`src/chaos/noncombat.py`** (88 lines): pure geometry for the rest/supply menus. `_outline(w,h)` (6-19) draws the 330x94
rounded-rectangle model `MENU_OUTLINE` (22); `menu_bounds(screen, expected)` (25-56) finds the outline within ±16 px of the
expected row using Canny(20,50) + 5x5 dilation + `TM_CCORR` score `>= .93` and four 18x18 corner checks `>= .8`;
`menu_stack(screen, expected_rows)` (59-68) requires all rows found, left edges within 4 px and vertical spacing within 4 px;
`active_menu(screen, bounds, active, inactive)` (71-88) compares a row against active/inactive references at offsets
-2..2 and is "enabled" when the best active error `<= .08` and the inactive error is `>= .008` larger. Called from
`NodeObserver.noncombat_controls` (`node_observer.py:356, 370`).

**`src/chaos/observer.py`** (233 lines): `RecruitmentObserver` (14-224) — data-driven recruitment recognition.
`load_config` (15-17) reads `recruitment_layout.json`; `__init__` (19-76) resolves the 4 heroes, loads only the *needed*
templates (`needed` set at 37-49) from `images/chaos/hero_selection/`, applies `exclude` masks and builds portrait variant
tuples; `validate_screen` (78-82); `find(screen, name, region=None)` (84-103: `start` fallback to `entry_symbol`+`start_frame`,
`filter_panel` needs ≥3 element symbols in `filter_element_row`); `_find_template` (105-166: generic unique-hit rule,
role-icon rule, multi-hit portrait rule); `hero_selected` (175-196: gold outline on three edges of a 300-px-wide card);
`completed` (198), `class_button` (201-208), `header` (210), `get_fallback_hero` (213-217), `replace_hero` (219-224).
`KnightObserver` (227-233) is a one-hero legacy observer used by tests only.

**`src/chaos/bot.py`** (604 lines): base bot and recruitment. `_Stopped` (18), `RecognitionTimeout(RuntimeError)` (22),
`PartyCostExceededError` (26-33). `KnightRecruitmentBot` (36-354): `__init__` (37-48, creates a `chaos_recruitment_*` temp dir
under `runtime_dir`), `_check_stop` (57-71, pause/stop gate), `_capture` (73-81, file-based screenshot), `_record` (83-89),
`_wait(phase, predicate)` (91-123, the stability loop), `_tap(bounds)` (125-142), `_point(name)` (144-146), entry/theme
predicates (148-168), filter/element logic (170-248), portrait/selection logic (250-275), `_confirm_recruitment` (283-309),
`_recruit_one` (311-318, scroll-less legacy version), `run` (323-354). `PartyRecruitmentBot(KnightRecruitmentBot)` (357-604):
overrides the per-class predicates (371-414), `_return_to_cards` (416-426), `_wait_recruit_action` (428-465),
`_handle_cost_exceeded` (467-488), `_scroll_hero_list` (490-503), `_wait_hero_portrait` (505-542),
`_handle_hero_not_found` (544-567), `_recruit_one` (569-588), `_recruit_all` (590-604).

**`src/chaos/event_flow.py`** (48 lines): `TERMINALS` (9), `EVENT_STATES` (10-14), `run_event_flow(bot)` (17-48) — the bounded
"re-observe after every handler" loop that owns all event-node screens. Called from `NodeProgressionBot.run`
(`exploration.py:1431`); calls back into `bot._state`, `bot._capture`, `bot._event_signature`, `bot._dispatch_event_screen`.

**`src/chaos/exploration.py`** (1743 lines): constants `EVENT_FOLLOWUPS`, `REWARD_POPUPS`, `POPUP_FOLLOWUPS`,
`STORY_FOLLOWUPS`, `HERO_NAMES` (23-50). `NodeProgressionBot(KnightRecruitmentBot)` (53-1513): capture/wait/report
plumbing (82-225), classification (227-300), control lookup and verified-tap primitives (302-430), story (432-456), battle
(467-533), rank-up (535-583), rest/loot/supply/shop/purchase (585-854), defeat/summary (856-883), event handling
(885-1364), node selection/entry (1366-1414), main dispatcher `run` (1416-1513). `ExplorationBot` (1516-1743) is the GUI
facade: constructor (1518-1545), pause API (1547-1563), `_restart_after_pause` (1565-1585), `get_stats` (1587-1602),
`run`/`_run` (1604-1693, the clear-repeat loop), `_run_stages` (1695-1743).

**`src/chaos/node_observer.py`** (1193 lines): `NodeObserver` (27-1193) — all exploration recognition. `__init__` (28-89)
loads every marker in `node_layout.json`, the blocked-icon registry, the class-icon registry and the hero→class map;
`matches`/`all` (95-118); rank-menu geometry (120-165); `find` dispatcher with ~20 special names (167-283); per-screen
control builders (285-542, 578-599, 1053-1071, 1143-1152); `forbidden` (601-617); map candidates (619-653); loot and
loot-consume geometry (655-796); `classify` (798-845); hero-departure / event-intro / event-card geometry (847-942,
978-1029); `event_choice` (944-963, **not called by the bot**), `rank` (1031-1048), shop helpers (1073-1141),
`summary_boss_count` (1154-1169), `read_rank_digit` (1171-1188), `progress_signature` (1190-1193).

**`src/chaos/debug.py`** (140 lines): `ExplorationEvidence` (17-63; in-RAM ring of frames, `deque(maxlen=12)` recent +
`deque(maxlen=8)` transitions, exported to PNG + `frames.json` only by `failure_report.py`), `_DiagnosticHandler` (66-68),
`ExplorationDebugRecorder` (71-140; opt-in `recognition.jsonl` and up to 12 `failure_NN.png/.json`). `ExplorationEvidence` is
instantiated unconditionally by `NodeProgressionBot` (`exploration.py:66`); the recorder only with `debug_mode`
(`exploration.py:1539-1545`).

**`node_layout.json`** (5732 lines) and **`recruitment_layout.json`** (882 lines): data only. See sections 2, 5, 8.

Call graph (runtime): `gui.SessionView._start_chaos_bot` (`gui.py:1936-1985`) → `ExplorationBot(...)` → thread
`_run_chaos_bot` (`gui.py:1984-2002`) → `ExplorationBot.run/_run/_run_stages` → `PartyRecruitmentBot.run` → then
`NodeProgressionBot.run` → (`run_event_flow`) → `NodeProgressionBot._dispatch_event_screen`. Both bots talk only to the
`adb_controller` (`capture_frame`, `screenshot`, `tap`, `swipe`) and to their observer. `src/failure_report.py:71-77` imports
`ExplorationEvidence` to export frame history on failure. Nothing else in `src/` imports the chaos package except `gui.py`
(`gui.py:49-51, 71-73`).

---

## 2. User options

### 2.1 GUI controls on the "자동 탐사" tab (`gui.py:1087-1182`, plus the shared debug checkbox `gui.py:397-403`)

| # | GUI label (Korean) [English in `src/i18n.py`] | Widget / var | Feeds | Type, allowed values | Default |
|---|---|---|---|---|---|
| 1 | `기사:` / `전사:` / `정령사:` / `도적:` ("Knight:"/"Warrior:"/"Soul Weaver:"/"Thief:") — group `영웅 영입` ("Hero Recruitment") | readonly Combobox per class, in `class_order` order (`gui.py:1102-1113`); items = heroes of that class from `recruitment_layout.json`, shown as `<name> · <element>` (`_chaos_hero_label`, 1189-1192) | `hero_ids` (list, one per class) | ids. Knight: `shadow_rose`(그림자 로제, dark), `ras`(모험가 라스, fire), `arowell`(자유의 기사 아로웰, light). Warrior: `wukong`(불사형 오공, forest). Soul Weaver: `destina`(데스티나, forest), `lisette`(리제트, light). Thief: `savior_adin`(구원자 아딘, light), `jenua`(제뉴아, fire), `rhianna_luciella`(리안나 루시엘라, dark) | knight `shadow_rose`, warrior `wukong`, soul weaver `destina`, thief **`savior_adin`** (`gui.py:1110`; note the JSON `default_hero` for thief is `jenua`, used only when the constructor gets `hero_ids=None`) |
| 2 | `랭크업:` ("Rank Up:") + combobox `1순위`/`2순위`/`3순위`/`4순위`/`제외` ("Priority {rank}" / "Exclude") | readonly Combobox per class (`gui.py:1115-1119`), decoded by index (`ui_values.py:19-24`) | `rank_priority` | 1, 2, 3, 4 or None (exclude). Setting a class to 1 while another already has 1 moves that other class to the first unused value (`gui.py:1062-1085`); other duplicates are not resolved (stable sort keeps class order) | `DEFAULT_PRIORITIES`: warrior 1, thief 2, knight 3, soul weaver excluded (`ui_values.py:4`) |
| 3 | `코스트 초과 시 대체 영웅 자동 영입` ("Auto-recruit fallback hero if cost exceeded") | Checkbutton `chaos_cost_fallback` (`gui.py:1123-1125`) | `auto_fallback` | bool | `True` |
| 4 | `무작위 선택 (선택지 내용 미판독)` ("Random Choice (Does not read option text)") — group `미등록 이벤트 처리` ("Unregistered Event Handling") | the only Radiobutton, `chaos_event_mode` (`gui.py:1144, 1148`) | nothing: `_start_chaos_bot` passes the literal `event_mode="random"` (`gui.py:1971`); `NodeProgressionBot` accepts `'ocr'`/`'random'` but always stores `'random'` (`exploration.py:58-60`) | — | `"random"` |
| 5 | `미확인 이벤트 저장(제보용)` ("Save unrecognized events (for reporting)") | Checkbutton `chaos_save_unknown` (`gui.py:1145, 1149`) | `save_unknown_events` | bool | `False` |
| 6 | `미래 투자만 구매 (상점마다 1회)` ("Buy 'Future Investment' only (once per shop)") — group `상점` ("Shop") | Checkbutton `chaos_buy_future_investment` (`gui.py:1146, 1155`) | `buy_future_investment` | bool | **`True` in the GUI** (`gui.py:1146`); the bot constructors default to `False` (`exploration.py:56, 1520`) |
| 7 | `목표 완주:` … `회` ("Target Clears:" … ) | Entry `chaos_target_clears_entry` (`gui.py:1165-1169`); validated as int ≥ 1, else messagebox `목표 완주 횟수는 1 이상의 정수여야 합니다.` (`gui.py:1960-1966`) | `target_clears` | int ≥ 1 (facade clamps with `max(1, int(x))`, `exploration.py:1526`) | `"1"` |
| 8 | `디버그 모드 (상세 로그)` (shared option, `gui.py:397-403`) | Checkbutton `debug_mode_var` | `debug_mode` | bool | `False` |
| 9 | `자동 탐사 시작` ("Start Dimensional Exploration"), `중지` ("Stop"), `⏸ 일시정지` ("⏸ Pause"), `▶ 재개` ("▶ Resume") | buttons (`gui.py:1161-1177`) | actions | — | — |

Static hints (not options): `탐사 초기 화면 또는 노드 지도에서 시작하세요.\n현재 설정된 난이도를 사용합니다.` ("Start from the
Exploration main screen or node map. Uses the currently selected difficulty.", `gui.py:1136-1141`; the bot never sets the
difficulty) and `등록된 이벤트는 기존 규칙 우선. 저장은 기본 꺼짐이며 자동 전송하지 않습니다.` (`gui.py:1158`). **The second
sentence does not match the code**: registered events are chosen randomly like unregistered ones (section 5.2).

The task brief calls the repeat setting "목표 클리어 수"; the actual label is `목표 완주:`.

How `rank_priority` is built (`gui.py:1944-1959`): `(priority, hero_id)` pairs for classes not excluded, stable-sorted by
priority; if no class has a priority, `rank_priority = list(hero_ids)`.

### 2.2 Constructor arguments that behave like settings

| Argument | Where | Default | Notes |
|---|---|---|---|
| `hero_ids` | `ExplorationBot.__init__` `exploration.py:1518`, `PartyRecruitmentBot` `bot.py:360` | `None` → `default_hero` of each class (`observer.py:22-23`) | exactly one hero per class, all four classes required (`observer.py:24-28`, `bot.py:367-368`) |
| `rank_priority` | `exploration.py:1518, 1523` | `['wukong', 'jenua']` (`exploration.py:64`) | list of hero ids, highest priority first; `None`/empty → that default |
| `target_clears` | `exploration.py:1518, 1526` | `1` | |
| `repeat_on_failure` | `exploration.py:1518, 1629` | `True` | **not exposed in the GUI** → always on: a defeat or incomplete run never ends the session |
| `event_mode` | `exploration.py:1518` | `'random'` | `'ocr'` accepted then forced to `'random'` |
| `save_unknown_events` | `exploration.py:1519` | `False` | writes `runtime_dir/unknown_events/<ts>_<ns>/NN_<label>.png+.json`, max 12 (`exploration.py:207-219`) |
| `diagnostic_capture` | `exploration.py:1519` | `False` | **not exposed in the GUI**; writes every node-stage capture to `screen_path` and copies frames on `_record` (`exploration.py:100-101, 129`) |
| `auto_fallback` | `exploration.py:1519`, `bot.py:360` | `True` | |
| `buy_future_investment` | `exploration.py:1520` | `False` | the only code that spends a currency |
| `debug_mode` | `exploration.py:1520` | `False` | recorder under `<recruitment runtime_dir>/debug` |
| `max_nodes` | `exploration.py:1518` (→ `NodeProgressionBot`) | `None` | test-only knob: stops with `status='completed'`, reason `지정한 노드 검증 완료`, not counted as a clear (`exploration.py:1423-1425`) |

### 2.3 JSON content a user or preset can change (thresholds, retries, coordinates are listed in sections 8 and 9 instead)

`recruitment_layout.json`:
- `classes` (`:751-783`): per class `label`, `anchor`/`header`/`completed_icon` marker names, `default_hero`.
- `heroes` (`:785-861`): the catalog shown in the GUI — `name`, `class`, `element`, optional `cost: "high"`, optional
  `fallback` (only `lisette→destina`, `rhianna_luciella→savior_adin`). `get_fallback_hero` (`observer.py:213-217`) uses the
  hero's `fallback`, else the class `default_hero`, and returns a fallback whenever that id differs from the hero.
  Consequence: `ras`/`arowell` fall back to `shadow_rose`, `savior_adin` to `jenua`; `shadow_rose`, `wukong`, `destina`,
  `jenua` have no fallback. Fallback is one level only (templates for the fallback are pre-loaded, `observer.py:46-49`).
- `class_order` (`:745`) drives GUI row order and recruitment order.
- `hero_list_scroll.max_swipes_per_direction` (`:863-874`, 8) is the search breadth.

`node_layout.json`:
- `priority` (`:13-19`): `["rest","battle","elite","shop","supply","event"]` — node preference; `boss` is always appended last.
- `supported_nodes` (`:21-28`): `["rest","battle","elite","boss","supply","shop","event"]` — a kind outside this list makes the
  bot stop with `status='stopped'`, reason `<label> 노드 내부 규칙 미구현 — 진입 전 중지` (`exploration.py:1373-1376`);
  unreachable with the shipped data because `candidates()` only yields these seven kinds.
- `events` (`:4187-5633`) and `event_result_markers` (`:5634`): the 42-entry event registry (section 5.2).
- `event_effect_priority` (`:5638-5646`): read only by the unused `NodeObserver.event_choice` (`node_observer.py:952`).

### 2.4 "Presets"

There are **no named presets**. A "preset" is the per-session persisted GUI selection (`test_chaos_presets.py`, `gui.py:1217-1270`):
- File: `%LOCALAPPDATA%/SecretShopBot-E7/exploration-presets.json` (fallback `~/AppData/Local`, `gui.py:1217-1220`), shape
  `{"sessions": {"session_N": {"heroes": {role: hero_id}, "rank_priorities": {role: 1..4 | null}, "auto_fallback": bool}}}`
  (`gui.py:1258-1264`). Saved atomically (temp file + `os.replace`) on any combobox change or fallback toggle; restored at
  widget creation and after an app update (`gui.py:1179, 1222-1245, 3199-3200`). Unknown hero or priority → default kept
  (`test_chaos_presets.py:76-85`). Legacy Korean priority labels (`'1순위'`…`'제외'`) are accepted (`ui_values.py:5`).
- Not persisted: `save_unknown_events`, `buy_future_investment`, `target_clears`, `debug_mode`.

---

## 3. Screen catalogue

### 3.1 `NodeObserver.classify(screen)` — first match wins (`node_observer.py:798-845`)

Every template hit below also has to pass the marker's colour-error gate (section 8.1).

| # | Label | Identifying anchors | Line |
|---|---|---|---|
| 1 | `battle_unclaimed_reward` | text-masked confirm/cancel pair anywhere (`recruit_skip_buttons`) **and** victory heading shape score ≥ .9 | 799, 456-467 |
| 2 | `shop_purchase_confirm` | exactly one `shop_purchase_dialog` | 800 |
| 3 | `defeat` | exactly one `defeat` crest **and** exactly one `defeat_ornament`, offset `abs(ox-x+72) <= 4`, `abs(oy-y-98) <= 4`; returns the crest bounds (the tap target) | 801, 188-199 |
| 4 | `expedition_summary` | each of `expedition_summary`, `summary_nodes_icon`, `summary_fragments_icon`, `summary_loot_icon`, `summary_close` found exactly once | 802, 1143-1152 |
| 5 | `exploration_entry` | exactly one `exploration_entry` (start button); fallback `entry_symbol` + `entry_action` | 803, 270-271 |
| 6 | `unclaimed_reward` | exactly one `unclaimed_dialog` | 804 |
| 7 | `rank_reward` | `rank_reward_controls`: one each of `event_rank_reward_icon`, `recruit_card_frame`, `event_reward_continue` with containment geometry, plus optional `event_rank_reward_button` inside the card | 805, 469-488 |
| 8 | `recruit_reward` | `recruit_reward_controls`: one each of `recruit_card_frame`, `recruit_reward_title`, `recruit_continue`, plus ≤1 class ticket icon or `recruit_title_legacy` | 806, 490-504 |
| 9 | `event_warning` | `event_warning_controls`: confirm/cancel pair inside `[375,320,550,325]` (confirm centre exactly 215±4 px right of cancel) plus two full-width modal border rows (Canny 10/30, ≥80 % row coverage) 220–500 px apart | 807, 506-542 |
| 9b | `event_warning` (partial) | any `story_confirm` or `story_cancel` frame hit — a half-visible modal blocks the screen behind it | 810 |
| 10 | `levelup` | `levelup_controls`: `level_frame` ring (scales 1, .95, 1.05, .9, 1.1) + one `level_close` arrow | 811, 578-599 |
| 11 | `rank_result` | two `rank_result_mark` + one `rank_result_arrow` in `[710,205,320,50]`, ordered mark→arrow→mark, vertical centres within 4/5 px | 812, 1053-1071 |
| — | `None` | a `rank_result_arrow` is visible but the rank result is incomplete (transition guard) | 815 |
| 12 | `event_loot_popup` | exactly one `event_loot_close` (cross) | 816 |
| 13 | `event_loot_consume` | geometry only: 1–5 slots (plus-crosses and/or selected-slot symbols) **and** ≥1 square inventory item | 817, 722-739 |
| 14 | `loot` | exactly three `loot_reroll` dice **and** (`loot_button` active or `loot_button_dim`) | 818 |
| 15 | `battle_rank_complete` / `victory` | `victory` heading **and** active `continue`; `battle_rank_complete` if a `battle_rank_complete_<role>` icon sits in `[704,532,48,48]` | 819-821, 250-259 |
| 16 | `shop` | `shop_frame` **and** `shop_exit` | 822 |
| 17 | `rest` | `rest_controls` (section 3.3) | 823, 285-300 |
| 18 | `supply` | `supply_controls` (section 3.3) | 824, 392-406 |
| 19 | `rank_menu` | `rank_title` (border-only mask) + `map_footer` + ≥1 class-icon row with score ≥ .80 and no duplicate class — no OCR | 825, 544-548, 120-143 |
| 20 | `story` | `skip` arrow with exactly one `story_history` icon 175–210 px to its left (±12 px vertical) | 826, 172-183 |
| 21 | `event_result` | exactly one registry `result_marker` (or `event_mushroom_end` / `event_wall_torch_result`) + `event_advance` + no choice cards | 827, 939-942 |
| 22 | `unknown_event_result` / `event` | `known_event_candidates` non-empty; with `event_advance` and no cards → `unknown_event_result`, else `event` | 828-833, 969-976 |
| 23 | `battle_setup` | `battle_start`; fallback `setup_symbol` + `action_frame` (v1.7.9 replaced the fallback's marker: see the addendum) | 834, 272-273 |
| 24 | `<kind>_detail` / `node_detail` | `enter_node` present (raw button, or `action_frame` when a detail icon exists) and exactly one of the seven detail icons in `[1200,85,70,65]`; no icon → `node_detail` | 835-836, 567-576 |
| — | `None` | a detail icon is visible without `enter_node`; or `action_frame` + `map_footer` (unrecognised pane over the map) | 837-842 |
| 25 | `map` | `map_footer` **and** ≥1 arrow (`arrow` or `arrow_boss`) | 843, 619-624 |
| 26 | `battle` | `battle_ui` | 844 |
| — | `None` | otherwise | 845 |

### 3.2 Labels added by the bot layer (`NodeProgressionBot._classify_observed`, `exploration.py:250-300`)

| Label | Condition | Line |
|---|---|---|
| `event_hero_menu` | `event_context` **and** `event_hero_candidates(screen)` non-empty (class icon + rank mark per row) — checked before `classify` | 252-255 |
| (rejected → `None`) | a verified non-combat node (`_verified_noncombat_node ∈ {rest,supply,shop,event}`) but `classify` names a *different* non-combat node | 257-261 |
| `rest`/`supply`/`shop`/`event`/`unknown_event` via geometry fallback | `classify` is `None` and `_noncombat_scene` (needs `_verified_noncombat_node`) recognises the scene | 262-265, 302-315 |
| `story_confirm` | `_story_skip_confirmation_pending` and the screen is `story_confirm`/`event_warning` with both frames | 266-270 |
| `shop_exit_confirm` | `_shop_exit_confirmation_pending` and (both frames visible **or** `recruit_skip_buttons` pair) | 271-278 |
| `unclaimed_reward` | `_supply_exit_confirmation_pending` and the pair is visible | 279-282 |
| `event` / `unknown_event` (context) | `classify` is `None`, `event_context` set, cards present → `event` if a registry marker matches, else `unknown_event` | 291-294 |
| `unknown_event_result` (context) | `classify` is `None`, `event_context` set, `event_advance` visible | 295-297 |
| `event_intro` (context) | `_event_intro_pending` and `event_intro_panel` | 298-299 |

`node_detail` is never handled by the dispatcher: it ends the run with `RuntimeError('<state>: 중간 화면에서 재개할 수 없습니다. 지도에서 시작해 주세요.')`
(`exploration.py:1504-1505`). `hero_departure` is listed in `EVENT_STATES`/`EVENT_FOLLOWUPS` and dispatched
(`exploration.py:904-905, 1127-1128`) but **no classifier ever produces it** (dead label).

### 3.3 Recognitions that are "no OCR, geometry only" (no text template involved)

| Recognition | Method | Line |
|---|---|---|
| rank menu (`is_rank_menu`) | border template + footer + class-icon rows | `node_observer.py:544-548` |
| selected rank row / hero departure highlight / recruited hero gold border | HSV gold `H 10–40, S ≥ 25, V ≥ 150`, ≥75 % coverage on three edges | 550-560, 847-860; `observer.py:175-196` |
| theme selected/unselected | correlation + colour error | `theme_selection.py:40-69` |
| rest / supply menus | Canny outline model, corner checks, active-vs-disabled colour | `noncombat.py:25-88` |
| event choice cards | corner-ornament pairing: left corner `[x,y]`, right corner `x+330..345`, row ±3 px, gaps 378–382 px; card = `(x+5, y+4, 362, 131)` | `node_observer.py:978-1014` |
| enabled event card | 99th percentile of the grey card interior ≥ 170 | 1016-1029 |
| event intro panel | ornament + violet text mask (`H 105–135, S 15–100, V ≥ 150`, ≥700 px, ≥2 text rows) | 898-914 |
| event result "page changed" | stroke mask (`S < 100, V > 170`) on `[260:1020, 455:550]`, half-size resize, components ≥3 px, dilate 3x3; changed ≥30 px and ≥10 % | 916-937 |
| event page signature | `S < 110, V > 170` mask of `[75:1205, 455:688]`, `INTER_AREA` resize to 282x58, SHA-256 | `exploration.py:221-225` |
| event warning modal borders | Canny row coverage | `node_observer.py:521-542` |
| loot selection | one `loot_selected_edge` + three dice | 205, 672-677 |
| loot consume slots / items | plus-cross contours (`S < 80, V ≥ 190`) in `[650,510,490,100]`; adaptive threshold (Gaussian, block 11, C 2) squares 55–110 px in `[650:1140, 145:470]` | 682-739 |
| level-up close | ornament scale search + arrow | 578-599 |
| defeat | crest + ornament offset | 188-199 |
| rank result | mark/arrow/mark band | 1053-1071 |
| shop price unaffordable | red pixels `H ≤ 10 or ≥ 170, S ≥ 150, V ≥ 140`, count ≥ max(8, 1.5 % area) | 1133-1141 |
| shop currency digits present / changed / stable | bright-neutral mask `S < 80, V ≥ 175` on `[922,18,56,32]` | 1073-1093 |
| battle progress | mean absolute difference of two fixed strips > 8 | `exploration.py:503-512`; `node_observer.py:1190-1193` |
| node reachability | arrow directly below icon (±22 px, 0 < dy < 45) | `node_observer.py:626-638` |
| blocked ("forbidden") icons | template match of `dont_select_*.png` at scales 1, .85, .9, .8, 1.1 (thr .88, err .18), plus a 64-px scale inside a verified shop display | 601-617 |

### 3.4 Special lookups in `NodeObserver.find(screen, name)` when `region is None` (`node_observer.py:167-283`)

| name | Result |
|---|---|
| `story_confirm` / `story_cancel` | confirm / cancel of the text-masked pair (`recruit_skip_buttons`, 506-515) — **no context check here**; the bot gates it |
| `skip` | arrow only if paired with the history icon (172-183) |
| `rank_result_before_icon` / `rank_result_after_icon` | from `rank_result_controls` |
| `event_rank_reward_button` / `event_reward_continue` | from `rank_reward_controls` |
| `defeat` | crest + ornament (188-199) |
| `expedition_summary` | only when all five summary anchors are present |
| `loot_button` | needs three dice and a selected card; active score − dim score ≥ .02 (202-216) |
| `loot_reward` / `reward_hero` / `battle_rank_reward` | from `battle_reward_controls` (423-454) |
| `battle_unresolved_reward` | a reward pill that is not one of the known controls |
| `battle_warning_cancel` | cancel of the pair, only with the victory heading behind it |
| `ticket_class_*` | scaled icon search (`match_scales`) |
| `recruit_reward_title` / `recruit_continue` | from `recruit_reward_controls` |
| `rest_option_2/3/4`, `supply_menu_first` | fixed row rectangles when the shape matches any accepted variant (374-390) |
| `supply_loot` / `supply_done` / `detail_rest` / `rest_done` / `leave` | from `supply_controls` / `rest_controls` |
| `rank_title` | its own crop rectangle, only on a rank menu |
| `rank_button` | only when exactly one row is gold-selected |
| `battle_rank_complete` | victory heading + active continue + class icon |
| `levelup` / `level_close` | from `levelup_controls` (`level_close` is the fixed tap rectangle `[582,624,116,28]`) |
| `rank_close` | fixed `[582,679,120,24]`, only on a rank result |
| any marker | otherwise exactly one hit in its region; fallbacks for `exploration_entry`, `battle_start`, `enter_node`, `continue` |
| hero id | row bounds `(397, cy, 140, 27)` on a rank menu when the class path is available |

---

## 4. Top-level flow

### 4.0 Primitives every state uses

| Primitive | Behaviour | Line |
|---|---|---|
| `_capture` (node stage) | `adb.capture_frame()` (PNG bytes from `exec-out screencap -p`); up to `recognition_attempts` (3) tries 1 s apart until a 720x1280 frame arrives, else `RuntimeError('새 1280×720 화면을 읽지 못했습니다.')`. Keeps the frame in RAM only (`last_screen`) | `exploration.py:82-102` |
| `_capture` (recruitment stage) | writes `<runtime_dir>/chaos_recruitment_*/current.png` through `adb.screenshot`, re-reads it; failure → `RuntimeError('화면 캡처 실패 — 이전 화면으로 입력하지 않습니다.')`; not 1280x720 → `RuntimeError` | `bot.py:73-81`, `observer.py:78-82` |
| `_wait(phase, predicate)` | 30 s window (`timeout_seconds`); each poll captures and evaluates the predicate; `RecognitionPending` counts as "nothing yet"; the returned value must be **equal** on `stable_frames` (2) consecutive captures; returns it. Sleeps `poll_seconds` between polls through `stop_event.wait` | `bot.py:91-123` |
| `_wait` wrapper (node stage) | a `RecognitionTimeout` is retried up to 3 times (`recognition_attempts`) with no input; the last one writes the failure diagnostic and re-raises | `exploration.py:104-122` |
| `_tap(bounds)` | taps the centre (must be inside 1280x720), `adb.tap(x, y, delay=0)`; ADB failure → `RuntimeError('ADB 입력 실패 — 중복 입력하지 않고 중지합니다.')`; `stats['clicks'] += 1`; waits `poll_seconds` | `bot.py:125-142` |
| `_state(phase, allowed)` | waits until `_classify` is in `allowed`; a `map` result clears the verified-node memory | `exploration.py:333-339` |
| `_guarded_tap(phase, state, marker, exiting, followups, defer_markers)` | waits until the screen is exactly `state` and no deferred marker is visible; scans for blocked icons (found and not `exiting` → `RuntimeError('금지 항목이 발견되어 입력을 중지했습니다.')`); re-captures and taps only if the control is at the identical position (≤3 tries); returns the follow-up state or `None` after a tap | `exploration.py:341-375` |
| `_dismiss_popup(phase, state, marker, allowed, max_retries=2, wait_seconds=3, after_input)` | one guarded tap on the close control, wait for `allowed`; the same popup after `wait_seconds` → re-tap the freshly located control (≤2 times); 3 stale re-checks → just wait for `allowed`; on timeout one more capture, and if the popup is still there → `RecognitionTimeout('<phase>: 닫기 입력 후에도 결과창이 남아 있습니다.')` | `exploration.py:377-430` |
| `_classify` | `observer.classify` + the bot-level labels of section 3.2 | `exploration.py:240-300` |

### 4.1 Whole-run loop and "clear repeat" (`ExplorationBot._run`, `exploration.py:1614-1693`)

```
loop:
  result = _run_stages()                       # one round; ResumeExploration -> _restart_after_pause(), continue
  status == 'round_failed'  -> failed_rounds += 1
                              repeat_on_failure False -> return status 'stopped' ('미완주 또는 패배 결과 처리 후 중지')
                              else attempt += 1, rebuild both bots on the same stop event, next round
  status == 'round_cleared'  -> cleared_rounds += 1
                              cleared_rounds >= target_clears -> return status 'completed' ('목표 완주 N회 달성')
                              else attempt += 1, rebuild, next round
  other status (completed / stopped / failed) -> return it
```
- `_Stopped` anywhere → `status='stopped'`, `reason='사용자 중지'`; any other exception → `status='failed'`, reason = message, `_record('failed')` (1683-1693).
- Before every new round the stop event is checked (1640-1641, 1664-1665). **There is no cap on attempts** and `repeat_on_failure` is always `True` from the GUI, so a run ends only by reaching the target, by the user, or by a non-retryable error (`failed`, e.g. recognition timeout, unsupported screen).
- A round is `round_cleared` only when the summary's boss count reads 3; defeat and 0–2 bosses are `round_failed` (test `test_chaos_clear_repeat.py:39-52, 82-88`).
- The next round starts from the exploration entry screen: the party is still recruited, so recruitment is skipped and the bot taps `enter` again (`exploration.py:1700-1735`).

### 4.2 Stage entry (`_run_stages`, `exploration.py:1695-1743`)

1. Capture; `state = nodes._classify(screen)` (or the context-free `observer.classify` right after a pause). `exploration_entry` counts as "nothing recognised" (1700-1702).
2. If nothing is recognised and `recruitment._entry(screen)` is `None`: `_wait('현재 탐사 화면 안정화 대기', ready)` accepts (a) any classified node screen, (b) a resumable non-combat scene — `noncombat_kind ∈ {rest,supply,shop,event}` whose `noncombat_controls` succeeds → `_verified_noncombat_node` set, (c) a recruitment entry (1703-1722).
3. Still nothing → recruitment stage: `active = recruitment; result = recruitment.run()`; return if not `completed`. Otherwise wait for `enter` while the four heroes are complete, re-capture, verify, and tap `enter` (1724-1735).
4. Otherwise `active = nodes`; rest/supply/shop/event(/unknown_event) set the verified node and the event context; `return nodes.run()` (1736-1743).

**Start screen:** any node screen (map, detail pane, node interior), the screen with the start button, the theme card, the class-ticket screen or a hero list — or a screen that becomes one of these within 3 x 30 s. Anything else fails the run with reason `현재 탐사 화면 안정화 대기 (3/3): 대기 시간 초과…`.

### 4.3 Recruitment stage (`KnightRecruitmentBot.run`, `bot.py:323-354`; details in section 6)

| Step | Entry | Tap / wait | Failure |
|---|---|---|---|
| 1 | `_wait('탐사 시작 화면 확인', _entry)` → `done` / `start` / `theme` / `cards` (326) | | 30 s timeout → `failed` |
| 2 | `done` (all four class completion icons) → skip to 7 (327, 339-342) | | |
| 3 | `start` → tap the start button (329-330) | `_wait('고용 서약서 화면 대기', _theme_ready)`; `popup` (unlock notice) → tap fixed `[640,590]` and wait until the notice is gone (331-334) | timeout → `failed` |
| 4 | theme `unselected` → tap the card; `_wait('고용 서약서 선택 완료 확인', _theme_confirm)` → tap `confirm_theme` (335-337) | | |
| 5 | `_recruit_all` (bot.py:590-604): per hero in `class_order`: wait `done` or the class ticket button; `_recruit_one` | | see section 6 |
| 6 | `_wait('네 영웅 영입 완료 확인', completed)` (604) | | |
| 7 | `status='completed'`, phase `영웅 4명 영입 완료`, reason `탐사 입장 전 중지` (339-342) | facade taps `enter` (`exploration.py:1728-1735`) | |
| errors | `_Stopped` → `stopped`/`사용자 중지`; `PartyCostExceededError` → `failed`, phase `영웅 소지/코스트 오류`; other → `failed` | | 343-352 |

### 4.4 Node-stage dispatcher (`NodeProgressionBot.run`, `exploration.py:1416-1513`)

Each iteration: stop check → terminal status breaks → `max_nodes` check (1423-1425) → `state = _wait('탐사 화면 확인', any classified screen)` → dispatch. Handlers perform **one verified job** and return; the loop re-observes.

| state | Action | Line |
|---|---|---|
| any `EVENT_STATES` while `event_context`; and always `event`, `unknown_event`, `event_result`, `unknown_event_result`, `event_loot_consume`, `event_warning`, `battle_unclaimed_reward`, `rank_reward`, `recruit_reward`, `battle_rank_complete`, `hero_departure` | `run_event_flow(self)` (section 4.7), `continue` | 1428-1432 |
| `defeat` | `_defeat()`, `continue` | 1433-1435 |
| `expedition_summary` | `_finish_results()`, break | 1436-1438 |
| `exploration_entry` | outcome `defeat` → `round_failed` ('패배 결과 처리 및 초기 화면 복귀 완료'); otherwise `stopped` ('초기 화면 복귀 — 최종 클리어 정산 미확인'); break | 1439-1444 |
| `map` | clear verified node, event context, report dir, pending event id and rejected choices; `_select_node()`; break if it stopped | 1445-1451 |
| `battle_detail`, `rest_detail`, `supply_detail`, `elite_detail`, `boss_detail`, `event_detail`, `shop_detail` | `_enter_confirmed_node(kind)` (resume on an open detail pane) | 1452-1453 |
| `battle_setup` | guarded tap `battle_start`; wait `battle`/`story`/`story_confirm` | 1454-1456 |
| `battle` | `_battle()` | 1457 |
| `story`, `story_confirm` | `_story(state)` | 1458 |
| `rest`, `supply`, `loot` | `_rest()`, `_supply()`, `_loot()` | 1459-1461 |
| `shop`, `shop_purchase_confirm` | `_shop()` | 1462 |
| `shop_exit_confirm` | `_shop_confirm()` (Confirm the exit, wait `map`, nodes+1). Only producible while `_shop_exit_confirmation_pending` is set, i.e. inside `_shop()`, which handles it itself; this branch is a safety net | 1463, 852-854 |
| `rank_reward` | `_event_rank_reward()` | 1464 |
| `rank_menu` | `_rankup()`, then wait an event follow-up | 1465-1467 |
| `event_loot_popup`, `rank_result` | dismiss with `event_loot_close` / `rank_close`; a `rank_result` that leads to `rank_reward` taps `event_reward_continue` so an already-finished rank-up is not spent twice | 1474-1483 |
| `levelup` | dismiss with `level_close` | 1486-1487 |
| `victory` | `_victory()` | 1488-1489 |
| `recruit_reward` | `_skip_recruit_reward()` | 1490-1491 |
| `unclaimed_reward`, `event_warning` | in event context → `_handle_event_confirm()` (Cancel). Outside: `unclaimed_reward` → tap **Confirm** (leave without the loot) with `_tap_with_verify`, then wait for a known screen; a bare `event_warning` → `RecognitionTimeout('미등록 확인창의 의미를 확인하지 못했습니다.')` | 1492-1503 |
| anything else (`node_detail`, `event_hero_menu` outside an event, …) | `RuntimeError('<state>: 중간 화면에서 재개할 수 없습니다. 지도에서 시작해 주세요.')` → `failed` | 1504-1505 |

Exit: `_Stopped` → `stopped`/`사용자 중지`; any other exception → `failed`, `_record('failed')` (1507-1513). `RecognitionTimeout` is just one kind of exception here: after 3 recognition attempts the run fails; it is never converted into a retry at this level.

### 4.5 Node selection and entry (`exploration.py:1366-1414`)

`_select_node`: wait until `classify == 'map'` and `choose_node` returns the same `(kind, bounds)` twice → unsupported kind → `status='stopped'` → one re-capture must give the same kind within 10 px (after a 0.2 s retry if the map is momentarily unrecognised), else `RuntimeError('노드 후보 변경')` → `current_node_kind = kind`, `event_context = (kind == 'event')` → tap the icon → `_state(kind + '_detail')` → `_enter_confirmed_node(kind)`.

`_enter_confirmed_node`: wait `enter_node` on the detail pane and re-check it (`RecognitionTimeout('노드 진입 직전 상세 종류 또는 버튼 위치 변경')`) → remember the node for rest/supply/shop/event (`_verified_noncombat_node`) → tap → `_event_intro_pending = (kind == 'event')` → `_state('노드 내부 진입 확인', allowed)` with target `battle_setup` (battle, elite, boss), `rest`, `supply`, `shop` or `event`, plus `story`/`story_confirm`, plus `EVENT_FOLLOWUPS − {map}` for an event and `unclaimed_reward` for supply.

### 4.6 Node interior handlers

**Rest** (`_rest`, 585-608). If the `rest_done` mark is absent: guarded tap `detail_rest` (the top menu option = rank-up) → wait `rank_menu` → `_rankup()` → close reward popups → wait `rest`/`map`; `map` → nodes+1, done. Otherwise wait until `rest_done` is visible and `leave` is offered. Then guarded tap `leave` (exiting) → wait `map` → nodes+1.
A rank-up that cannot find a target raises and fails the run (section 6.3).

**Supply** (`_supply`, 637-745).
1. If an unclaimed-loot warning is already open at entry (`unclaimed_reward`, `story_confirm` or a confirm frame): tap **Cancel** (frame cancel or `story_cancel`), wait 0.5 s, recapture. No cancel found → `RecognitionTimeout('보급 경고 취소 버튼 미확인 — 고정 좌표 입력 없이 중지')` (639-650).
2. If not done: wait for `supply_done` → `already_done`, or the `supply_loot` button → fresh re-check (`RecognitionTimeout('보급 전리품 클릭 직전 화면 변경 — 입력 없이 중지')`) → tap (652-670).
3. Wait for the loot list: up to 3 rounds with 3 s pauses and at most 2 re-taps of the re-located button (`x/2`); a screen that is no longer the supply scene ends the waiting (671-699).
4. Not in `loot` yet → `_state({'loot','supply','map'} ∪ REWARD_POPUPS)`; then close popups; `map` → nodes+1; `loot` → `_loot()` then close popups, `map` → nodes+1 (700-714).
5. Leave: wait `leave` while `supply` and `supply_done` are present; re-check (`RecognitionTimeout('보급 떠나기 직전 화면 변경 — 입력 없이 중지')`); set `_supply_exit_confirmation_pending`; tap; wait `map` / `unclaimed_reward` / `story_confirm` (716-734).
6. If the "unclaimed loot" dialog appears on exit: tap **Confirm** (leave without it) with `_tap_with_verify`, wait `map` (735-741). Flag cleared in `finally`; nodes+1 (742-745).

**Loot** (`_loot`, 610-635). Wait until `classify == 'loot'` and `loot_choices` is non-empty → take `allowed[0]` (leftmost card without a blocked icon; all blocked → `RuntimeError('모든 전리품이 금지 항목입니다. 선택 없이 중지합니다.')`) → re-check (`RuntimeError('전리품 후보가 변경됐습니다.')`) → tap the card unless it is already the selected one → wait until it is selected and the claim button is active (the card turning forbidden → `RuntimeError('선택 전리품이 금지 항목으로 확인됐습니다.')`) → re-check (`RuntimeError('전리품 확정 직전 화면 변경')`) → tap → wait until the selection is gone and the state is `supply`, `victory` or an event follow-up. Cards are the fixed rectangles `[195,96,250,425]`, `[515,96,250,425]`, `[835,96,250,425]` (`node_layout.json:4167-4185`), anchored by three `loot_reroll` dice (`node_observer.py:655-662`).

**Shop** (`_shop`, 747-764). A resumed `shop_purchase_confirm` is **cancelled** first (748-750). If `buy_future_investment`: `_purchase_future_investment()` (section 10.4). Guarded tap `shop_exit` (exiting) → set `_shop_exit_confirmation_pending` → `_state({'map','shop_exit_confirm'})`; a confirmation dialog is answered with **Confirm** (`_shop_confirm`, 852-854); otherwise nodes+1.

**Story** (`_story`, 432-456). `story_confirm` without the bot's own skip input → `RecognitionTimeout('스토리 스킵 입력 이력이 없어 확인 입력을 보류합니다.')`. On `story`: `_dismiss_popup('스토리 건너뛰기', 'story', 'skip', allowed | {'story_confirm'}, after_input=skipped)` (the callback arms the confirm permission after every skip tap); if the next screen is `story_confirm` → `_dismiss_popup('스토리 건너뛰기 확인', 'story_confirm', 'story_confirm', allowed)`. `allowed` = `STORY_FOLLOWUPS` + the verified node (rest/supply/shop) + in event context `EVENT_FOLLOWUPS − {story_confirm, event_warning, unclaimed_reward, battle_unclaimed_reward}`. The permission flag is always cleared in `finally`.

**Level-up popup**: `_dismiss_popup('레벨업 팝업 닫기', 'levelup', 'level_close', POPUP_FOLLOWUPS)`; the tap target is the fixed `[582,624,116,28]`.

**Rank result / event loot popup** (1474-1483, 967-971): dismiss with `rank_close` (fixed `[582,679,120,24]`) or `event_loot_close`; up to 3 chained popups (`_settle_reward_popups`, 458-465; more → `RecognitionTimeout('획득 결과창 반복 — 추가 입력 없이 중지')`).

**Rank-up** (`_rankup`, 564-583): `_wait('우선순위 랭크 확인', _rank_target)` → fresh re-check (`RuntimeError('랭크업 대상이 변경됐습니다.')`) → tap the hero row → wait until that row is gold-selected and `rank_button` is active (blocked icon → `RuntimeError('금지 항목 발견')`) → re-check (`RuntimeError('랭크업 선택 상태 변경')`) → tap → wait `rank_result`/`battle_rank_complete` → close the result with `rank_close`.

**Victory** (`_victory`, 1268-1322). `stats['outcome'] = 'victory'`. An unresolved reward card → `RecognitionTimeout('종류를 확인하지 못한 전투 보상이 있어 계속 탐사를 중지했습니다.')`. Order: (1) rank reward and no loot reward → tap `battle_rank_reward`, rank up if the menu opens; (2) in event context: loot reward → tap `loot_reward`; otherwise guarded tap `continue` (deferred while a loot/rank/unresolved reward is visible), then the hero-reward confirmation if a hero card was present; (3) normal battle: loot reward → tap, go through `_loot()`, popups; then `continue`; if the screen is still `victory` (more rewards) return and let the loop repeat; a hero reward card → `_wait_skipped_hero` (Confirm the skip, section 4.7). Afterwards `expedition_summary` → `_finish_results()`; `exploration_entry` → `stopped` ('초기 화면 복귀 — 최종 클리어 정산 미확인'); `map`/story → nodes+1. The bot **never recruits** a hero offered as a battle reward (1304).

**Defeat** (`_defeat`, 856-860): `outcome = 'defeat'`; guarded tap on the defeat crest (the "go to results" area) → wait `expedition_summary`. Next loop iteration handles the summary.

**Summary** (`_finish_results`, 862-883). Unless the outcome is `defeat`: wait until `summary_boss_count` returns a value (OCR, section 7); record it; `cleared = (bosses == 3)`; `outcome` = `victory` or `incomplete`. Guarded tap `summary_close` → wait `exploration_entry` → `status` = `round_cleared` (cleared) or `round_failed` (defeat or incomplete). An unreadable count keeps the summary open and fails the run (no tap).

### 4.7 Event flow (`event_flow.py:17-48`)

`run_event_flow(bot)`: `event_context = True`; deadline = now + `event_timeout_seconds` (1200 s default); at most `event_max_steps` (100) steps. Each step: stop check → deadline → `RecognitionTimeout('이벤트 전체 진행 시간 초과')` → `state = bot._state(label, EVENT_STATES ∪ TERMINALS ∪ {'map'})` → `map`: `nodes = starting_nodes + 1`, clear event flags, return → a terminal (`defeat`, `expedition_summary`, `exploration_entry`): return it → the pair `(state, page signature)` seen more than `event_same_page_limit` (6) times → `RecognitionTimeout('동일 이벤트 화면 반복 — 추가 입력 없이 중지')` → `bot._dispatch_event_screen(state)`. Step limit → `RecognitionTimeout('이벤트 화면 처리 횟수 제한 초과')`.

| state | Handler | Line |
|---|---|---|
| `event_hero_menu` (and the dead `hero_departure`) | `_event_hero_menu()` | 904-907, 1130-1184 |
| `event_intro` | `_event_intro()`: one tap at fixed `(640,490)` on the narration body, then wait for a changed page | 908-909, 1186-1200 |
| `event`, `unknown_event` | `_event()` → `_unknown_event()` (section 5.2) | 910-911 |
| `event_result`, `unknown_event_result` | `_event_result()`: tap the freshly located `event_advance` arrow; one page per dispatch; a page counts as changed only when the result marker differs or the caption strokes changed | 912-913, 1202-1251 |
| `story`, `story_confirm` | `_story(state)`, then wait an event follow-up | 914-916 |
| `loot` | `_loot()` | 917-918 |
| `event_loot_consume` | `_handle_loot_consume()`: fill the empty slots with distinct inventory items — blocked thumbnails are deliberately consumed first — then tap the active confirm (`[472,642,336,62]`); not enough items → `RecognitionTimeout` | 919-920, 981-1032 |
| `recruit_reward` | `_skip_recruit_reward()`: tap `recruit_continue`; if a confirm/cancel pair follows, tap **Confirm** (skip the hero) | 921-922, 1324-1364 |
| `rank_reward` | `_event_rank_reward()`: tap `event_rank_reward_button`; rank up; tap `event_reward_continue` | 923-924, 1253-1266 |
| `rank_menu` | `_rankup()`, wait follow-up, leave a used `rank_reward` card | 925-928, 961-965 |
| `rank_result`, `event_loot_popup`, `levelup` | close with `rank_close`, `event_loot_close`, `level_close` | 929-931 |
| `event_warning`, `unclaimed_reward` | `_handle_event_confirm(last choice)`: tap **Cancel**, remember the rejected choice | 932-933, 1034-1065 |
| `battle_setup` | guarded tap `battle_start` | 934-936 |
| `battle` | `_battle()` | 937-938 |
| `victory` | `_victory()` | 939-940 |
| `battle_unclaimed_reward` | guarded tap `battle_warning_cancel` (Cancel), re-check the remaining rewards | 941-943 |
| `battle_rank_complete` | unresolved reward → `RecognitionTimeout`; loot reward → tap `loot_reward`; else guarded tap `continue`, then the skip confirmation if a hero card is present | 944-958 |
| other | `RecognitionTimeout('지원하지 않는 이벤트 화면: ' + state)` | 959 |

`_event_hero_menu()` (1130-1184): rows with a class icon and rank mark are candidates; pick one at random; tap the row; wait until it is gold-highlighted, the stored portrait still matches and the action button is either active or dimmed; dimmed → try the next candidate; active → tap it. All dimmed → `RecognitionTimeout('실행 가능한 이벤트 영웅 없음 — 추가 입력 없이 중지')`. A textless confirm pair right after that action is confirmed (1170-1180); `stats['event_hero_actions'] += 1`.

### 4.8 Battle (`_battle`, `exploration.py:467-533`)

Poll every 2 s until `battle_timeout_seconds` (300 s) (`exploration.py:467-533`):
| Observation | Result |
|---|---|
| `defeat` | `outcome='defeat'`, return |
| `expedition_summary` | boss count 3 → `outcome='victory'`; return (the final boss can skip the victory page) |
| `event`/`unknown_event` in event context | return (the flow re-validates the choices) |
| `event_hero_menu`, `victory`, `battle_rank_complete`, `levelup`, `event_loot_popup`, `rank_result`, `rank_reward`, `rank_menu`, `recruit_reward`, `loot`, `event_result`, `unknown_event_result`, `map` | auto battle verified, return |
| `story`/`story_confirm` | `_story()`; back to `battle` → keep waiting, anything else → return it |
| `battle` | progress = mean abs difference of `progress_signature` > `progress_difference` (8); two progress hits verify auto. If auto is not yet verified and not yet tapped and no progress for `initial_stall_seconds` (12): no `auto_controls` visible → guarded tap `auto` **once** (`auto_tapped`), else keep waiting. No progress for `battle_stall_seconds` (90) → `RuntimeError('전투 진행 신호 없음 — 자동 전투를 다시 누르지 않고 중지합니다.')` |
| other (loading, unknown) | progress timer reset |
| timeout | `RuntimeError('전투 제한 시간 초과')` |

Boss nodes use the same path as battle/elite: detail → `battle_setup` → `battle` → `victory` or directly `expedition_summary`.

### 4.9 Failure taxonomy

| Failure | Raised as | Effect |
|---|---|---|
| 3 x 30 s without a stable match (node stage) or one 30 s window (recruitment) | `RecognitionTimeout` | `status='failed'`; diagnostic PNG+JSON written; no input sent |
| policy violations (blocked icon, changed screen before a tap, no candidate, unknown reward) | `RuntimeError` | `status='failed'` |
| unreadable rank digit | `RecognitionPending` inside `_wait` (keeps polling) → after the window `RecognitionTimeout` | `failed` |
| defeat or 0–2 bosses on the summary | status `round_failed` | next round (always, from the GUI) |
| unsupported node kind (data-edit only) | status `stopped` | run ends |
| user stop / stop while paused | `_Stopped` | `status='stopped'`, reason `사용자 중지` |

---

## 5. Node progression logic

### 5.1 Choosing the next node (`node_observer.py:619-653`, `exploration.py:1366-1391`)

1. **Arrows**: `arrow` (region `[0,50,1280,550]`, thr .9/err .18) plus `arrow_boss` (thr .87/err .18), de-duplicated within 15 px. An arrow marks a node the player may enter.
2. **Node icons**: for each kind in `priority + ['boss']` = `rest, battle, elite, shop, supply, event, boss`, every `node_<kind>` hit (region `[0,60,1280,560]`, thr .9/err .08) becomes a candidate when an arrow's centre is within 22 px horizontally of the icon centre and 0 < `icon_y − arrow_y` < 45. Every arrow must resolve to exactly one candidate, otherwise `RecognitionPending('진입 가능 표시와 노드 종류를 명확히 연결하지 못했습니다.')` (626-638).
3. **Blocked icons** (`forbidden`, 601-617): every `dont_select_*.png` in `images/chaos/node_progression/templates/blocked_choices/` (after the `blocked_choice_crops` icon-only crop) is searched over the whole screen at scales 1, .85, .9, .8, 1.1 (thr .88, err .18; overlapping hits of the same icon merged). A blocked icon lying within 25 px of a candidate removes that candidate; a blocked icon that belongs to **no** candidate stops everything: `RuntimeError('금지 항목이 있는 선택 화면입니다. 대응 규칙 확인이 필요합니다.')`. No candidate left → `RuntimeError('선택 가능한 노드가 없습니다.')` (640-651).
4. **Pick**: `min(candidates, key=(priority index, y, x))` — `rest` first, then `battle`, `elite`, `shop`, `supply`, `event`, `boss`; ties go to the top-most, then left-most (652-653).
5. The bot taps the icon; the detail pane must show the same kind's icon and an `enter_node` button (section 4.5).

There is no "filter panel" for nodes. The only filter-like UI is the element filter of hero recruitment (section 6.1) and the blocked-icon exclusion above.

### 5.2 Event choices

- **Registered vs unregistered**: `known_event_candidates` (`node_observer.py:969-976`) returns the ids whose `state_marker` matches; if none, the ids whose `state_marker` **or any** `choice_marker` matches. Exactly one → `classify` says `event` (a registered event) and the bot stores `pending_event_id` (`exploration.py:283-286`); otherwise `unknown_event`. On the result page a registered marker plus the advance arrow gives `unknown_event_result`.
- **Choice policy is the same for both**: `_unknown_event` (`exploration.py:1067-1125`) computes `available_event_cards` = detected cards minus those containing a blocked icon minus those that are dimmed (99th-percentile brightness < 170) minus choices already rejected by a warning, then `random.choice(available)`; a fresh capture must show the same page and the same target before tapping; 3 failed re-checks → `RecognitionTimeout('이벤트 선택지가 계속 변경됩니다 — 추가 입력 없이 중지')`; no candidate → `RuntimeError('금지/비활성 선택지 제외 후 후보 없음')`.
- The registry's per-event "reviewed choice" and `event_effect_priority` (`rank_up, experience, currency_reward, battle_reward, heal, hero_recruit, random_loot, leave`) are consumed only by `NodeObserver.event_choice` (`node_observer.py:944-963`), which **no runtime code calls**; tests assert it is *not* used (`test_chaos_registered_events.py:29`, `test_chaos_event_modes.py:20`). So there is no priority rule in the running bot. `random` is unseeded.
- After a tap, `_event_transition` (`exploration.py:888-900`) waits for a different page signature or a new state; a textless warning pair right after the choice → `event_warning` → `_handle_event_confirm` taps Cancel and adds that choice to `rejected_event_choices` (1034-1065). Rejected choices are cleared when a non-warning state is accepted (`_accept_event_page`, 973-979) or the map returns.
- Registered events (42; `node_layout.json:4187-5633`). All headings are crops of `R/event_<id>_live.png`; the table lists the reviewed choice that the unused `event_choice` would pick.

| # | id | state marker (crop → region, thr/err) | reviewed choice marker (effect → tap bounds) | result marker |
|---|---|---|---|---|
| 1 | `magic_circle` | `event_magic_circle` [359,472,564,29] → [340,457,600,60] .92/.07 | `event_magic_safe` (battle_reward → [78,556,362,131]) | `event_magic_result` |
| 2 | `mushroom` | `event_mushroom` [276,465,733,45] → [260,450,765,75] .92/.07 | `event_mushroom_rank` (rank_up → [78,556,362,131]); `event_mushroom_random` (random_loot → [840,556,359,131]) | `event_mushroom_result` |
| 3 | `stairs` | `event_stairs` [276,464,734,44] → [260,450,770,75] .92/.07 | `event_stairs_leave` (leave → [646,556,363,131]) | `event_stairs_result` |
| 4 | `abandoned_pack` | `event_abandoned_pack` [284,462,707,48] → [270,450,735,70] .93/.055 | `event_pack_experience` (experience → [648,556,362,131]) | `event_pack_result` |
| 5 | `prayer_stone` | `event_prayer_stone` [435,468,412,36] → [415,455,450,60] .93/.055 | `event_prayer_read` (experience → [648,556,362,131]) | — |
| 6 | `ancient_mural` | `event_ancient_mural` [270,458,744,34] → [250,445,784,60] .93/.055 | `event_mural_fuel` (currency_reward → [838,556,362,131]) | — |
| 7 | `broken_trap` | `event_broken_trap` [305,460,674,32] → [285,445,714,60] .93/.055 | `event_trap_battle` (battle_reward → [268,556,362,131]) | `event_broken_trap_result` |
| 8 | `broken_mask` | `event_broken_mask` [290,468,700,36] → [270,455,740,60] .93/.055 | `event_mask_incense` (random_loot → [838,556,362,131]) | `event_broken_mask_result` |
| 9 | `blue_flower` | `event_blue_flower` [312,467,655,39] → [290,450,700,70] .92/.07 | `event_flower_rank` (rank_up → [78,556,362,131]) | — |
| 10 | `firefly_garden` | `event_firefly_garden` [304,478,663,18] → [280,460,710,50] .92/.07 | `event_firefly_rank` (rank_up → [78,556,362,131]) | — |
| 11 | `observatory` | `event_observatory` [314,467,662,40] → [290,450,710,70] .92/.07 | `event_observatory_leave` (leave → [648,556,362,131]) | — |
| 12 | `cliff_mark` | `event_cliff_mark` [300,467,680,40] → [280,450,720,70] .92/.07 | `event_cliff_leave` (leave → [648,556,362,131]) | — |
| 13 | `blue_flame` | `event_blue_flame` [300,468,680,38] → [280,450,720,70] .92/.07 | `event_flame_loot` (random_loot → [268,556,362,131]) | — |
| 14 | `broken_mask_followup` | `event_mask_followup` [300,457,680,60] → [280,440,720,90] .92/.07 | `event_mask_stop` (leave → [648,556,362,131]) | — |
| 15 | `small_flame` | `event_small_flame` [300,465,680,30] → [280,450,720,60] .92/.07 | `event_small_flame_heal` (heal → [78,556,362,131]) | — |
| 16 | `small_flame_followup` | `event_small_flame_followup` [290,460,680,45] → [270,445,720,75] .92/.07 | `event_small_flame_leave` (leave → [648,556,362,131]) | — |
| 17 | `windy_path` | `event_windy_path` [305,465,670,25] → [280,450,720,55] .92/.07 | `event_windy_path_thief` (hero_recruit → [458,556,362,131]) | — |
| 18 | `two_paths` | `event_two_paths` [537,478,209,18] → [520,465,245,45] .9/.06 | `event_two_paths_loot` (random_loot → [268,556,362,131]) | — |
| 19 | `wall_torch` | `event_wall_torch` [350,475,250,26] → [340,470,270,36] .9/.05 | `event_wall_torch_exp` (experience → [648,556,362,131]) | `event_wall_torch_result` |
| 20 | `old_woman` | family A (below) | `event_old_woman_loot` (random_loot → [78,556,362,131]) | — |
| 21 | `golden_altar` | family A | `event_golden_altar_rank` (rank_up → [458,556,362,131]); `event_golden_altar_flee` (currency_reward → [838,556,362,131]) | — |
| 22 | `mimic` | family A | `event_mimic_leave` (leave → [648,556,362,131]) | — |
| 23 | `temple_ruins` | family A | `event_temple_ruins_recruit` (hero_recruit → [648,556,362,131]) | — |
| 24 | `gatekeeper_sword` | family A | `event_gatekeeper_sword_battle` (battle_reward → [78,556,362,131]) | — |
| 25 | `door_crevice` | family A | `event_door_crevice_fuel` (currency_reward → [268,556,362,131]) | — |
| 26 | `armory_enemy` | family A | `event_armory_enemy_battle` (battle_reward → [78,556,362,131]); `event_armory_enemy_leave` (leave → [838,556,362,131]) | — |
| 27 | `deep_pond` | family A | `event_deep_pond_loot` (random_loot → [268,556,362,131]) | — |
| 28 | `library_book` | family A | `event_library_book_loot` (random_loot → [268,556,362,131]) | — |
| 29 | `ritual_altar` | family A | `event_ritual_altar_leave` (leave → [648,556,362,131]) | — |
| 30 | `prison_search` | family A | `event_prison_search_fuel` (currency_reward → [458,…]); `event_prison_search_battle` (battle_reward → [78,…]); `event_prison_search_heal` (heal → [838,…]) | — |
| 31 | `spirit_dance` | family A | `event_spirit_dance_heal` (heal → [268,…]) | — |
| 32 | `bone_throne` | `event_bone_throne` [286,463,710,44] → [270,450,740,70] .92/.055 | `event_bone_throne_rank` (rank_up → [838,…]) | — |
| 33–42 | `blood_shelter`, `open_spellbook`, `broken_stele`, `bent_bars`, `sharp_teeth`, `wind_prayer`, `feuding_tablet`, `torn_map`, `wandering_ghost`, `rusted_bars` | family B (below) | `event_<id>_choice_N` — 33 `blood_shelter`: `choice_1` rank_up (→ [78,…]) and `choice_3` experience (→ [838,…]); 34 `open_spellbook`: `choice_3` rank_up (→ [838,…]); 35 `broken_stele`: `choice_1` currency_reward (→ [268,…]); 36 `bent_bars`: `choice_3` experience (→ [838,…]); 37 `sharp_teeth`: `choice_2` leave (→ [648,…]); 38 `wind_prayer`: `choice_2` experience (→ [648,…]); 39 `feuding_tablet`: `choice_2` hero_recruit (→ [648,…]); 40 `torn_map`: `choice_2` leave (→ [648,…]); 41 `wandering_ghost`: `choice_1` currency_reward (→ [268,…]); 42 `rusted_bars`: `choice_2` battle_reward (→ [458,…]); tap bounds = the card containing that choice | — |

Families: **A** (ids 20–31) = heading crop `[250,485,240,26]` → region `[240,475,260,46]`, thr .9/err .05; choice crops are 27-px-high caption strips at y=588 → region y=578 (h 47), thr .85/err .08. **B** (ids 33–42) = heading crop `[270,463,735,48]` → region `[260,453,755,68]`, thr .9/err .08; choice markers are whole-card crops `[x,587,326,90]` → region `[x−8,579,342,106]`, thr .87/err .1 (x ∈ {96, 286, 476, 666, 856} depending on the card). `choice_regions` are the three/two fixed card rectangles `[78|268,556,362,131]`, `[458|648,556,362,131]`, `[838,556,359|362,131]`. `event_result_markers` = `event_mushroom_end`, `event_wall_torch_result` (`node_layout.json:5634`). Events 33–42 also carry a `source_report` field (metadata only).

The choice-marker crops of families A and B and the heading crops appear, from their size and source, to be **text crops** (caption strips / event titles) and therefore language-dependent (not verified: images were not opened), unlike the generic corner-ornament detection that the bot actually relies on.

---

## 6. Recruitment / hero selection

### 6.1 Filling the four class slots (`PartyRecruitmentBot`, `bot.py:357-604`)

Order: `class_order` = knight, warrior, soul_weaver, thief; `observer.heroes` is sorted the same way (`observer.py:29`). For each hero (`_recruit_all`, 590-604): wait until the hero is complete (`hero_completed`: the class completion icon is in its slot **and** no class ticket button is visible, `observer.py:168-173`) or the class ticket button is visible; if not complete → `_recruit_one` (569-588):

1. Tap the class ticket button: `class_button` = class icon (`anchor`, searched in its 280x180 slot) + `recruit_card` button searched at `(x + w//2 − 125, y + h//2 + 252, 250, 90)` (`button_offset`); on the English fixture the four buttons are at x = 112, 392, 672, 952, y = 490, size 216x48 (`test_exploration_english_anchors.py:36-40`).
2. `_configure_element_filter()` (194-248, up to 3 attempts, then `RecognitionTimeout('필터/속성 선택을 3회 확인하지 못했습니다 — 추가 입력 없이 중지합니다.')`): wait for the hero list of the active class (class icon visible, filter panel closed) → tap `filter` (icon, region `[665,0,175,65]`) → settle 1 s → wait for the open panel → if another element is already selected → `RuntimeError('다른 속성이 이미 선택되어 있습니다. 필터를 초기화해 주세요.')`; if the hero's element is already selected → done; else tap the element's unselected icon (`<element>_1`), settle, wait for the selected icon (`<element>_2`) at the same place (±10 px). Each tap is preceded by a fresh re-capture.
3. Tap the fixed `filter_dismiss_point` `[960,590]` to close the panel.
4. `_wait_hero_portrait()` (505-542): poll for the portrait (region `[330,70,950,535]`) with the class header visible and the panel closed; if the list is showing the class but not the portrait for ≥3 polls → swipe. Swipes: 8 forward (`[1170,335]` → `[650,335]`, 350 ms, settle 0.5 s) then 16 backward, so the list ends where it started; the 30 s window restarts after every swipe. Portrait stable → return it; swipes exhausted → `None`; window expires on loading/unknown screens → `RecognitionTimeout`.
5. `None` → `_handle_hero_not_found()` (544-567): with `auto_fallback` and a different fallback hero → go back to the cards, swap `active_hero`, `observer.replace_hero`, recruit again; otherwise `PartyCostExceededError` (`'<name>' 영웅을 목록에서 찾을 수 없습니다. (영웅 미소지 또는 파티 코스트 초과로 미노출) — 영웅 보유 여부 또는 스킬트리 코스트 확장을 확인해 주세요.`).
6. Tap the portrait (`_select_hero`), then `_wait_recruit_action()` (428-465): the same portrait must show the gold selection outline and the `recruit_active` button on 2 consecutive frames → `active`; portrait selected but no button on 3 consecutive frames → `cost_exceeded` → `_handle_cost_exceeded()` (467-488, same fallback rule, error `'<name>' 목록 미노출 (영웅 미소지 또는 파티 코스트 초과)`); 30 s → `RuntimeError`.
7. Tap the recruit button; `_confirm_recruitment()` (283-309): wait for completion; if not complete after 3 s and the same hero is still selected with an active button, re-tap, at most 2 times.

`_return_to_cards` (416-426): up to 6 taps on the fixed back point `[42,35]` until a class button is visible. `stats['recruited']` counts finished slots.

Selection proof (`hero_selected`, `observer.py:175-196`): the portrait's right edge defines a 300-px card; three strips (top, bottom, left) must each be ≥75 % gold (HSV `10–40, ≥25, ≥150`). Several owned copies are interchangeable: all portrait variants and copies above threshold are collected and the top-most/left-most is used (`observer.py:136-153`).

### 6.2 What "rank priority" does

The GUI order becomes `rank_priority`. At every rank-up opportunity (rest node, event rank reward, battle rank reward) `_rank_target` (`exploration.py:535-562`) walks that list and rank-ups **the first hero whose rank is below 5**; heroes at rank 5 (MAX) are skipped. A hero excluded in the GUI is simply absent from the list. With all four excluded the facade passes `list(hero_ids)` (class order).

### 6.3 Rank digit reading (`node_observer.py:1031-1048, 120-165, 1171-1188`)

- Rows: `_rank_menu_rows` scans four bands `screen[y:y+80, 350:410]` for y ∈ {75, 180, 285, 390} with every `class_<role>.png` (plain `TM_CCOEFF_NORMED`, best score ≥ 0.80); a class seen twice → not a rank menu. `(cx, cy)` is the top-left of the class-icon hit.
- Narrow crop: `screen[cy+35 : cy+61, cx+13 : cx+30]` (17x26 px). If that fails, wide crop: `screen[cy+35 : cy+61, max(0,cx−1) : cx+35]` (36x26 px). Both allow MAX.
- Fallback when no class template matches (name-plate path): the hero's name-plate hit `(x, y)` gives `screen[y+35 : y+61, max(0,x−16) : x+1]` (17x26) then `screen[y+35 : y+61, max(0,x−30) : x+6]` (36x26).
- Acceptance (`read_rank_digit`): OCR on the 4x-upscaled crop, recognition only; exactly one row required; `MAX`/`MA`/`MX`/`최대` anywhere (case-insensitive) → 5; confidence ≥ .65 → first character in `1`–`5` → its value, `S`/`s` → 5; anything else → `None`.

```python
if allow_max and (any(tok in upper for tok in ('MAX', 'MA', 'MX', '최대')) or 'MAX' in upper):
    return 5
if confidence >= .65:
    for ch in cleaned:
        if ch in ('1', '2', '3', '4', '5'):
            return int(ch)
        if ch in ('S', 's'):
            return 5
return None
```

Unreadable digit in `_rank_target`: if a lower-priority hero reads < 5, the unread hero is **assumed to be MAX** and skipped; otherwise `RecognitionPending` (keeps polling; after 3 x 30 s the run fails). If every listed hero is rank 5 the call raises `RuntimeError('<last> 랭크업 가능 여부를 확인하지 못했습니다.')` — i.e. a fully maxed party at a rest node ends the run as `failed` (no test covers this case). The tap target is the name plate if it matches, else the fixed row `(397, cy, 140, 27)`; the selected row is verified by the gold outline (`_rank_row_selected`, 550-560).

The shipped fixtures read rank 1 for wukong/jenua/shadow_rose/destina on `rest_rank_menu_live.png` and rank 5 for wukong on `rest_rank_menu_live2.png` (`test_chaos_nodes.py:145-158`).

---

## 7. OCR uses

OCR engine: `rapidocr_onnxruntime.RapidOCR(intra_op_num_threads=2, inter_op_num_threads=2)` created lazily on first use (`node_observer.py:58` holds the instance; tests inject a mock). Every call is `self.ocr(image, use_det=False, use_cls=False)` — **recognition only, no detection, no rotation classifier** — and expects `(rows, _)` with `rows == [[text, score]]`. The engine is on the `NodeObserver` only; the recruitment observer has no OCR. Confirmed by grep over `src/`: the only OCR code in the chaos package is `node_observer.py:1095-1188`; `gui.py` has none; `src/shop_purchase_observer.py:90-112` has its own OCR for the secret-shop bot (not chaos).

Exactly three OCR functions exist:

| Function | Call sites | Crop (source of geometry) | Upscale | Acceptance | On failure |
|---|---|---|---|---|---|
| `read_rank_digit(sample, allow_max=True)` (`node_observer.py:1171-1188`) | `scan_rank_menu_heroes` 154, 156; `rank` 1042, 1045 | rank digit next to the class icon: `[cx+13, cy+35, 17, 26]`, then `[cx−1, cy+35, 36, 26]`; name-plate fallback `[x−16, y+35, 17, 26]`, `[x−30, y+35, 36, 26]` (section 6.3) | 4x (`cv2.resize`, default bilinear) | one row; `MAX`/`MA`/`MX`/`최대` → 5; confidence ≥ .65 and first char in `1`–`5` or `S`/`s` → digit / 5 | returns `None` → caller assumes MAX or raises `RecognitionPending` (polling) → `RecognitionTimeout` → run `failed` |
| `shop_number(screen, region)` (`node_observer.py:1095-1105`) | `shop_investment_offer` 1127 (price at product origin + `shop_purchase.price_offset` `[71,193,45,29]`), 1128 (balance, `shop_purchase.currency_region` `[922,18,56,32]`); `_purchase_future_investment` `exploration.py:794` (confirm dialog price, `shop_purchase.confirm_price_region` `[680,489,48,34]`) | see call sites; geometry from `node_layout.json:5674-5698` | 3x | one row; `score >= .9` and `re.fullmatch(r'[0-9]{1,5}', text)` after stripping and removing `,` → `int` | raises `RecognitionPending('상점 가격 또는 보유 파편 재확인')`: inside a `_wait` predicate → keep polling; the direct call at `exploration.py:772` propagates → run `failed` |
| `summary_boss_count(screen)` (`node_observer.py:1154-1169`) | `_battle` `exploration.py:481`; `_finish_results` 866 | `summary_boss_count_region` `[268,236,29,29]` (`node_layout.json:5662-5666`); only evaluated when `classify == 'expedition_summary'` | 4x | one row; `confidence >= .95` and `text in ('0','1','2','3')` | returns `None` → caller keeps polling → `RecognitionTimeout` → run `failed`, summary left open |

No regex is used for the rank digit or the boss count (character membership only). OCR is never used to classify a screen, to read event text or hero names.

---

## 8. Templates

### 8.1 How templates are loaded and scored

- **Loading**: every image is read with `read_image` (`image_matcher.py:37-46`: `np.fromfile` + `cv2.imdecode(..., IMREAD_COLOR)`), so templates are 3-channel BGR and **PNG alpha is ignored**. A marker's `crop` is applied, then `exclude` (if any) is turned into a 0/255 mask stacked as a 4th channel by `apply_exclusions` (`template_masks.py:5-16`). `NodeObserver` loads **all 238** node markers at construction (`node_observer.py:32-41`); `RecruitmentObserver` loads only the `needed` subset (`observer.py:37-55`). The `template_masks.json` / `ImageMatcher.load_template` mechanism of `image_matcher.py` is not used by the chaos package (no such file under `images/chaos/`).
- **Fixed-position path** (masked template whose region has exactly the template size): `matches_fixed_mask` (`template_masks.py:26-42`) — no search; needs mean abs error /255 ≤ err, `1 − RMSE/255 ≥ thr`, and a per-channel zero-mean cosine ≥ thr.
- **Sliding path**: `ImageMatcher.match_template` (`image_matcher.py:106-126`). Unmasked → `cv2.matchTemplate(TM_CCOEFF_NORMED)` on BGR. Masked → `min(masked TM_CCOEFF_NORMED, 1 − sqrt(masked TM_SQDIFF / (mask pixels × 3)) / 255)`, NaN → −1. `shape_only=True` → grey masked `TM_CCOEFF_NORMED`.
- **Node acceptance** (`node_observer.py:95-118`): peak score ≥ thr **and** `color_error(patch, template) ≤ err`; up to 100 peaks with ±half-template suppression. `find()` needs exactly one hit unless a special handler says otherwise (section 3.4).
- **Recruitment acceptance** (`observer.py:105-166`): defaults thr .90 / err .09; generic names need a unique peak (a second peak ≥ thr → rejected); role icons take the best peak; portraits accept several candidates and pick the top-most/left-most.

"FIXED" below = fixed-position path; "sliding" = search inside the region; "?" = PNG size not read, fixed only if the PNG is exactly the region size.

### 8.2 Node templates that are not part of the event registry (`node_layout.json:30-4166`; 140 markers)

| Marker(s) | File | Crop | Region | thr/err | Mask |
|---|---|---|---|---|---|
| **Entry and shared action frames** | | | | | |
| `exploration_entry` | `Ht/themes/start_chaos_button.png` | – | [900,600,380,120] | .90/.12 | no |
| `entry_action` | `Ht/controls/entry_action.png` | – | [900,600,380,120] | .90/.055 | 1 rect [30,8,276,56] (frame only), ? |
| `entry_symbol` | `Ht/controls/entry_symbol.png` | – | [950,480,90,80] | .90/.09 | no |
| `setup_symbol` | `Ht/controls/setup_symbol.png` | – | [130,630,85,75] | .90/.09 | no (removed in v1.7.9: see the addendum) |
| `detail_symbol` | `Ht/controls/detail_symbol.png` | – | [1200,85,70,65] | .90/.09 | no — **unused** |
| `continue_frame` | `Ht/controls/continue_frame.png` | – | [460,615,360,90] | .90/.09 | 1 rect [30,8,274,52], ? |
| `level_frame`, `levelup` | `Ht/controls/level_frame.png` | – | [382,168,518,263] | .90/.09 | 1 rect [140,45,240,140] (ring only), ? |
| `action_frame`, `enter`, `rank_button` | `Ht/controls/exploration_action.png` (300x64) | – | [930,620,320,80] | .90/.055 | 1 rect [18,6,264,52] (frame only), sliding |
| `enter_node` | `X/enter_node_button.png` (300x64) | – | [930,620,320,80] | .90/.055 | no |
| `battle_start` | `X/battle_start_button.png` | – | [930,620,320,80] | .90/.055 | no |
| `continue` | `X/continew_button.png` | [43,0,75,27] | [480,620,330,80] | .90/.055 | no (caption-like crop) |
| `leave` | `X/leave_button.png` | – | [930,620,320,80] | .90/.055 | no (last resort only) |
| **Map and detail panes** | | | | | |
| `map_footer` | `R/map_first_battle_live.png` | [316,642,42,39] | [308,634,58,55] | .90/.055 | no |
| `arrow` | `R/map_first_battle_live.png` | [221,282,23,23] | [0,50,1280,550] | .90/.18 | no |
| `arrow_boss` | `R/boss_map_live.png` | [928,280,23,23] | [0,50,1280,550] | .87/.18 | no |
| `node_rest`, `node_battle`, `node_elite`, `node_shop`, `node_supply`, `node_event`, `node_boss` | `T/nodes/rest_node.png`, `battle_node.png`, `battle_elite_node.png`, `shop_node.png`, `supply_node.png`, `random_event_node.png`, `boss_node.png` | – | [0,60,1280,560] | .90/.08 | no |
| `detail_battle` | `R/battle_detail_live.png` | [1210,96,45,40] | [1200,85,70,65] | .90/.055 | no |
| `rest_detail` | `R/rest_detail_live.png` | [1210,96,45,40] | [1200,85,70,65] | .90/.055 | no |
| `supply_detail` | `R/supply_detail_live.png` | [1210,96,45,40] | [1200,85,70,65] | .90/.06 | no |
| `elite_detail`, `boss_detail` | `R/elite_detail_live.png`, `R/boss_detail_live.png` | [1210,96,45,40] | [1200,85,70,65] | .90/.06 | no |
| `event_detail` | `R/event_detail_live.png` | [1210,96,45,40] | [1200,85,70,65] | .92/.07 | no |
| `shop_detail` | `T/nodes/shop_detail_icon.png` | – | [1200,85,70,65] | .90/.06 | no |
| **Battle** | | | | | |
| `battle_ui` | `R/battle/auto_off_live.png` | [1228,16,29,35] | [1215,0,65,75] | .90/.30 | no |
| `auto` | `T/battle/battle_auto_button.png` | – | [1095,0,70,65] | .90/.12 | no |
| `auto_controls` | `R/battle/auto_started_live.png` | [983,627,44,43] | [970,610,75,80] | .90/.055 | no |
| `victory` | `R/battle/victory_live.png` | [510,22,290,66] | [450,0,400,110] | .90/.055 | no (heading crop) |
| `level_close` | `R/battle/victory_levelup_arrow_live.png` | [626,658,28,23] | [590,635,100,65] | .85/.10 | no |
| `defeat` | `R/battle_defeat_live.png` | [550,52,184,216] | [538,40,208,240] | .90/.15 | no |
| `defeat_ornament` | `R/battle_defeat_live.png` | [478,150,76,112] | [466,138,100,136] | .90/.15 | no |
| `battle_loot_icon` | `T/battle/loot_icon.png` | [1,5,73,60] | [240,205,800,95] | .90/.09 | no |
| `battle_rank_icon` | `R/battle/victory_rank_reward_live.png` | [600,215,80,80] | [240,205,800,95] | .90/.09 | no |
| `battle_reward_button` | `T/battle/reward_button.png` | – | [220,495,850,80] | .90/.09 | 1 rect [18,8,176,38], ? |
| `battle_rank_complete_knight` | `Hr/knight_select_finish.png` | [300,505,28,28] | [704,532,48,48] | .90/.10 | no |
| `battle_rank_complete_warrior` | `R/battle/victory_rank_complete_warrior_local_live.png` | [715,541,28,28] | [704,532,48,48] | .90/.10 | no |
| `battle_rank_complete_soul_weaver` | `Hr/soul_weaver_destina_recruited_live.png` | [860,505,28,28] | [704,532,48,48] | .90/.10 | no |
| `battle_rank_complete_thief` | `R/battle/victory_rank_complete_live.png` | [715,541,28,28] | [704,532,48,48] | .90/.10 | no |
| **Story** | | | | | |
| `skip` | `R/story/Screenshot_2026.09.24_13.49.22.466.png` | [1236,23,20,30] | [1228,12,40,48] | .90/.40 | no |
| `story_history` | same file | [1045,19,38,39] | [1035,9,58,59] | .90/.40 | no |
| `story_replay` | same file | [978,18,45,42] | [968,10,65,58] | .90/.07 | no — diagnostic dump only |
| **Generic confirm/cancel dialogs** | | | | | |
| `recruit_skip_confirm_frame`, `story_confirm` | `R/recruit_skip_confirm_local_live.png` | [649,430,198,60] | [635,415,225,90] | .90/.055 | 1 rect [15,10,168,40] (label), sliding |
| `recruit_skip_cancel_frame`, `story_cancel` | `R/recruit_skip_confirm_local_live.png` | [434,430,198,60] | [420,415,225,90] | .90/.055 | 1 rect, sliding |
| `unclaimed_dialog` | `X/Screenshot_2026.09.24_10.25.40.237.png` | [453,300,377,47] | [410,280,450,85] | .90/.06 | no (caption-like crop) |
| **Rank menu / rank result / hero departure** | | | | | |
| `rank_title` | `R/rest_rank_menu_live.png` | [0,65,322,540] | same | .90/.09 | 1 rect [12,12,298,516] (border only), FIXED |
| `wukong` | `R/rest_rank_menu_live.png` | [397,413,96,27] | [345,75,300,510] | .85/.15 | no (name plate) |
| `jenua` | same | [397,308,64,27] | [345,75,300,510] | .85/.15 | no |
| `shadow_rose`, `rose` | same | [397,98,120,27] | [345,75,300,510] | .85/.15 | no |
| `destina` | same | [397,203,90,27] | [345,75,300,510] | .85/.15 | no |
| `savior_adin`, `adin` | `Hr/thief_Savior_Adin_selected.png` | [140,82,85,25] | [345,75,300,510] | .78/.15 | no |
| `rhianna_luciella`, `rhianna` | `R/rest_rank_menu_live2.png` | [397,203,140,27] | [345,75,300,510] | .85/.15 | no |
| `lisette` | `R/rest_rank_menu_live2.png` | [397,308,64,27] | [345,75,300,510] | .85/.15 | no |
| `wukong_selected` | `R/rest_wukong_selected_live.png` | [135,82,96,25] | [80,74,210,39] | .90/.055 | no — **unused** |
| `jenua_selected` | `Hr/thief_jenua_full_selected.png` | [125,82,117,25] | [80,75,225,40] | .90/.07 | no — **unused** |
| `shadow_rose_selected`, `rose_selected` | `Hr/knight_hero_selected_menu.png` | [125,82,117,25] | [80,75,225,40] | .90/.07 | unused |
| `destina_selected` | `Hr/soul_weaver_destina_full_selected.png` | [125,82,117,25] | [80,75,225,40] | .90/.07 | unused |
| `savior_adin_selected`, `adin_selected` | `Hr/thief_Savior_Adin_selected.png` | [125,82,117,25] | [80,75,225,40] | .90/.07 | unused |
| `rhianna_luciella_selected`, `rhianna_selected` | `Hr/thief_Rhianna and Luciella_selected.png` | [120,82,128,25] | [80,75,225,40] | .85/.10 | unused |
| `lisette_selected` | `Hr/soul_weaver_Lisette_selected.png` | [125,82,117,25] | [80,75,225,40] | .85/.10 | unused |
| `rank_result_mark` | `R/rank_result_event_live.png` | [893,220,21,24] | [710,205,320,50] | .88/.12 | no |
| `rank_result_arrow` | same | [837,217,26,24] | [710,205,320,50] | .85/.15 | no |
| `event_hero_rank_mark` | `R/rest_rank_menu_live.png` | [361,135,20,22] | [345,120,55,370] | .88/.15 | no |
| `event_hero_action_dim` | `R/event_hero_departure_local_live.png` | [938,628,300,64] | same | .90/.09 | 1 rect [18,6,264,52], FIXED |
| **Rest** (menu rows all use the 2-rect mask `[[18,14,294,70],[310,30,20,36]]` = caption + right-edge sparkle) | | | | | |
| `rest_static_left` | `R/rest_menu_local_live.png` | [250,235,90,65] | same | .90/.09 | no |
| `rest_static_roof` | same | [700,230,80,50] | same | .90/.09 | no |
| `detail_rest` | same | [905,148,330,94] | same | .90/.055 | 2 rects, FIXED |
| `rest_option_disabled` | `R/rest_completed_live.png` | [905,148,330,94] | same | .90/.09 | 2 rects, FIXED |
| `rest_option_2`, `rest_option_3`, `rest_option_4` | `R/rest_menu_local_live.png` | [905,258/368/478,330,94] | same | .90/.09 | 2 rects, FIXED |
| `rest_option_4_active` | `T/rest/recovery_active.png` | – | [905,478,330,94] | .90/.09 | 2 rects, ? |
| `rest_done` | `R/rest_completed_live.png` | [1170,172,43,42] | [1140,140,110,100] | .85/.12 | no |
| **Supply** | | | | | |
| `supply_chest_closed` | `R/supply_menu_local_live.png` | [590,515,120,35] | [575,505,155,60] | .90/.055 | no |
| `supply_chest_open` | `R/supply_done_live.png` | [590,515,120,35] | [575,505,155,60] | .90/.055 | no |
| `supply_menu_first` | `R/supply_menu_local_live.png` | [905,258,330,94] | same | .90/.09 | 2 rects, FIXED |
| `supply_first_disabled` | `R/supply_done_live.png` | [905,258,330,94] | same | .90/.09 | 2 rects, FIXED |
| `supply_option_disabled` | `R/supply_done_live.png` | [905,368,330,94] | same | .90/.09 | 2 rects, FIXED |
| `supply_loot` | `R/supply_menu_local_live.png` | [905,368,330,94] | same | .90/.055 | 2 rects, FIXED |
| `supply_menu_first_variant` | `T/supply/menu_first.png` | – | [905,258,330,94] | .90/.055 | 2 rects, ? |
| `supply_loot_variant` | `T/supply/loot_active.png` | – | [905,368,330,94] | .90/.055 | 2 rects, ? |
| `supply_done` | `X/Screenshot_2026.09.24_09.29.50.037.png` | [1174,396,40,42] | [1140,365,100,100] | .85/.12 | no |
| **Shop** | | | | | |
| `shop_frame` | `R/shop/shop_full.png` | [381,79,47,85] | [375,73,60,100] | .95/.04 | no |
| `shop_display_base` | same | [381,570,18,38] | [375,560,40,55] | .90/.06 | no |
| `shop_exit` | same | [1057,646,60,27] | [930,620,320,80] | .90/.06 | no (caption-like crop) |
| `shop_npc` | same | [70,194,180,133] | [0,120,350,250] | .90/.10 | no — **unused** |
| `shop_future_investment` | `T/shop/future_investment.png` | [0,0,164,174] | [380,80,780,520] | .90/.08 | no (item art) |
| `shop_future_investment_title` | same | [30,14,108,30] | [380,80,780,520] | .92/.10 | no (title crop) |
| `shop_purchase_done` | `R/shop/future_investment_purchased.png` | [445,290,80,29] | [380,80,780,520] | .90/.10 | no (caption-like crop) |
| `shop_purchase_dialog` | `R/shop/future_investment_confirm.png` | [580,138,125,37] | [560,125,165,62] | .90/.10 | no (caption-like crop) |
| `shop_investment_confirm_item` | same | [505,313,74,75] | [490,298,266,105] | .90/.10 | no (item art) |
| `shop_purchase_button` | same | [795,490,51,33] | [780,475,85,65] | .90/.10 | no (caption-like crop) |
| `shop_purchase_cancel` | same | [440,490,51,33] | [425,475,85,65] | .90/.10 | no (caption-like crop) |
| `shop_insufficient_notice` | `R/shop/shop_not_enough_message.png` | [474,650,336,27] | [440,632,400,65] | .90/.12 | no (caption-like crop) |
| **Loot** | | | | | |
| `loot_reroll` | `R/loot_cards_live.png` | [203,539,28,32] | [180,530,930,55] | .90/.06 | no |
| `loot_button` | `R/loot_selected_live.png` | [473,626,334,70] | [460,615,360,90] | .88/.08 | 1 rect [28,8,278,54], sliding |
| `loot_button_dim` | `R/loot_cards_live.png` | [473,626,334,70] | [460,615,360,90] | .90/.06 | 1 rect, sliding |
| `loot_selected_edge` | `R/loot_selected_live.png` | [185,285,27,119] | [175,275,920,145] | .90/.12 | no |
| **Event screens (generic)** | | | | | |
| `event_card_left` | `R/event_magic_circle_live.png` | [73,652,20,39] | [35,640,1210,65] | .86/.30 | no |
| `event_card_right` | same | [410,552,33,36] | [35,535,1210,165] | .82/.30 | no |
| `event_advance` | `R/event_magic_result_live.png` | [632,691,16,14] | [600,670,80,45] | .90/.10 | no |
| `event_intro_panel` | `R/event_intro_issue17.png` | [620,433,40,15] | [612,429,56,23] | .94/.10 | no |
| `event_loot_close` | `R/event_loot_popup_local_live.png` | [584,684,20,20] | [550,665,180,50] | .92/.07 | no |
| `event_loot_consume_selected_slot` | `R/event_loot_consume_leaf_selected_live.png` | [849,510,28,28] | [650,500,490,110] | .90/.10 | no |
| `consume_confirm_active` | same | [472,636,336,68] | same | .90/.09 | 1 rect [32,8,272,48], FIXED |
| `consume_confirm_dim` | `R/event_loot_consume_leaf_live.png` | [472,636,336,68] | same | .90/.09 | 1 rect, FIXED |
| **Reward cards** | | | | | |
| `recruit_card_frame` | `R/event_recruit_reward_live.png` | [514,114,252,426] | same | .90/.09 | 1 rect [14,14,224,398] (frame only), FIXED |
| `recruit_title_legacy` | same | [595,458,95,40] | [575,445,135,65] | .90/.055 | no (caption-like crop) |
| `recruit_reward_title` | same | [535,454,212,55] | [525,445,232,75] | .90/.055 | 1 rect [18,8,176,38], sliding |
| `recruit_continue` | same | [473,615,334,75] | [460,605,360,95] | .90/.055 | 1 rect [28,8,278,58], sliding |
| `ticket_class_knight`, `_warrior`, `_thief`, `_soul_weaver` | `Hr/Screenshot_2026.09.24_10.44.15.754.png` | [180/460/1020/740,180,80,80] | [585,145,115,110] | .90/.15 | no; `match_scales` .9, .95, 1, 1.05 (shape-only) |
| `ticket_class_ranger` | `R/event_recruit_reward_live.png` | [600,160,80,80] | [585,145,115,110] | .90/.15 | scales .9–1.05 |
| `ticket_class_mage` | `T/recruitment/mage_filter_symbol.png` | – | [585,145,115,110] | .90/.15 | scales 2.25, 2.375, 2.5, 2.625 |
| `ticket_class_all` | `T/recruitment/all_ticket_symbol.png` (64x64) | – | [585,145,115,110] | .90/.09 | scales .95, 1, 1.05 |
| `event_rank_reward_icon` | `R/event_rank_reward_live.png` | [610,160,70,76] | [590,145,110,105] | .92/.055 | no |
| `event_rank_reward_button` | same | [535,454,210,54] | same | .90/.055 | 1 rect [18,8,174,38], FIXED |
| `event_reward_continue` | same | [475,614,330,77] | same | .90/.055 | 1 rect [28,14,274,48], FIXED |
| **Summary** | | | | | |
| `expedition_summary` | `R/expedition_summary_live.png` | [732,150,80,94] | [724,142,96,110] | .90/.12 | no |
| `summary_nodes_icon` | same | [530,156,80,80] | [522,148,96,96] | .90/.12 | no |
| `summary_fragments_icon` | same | [933,158,68,72] | [925,150,84,88] | .90/.12 | no |
| `summary_loot_icon` | same | [1130,156,80,80] | [1122,148,96,96] | .90/.12 | no |
| `summary_close` | same | [596,685,15,15] | [570,670,170,45] | .85/.18 | no |

"caption-like crop" = a small crop taken from a Korean-client screenshot at a button/label position; the audit did not open the image, so whether it contains localised text is inferred from size and source, not verified.

### 8.3 Event registry markers (98 markers)

The 42 events and their `state_marker`, `choice_marker`, `result_marker` names, crops, regions and thresholds are in the table of section 5.2 (none has an `exclude` mask). Markers of events 1–32 lie between `node_layout.json:1762` and `:3296` (interleaved with other screen markers), events 33–41 at `:3337-3643`, event 42 (`rusted_bars`) at `:3796-3829`; the events list itself is `:4187-5633`.

### 8.4 Registries loaded by directory glob (no JSON entry)

| Registry | Files | Use |
|---|---|---|
| `T/blocked_choices/*.png` | `dont_select_1.png`, `dont_select_2.png`, `dont_select_3.png`; icon-only crops `[53,7,75,74]`, `[69,5,89,88]`, `[40,6,81,65]` (`blocked_choice_crops`, `node_layout.json:5706-5724`) | `forbidden()` scan, thr .88 / err .18 |
| `T/classes/class_*.png` | `class_knight.png`, `class_soul_weaver.png`, `class_thief.png`, `class_warrior.png` (`rank_chevron.png` is ignored by the glob) | rank-menu rows, event hero rows; plain `TM_CCOEFF_NORMED` ≥ .80, no colour gate |
| `Ht/themes/select_supply_1.png` (76x88), `select_supply_2.png` | theme card before / after selection | `ThemeSelectionDetector` |

### 8.5 Recruitment templates (`recruitment_layout.json:27-737`; `file` relative to `images/chaos/hero_selection/`; no region = full screen)

| Marker(s) | File | Crop | Region | thr/err | Mask / rule |
|---|---|---|---|---|---|
| `start` | `t/themes/start_chaos_button.png` | – | [900,600,380,120] | .90/.09 | no |
| `start_frame` | `t/controls/entry_action.png` | – | [900,600,380,120] | .90/.09 | 1 rect [30,8,276,56], ? |
| `entry_symbol` | `t/controls/entry_symbol.png` | – | [950,480,90,80] | .90/.09 | no |
| `unlock` | `t/themes/new_supply_open.png` | – | full | .90/.09 | no |
| `confirm_theme` | `t/controls/exploration_action.png` (300x64) | – | [900,600,380,120] | .90/.09 | 1 rect [18,6,264,52], sliding |
| `knight`, `warrior`, `soul_weaver`, `thief` (class anchors) | `r/Screenshot_2026.09.24_10.44.15.754.png` | [180/460/740/1020,180,80,80] | [80/360/640/920,120,280,180] | .90/.09 | no |
| `knight_header`, `warrior_header`, `soul_weaver_header`, `thief_header` | `t/classes/<class>_list_icon.png` | – | [345,80,935,515] | .90/.09 | role-icon rule (best peak; area under the filter panel ignored) |
| `recruit_card` | `r/Screenshot_2026.09.24_10.44.15.754.png` | [112,490,216,48] | sub-region supplied by `class_button` | .90/.09 | 1 rect [22,7,172,34] |
| `filter` | `t/controls/filter_symbol.png` (21x18) | – | [665,0,175,65] | .90/.09 | no |
| `filter_panel` | `t/controls/filter_panel_frame.png` (870x335) | – | [65,65,870,335] | .90/.09 | 1 rect [12,12,846,311] (border only), FIXED; additionally needs ≥3 element symbols in `filter_element_row` [495,110,345,60] |
| `dark_1`, `dark_2`, `fire_1`, `fire_2`, `forest_1`, `forest_2`, `light_1`, `light_2`, `ice_2` | `t/controls/<name>.png` | – | full | .90/.06 | no (`ice_1.png` exists but has no marker) |
| `filter_element_label` | `r/filter_element_label.png` | – | [415,75,90,50] | .90/.09 | never loaded (text label) |
| `rose` (+ alternate `t/controls/rose_english.png`) | `t/controls/rose_portrait.png` | – | [330,70,950,535] | .90/.09 | portrait rule |
| `wukong` | `t/heroes/warrier_wukong.png` | [48,0,84,45] | [330,70,950,535] | .90/.09 | portrait rule |
| `destina` (+ alternate `t/heroes/soul_weaver_destina_skin.png`) | `t/heroes/soul_Weaver_destina.png` | – | [330,70,950,535] | .90/.09 | portrait rule |
| `lisette` | `t/heroes/soul_Weaver_Lisette.png` | – | [330,70,950,535] | .90/.09 | portrait rule |
| `jenua` | `t/heroes/thief_Jenua.png` | – | [330,70,950,535] | .90/.09 | portrait rule |
| `savior_adin` | `t/heroes/thief_Savior_Adin.png` | – | [330,70,950,535] | .90/.09 | portrait rule |
| `rhianna_luciella` | `t/heroes/thief_Rhianna and Luciella.png` | – | [330,70,950,535] | .90/.09 | portrait rule |
| `ras` | `t/heroes/knight_ras.png` | – | [330,70,950,535] | .90/.09 | portrait rule |
| `arowell` | `t/heroes/Arowell.png` | – | [330,70,950,535] | .90/.09 | portrait rule |
| `<hero>_selected` (9) | `r/` screenshots | name-plate crops at y=82, h=25 | [100/105,72,160–175,40/45] | .85/.10, .90/.07 or .90/.09 | loaded for chosen heroes and fallbacks, **never used** |
| `<hero>_completed` (9, e.g. `completed_rose`, `wukong_completed`) | `r/` screenshots | name crops | [140–985,458,160–170,50] | .75/.15 or .90/.09 | loaded, **never used** |
| `knight_completed_icon` | `r/knight_select_finish.png` | [300,505,28,28] | [268,493,76,52] | .90/.09 | no |
| `warrior_completed_icon` | `r/warrior_wukong_recruited_live.png` | [580,505,28,28] | [548,493,76,52] | .90/.09 | no |
| `soul_weaver_completed_icon` | `r/soul_weaver_destina_recruited_live.png` | [860,505,28,28] | [828,493,76,52] | .90/.09 | no |
| `thief_completed_icon` | `r/thief_jenua_recruited_live.png` | [1140,505,28,28] | [1108,493,76,52] | .90/.09 | no |
| `recruit_active` | `t/controls/exploration_action.png` | – | [930,615,320,90] | .90/.055 | 1 rect, sliding |
| `completed` | `r/knight_select_finish.png` | [170,430,104,25] | [150,418,150,48] | .90/.09 | no (legacy one-hero observer only) |

Only markers in `needed` (`observer.py:37-49`) are loaded: the ten base names, the `*_2`/`*_1` element icons, and anchor/header/completed icon/portrait/selected/completed name/`<element>_1` of the four chosen heroes and their fallbacks.

### 8.6 Directory layout of `images/chaos/` (345 PNG + `.gitkeep` placeholders + 1 zip)

| Directory | PNG files | Referenced at runtime |
|---|---|---|
| `hero_selection/raw` | 39 | 17 |
| `hero_selection/templates/classes` | 4 | 4 |
| `hero_selection/templates/controls` | 22 | 19 |
| `hero_selection/templates/heroes` | 12 | 8 |
| `hero_selection/templates/states` | 0 | 0 |
| `hero_selection/templates/themes` | 6 | 4 |
| `node_progression/raw` | 116 | 78 |
| `node_progression/raw/battle` | 12 | 7 |
| `node_progression/raw/shop` | 8 | 4 |
| `node_progression/raw/story` | 4 | 1 |
| `node_progression/templates/battle` | 4 | 3 |
| `node_progression/templates/blocked_choices` | 3 | 3 |
| `node_progression/templates/classes` | 5 | 4 |
| `node_progression/templates/controls` | 0 | 0 |
| `node_progression/templates/nodes` | 8 | 8 |
| `node_progression/templates/recruitment` | 2 | 2 |
| `node_progression/templates/rest` | 1 | 1 |
| `node_progression/templates/shop` | 1 | 1 |
| `node_progression/templates/states` | 0 | 0 |
| `node_progression/templates/story` | 3 | 0 |
| `node_progression/templates/supply` | 2 | 2 |
| `raw` | 93 (+ `Screenshot_2026.09.24_10.44.15.754.zip`) | 6 |
| **total** | **345** | **172** |

"Referenced at runtime" = files named by the two layouts + the globbed registries of section 8.4 (same set that `build_support/release_assets.py:26-57` ships). The `raw/` folders hold full gameplay screenshots from the Korean and English clients (`*_live.png`, `Screenshot_*`, `*_issueNN.png`) that the markers are cropped from; the 173 unreferenced PNGs are read directly by tests (for example `map_after_rest_live.png`, `entry_after_defeat_live.png`, `expedition_clear_summary_live.png`) or are development captures.

---

## 9. Timing and retry constants

| Constant | Value | Where | Meaning |
|---|---|---|---|
| `timeout_seconds` | 30 | `node_layout.json:6`, `recruitment_layout.json:6` | one `_wait` window |
| `poll_seconds` | 0.5 (node stage) / 0.3 (recruitment) | `:7` in both files | delay between polls and after every tap |
| `stable_frames` | 2 | `:8` | identical consecutive observations required before a value is accepted |
| `recognition_attempts` | 3 | `node_layout.json:5660` | capture retries, `_wait` retries, pre-tap re-checks, event-result and skip-confirm re-checks |
| `recognition_retry_seconds` | 1 | `node_layout.json:5661` | pause between capture retries and `_wait` retries |
| `filter_settle_seconds` | 1 (code default, not in JSON) | `bot.py:213` | wait after filter / element taps |
| filter configuration attempts | 3 | `bot.py:216` | then `RecognitionTimeout` |
| recruitment confirm | 3 s spacing, ≤2 re-taps | `bot.py:290, 305-309` | |
| `_return_to_cards` | ≤6 back taps, `poll_seconds` apart | `bot.py:419-425` | |
| `_wait_recruit_action` | 30 s window, `max_disabled_checks = 3` | `bot.py:432-438` | |
| hero list scroll | 8 forward + 16 backward swipes, 350 ms, settle 0.5 s; each swipe restarts a 30 s window; "missing" after ≥ max(3, `stable_frames`) polls | `recruitment_layout.json:863-875`, `bot.py:502, 513-536` | |
| `battle_timeout_seconds` | 300 | `node_layout.json:10` | maximum battle wait |
| `battle_stall_seconds` | 90 | `:11` | no progress → `RuntimeError` |
| `initial_stall_seconds` | 12 | `:9` | idle time before the single auto-battle tap |
| `progress_difference` | 8 | `:12` | mean absolute frame difference that counts as progress |
| battle poll / progress hits | 2 s / 2 | `exploration.py:531, 513` | |
| `story_retry_seconds` | 3 (code default, not in JSON) | `exploration.py:450, 454` | story popup re-tap spacing |
| `_dismiss_popup` | ≤2 re-taps, 3 s spacing, 3 stale re-checks | `exploration.py:377, 393, 419-421` | |
| `_settle_reward_popups` | 3 popups | `exploration.py:459` | |
| supply loot entry | 3 rounds, 3 s, ≤2 re-taps | `exploration.py:672-699` | |
| supply cancel wait | 0.5 s | `exploration.py:648` | |
| event choice re-checks | 3 attempts, 1 s | `exploration.py:1078-1081` | |
| `event_timeout_seconds` | 1200 (code default) | `event_flow.py:21` | whole event node |
| `event_max_steps` | 100 (code default) | `event_flow.py:22` | handler dispatches per event node |
| `event_same_page_limit` | 6 (code default) | `event_flow.py:45` | same state + page signature |
| `_select_node` re-capture | 0.2 s, 10 px tolerance | `exploration.py:1379-1383` | |
| unknown-event reports | ≤12 per run | `exploration.py:208` | |
| evidence ring | 12 recent + 8 transition frames, ≥1 s sampling | `debug.py:21-42` | |
| debug recorder | 2 MB x 2 backups; ≤12 failure dumps | `debug.py:75-76, 99` | |
| GUI stats refresh | 500 ms | `gui.py:1989, 2126` | |

Recognition-side constants that live in code, not JSON: peak cap 100 per search (`node_observer.py:106`); class-icon row score ≥ .80 (138, 878); `forbidden` scales 1/.85/.9/.8/1.1 and shop scale `64/max(h,w)` in `[380,80,780,520]` (607-609); loot-consume thumbnail scales .5/.6/.7 in `[650,145,490,325]` (752-755); slot icon scales .8–1.2 at thr .80/err .20 (766-769); level-up frame scales 1/.95/1.05/.9/1.1 (582); active-vs-dim margin .02 (216, 796); outline score .93 and corner .8 (`noncombat.py:44, 54`); menu active error ≤ .08 with margin .008 (`noncombat.py:88`); theme .90/.06/.04 (`theme_selection.py:28-29`).

---

## 10. Stop / pause / error handling, and currency

### 10.1 Stop

- GUI `_stop_bot` (`gui.py:2155-2172`) → `ExplorationBot.set_user_action('stop')` (`exploration.py:1547-1555`) → `stop_event.set()` on the active bot **and** the pause request is cleared. Both stage bots share one `threading.Event` (1533, 1573, 1646, 1670), so it survives pause-restarts and new rounds. `request_stop_for_close` (app close) does the same (`gui.py:2206-2211`).
- The event is polled at every capture, before and after every tap, inside every `_wait` poll (through `stop_event.wait(poll)`) and at every event-flow step; when set, `_check_stop` raises `_Stopped` (`bot.py:57-59`). No tap is ever sent after the check that precedes it.
- Handling: `NodeProgressionBot.run` → `status='stopped'`, `reason='사용자 중지'` (`exploration.py:1507-1508`); recruitment → same (`bot.py:343-344`); the facade repeats it for anything escaping (1683-1686). No navigation, no "back" tap, nothing is closed: **the screen is left exactly as it was**, which can be an open dialog (purchase confirmation, story-skip confirmation, reward card).
- On the next start such leftovers are handled as follows: an open `shop_purchase_confirm` is cancelled (`exploration.py:748-750`); a story-skip confirmation is refused (`_story`, 434-435 → run `failed`); a textless confirm/cancel pair in an event is cancelled (`_handle_event_confirm`), outside an event it fails the run (1503); an `unclaimed_reward` outside an event is confirmed (leave without loot, 1495-1501).

### 10.2 Pause / resume

- `_pause_bot` (`gui.py:2128-2134`) → `pause_control.pause()` (sets `requested`). `paused` = `acknowledged` is set; `pause_requested` = `requested` is set (`exploration.py:1557-1563`); the GUI shows `pausing` / `paused` statuses (`exploration.py:1594-1597`).
- The worker notices at its next `_check_stop`: sets `acknowledged`, then blocks in a loop of `stop_event.wait(.05)` while `requested` stays set (`bot.py:60-71`). While blocked no capture or input happens; a stop during the pause wakes it and raises `_Stopped`.
- `_resume_bot` (`gui.py:2140-2148`, only when `paused`) → `requested.clear()` → the worker raises `ResumeExploration` (a `BaseException`, so stage-level `except Exception` cannot swallow it) → `ExplorationBot._run` catches it and calls `_restart_after_pause` (`exploration.py:1620-1622, 1565-1585`): both stage bots are rebuilt (all handler-local coordinates, pending-confirmation flags and timers are dropped), `clicks`, `nodes`, `auto_verified`, `outcome` and the auto-tap flag are copied, the event context is kept and `_event_intro_pending` is re-armed, and the next entry scan uses the context-aware classifier. Stats that are not copied (`shop_purchases`, `event_hero_actions`, `summary_boss_count`) are lost.
- The user is expected to return to the exploration screen before resuming (GUI hint, `gui.py:1178`).

### 10.3 Error handling and diagnostics written to disk

| Situation | Status | Files written (all under `runtime_dir` = `logs/<session_id>/`, `gui.py:232`) |
|---|---|---|
| any exception in a stage | `failed` | node stage: `chaos_recruitment_*/failure.png` + `failure.json` (screen, classify results, every marker's best score — `exploration.py:147-205`); recruitment: `NN_failed.png` (`bot.py:83-89`) |
| recognition timeout (3rd attempt) | `failed` | `recognition_timeout.png` + `.json` (`exploration.py:118`) |
| opt-in `save_unknown_events` | — | `unknown_events/<ts>_<ns>/NN_choices|selected|result|dialogue|failed.png` + `.json`, ≤12 (`exploration.py:207-219`) |
| opt-in `debug_mode` | — | `chaos_recruitment_*/debug/recognition.jsonl` (rotating) and `failure_NN.png/.json` (`debug.py:71-140`) |
| opt-in `diagnostic_capture` | — | `chaos_recruitment_*/current.png` every capture and `NN_<label>.png` copies (`exploration.py:100-101, 129`) |
| always (recruitment stage) | — | `current.png` per capture and `NN_observed|before_input|completed|failed.png` per accepted step (`bot.py:73-89`) |
| GUI after the run | `failed`, or `stopped` with another reason than user stop | `logs/report/<ts>_<session>_<id>/screen.png` + frame history (`gui.py:1995-1998`, `failure_report.py:17-77`) |

Failures are logged with `logger.exception`; the error text (Korean) becomes `stats['reason']` and is shown in the GUI.

### 10.4 The only currency spend: "미래 투자" (Future Investment) in the shop

Only when `buy_future_investment` is on (GUI default on). `_purchase_future_investment` (`exploration.py:766-850`) and `shop_investment_offer` (`node_observer.py:1107-1131`):

1. **Offer**: the screen must be a shop; skip if the "not enough" notice is up, if the item art (`shop_future_investment`) is absent (a dimmed card is re-located from its title crop), if the "purchased" mark (`shop_purchase_done`) is in the card, if any blocked icon lies in the card, if the price is drawn in red, or if OCR gives `price <= 0` or `price > balance`. Price and balance are read by OCR (section 7). Otherwise `('buy', price, balance, x, y, button)`; the button is `button_offset` [6,185,150,45] from the card origin.
2. Re-capture must give the same offer (`RecognitionTimeout('미래 투자 선택 직전 상품 또는 재화 변경')`), and the balance digits must be visible (`RecognitionTimeout('구매 전 파편 숫자 표시 미확인 — 구매 입력 없이 중지')`).
3. Tap the product. Wait for the confirmation dialog (`shop_purchase_confirm`) or the "not enough" notice (→ return, no purchase).
4. **Confirmation checks** (`confirm`, 787-797): dialog still open; the item icon `shop_investment_confirm_item` present; no blocked icon inside the item area; price not red; OCR price **equal** to the shop price; purchase button found. Any mismatch → tap `shop_purchase_cancel`.

```python
if not self.observer.find(screen, 'shop_investment_confirm_item'): return ('cancel', '미래 투자 아이콘 미확인')
for _, (bx,by,bw,bh) in self.observer.forbidden(screen):
    if 300 <= by+bh/2 <= 415 and 480 <= bx+bw/2 <= 800: return ('cancel', '금지 상품 감지')
cfg = self.observer.config['shop_purchase']
if self.observer.shop_price_unaffordable(screen, cfg['confirm_price_region']): return ('cancel', '구매 금액 재화 부족')
actual_price = self.observer.shop_number(screen, cfg['confirm_price_region'])
if actual_price != price: return ('cancel', f'구매 금액 변경: {price} → {actual_price}')
button = self.observer.find(screen, 'shop_purchase_button')
return ('confirm', *button) if button else None
```

5. One last fresh capture must show the same decision (`RecognitionTimeout('구매 확정 직전 화면 변경')`), then tap `shop_purchase_button` **once**.
6. **Verification** (810-850): reward popups are closed (≤4), then the shop must come back with either the "not enough" notice (purchase failed, return) or a balance-digit mask that **changed** from before (`≥ max(12, 10 %)` differing pixels) and then became **stable** (`≤ max(3, 3 %)`); only then `stats['shop_purchases'] += 1`. A timeout raises `RecognitionTimeout('미래 투자 구매 성공 여부 미확인: … — 구매 재입력 없이 중지')` — the purchase is never re-tapped. The log names the currency "파편" (fragments); the test fixtures show a price of 50 (`test_chaos_shop.py:24-26`). The price is never hard-coded.
7. No other purchase exists: loot reroll dice are only anchors and never tapped; hero recruitment consumes the run's class tickets; event choices are random and may have in-game consequences but no shop purchase.

`shop_purchases` lives on the per-round `NodeProgressionBot`, so it resets for every new round and after a pause-resume.

---

## 11. Stats and results

| Key | Written by | Values |
|---|---|---|
| `phase` | everywhere (`bot.py:92`, `exploration.py:93, 468, 524, 1427`, `event_flow.py:30`) | Korean step name (also used as the GUI status text; only a few are translated) |
| `status` | `bot.py:44, 324, 339-350`; `exploration.py:1375, 1424, 1441-1443, 1508-1510, 1656, 1631, 1679-1689` | `ready`, `running`, `completed`, `stopped`, `failed`, `round_cleared`, `round_failed`; GUI-only `paused`/`pausing` |
| `reason` | same places | free text |
| `clicks` | `bot.py:135` | successful taps |
| `recruited` | `bot.py:341, 369, 603` | finished class slots |
| `nodes` | `exploration.py:80`, +1 at 595, 608, 706, 711, 745, 762, 854, 1124, 1217, 1265, 1301, 1322, 1483; `event_flow.py:33` | completed nodes |
| `auto_verified` | `exploration.py:492, 515` | auto battle confirmed |
| `outcome` | `exploration.py:477, 482, 857, 869-872, 1269` | `defeat`, `victory`, `incomplete` |
| `event_step` | `event_flow.py:29` | |
| `event_hero_actions` | `exploration.py:1181` | |
| `shop_purchases` | `exploration.py:849` | verified purchases this round |
| `summary_boss_count` | `exploration.py:869` | 0–3 (OCR) |
| `cleared_rounds`, `failed_rounds`, `target_clears`, `attempt` | facade (`exploration.py:1598-1602, 1633-1639, 1659-1663, 1677-1681`) | |

`get_stats()` returns the **active** stage's dict plus the four facade keys; while paused the status/phase are replaced (`exploration.py:1587-1602`).

Terminal results of `ExplorationBot.run()` (each also carries `cleared_rounds`, `failed_rounds`, `target_clears`, `attempt`):

| status | When | reason |
|---|---|---|
| `completed` | `cleared_rounds >= target_clears` | `목표 완주 N회 달성` |
| `completed` | `max_nodes` reached (test knob) | `지정한 노드 검증 완료` |
| `stopped` | user stop | `사용자 중지` |
| `stopped` | unsupported node kind (data edit only) | `<label> 노드 내부 규칙 미구현 — 진입 전 중지` |
| `stopped` | `repeat_on_failure=False` after a failed round | `미완주 또는 패배 결과 처리 후 중지` |
| `stopped` | entry screen reached from a battle without a summary | `초기 화면 복귀 — 최종 클리어 정산 미확인` |
| `failed` | exception in a stage | exception text |

GUI after the run (`gui.py:1995-2027`): completion sound for `completed`, otherwise the stopped sound; a failure report is saved for `failed` and for `stopped` with a reason other than user stop.

---

## 12. Fixtures and tests worth reusing

`tests/fixtures/exploration/*.npz` (28 files; every array is `uint8 (720, 1280, 3)` = a BGR frame, except the two `legacy_theme_*` crops). 26 are English-client captures. All are loaded with `np.load(path, allow_pickle=False)` and read by name.

| File | Keys | What it shows | Asserted by |
|---|---|---|---|
| `english_battle_20261024.npz` | `entry`, `selected_hero`, `selected_filter`, `battle_detail`, `battle_setup`, `levelup`, `victory` | entry screen, hero selected, filter panel with the element selected, battle detail pane, battle setup, level-up popup, victory | `test_exploration_english_battle.py:27-97`: `classify` → `exploration_entry`, `battle_detail`, `battle_setup`, `levelup`, `victory`; `_element_state(selected_filter)[0]=='selected'`; `_recruit(selected_hero)` not None; `battle_start`/`start` unique to their screens; replay map→detail→setup→levelup→victory = 5 taps, `nodes==1` |
| `english_battle_all_ticket_20261025.npz` | `screen` | victory page with an "all classes" recruit ticket | `test_exploration_battle_loot.py:25, 68-122`: loot claimed before the hero ticket is skipped |
| `english_battle_background_20261025.npz` | `screen` | victory page, changed background | `test_exploration_battle_loot.py:23, 34-47`: `loot_reward == (668,506,212,55)`, no unresolved reward |
| `english_battle_loot_20261024.npz` | `screen`, `warning` | victory page with a loot reward; unclaimed-reward warning | `test_exploration_battle_loot.py:20-31, 190-233`: `classify=='victory'`, `loot_reward == (668,506,212,55)`; unknown reward stops before continue; warning recovers by cancel |
| `english_battle_rewards_20261026.npz` | `screen` | victory page with several reward cards | `test_exploration_battle_loot.py:27, 78-151`: rank reward needs only icon + pill |
| `english_entry_20261024.npz` | `theme_unselected`, `theme_selected`, `tickets`, `knight_list`, `party_complete`, `map`, `legacy_theme_1` (129x143), `legacy_theme_2` (117x147), `filter_open` | recruitment screens and the map | `test_exploration_english_anchors.py:28-150`: theme states; class buttons at x 112/392/672/952 (y 490, 216x48); `filter == (700,24,21,18)`; `enter == (938,628,300,64)` only on `party_complete`; resume taps `[(123,150,76,88), (938,628,300,64)]`; `classify(map)=='map'`, `choose_node(map)==('battle',(190,310,83,79))`; `filter_panel == (65,65,870,335)` needs the element symbols; filter sequence taps `[(700,24,21,18), dark_1]` |
| `english_event_choice_warning_20261025.npz` | `screen` | textless confirm/cancel right after an event choice | `test_exploration_event_choice_warning.py:35-119`: cancel (434,465,198,60), confirm (649,465,198,60); no modal borders; cancel then the other choice, never confirm |
| `english_event_result_20261025.npz` | `screen` | unregistered event result with an animated arrow | `test_exploration_event_result_animation.py:43-102`: `unknown_event_result`, no cards; arrow/background motion is not a new page; `test_exploration_pause.py:144` |
| `english_event_warning_20261025.npz` | `screen` | full event warning modal | `test_exploration_event_warning.py:34-100`: controls at y=465; `classify=='event_warning'`; cancel rejects the previous choice |
| `english_eye_intro_choices_20261026.npz` | `intro`, `choices` | narration panel, then a three-choice page | `test_exploration_eye_intro_choices.py:36-87`: `event_intro`; cards `[(78,556,362,131), (458,…), (838,…)]`, all three available |
| `english_loot_selection_20261025.npz` | `screen` | loot list, nothing selected | `test_exploration_loot_selection.py:34-86`: `classify=='loot'`, dim button only; composited selection authorizes `(473,626,334,70)` |
| `english_max_rank_result_20261025.npz` | `screen` | rank result at MAX | `test_exploration_rank_result_band.py:32-65`: recognised with OCR forbidden; marks + arrow suffice; variable spacing |
| `english_rank_result_20261025.npz` | `screen` | rank result page | `test_exploration_rank_result_symbols.py:35-99`: no OCR; closed once → map; missing mark → no close tap |
| `english_rank_reward_20261025.npz` | `screen` | event rank-up reward card | `test_exploration_rank_reward_frames.py:36-100`: `rank_reward`; both controls; localised text excluded |
| `english_recruit_ticket_20261024.npz` | `screen` | hero-recruitment reward (soul weaver) | `test_exploration_recruit_ticket.py:28-123`: `recruit_reward`, role `soul_weaver`, `recruit_continue == (473,615,334,75)` |
| `english_rest_active_recovery_20261025.npz` | `screen` | rest menu, 4th option active | `test_exploration_rest_menu.py:33-145`: `detail_rest == (905,148,330,94)`, `rest_option_4 == (905,478,330,94)` |
| `english_rest_detail_20261024.npz` | `screen` | rest detail pane | `test_exploration_detail_icons.py:26-123`: `rest_detail`, `enter_node == (939,629,300,64)` |
| `english_rest_menu_20261024.npz` | `screen` | rest menu | `test_exploration_rest_menu.py:28-127`: `classify=='rest'`, `leave == (938,628,300,64)` |
| `english_shop_detail_20261025.npz` | `screen` | shop detail pane | `test_exploration_detail_icons.py:23, 51-57`; `test_exploration_node_transition.py:22-40` |
| `english_shop_live_20261025.npz` | `screen` | shop interior | `test_exploration_node_transition.py:20-116`: resumes without recruitment; the "book" is a forbidden item; `test_exploration_noncombat_coordinates.py:136-194` |
| `english_summary_20261025.npz` | `screen` | expedition summary, 3 bosses | `test_exploration_english_summary.py:23-76`: `summary_boss_count == 3`; icons and close required; final boss exits battle and counts the clear |
| `english_supply_background_20261025.npz` | `screen` | supply node, different background | `test_exploration_supply_menu.py:23-116` |
| `english_supply_geometry_20261025.npz` | `screen` | supply node that only the geometry fallback recognises | `test_exploration_noncombat_coordinates.py:21-257`: `classify is None`; with a verified node → `supply`, `supply_loot == (905,368,330,94)` |
| `english_supply_menu_20261024.npz` | `screen` | supply menu | `test_exploration_supply_menu.py:21-116`: `supply_loot == (905,368,330,94)`, `leave == (938,628,300,64)` |
| `english_two_consume_slots_20261027.npz` | `screen`, `partial`, `full`, `reward`, `result` | loot-consume popup with two empty slots and seven items; one filled; both filled; reward popup; result | `test_exploration_multi_consume.py:53-214`: pluses `[(846,557), (946,557)]`; chain back to map |
| `english_wukong_list_20261025.npz` | `screen` | English hero list with Wukong | `test_exploration_wukong_crop.py:21-50`: `wukong == (879,191,84,45)` |
| `story_issue30_20261110.npz` | `levelup` | level-up popup appearing at the final skip-confirm check | `test_chaos_story_skip_confirm.py:27, 94-115` |
| `story_issue31_20261110.npz` | `bright_story`, `autoplay_story`, `victory` | bright story page, auto-play story page, victory | `test_chaos_story_skip_confirm.py:208-221`: both classify `story`, skip found, two taps to victory |

The other two `.npz` in `tests/fixtures/` (`penguin/`, `shop_purchase/`) belong to other features. Pure-logic tests worth porting as behaviour specs (no fixture): `test_chaos_clear_repeat.py` (round accounting), `test_chaos_popup_close.py` (popup retry rules), `test_chaos_event_flow.py` (same-page loop), `test_exploration_pause.py`, `test_chaos_shop.py` (purchase rules), `test_chaos_filter_retry.py`, `test_chaos_recruit_retry.py`, and the rank-priority tests in `test_chaos_nodes.py:202-233`.

---

## 13. Port hazards

**OpenCV-specific behaviour**
- Masked template matching is OpenCV-defined: `cv2.matchTemplate(..., TM_CCOEFF_NORMED, mask=)` and masked `TM_SQDIFF` (`image_matcher.py:120-122`), plus `TM_CCORR` for the menu outline (`noncombat.py:43`). Scores are not identical across libraries; thresholds were tuned against OpenCV 4.8.1.78 (`requirements.txt`).
- Multi-channel `TM_CCOEFF_NORMED` on BGR (not grey) for most markers; grey only with `shape_only=True`.
- HSV uses OpenCV ranges (H 0–179): gold `10–40`, violet `105–135`, red `≤10 or ≥170`.
- Contour and morphology APIs: `cv2.findContours` (two retrieval modes), `cv2.boundingRect`, `cv2.adaptiveThreshold`, `cv2.connectedComponentsWithStats`, `cv2.dilate`, `cv2.Canny`, `cv2.resize` with default bilinear and with `INTER_AREA` (the page signature resizes a 0/1 mask to 282x58 — a non-integer factor; only self-consistency matters).
- `cv2.minMaxLoc` tie-breaking (first maximum) affects "unique peak" checks.
- `np.percentile(..., 99)` (linear interpolation) decides whether an event card is enabled.

**Exact pixel geometry at 1280x720**
- Every region, offset and fixed tap point is absolute; `validate_screen` rejects any other size (`node_observer.py:91-93`, `observer.py:78-82`); taps outside 1280x720 raise (`bot.py:129-130`). A different resolution or DPI scaling needs a full re-calibration, not a scale factor.
- Hit areas are tight: arrow-to-icon link ±22 px, 0 < dy < 45; paired buttons 215 ± 4 px; crest/ornament offsets ±4 px; menu rows 110 px apart; theme card centres within 20 px.

**Input-history flags (security-relevant global state on the bot instance)**
- `_story_skip_confirmation_pending`, `_shop_exit_confirmation_pending`, `_supply_exit_confirmation_pending`, `_recruit_skip_confirmation_pending`, `_event_intro_pending`, `_verified_noncombat_node`, `event_context`, `pending_event_id`, `rejected_event_choices`, `_last_event_choice_bounds`, `auto_verified`, `auto_tapped`, `_selection_target`. The textless confirm/cancel pair is recognised without context (section 3.4); only these flags make **Confirm** actionable, and only right after the bot's own input. A port must replicate the arming/clearing order (each is cleared in `finally` or on the next accepted state), otherwise the bot can confirm unknown dialogs.
- `_classify` is order-sensitive: the verified node can veto a different non-combat classification and the geometry fallback only runs when `classify` is `None`.

**Threads and cancellation**
- The bot runs in a daemon thread (`gui.py:1984`); Tk is touched only through `root.after`. Stop is a shared `threading.Event`; pause is a two-event handshake with a 50 ms poll; resume unwinds with a `BaseException` subclass that must bypass ordinary error handlers and rebuild the stage objects.

**Non-determinism**
- `random.choice` (unseeded) for event choices and event hero selection; wall-clock deadlines via `time.monotonic`; ADB capture latency shapes every timeout.

**File writes and paths**
- Recruitment writes a PNG per poll and a copy per step; failure diagnostics, opt-in reports and debug logs are written under the CWD-relative `logs/<session_id>/`. Non-ASCII-safe I/O is done with `np.fromfile` / `ndarray.tofile` / `cv2.imencode` rather than `cv2.imread` (Windows Korean paths). Temp dirs `chaos_recruitment_*` are never removed by `src/`.

**Windows / packaging assumptions**
- Preset path from `%LOCALAPPDATA%` (`gui.py:1219`); fonts `맑은 고딕`; `winsound`; bundled `adb.exe`; the release ships only the 172 referenced images plus both JSON layouts (`EAB.spec:24-33`, `build_support/release_assets.py`).
- OCR: `rapidocr-onnxruntime==1.4.4` created with default arguments (`node_observer.py:1099, 1160, 1174`); no code references the packaged `assets/ocr/korean_PP-OCRv4_rec_mobile.onnx` although it is shipped and its README says it is "loaded lazily only for unknown-event text mode" — that mode no longer exists. **Unclear** which recognition model the shipped build actually loads for the three digit readers; verify in the target environment before trusting the digit confidences (.65 / .9 / .95) and the `MAX`/`최대` tokens.

**Language dependence**
- Game-screen recognition is deliberately language-neutral (icons, frames, geometry; captions masked). Remaining risks: caption-like crops listed in section 8 (`continue`, `shop_exit`, `shop_purchase_*`, `shop_insufficient_notice`, `shop_purchase_done`, `unclaimed_dialog`, `recruit_title_legacy`, `shop_future_investment_title`, the event registry crops of section 5.2); the hero name plates are only a fallback path; `최대` in `read_rank_digit` presumes a Korean-capable OCR model. Whether the purchase flow works on the English client is **unclear** (no English shop-purchase fixture; the only English shop fixture tests the blocked "book" item).
- Bot-internal strings (phases, reasons, log lines) are Korean and double as GUI status text; `src/i18n.py` translates only some of them, and the GUI reads comboboxes by index for that reason.

**Behaviour that looks like a bug or dead code (port as-is or decide deliberately)**
- `event_choice` / `event_effect_priority` / per-event "reviewed choices" are unused by the bot; the GUI sentence "등록된 이벤트는 기존 규칙 우선" is inaccurate.
- `hero_departure` state is never produced; `node_detail` always fails the run.
- Unused templates/keys: `detail_symbol`, `shop_npc`, `story_replay`, nine `*_selected` node markers, recruitment `*_selected` / `*_completed`, `filter_element_label`, JSON `event_advance_bounds`.
- A party at MAX rank everywhere makes a rest node fail the run (section 6.3).
- `repeat_on_failure` is always on and attempts are unbounded; `buy_future_investment` defaults differ between GUI (`True`) and constructors (`False`).
- An `unclaimed_reward` dialog found outside an event context is confirmed (loot forfeited) — `exploration.py:1495-1501`.

---

## Addendum — v1.7.9 (read 2026-12-13 for v0.3.10 of this port)

EAB `1964e4c` (v1.7.9), its issue 33: a run stopped at the battle setup screen. The screen was told by `battle_start`, with
`setup_symbol` [130,630,85,75] as the fallback — and `setup_symbol` is the party-order icon, which goes dark in the imprint
layout, so neither matched. In v1.7.9 the fallback reads two static icons instead, both required:

| marker | file | region | thr / err |
|---|---|---|---|
| `setup_manage_symbol` | `Ht/controls/setup_manage_symbol.png` | [42,616,66,56] | .90/.055 |
| `setup_cp_symbol` | `Ht/controls/setup_cp_symbol.png` | [208,618,48,48] | .90/.055 |

When both are found, `battle_start` resolves to `action_frame` as before. `setup_symbol` is gone from the layout, and with
it from `exploration_templates.npz` and `image/exploration/` (239 markers and 59 as v1.7.8 had, one marker replaced by two:
350 entries in the archive, 309 PNGs). `maa/node_perception.py` has the same rule; the screen of the issue is
`tests/maaengine/fixtures/exploration/english_battle_setup_issue33_20261210.npz` (EAB's fixture). Everything else in
`node_layout.json` and `recruitment_layout.json` is v1.7.8's.
