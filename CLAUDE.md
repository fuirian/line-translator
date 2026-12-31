# CLAUDE.md

이 파일은 이 저장소에서 작업하는 Claude(및 다른 AI 에이전트)가 따라야 할 규칙입니다.
`(TBD)` 또는 `(추정)` 표시가 붙은 항목은 아직 확정되지 않은 내용이니, 관련 작업을 하기 전에 사용자에게 먼저 확인하세요.

## 프로젝트 개요: 한 줄 번역기

외국어 웹 페이지 링크를 붙여넣으면 본문을 **한 줄(문장) 단위로 원문과 번역을 나란히** 보여주는 웹 앱.

### 핵심 요구사항
1. **회원가입 없이 사용 가능**: 비회원도 링크를 넣고 번역을 볼 수 있어야 한다. 가입을 강요하는 흐름을 만들지 않는다.
2. **링크 기반 한 줄 번역**: URL을 받아 본문을 추출하고, 문장/줄 단위로 나눠 원문과 번역을 짝지어 보여준다.
3. **번역 엔진 2단계**
   - 기본(무료/비회원): 기계번역(MT) API 사용
   - 유료 회원: LLM 기반 문맥 번역 (앞뒤 문장을 고려한 번역)
4. **회원 기능**: 단어장, 문장 저장

### 현재 단계
- 저장소 초기 세팅만 된 상태. 기능 구현은 아직 시작하지 않았다.
- 사용자가 요청하지 않은 기능을 미리 만들지 않는다.

## 기술 스택

백엔드는 **Python**으로 결정했다 (2026-12-17). 나머지는 아직 정해지지 않았다. TBD 항목은 임의로 고르지 말고 사용자에게 물어본다.

