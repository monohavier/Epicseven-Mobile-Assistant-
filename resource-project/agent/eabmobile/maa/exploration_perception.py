"""What the exploration port sees on a screen: EAB's NodeObserver, RecruitmentObserver and menu geometry on the
port's matching core (design 15.3). Nothing here sends input or reads the clock.

  NodePerception           EAB src/chaos/node_observer.py      (node_perception.py)
  RecruitmentPerception    EAB src/chaos/observer.py           (recruitment_perception.py)
  ThemeSelection, ThemeObservation                              EAB src/chaos/theme_selection.py
  menu_bounds, menu_stack, active_menu                          EAB src/chaos/noncombat.py (noncombat.py)
  RecognitionPending        EAB src/chaos/errors.py
"""
from ..exploration.errors import RecognitionPending  # noqa: F401 - the port's error of an unresolved observation
from .node_perception import NodePerception  # noqa: F401
from .noncombat import active_menu, menu_bounds, menu_outline, menu_stack  # noqa: F401
from .recruitment_perception import RecruitmentPerception, ThemeObservation, ThemeSelection  # noqa: F401
