# 번들 폰트

`InterviewReels-Black.ttf`, `InterviewReels-Bold.ttf`는 **Noto Sans KR**(Black / Bold, static)을
그대로 복사해 `name` 테이블의 패밀리 이름만 정리한 파일입니다.

- 원본: Google Noto Sans KR (https://fonts.google.com/noto/specimen/Noto+Sans+KR)
- 라이선스: SIL Open Font License 1.1 (같은 폴더 `OFL.txt`)
- 이름을 바꾼 이유: 원본 static 파일이 Black/Bold/Medium 모두 family 이름이
  `Noto Sans KR Thin`으로 들어 있어 libass가 굵기를 구분하지 못했습니다. 그래서
  `InterviewReels Black` / `InterviewReels Bold` 패밀리로 분리해 ASS 자막에서 정확히 선택되게 했습니다.
- 글리프·굵기는 원본과 동일합니다(Variable Font 아님, static).