| 영역 | 상태 |
| --- | --- |
| 언어 | Python 3.12 |
| 웹 프레임워크 | FastAPI (추정: 추천안으로 시작, 바꿀 수 있음) |
| 화면 | 서버 렌더링 Jinja2 템플릿 + 순수 CSS (추정: 별도 프론트엔드 프레임워크가 필요해지면 다시 결정) |
| 테스트 | pytest + FastAPI TestClient |
| 린트 / 포맷 | ruff |
| CI | GitHub Actions |
| 패키지 관리 | venv + `requirements.txt` / `requirements-dev.txt` |
| 화면 방식 | 원문 페이지를 띄우지 않고, 본문 텍스트만 뽑아 우리 화면에 한 문장씩 보여준다 |
| 페이지 가져오기 | httpx (비동기) |
| 본문 추출 | trafilatura, 실패하면 readability-lxml, 둘 다 실패하면 "본문을 찾지 못했어요" |
| 문장 분리 | pysbd (지원 언어), 그 외 언어는 문장부호 기준 규칙. 한국어 원문(kss)은 필요해지면 추가 |
| DB | PostgreSQL 18 + SQLAlchemy 2 + psycopg 3. 로컬은 `docker compose up -d db`, 다른 DB는 `DATABASE_URL` (`postgres://`도 받음). 마이그레이션은 Alembic(`migrations/`), 앱 시작 시 `upgrade head` 자동 적용. 모델을 바꾸면 `alembic revision --autogenerate`로 마이그레이션을 만들어 함께 커밋 (CI가 `alembic check`로 확인). 사용자, 세션, 링크·본문, 문장별 번역, 단어장, 저장 문장을 저장. 테스트는 기본 SQLite 메모리 DB, `TEST_DATABASE_URL`을 주면 PostgreSQL로 (CI는 둘 다) |
| 인증 | 이메일 + 비밀번호 (`app/auth.py`). argon2 해시, 세션 토큰은 HttpOnly 쿠키 `lt_session`, DB에는 SHA-256 해시만. 이메일 인증·비밀번호 찾기·소셜 로그인은 아직 없음. 로그인하면 비회원 때 등록한 링크를 계정으로 옮김 |
| 단어장 | 회원 전용 (`app/vocab.py`, 테이블 `vocab_words`). 번역 화면에서 단어를 드래그(또는 더블클릭)하면 `vocab.js`가 저장하지 않아도 바로 사전 뜻을 보여주고(`POST /links/{id}/lookup`, 비회원도, 본인 링크만), 그 문장 번역을 열어 번역문에서 같은 뜻 부분을 `<mark>`로 표시한 뒤, "단어장에 저장" 버튼으로 `POST /vocab`에 저장. 같은 뜻 찾기는 Azure 단어 정렬(`includeAlignment`, 번역마다 `translations.alignment`에 저장). **정렬 번호는 글자가 아니라 UTF-8 바이트 위치**라서 `vocab.js`가 글자 위치로 바꿔 쓴다 (한글은 한 글자 3바이트). 정렬 없는 예전 번역은 `POST /links/{id}/alignment`가 Azure로 그 문장만 다시 번역해서 채운다 (안 되면 빈 문자열로 저장해 다시 부르지 않음). 비회원은 401과 가입 안내. 같은 사람이 같은 단어(대소문자 무시)는 한 번만. 원문 문장·출처 URL·링크·문장 번호는 서버가 본인 링크에서 꺼낸다. 목록·검색·수정·삭제는 `/vocab` 페이지, "원문에서 보기"는 `/links/{id}#s{n}`로 그 문장에 돌아간다. 저장하는 뜻은 번역문 속 의역이 아니라 사전 뜻 (아래 "단어 뜻") |
| 북마클릿·붙여넣기 | 서버(데이터센터 IP)를 막는 사이트(AO3, newsinlevels 등)용. 봇 차단을 우회하지 않고 사용자 브라우저에서 본문을 받는다. `/bookmarklet` 페이지의 북마클릿이 읽던 페이지 HTML을 `POST /import`(multipart, 최대 5MB)로 보낸다. 다른 사이트에서 온 POST라 쿠키가 안 붙으므로 주인 `import:<토큰>`으로 임시 저장하고 `GET /import/{token}`에서 쿠키 주인에게 옮긴다 (1시간 지나면 무효, 다음 가져오기 때 삭제). 우리 사이트 화면에서 누르면 번역하지 않고 `/bookmarklet?own_page=1`로 보내 쓰는 방법을 알려주고, 안내 페이지의 버튼은 끌어다 놓기 전용이라 클릭을 막는다. 붙여넣기는 `POST /texts` (최대 20만 자, 줄마다 문단, URL은 빈 문자열). 링크 가져오기가 401·403·429·503이면 "사이트가 막고 있어요"와 두 방법을 안내 |
| 문장 저장 | 회원 전용 (`app/saved.py`, 테이블 `saved_sentences`). 번역 화면 문장 옆 ☆(`sentences.js`) → `POST /sentences`. 원문·번역·출처·문장 위치는 서버가 본인 링크에서 꺼내고, 아직 번역 안 된 문장은 그 문장만 번역해서 저장(실패해도 원문은 저장). 같은 문장은 한 번만, 저장한 문장은 ★로 표시하고 다시 누르면 `DELETE /sentences`로 저장 취소(메모가 있으면 409를 받고 한 번 확인한 뒤 `with_note=true`로 지운다). 목록·검색(원문·번역·메모)·메모·삭제·원문에서 보기는 `/sentences` 페이지. 저장한 문장·단어장 목록은 `_saved_list.html`과 `saved-list.js`를 같이 쓴다: [전체 \| 메모 있음] 필터(`?memo=1`), 카드는 접힌 채로 나오고 펼치면 메모·원문 링크, ⋯ 메뉴에 수정(메모)·삭제 |
| 라이브러리 | 회원 전용 (`app/library.py`, 테이블 `library_items`). 번역 화면 제목 옆 "라이브러리에 저장"(`library.js`) → `POST /library/{link_id}`, 다시 누르면 `DELETE`. 본인 링크만, 같은 링크는 한 번만. 제목·주소는 링크에서 읽고, 목록에서 빼도 글·번역·저장 문장은 남는다. 저장한 글은 마지막으로 읽은 문장(`position`, 0부터)을 기록한다: 스크롤을 멈추거나 화면을 떠날 때 `PUT /library/{link_id}/position`, 다시 열면 그 문장부터 보여주고 "처음부터 보기"를 띄운다. `#s{n}`("원문에서 보기")으로 열었으면 그 문장을 보여주고, 읽던 곳보다 뒤로 갔을 때만 위치를 바꾼다. 목록(`/library`)은 최근에 읽거나 저장한 순서. 비회원은 버튼과 `/library`에서 가입 안내 |
| 메뉴바·마이페이지 | 상단 메뉴바(밑줄 탭)는 모두에게 번역(`/`) · 저장한 문장(`/sentences`), 로그인하면 번역 · 라이브러리(`/library`) · 저장한 문장 · 단어장(`/vocab`)이고, 마이페이지(`/me`)는 오른쪽 로그아웃 옆에 있다. 아이디(이메일)는 상단에 띄우지 않는다. 지금 페이지는 `active`. 번역 화면은 입력칸 위 [링크 \| 텍스트] 버튼으로 새로고침 없이 바꾼다(`landing.js`, 입력하던 내용 유지, 주소는 `/`와 `/?mode=text`로 맞춰 바뀌고 이 주소로 바로 열어도 된다. 스크립트가 없으면 보통 링크로 동작). 첫 화면은 흑백 선 그림 시안(로고 `logo.svg`는 짧고 작게 "한 줄 번역기", 그림 `landing.svg`, 실제 번역 화면처럼 생긴 "이렇게 읽어요" 미리 보기 카드: 문장 번호·원문·번역·☆, 누르면 번역 열고 닫기 `landing.js`). 마이페이지는 계정 정보(이메일, 가입일, 단어·문장 개수, 로그아웃). `/me`는 비회원이면 로그인으로 |
| 단어 뜻 | `app/dictionary.py`: Azure Translator 사전 조회(Dictionary Lookup, 같은 키·같은 무료 한도, 영어↔다른 언어만. 굽은 따옴표는 곧은 따옴표로, 문장 첫 대문자 단어는 소문자로도 찾음) → 없으면 번역 엔진으로 단어 번역 → 그래도 없으면 빈 뜻(사용자가 직접 입력). 찾은 뜻은 서버 메모리에 최근 5천 개까지 기억(실패는 기억 안 함) |
| 듣기 (TTS) | 유료 회원 전용 (`app/speech.py`, Azure Speech 뉴럴 음성, 무료 F0 월 50만 자·1분 20번, 한자는 2자로 셈). 키 `AZURE_SPEECH_KEY`/`AZURE_SPEECH_REGION`(번역 키와 별개, 둘 다 필요). 번역 화면 문장, 단어 뜻 창, 단어장의 듣기 버튼(`speech.js`) → `GET /links/{id}/sentences/{n}/speech`, `GET /links/{id}/speech?word=`, `GET /vocab/{id}/speech` (비회원 401, 무료 회원 403, 키 없음 503, 본인 것만). 키가 없으면 버튼을 그리지 않는다. 무료 회원·비회원에게는 자물쇠 버튼을 보여주고, 누르면 유료 안내만 띄운다(`_speech.html`, 결제가 생기면 여기에 링크). 원문 언어를 알면 그 언어 목소리, 모르면 언어를 스스로 알아내는 목소리. 소리는 서버에 저장하지 않고 브라우저 캐시(30일)에 둬서 다시 들어도 한도를 안 쓴다. 느리게 듣기는 재생 속도만 바꾼다 |
| 유료 회원 표시 | `users.is_paid`. 결제가 없어서 Neon SQL Editor에서 직접 켠다 (README "듣기 켜기") |
| 관리자 | 환경 변수 `ADMIN_EMAILS`(쉼표로 구분)의 이메일로 가입한 회원. 결제 없이 유료 기능을 모두 쓰고, 마이페이지에 "등급: 관리자"가 보인다. 유료 기능은 `is_paid`를 직접 보지 말고 `has_paid_access(user)`(`app/main.py`)로 확인한다. 이메일 인증이 없어서 이 이메일로는 새로 가입할 수 없게 막으므로, 가입을 먼저 하고 변수를 넣는다. 관리자 이메일은 코드·테스트·문서에 적지 않는다 |
| 결제 | TBD |
| 기계번역 API | Azure Translator(기본, 무료 월 200만 자) → DeepL(월 50만 자) → Google Cloud Translation(월 50만 자) 순서. 키는 `.env` (`AZURE_TRANSLATOR_KEY`/`AZURE_TRANSLATOR_REGION`, `DEEPL_API_KEY`, `GOOGLE_TRANSLATE_API_KEY`). 키 있는 엔진만 쓰고, 한도 초과·오류면 다음 엔진(`FallbackTranslator`). 키가 하나도 없으면 원문만 표시 |
| 한도 알림 | `app/usage.py`, 테이블 `api_usage`. 번역·사전·음성 엔진이 처리한 글자 수를 엔진·달(UTC)별로 세고, 엔진이 한도 초과로 답하면(`QuotaExceededError`) 시각을 남긴다. 사용량은 관리자만 본다: 마이페이지의 "이번 달 무료 한도"와 `GET /status/quota`(관리자 로그인 또는 `Authorization: Bearer` 토큰, 아니면 404. 토큰의 SHA-256은 `QUOTA_TOKEN_SHA256`, 배포 값은 `render.yaml`). 이용자에게는 한도 이야기를 하지 않고 일반 오류 안내만 보여준다. 외부의 정기 확인이 이 주소를 읽어 알린다. 새 엔진을 붙이면 `meter`를 넘기고 `MONTHLY_LIMITS`에 한도를 적는다. 사용자별 한도는 없다 |
| 번역 구조 | 번역은 숨김이 기본이다. `reader.js`가 화면에 보이는 문장과 화면 1.5개 아래까지만 30문장씩 미리 번역해 두고(스크롤하면 앞쪽을 계속 번역), 문장을 누르면 바로 보여준다. 끝까지 안 읽은 긴 글은 아래쪽을 번역하지 않는다. 화면은 문장마다 흰 카드(번호 동그라미, 번역은 구분선 아래, 번역이 열리면 ☆는 카드 오른쪽 아래), 위에 ★ 안내 줄과 "전체 번역 보기". 읽은 위치(`progress.js`, 화면 위 1/3 선을 지난 마지막 문장을 N / 전체 문장으로, 라이브러리에 저장한 글만 위치를 기록)는 넓은 화면(1100px 이상)에서 본문 왼쪽 카드(막대·그림 `reading.svg`), 좁은 화면에서 아래 가운데 바. 아직 안 된 문장을 누르면 그 문장을 먼저 번역한다 (`POST /links/{id}/translations`). 실패하면 그 카드 안에 이유와 "다시 시도" 버튼. 글 제목도 문장처럼 누르면 번역이 열린다(번역은 제목 아래, "전체 번역 보기"에 포함, 화면을 열면 바로 미리 번역). `POST /links/{id}/title-translation`, 번역 표에 문장 번호 -1(`TITLE_INDEX`)로 저장. 제목은 단어장·☆·읽은 위치에 들어가지 않는다. `app/translation/`의 `Translator` 인터페이스. 번역 결과를 **사용자끼리 공유하는 캐시는 두지 않는다** (번역본 재배포가 될 수 있음). 번역은 링크별로 저장하고, 링크는 등록한 방문자(쿠키 `lt_visitor`)만 볼 수 있다. 다른 브라우저(예: 카카오톡 → 사파리)에서 주소를 열면 내용 대신 "이 브라우저에서 열기" 화면(`open_elsewhere.html`)이 나오고, 누르면 `POST /links/{id}/copy`가 주소·본문만 그 브라우저의 새 링크로 복사한다(`links.copied_from`, 번역은 복사하지 않고 새로 함, 같은 사람이 다시 열면 그 복사본으로). 링크 미리 보기 봇이 GET으로 복사본을 만들지 않게 복사는 POST로만. 주소로 연 페이지의 오류는 JSON이 아니라 한국어 안내 화면(`error.html`), API 오류는 `charset=utf-8` JSON 대상 언어는 매개변수 (`TRANSLATION_TARGET_LANG`, 기본 ko). 원문 언어는 엔진이 자동 감지 |
| LLM 제공자 | TBD (유료 문맥 번역. `Translator` 인터페이스에 엔진으로 추가) |
| 디자인 | 색·여백·글꼴·카드 모양은 피그마를 따르고, 메뉴·로고·기능이 다르면 지금 사이트가 우선. 색은 `style.css`의 변수(`--accent` 파랑, `--primary` 검정 버튼)를 쓴다. 글꼴은 Pretendard (jsDelivr CDN) |
| 정적 파일 | 템플릿에서는 `asset_url(request, '파일')`로 넣는다. 내용 해시를 `?v=`로 붙여서 파일이 바뀌면 브라우저가 새로 받는다 |
| 컨테이너 | `Dockerfile` (python:3.12-slim, non-root, `$PORT` 사용). 비밀값은 이미지에 넣지 않고 실행 시 환경 변수로 |
| 배포 | Render 무료 웹 서비스(Docker, Singapore) + Neon PostgreSQL 무료 (Singapore). 설정은 `render.yaml`(Blueprint), 비밀값은 Render 환경 변수에 직접 입력. main 머지 후 CI가 통과하면 자동 배포. 상태 확인은 `GET /healthz`(DB 안 건드림). Neon은 pooler가 아닌 직접 연결 주소 사용. 무료라 15분 접속 없으면 잠듦 |

