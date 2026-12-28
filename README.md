# GazeCam

웹캠으로 눈을 추적해서, 레이싱 게임의 카메라가 보는 쪽으로 돌게 하는 Windows 프로그램입니다.
코너 안쪽이나 사이드미러 쪽을 보면 화면이 그쪽으로 돕니다.

![설정 화면](docs/images/main.png)

## 설치

1. **[GazeCam-Setup.exe 내려받기](https://github.com/YOOJUNGYU/gaze-cam/releases/latest/download/GazeCam-Setup.exe)** 후 실행합니다. Windows 10/11 64비트용이고 관리자 권한은 필요 없습니다.
2. "Windows의 PC 보호" 창이 뜨면 **추가 정보 → 실행**을 누릅니다. 유료 코드 서명이 없어서 나오는 경고입니다.
3. 처음 켜면 시선 보정을 합니다. 화면의 점을 눈으로 따라가면 되고 약 30초 걸립니다.
4. '게임 연동' 탭에서 게임에 맞는 **연동 방식**을 고릅니다. 유로트럭 2는 'TrackIR/FreeTrack'입니다.
5. 게임을 켜면 추적이 시작됩니다. **Ctrl+F9**로 직접 켜고 끌 수도 있습니다. 카메라가 치우치면 정면을 보며 **Ctrl+F10**을 누릅니다.

오른쪽 위 아바타는 고개, 눈동자, 눈 깜빡임을 실시간으로 따라 합니다. 추적이 잘 되는지 바로 확인할 수 있습니다.

창을 닫아도 작업 표시줄 오른쪽의 숨겨진 아이콘(∧)에 남아 계속 동작합니다. 아이콘을 누르면 창이 열리고, 우클릭 → **종료**로 끝냅니다.
창을 닫고 추적도 끄면 웹캠은 꺼집니다.

노트북 내장 웹캠과 USB 웹캠을 모두 쓸 수 있습니다. 새 버전은 자동으로 받아 다음에 켤 때 설치합니다.

## 게임 연동

| 방식 | 쓰는 곳 |
|---|---|
| TrackIR/FreeTrack | 헤드 트래킹을 지원하는 게임. GazeCam을 먼저 켜고, 게임 설정에 TrackIR 항목이 있으면 켭니다 |
| 마우스 시점 | 마우스로 둘러볼 수 있는 게임. 게임의 회전 한계에 닿거나 마우스를 직접 움직이면 가운데가 어긋날 수 있어, TrackIR이 되는 게임에는 권하지 않습니다 |
| 좌우 보기 키 | 보기 키만 있는 게임 |
| OpenTrack UDP | OpenTrack 신호를 받는 게임 모드. GazeCam이 직접 보내므로 OpenTrack 프로그램은 필요 없습니다 |

게임패드 스틱으로만 둘러볼 수 있는 게임과, 안티치트가 막는 게임에서는 쓸 수 없습니다.

추가로 설치할 것은 없습니다. 알려진 게임(아세토 코르사 시리즈, 유로트럭 2, 아메리칸 트럭, iRacing, RaceRoom, BeamNG, rFactor 2, Automobilista 2, Project CARS 2, WRC 10)은 켜면 추적을 시작하고 끄면 멈춥니다.
다른 게임은 켜 둔 채 '게임 연동' 탭의 **게임 추가**를 누르면 됩니다. 연동 방식은 게임에 따라 저절로 바뀌지 않습니다. 고른 방식을 모든 게임에 씁니다.
'프로그램' 탭에서 **Windows를 켤 때 함께 시작**을 켜 두면 게임만 실행하면 됩니다.

연결되면 GazeCam의 '추적 중' 아래에 게임 이름이나 번호가 나옵니다.

### 게임별 설정

앱의 '게임별 안내' 탭에도 같은 내용이 있습니다. 공개된 자료를 모은 것이며, 실제 게임에서 직접 확인한 것은 아직 없습니다.

| 게임 | 연동 방식 | 게임 안에서 할 일 |
|---|---|---|
| 유로트럭 2, 아메리칸 트럭 | TrackIR/FreeTrack | 'Eye Tracking HW'는 끕니다('감지된 하드웨어 없음'은 다른 장비용 문구). 안 움직이면 게임을 끄고 `문서\Euro Truck Simulator 2\config.cfg`(아메리칸 트럭은 `문서\American Truck Simulator\config.cfg`)에서 `uset g_trackir "1"`로 바꿉니다. 그래도 안 움직이면 키 설정에서 헤드 트래킹 켜기/끄기 키를 지정해 한 번 누릅니다 |
| WRC 10 | 좌우 보기 키 | Key bindings → View의 Look left, Look right를 GazeCam의 두 키와 똑같이 지정합니다. TrackIR 지원 게임 목록에 없어 부드럽게 따라 돌지는 않습니다 |
| 아세토 코르사 에보 | 좌우 보기 키 | 왼쪽/오른쪽 보기 키를 GazeCam과 똑같이 지정합니다. 되는 방식을 아직 확인하지 못했습니다. TrackIR 탭은 실제로 동작하지 않는다는 보고가 있습니다 |
| 아세토 코르사, 컴페티치오네 | TrackIR/FreeTrack | 설정은 그대로 두고 조종석 시점을 씁니다 |
| iRacing | TrackIR/FreeTrack | Options → Graphics → Enable TrackIR을 켭니다 |
| RaceRoom, BeamNG, rFactor 2 | TrackIR/FreeTrack | 바꿀 것이 없습니다 |
| Automobilista 2 | TrackIR/FreeTrack | 'Steam VR 모드로 실행'하고 헬멧 카메라를 씁니다 |
| Project CARS 2 | TrackIR/FreeTrack | 확인된 안내가 없습니다. 안 움직이면 'Steam VR 모드로 실행'해 봅니다 |

## 잘 안 될 때

- **얼굴을 못 찾음:** 얼굴 앞쪽을 밝게 하고, 웹캠을 모니터 위 가운데에 둡니다.
- **시선이 어긋남:** 얼굴 앞쪽을 밝게 하고 [시선 보정]을 다시 합니다. 끝나면 예상 오차가 나옵니다. 앉은 자리나 웹캠 위치가 바뀌어도 다시 하는 것이 좋습니다. '보는 곳을 화면에 표시'를 켜면 맞는지 볼 수 있습니다.
- **화면이 출렁임:** '부드러움'을 높이거나 '시선 민감도'를 낮춥니다.
- **표시가 게임 위에 안 보임:** 게임을 테두리 없는 창 모드로 바꿉니다.

- **프로그램이 멈춤:** 15초 동안 응답이 없거나 비정상 종료하면 스스로 다시 켜지고 하던 추적을 이어 갑니다. 원인은 `%APPDATA%\GazeCam\error.log`에 남습니다.

## 개인정보

웹캠 영상은 저장하거나 전송하지 않습니다. 인터넷 연결은 GitHub에서 새 버전을 확인하고 받을 때만 하며, '자동 업데이트'를 끄면 연결하지 않습니다.

## 개발

Windows에 Python 3.14와 Inno Setup 6이 필요합니다. `build.ps1`이 `release\GazeCam-Setup.exe`를 만들고, `python tests\test_all.py`가 시험을 돌립니다. 새 버전은 `gazecam/__init__.py`의 번호를 올린 뒤 WSL에서 `./release.sh`로 올립니다.

포함된 다른 저작물은 [licenses/NOTICE.txt](licenses/NOTICE.txt)에 있습니다.
