# 한 줄 번역기 (line-translator)

외국어 웹 페이지 링크를 붙여넣으면, 본문을 **한 줄씩 원문과 번역을 나란히** 보여주는 웹 앱입니다.

> 🚧 개발 초기 단계예요. 지금은 링크 등록 화면까지 만들어져 있어요.

## 주요 기능 (계획)

| 기능 | 비회원 | 회원 | 유료 회원 |
| --- | :---: | :---: | :---: |
| 링크로 본문 가져와 한 줄씩 보기 | ✅ | ✅ | ✅ |
| 기계번역 | ✅ | ✅ | ✅ |
| LLM 문맥 번역 (앞뒤 문장을 고려한 번역) | | | ✅ |
| 단어장 | | ✅ | ✅ |
| 문장 저장 | | ✅ | ✅ |

- **회원가입 없이** 바로 쓸 수 있어요.
- 가입하면 단어장과 문장 저장을 쓸 수 있고, 결제하면 LLM 문맥 번역을 쓸 수 있어요.

## 사용 흐름

1. 읽고 싶은 외국어 페이지의 링크를 붙여넣는다.
2. 본문이 문장 단위로 나뉘어 원문과 번역이 한 줄씩 짝지어 나온다.
3. (회원) 모르는 단어는 단어장에, 마음에 드는 문장은 저장해 둔다.

## 기술 스택

- 백엔드: Python 3.12, FastAPI
- 화면: Jinja2 템플릿 + CSS
- 테스트: pytest

번역 API, DB, 인증 등은 아직 정하지 않았어요. 자세한 상태는 [CLAUDE.md](CLAUDE.md)에 있어요.

## 로컬에서 실행하기 (Windows PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
uvicorn app.main:app --reload
```

브라우저에서 http://localhost:8000 을 열면 링크 등록 화면이 나와요.

테스트는 `pytest`, 린트는 `ruff check .`로 돌려요. PR을 열면 GitHub Actions가 둘 다 자동으로 돌려요.

## 기여

- 브랜치를 만들어 작업하고 PR을 열어주세요. PR은 [템플릿](.github/pull_request_template.md)을 채워주세요.
- 커밋 메시지는 [Conventional Commits](https://www.conventionalcommits.org/) 형식을 따릅니다. (예: `feat: 링크 본문 추출 추가`)
- API 키 등 비밀값은 커밋하지 말고 `.env`에 두세요.