### 폴더 구조
- `app/main.py`: FastAPI 앱과 라우트
- `app/url_validation.py`: 링크 형식 검증, 내부 주소 차단
- `app/fetcher.py`: 링크 HTML 가져오기 (DNS 결과·리다이렉트마다 내부 주소 재검사, 크기·시간 제한, 차단 응답 안내)
- `app/extract.py`: 본문 추출
- `app/sentences.py`: 문장 분리 (중국어·일본어는 。！？ 기준도 처리)
- `app/translation/`: 번역 엔진 인터페이스(`base.py`), Azure·DeepL·Google 엔진, 예비 엔진 전환(`fallback.py`)
- `app/config.py`: 환경 변수 (`.env`)
- `app/db.py`, `app/models.py`: DB 연결과 테이블 (User, AuthSession, LinkRecord, TranslationRecord, VocabWord, SavedSentence, LibraryItem, ApiUsage)
- `app/auth.py`: 회원가입, 로그인, 세션
- `app/store.py`: 링크·본문·번역 저장소 (DB)
- `app/vocab.py`: 회원 단어장 저장소 (DB)
- `app/saved.py`: 회원 저장 문장 저장소 (DB)
- `app/library.py`: 회원 라이브러리(저장한 글, 읽은 위치) 저장소 (DB)
- `app/speech.py`: 원문 읽어주기 (Azure Speech)
- `app/usage.py`: 엔진별 이번 달 사용량과 한도 상태 (DB)
- `app/dictionary.py`: 단어 뜻 찾기 (Azure 사전 → 번역 엔진)
- `migrations/`, `alembic.ini`: DB 마이그레이션
- `docker-compose.yml`: 로컬 PostgreSQL (+ 앱)
- `app/templates/`, `app/static/`: 화면 템플릿과 CSS
- `tests/`: pytest 테스트

