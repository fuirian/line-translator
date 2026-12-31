# 한 줄 번역기 (LineTrans)

외국어 웹 페이지 링크를 붙여넣으면, 본문을 **한 문장씩 원문과 번역으로** 보여주는 웹 앱입니다. 가입하지 않아도 바로 쓸 수 있어요.

**👉 사이트: https://line-translator-fl4w.onrender.com**

> 무료 서버라서 한동안 접속이 없었다면 첫 화면이 뜨는 데 30초~1분 정도 걸릴 수 있어요.

## 주요 기능

| 기능 | 비회원 | 회원 |
| --- | :---: | :---: |
| 링크나 텍스트를 넣어 한 문장씩 번역 보기 | ✅ | ✅ |
| 단어를 드래그해 사전 뜻 보기 | ✅ | ✅ |
| 읽은 위치 표시 (N / 전체 문장) | ✅ | ✅ |
| 라이브러리: 글을 모아두고 읽던 문장부터 이어 읽기 | | ✅ |
| 저장한 문장: 원문과 번역을 함께 저장, 메모, 검색 | | ✅ |
| 단어장: 단어와 뜻 저장, 메모, 검색 | | ✅ |
| 듣기: 원문 문장과 단어를 읽어줌, 느리게 듣기 | | 유료 |

앞뒤 문장을 고려하는 LLM 문맥 번역은 유료 회원 기능으로 계획하고 있고, 아직 만들지 않았어요.

## 사용 방법

1. **번역** 화면에서 [링크 | 텍스트] 중 하나를 고르고, 페이지 주소나 읽고 싶은 글을 붙여넣어요. 텍스트는 20만 자까지 넣을 수 있어요.
2. 문장을 누르면 번역이 열려요. 한꺼번에 보려면 **전체 번역 보기**를 눌러요. 번역에 실패한 문장은 **다시 시도**로 다시 번역할 수 있어요.
3. 모르는 단어를 드래그하면 사전 뜻이 바로 나와요.
4. 회원은 읽으면서 저장할 수 있어요.
   - 제목 옆 **라이브러리에 저장**: 다음에 열면 읽던 문장부터 이어서 보여줘요.
   - 문장 옆 **☆**: 저장한 문장에 넣어요. 다시 누르면 취소돼요.
   - 단어를 드래그한 뒤 **단어장에 저장**: 단어장에 넣어요.
5. 저장한 문장과 단어장에서는 메모를 쓰고, 검색하고, 메모가 있는 것만 모아 볼 수 있어요. **원문에서 보기**를 누르면 그 문장이 있던 자리로 돌아가요.

## 링크로 안 열리는 사이트 (AO3 등)

일부 사이트는 우리 서버 같은 데이터센터의 접속을 막아요. 그럴 때는 두 가지 방법이 있어요.

