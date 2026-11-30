# 출하 안전 교육

유조차 기사용 출하 안전 교육 사이트입니다. 3D 출하 시뮬레이터에서 상부 출하(등유·경유)와 하부 출하(휘발유) 순서를 배우고, 실습 시험(70점 이상 합격)을 봅니다.

- 기사: 차량번호와 비밀번호로 회원가입 → 관리자 승인 → 가입 때 고른 유종에 맞는 과정으로 교육·시험(상부/하부 출하 선택은 관리자 시뮬레이터에서만 가능). 교육·시험 화면 우측 상단 스피커 버튼으로 음성 안내 켜기·끄기(음소거 방식: 꺼도 안내 시간은 흐르고, 다시 켜면 그 시점부터 들림. 마지막 상태 기억)
- 관리자: 시뮬레이터 상세 화면에서 유조차 탑승·운전 연습(기사 화면에는 운전 버튼이 보이지 않음), 가입 승인·반려, 가입 자동 승인 토글(시연용: 켜 두면 새 가입이 승인 없이 바로 이용, 관리자가 끌 때까지 서버에 유지), 유종 변경, 비밀번호 초기화, 교육·시험 기록 확인, 합격자 명단 엑셀·PDF 다운로드, 접속 QR 코드

## 구성

| 파일 | 내용 |
|---|---|
| `index.html` | 3D 출하 시뮬레이터 (Three.js) |
| `app.js` | 로그인, 교육·시험 진행, 관리자 화면 |
| `questions.js` | 단계별 설명과 시험 오답·이유 (검토 후 수정) |
| `app.css` | 화면 스타일 |
| `tex/` | 하늘·콘크리트 등 텍스처 (Poly Haven, CC0), 기사 동작 `driver.glb` (Adobe Mixamo 뼈대·동작, Mixamo 이용 조건에 따라 사용), 유조차 `tanker.glb` (자체 제작, `blender/build_tanker.py`로 생성), 출하대 `bay.glb` (`build_bay.py`), 캐노피·주변 시설 `canopy.glb` (`build_canopy.py`), LC·접지함·로딩암 등 장비 `equipment.glb` (`build_equipment.py`, 공통 함수 `preview_model.py`. 글자·화면·상태등과 모양이 바뀌는 케이블·호스는 코드 그대로), 기사 `worker.glb` (`build_worker.py`: 블렌더 확장 MPFB로 만든 사람 몸에 MakeHuman 시스템 에셋(CC0)의 피부·눈·머리·작업복을 입히고, 조끼·안전대·헬멧·안전화는 자체 제작. 하나로 이어진 몸을 Mixamo 뼈대로 움직이고, 뼈대는 페이지의 관절을 따라감) |
| `blender/` | 3D 모델을 만드는 블렌더 스크립트. 블렌더 5.3에서 `blender -b -P blender/build_tanker.py -- --export tex/tanker.glb`로 다시 만든다. 조명용 HDRI는 Poly Haven `overcast_industrial_courtyard`(CC0)를 `blender/assets/`에 받아 쓴다(git 제외). 기사(`build_worker.py`)는 블렌더 확장 MPFB와 MakeHuman 시스템 에셋 팩(`makehuman_system_assets_cc0.zip`, MPFB에 설치)이 필요하다 |
| `preview/`, `preview2/`, `preview3/` | 배포 전 그래픽 미리보기(메인과 같은 구성의 사본). 로그인·교육·시험·문항·DB 연결은 메인과 같고, 조명·재질·3D 모델·호스와 기사 움직임 표현만 다르다. `preview3/`는 미리보기 2에 새 작업복(회색 투톤 점퍼·검정 바지·안전화, 로고 없음, `worker_workwear.py`)을 입힌 판으로, 앞으로 기사 동작 작업도 여기서 한다. 2026-11-30에 미리보기 3(커밋된 판)을 메인에 반영했다 |
| `preview4/` | 2026-11-30 교체 전의 옛 메인 보관본(비교·되돌리기용, 하늘 `sky_2k.jpg` 포함). 새 작업은 하지 않는다 |

### 그래픽 미리보기 2 (`preview2/`, 약 6.9MB)

미리보기 1을 바탕으로 그래픽을 더 다듬은 판입니다. 사용자 확인 뒤 메인에 반영합니다.

- 조명: 흐린 날 하늘(`sky_overcast.jpg`)과 반사용 주변 사진(`yard_reflection.jpg`). 측면 보조광, 색온도·대비 보정. 모델에 구운 접촉 그림자(정점 색)는 40%만 적용
- 유조차: 흰 도장을 금속이 아닌 도장 재질로 바꿈. 맨홀·사다리·배관 세부를 추가(`build_tanker_detail.py`, `build_tanker_finish.py`)
- 출하대·주변: 섬 도장과 통로 바닥의 사용 흔적, 천장등 빛, 이웃 칸 차량·소품(`build_bay_props.py`, `build_floor_finish.py`, `build_yard.py`, `build_terminal.py`, `build_rack_surface.py`, `bake_contact.py`)
- 하부 출하 호스: 주름·보강선이 보이는 호스(코드로 그림)가 커플러와 일직선으로 연결됨. 커플러 레버·클램프와 차량 쪽 어댑터·덮개는 `build_equipment.py`
- 기사: 다부진 체형과 얇은 망사 안전 조끼(`build_worker.py`, `worker_vest.py`). 늘어뜨린 팔을 몸 쪽으로 모으고, 몸통·목에도 동작 클립을 적용
- 미리보기 2의 모델은 `-- --export preview2/tex/<이름>.glb`로 내보낸다(메인 `tex/`와 따로 관리)

회원 정보와 기록은 Supabase(서울 리전) 데이터베이스에 저장됩니다. 테이블은 외부에서 직접 읽을 수 없고, 모든 동작은 세션과 권한을 검사하는 함수로만 처리합니다. 페이지에 들어 있는 키는 공개용(publishable) 키입니다.

테이블: `drivers`(회원), `sessions`(로그인), `attempts`(교육·시험 기록), `settings`(사이트 설정 — 현재 `auto_approve` 하나). `settings`는 `admin_settings`·`admin_set_auto_approve`(관리자 전용) 함수로만 읽고 바꾸며, `signup`은 `auto_approve`가 켜져 있으면 바로 승인 상태로 가입시킵니다. 관리자 기사 목록(`admin_drivers`)은 첫 합격일(`passed_at`)과 최근 합격일(`last_passed_at`)을 함께 돌려주고, 합격자 명단은 최근 합격순으로, 합격일 칸에 최근 합격일과 지난 일수(예: `2026. 11. 27. / 1일`)를 보여 줍니다.

## 운영 전 확인할 것

- 시험 문항과 설명(`questions.js`)은 출하 담당·안전 부서 검토가 필요합니다.
- 개인정보(차량번호, 성명, 소속, 교육 기록) 수집·보관은 회사 개인정보 보호 기준에 맞춰야 합니다.
- 이 사이트는 법정 안전교육을 대신하지 않는 보조 교육 자료입니다.