### 자주 쓰는 명령 (PowerShell)
- 가상환경 만들기: `python -m venv .venv` 후 `.venv\Scripts\Activate.ps1`
- 의존성 설치: `pip install -r requirements-dev.txt`
- DB 켜기: `docker compose up -d db`
- 개발 서버: `uvicorn app.main:app --reload` → http://localhost:8000
- 테스트: `pytest`
- 린트: `ruff check .` / 포맷: `ruff format .`
- Docker: `docker build -t line-translator .` 후 `docker run --rm -p 8000:8000 --env-file .env line-translator`
- CI: `.github/workflows/ci.yml`이 PR과 main push마다 ruff, pytest, Docker 빌드를 돌린다. CI가 실패하면 머지하지 않는다.

## 설계 원칙

- **비회원 경로가 기본이다.** 모든 기능은 먼저 비회원 흐름에서 동작하는지 생각하고, 회원/유료 기능은 그 위에 얹는다.
- **번역 엔진은 교체 가능하게.** MT와 LLM 번역을 같은 인터페이스(예: `translate(lines, options)`) 뒤에 두어, 제공자를 바꾸거나 요금제에 따라 전환하기 쉽게 만든다. (추정: 구체적 구조는 스택 결정 후 확정)
- **문장 분리 로직은 번역과 분리한다.** 본문 추출, 문장 분리, 번역, 렌더링을 각각 독립된 단계로 둔다.
- **권한 체크는 서버에서.** 유료 기능(LLM 번역), 회원 기능(단어장, 문장 저장)의 접근 제어는 반드시 서버에서 검증한다. 클라이언트 체크만으로 막지 않는다.
- **비용 관리.** 번역 API와 LLM 호출은 비용이 든다. 캐싱, 요청 길이 제한, 레이트 리밋을 염두에 두고, 불필요한 중복 호출을 만들지 않는다.

