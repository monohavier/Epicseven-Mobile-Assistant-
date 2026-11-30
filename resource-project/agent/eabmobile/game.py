"""Find the Epic Seven package on the device. Standard library only."""
import subprocess
from typing import Optional

# The Google Play package first; any other installed package that looks like Epic Seven is accepted too,
# because the ONE store and Galaxy Store builds use different names.
PREFERRED_GAME_PACKAGES = ('com.stove.epic7.google',)
GAME_PACKAGE_HINTS = ('epic7', 'epicseven')
GAME_NODES = ('LaunchEpicSeven', 'SecretShopLaunch', 'PenguinLaunch', 'ExplorationLaunch', 'ExplorationV2Launch')


def installed_game_package(list_output: str) -> Optional[str]:
    """`pm list packages` 의 출력에서 에픽세븐 패키지 하나를 고른다. 확실하지 않으면 None (기본 패키지 유지)."""
    installed = {line.split(':', 1)[1].strip() for line in list_output.splitlines() if line.startswith('package:')}
    for package in PREFERRED_GAME_PACKAGES:
        if package in installed:
            return package
    candidates = sorted(package for package in installed
                        if any(hint in package.lower() for hint in GAME_PACKAGE_HINTS))
    return candidates[0] if len(candidates) == 1 else None


def _installed_packages() -> str:
    """에이전트 프로세스는 권한 프로세스의 자식이라 pm 을 직접 실행할 수 있다. 실패하면 빈 문자열."""
    try:
        return subprocess.run(['/system/bin/pm', 'list', 'packages'], capture_output=True, text=True,
                              timeout=20).stdout
    except (OSError, ValueError, subprocess.SubprocessError):
        return ''
