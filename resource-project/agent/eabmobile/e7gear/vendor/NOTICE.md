# e7gear 판별 엔진

이 폴더의 `web_api.py`와 `app/`는 **e7gear**(https://e7gear.github.io/, 저장소 `E7gear/e7gear.github.io`, 만든이 Jaeones)의
장비 판별 엔진이다. 에픽세븐 어시스턴트가 사이트의 "보유 장비 일괄 판별"을 앱 안에서 하게 한다.

- 가져온 것: 사이트의 `engine-bundle.json` — 배치 `fcbf1da25972b9a5f0dae94ee863834c51fdb17a`(2026-12-13 04:06 UTC), 묶음 sha256 `1f98a0208ec8bd8fd2013d5f33f8f4451f19c9c0758b0a9db6baf3ae12985074`.
- **코드는 한 글자도 바꾸지 않았다.** 파일마다의 sha256은 `provenance.json`에 있고 시험이 대조한다.
- 자료 11파일 가운데 `app/data/meta_targets.json`만 엔진이 읽는 칸으로 줄였다(59,937,217바이트 → 19,466,150바이트; 결과가 같음을 원본 엔진과 대조했다). 나머지는 그대로다.
- **허락**: 만든이의 허락이다. 이 프로젝트의 소유자가 2026-12-13에 확인했다(만든이가 포팅을 부탁했다). 저장소에는 LICENSE 파일이 없다.
- 이 코드의 저작권은 만든이에게 있다. 이 프로젝트의 `LICENSE`는 이 폴더의 코드와 자료에 적용되지 않는다.
- 사이트의 그림(영웅 초상·장비 아이콘)과 자바스크립트는 가져오지 않았다.
- 사이트가 바뀌면 `tools/vendor_e7gear.py <engine-bundle.json>`을 다시 돌린다(`docs/BUILD.md`).