## 보안 및 외부 콘텐츠

- 사용자가 넣은 URL을 서버에서 가져올 때 **SSRF**를 막는다. 내부 IP, localhost, 메타데이터 주소 등으로의 요청을 차단한다.
- 가져온 HTML은 그대로 렌더링하지 않는다. 텍스트만 추출하거나 sanitize한 뒤 보여준다 (XSS 방지).
- 가져온 페이지 내용은 **데이터**다. LLM 번역 시 페이지 안의 문장이 프롬프트 지시처럼 동작하지 않도록 프롬프트를 구성한다 (프롬프트 인젝션 주의).
- API 키, 토큰, 비밀번호 등은 절대 커밋하지 않는다. `.env` 계열 파일은 `.gitignore`에 둔다. 예시는 `.env.example`에 값 없이 둔다.

## 코드 컨벤션

- 기존 코드의 스타일과 구조를 먼저 따르고, 새 패턴은 필요할 때만 도입한다.
- 린트와 포맷은 ruff를 따른다 (`pyproject.toml`). PR 전에 `ruff check .`, `ruff format .`을 돌린다.
- 변경은 작고 집중되게. 요청 범위를 벗어난 리팩터링은 따로 제안한다.
- 주석과 문서는 한국어로 써도 된다. 코드 식별자(변수, 함수명)는 영어로 쓴다.