- **북마클릿**: [북마클릿 안내 페이지](https://line-translator-fl4w.onrender.com/bookmarklet)의 버튼을 즐겨찾기 바로 끌어다 놓고, 읽고 싶은 페이지에서 누르면 내 브라우저가 연 페이지를 그대로 보내요. 휴대폰에서 설치하는 방법도 안내 페이지에 있어요.
- **텍스트 붙여넣기**: 번역 화면에서 **텍스트**를 고르고 글을 붙여넣어요.

## 회원가입과 저장 범위

- 이메일과 비밀번호로 가입해요. 비회원으로 등록한 링크는 로그인하면 계정으로 옮겨져서 다른 기기에서도 볼 수 있어요.
- 등록한 글과 번역은 나만 볼 수 있어요. 비회원은 브라우저 쿠키로 구분해요.
- 비회원이 다른 브라우저에서 같은 주소를 열면 **이 브라우저에서 열기** 화면이 나와요. 누르면 원문을 가져오고 번역은 새로 해요.
- 비밀번호 찾기와 계정 삭제는 아직 없어요.

## 기술 스택

- 백엔드: Python 3.12, FastAPI
- 화면: Jinja2 템플릿 + CSS + JavaScript (별도 프레임워크 없음)
- DB: PostgreSQL + SQLAlchemy, 마이그레이션은 Alembic
- 번역: Azure Translator, DeepL, Google Cloud Translation (LLM 번역은 추가 예정)
- 본문 추출과 문장 분리: trafilatura, readability-lxml, pysbd
- 테스트와 린트: pytest, ruff (GitHub Actions에서 자동 실행)

배포는 Render(서버) + Neon(DB) 무료 플랜이에요. 결제, LLM 제공자는 아직 정하지 않았어요. 자세한 상태는 [CLAUDE.md](CLAUDE.md)에 있어요.

## 로컬에서 실행하기 (Windows PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
docker compose up -d db          # PostgreSQL 켜기 (Docker Desktop 필요)
uvicorn app.main:app --reload
```

브라우저에서 http://localhost:8000 을 열면 번역 화면이 나와요. 앱이 켜질 때 DB 테이블을 자동으로 만들어요(마이그레이션 적용).

앱까지 Docker로 한 번에 켜려면 `docker compose up --build`를 쓰세요. DB를 끄려면 `docker compose down`(데이터는 남아요), 데이터까지 지우려면 `docker compose down -v`예요.

### DB 바꾸기

`.env`의 `DATABASE_URL`에 PostgreSQL 주소를 넣으면 그 DB를 써요. Neon 같은 곳에서 받은 `postgres://...` 주소를 그대로 넣어도 돼요. 테이블 구조를 바꿨다면 `alembic revision --autogenerate -m "설명"`으로 마이그레이션을 만들어 함께 커밋하세요.

### 번역 켜기

번역 엔진은 키를 넣은 것만 쓰고, **Azure → DeepL → Google** 순서로 써요. 앞 엔진이 한도를 다 쓰거나 오류가 나면 다음 엔진으로 넘어가요. 하나만 넣어도 돼요.

| 엔진 | 무료 한도 | 키 받는 곳 | `.env` 이름 |
| --- | --- | --- | --- |
| Azure Translator | 월 200만 자 (F0) | [Azure Portal](https://portal.azure.com)에서 Translator 리소스를 Free F0으로 만들고 "키 및 엔드포인트" | `AZURE_TRANSLATOR_KEY`, `AZURE_TRANSLATOR_REGION` |
| DeepL | 월 50만 자 | [DeepL API](https://www.deepl.com/pro-api) Free 플랜 (끝이 `:fx`) | `DEEPL_API_KEY` |
| Google Cloud Translation | 월 50만 자 | [Google Cloud 콘솔](https://console.cloud.google.com)에서 Cloud Translation API 사용 설정 후 API 키 만들기 | `GOOGLE_TRANSLATE_API_KEY` |

1. `.env.example`을 복사해 `.env`를 만들고 받은 키를 넣어요. `.env`는 커밋되지 않아요.
2. 서버를 다시 켜면 읽고 있는 위치보다 조금 앞까지 번역을 미리 해두고, 문장을 누르면 바로 번역이 보여요. 키가 없으면 원문만 보여요.

### 무료 한도 확인

관리자 계정으로 로그인하면 마이페이지에 엔진별로 이번 달 무료 한도를 얼마나 썼는지 나와요. 관리자가 아니면 보이지 않아요. 이 기능을 켠 뒤로 사이트가 직접 센 글자 수라서 엔진 쪽 집계와 조금 다를 수 있어요.

### 듣기 켜기 (유료 회원)

1. [Azure Portal](https://portal.azure.com)에서 Speech(음성) 리소스를 Free F0으로 만들고, "키 및 엔드포인트"의 키와 지역을 `.env`의 `AZURE_SPEECH_KEY`, `AZURE_SPEECH_REGION`에 넣어요. 번역 키와는 다른 키예요. 무료 한도는 월 50만 자이고, 한자는 한 글자를 두 글자로 세요.
2. 결제가 아직 없어서 유료 회원은 DB에서 직접 켜요. Neon의 **SQL Editor**에서 가입한 이메일로 실행하면 바로 적용돼요. 끄려면 `true`를 `false`로 바꿔요.

   ```sql
   UPDATE users SET is_paid = true WHERE email = '가입한 이메일';
   ```

무료 회원과 비회원에게는 자물쇠가 붙은 듣기 버튼이 보이고, 누르면 유료 회원 기능이라는 안내가 나와요. 키가 없으면 버튼이 아무에게도 안 보여요.

### 관리자 계정

관리자는 결제 없이 유료 기능을 모두 쓸 수 있어요.

1. 사이트에서 관리자로 쓸 이메일로 **먼저 가입**하고 로그인되는지 확인해요.
2. `.env`(배포한 사이트는 Render의 환경 변수)의 `ADMIN_EMAILS`에 그 이메일을 넣어요. 여러 명이면 쉼표로 나눠요.
3. 서버가 다시 켜지면 마이페이지에 "등급: 관리자"가 보여요.

이메일 인증이 아직 없어서, `ADMIN_EMAILS`에 넣은 이메일로는 새로 가입할 수 없게 막아요. 저장소가 공개라 이메일을 코드에 적지 마세요.

번역해서 보여줄 언어는 `TRANSLATION_TARGET_LANG`으로 바꿀 수 있어요 (기본 `ko`).

### 테스트와 린트

```powershell
pytest
ruff check .
ruff format .
```

테스트는 메모리 DB를 써서 PostgreSQL이나 API 키 없이도 돌아가요.

## Docker 이미지로 실행하기

```powershell
docker build -t line-translator .
docker run --rm -p 8000:8000 --env-file .env line-translator
```

- 이 방법은 DB를 함께 켜지 않아요. 컨테이너에서 접속할 수 있는 PostgreSQL 주소를 `.env`의 `DATABASE_URL`에 넣어 주세요. DB까지 한 번에 켜려면 위의 `docker compose up --build`를 쓰세요.
- 이미지에는 `.env`(API 키)가 들어가지 않아요. 키는 실행할 때 `--env-file`이나 배포 서비스의 환경 변수 설정으로 넘겨요.
- 배포 서비스가 정해주는 `PORT` 환경 변수를 따라요 (없으면 8000).

## 배포 (Render + Neon, 무료)

1. [Neon](https://neon.tech)에서 프로젝트를 만들어요. 지역은 **AWS Asia Pacific (Singapore)**. 대시보드의 **Connect**에서 "Connection pooling"을 끈 주소(`postgresql://...?sslmode=require`)를 복사해요.
2. [Render](https://render.com)에서 **New → Blueprint** → 이 저장소를 골라요. `render.yaml`대로 서비스가 만들어지고, 비밀값 입력 칸이 나와요.
   - `DATABASE_URL`: 1번에서 복사한 Neon 주소
   - `AZURE_TRANSLATOR_KEY`, `AZURE_TRANSLATOR_REGION`, `DEEPL_API_KEY`, `GOOGLE_TRANSLATE_API_KEY`, `AZURE_SPEECH_KEY`, `AZURE_SPEECH_REGION`: `.env`와 같은 값 (없는 건 비워 둬요)
3. 배포가 끝나면 `https://line-translator-xxxx.onrender.com` 주소가 나와요. 앱이 켜질 때 DB 테이블을 자동으로 만들어요.
4. 그다음부터는 main에 머지하고 CI가 통과하면 자동으로 다시 배포돼요.

- 무료 플랜이라 15분 동안 접속이 없으면 서버가 잠들고, 다음 첫 접속이 30초~1분 정도 걸려요.
- 상태 확인 주소는 `/healthz`예요 (DB를 건드리지 않아요).

## 기여

- 브랜치를 만들어 작업하고 PR을 열어주세요. PR은 [템플릿](.github/pull_request_template.md)을 채워주세요.
- 커밋 메시지는 [Conventional Commits](https://www.conventionalcommits.org/) 형식을 따릅니다. (예: `feat: 링크 본문 추출 추가`)
- API 키 등 비밀값은 커밋하지 말고 `.env`에 두세요.