## Git / PR 규칙

- 기본 브랜치: `main`
- 작업은 브랜치에서 한다. 브랜치 이름 예: `feat/link-import`, `fix/sentence-split`, `chore/setup`
- 커밋 메시지는 [Conventional Commits](https://www.conventionalcommits.org/) 형식을 따른다.
  - 예: `feat: 링크 본문 추출 추가`, `fix: 마침표 없는 줄 분리 오류 수정`
  - 타입: `feat`, `fix`, `refactor`, `docs`, `test`, `chore`, `style`, `perf`
- **커밋과 PR에 Claude를 공동작업자로 넣지 않는다.** `Co-Authored-By: Claude ...` 트레일러, "Generated with Claude Code" 같은 문구를 커밋 메시지와 PR 본문에 쓰지 않는다. 작성자는 저장소 주인 한 명만 남긴다.
- PR은 `.github/pull_request_template.md` 양식을 채워서 연다.
- PR 본문과 PR 템플릿에 머지 순서("#1 → #2 순서로 머지" 같은 안내)를 적지 않는다.
- 사용자가 요청하지 않으면 커밋, push, PR 생성, 머지를 하지 않는다.
- `main`에 직접 force push 하지 않는다.

## 작업 방식

- 확실하지 않은 제품 결정(요금제 범위, 비회원 사용 한도, 저장 데이터 범위 등)은 추측해서 구현하지 말고 사용자에게 묻는다.
- 새 기능이나 버그 수정에는 `tests/`에 pytest 테스트를 함께 추가하고, PR 전에 `pytest`를 통과시킨다.
- 작업이 끝나면 무엇을 바꿨는지, 어떻게 확인했는지를 짧게 정리한다.
