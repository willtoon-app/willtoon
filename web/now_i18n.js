// SPDX-License-Identifier: AGPL-3.0-only
// The words of the Now button in the top bar, its popover and the "Add a project" heading (web/newproject.js) in English,
// Japanese and Korean: the same keys and {placeholders} in all three. The page's language comes from web/i18n.js (uiLang).
"use strict";
const NOW_I18N = {
  en: {
    "pill": "Now",
    "pillTitle": "What runs now and what waits",
    "idle": "Nothing runs right now.",
    "running": "Working on",
    "waiting": "Waiting ({n})",
    "ended": "Recently ended",
    "open": "Open",
    "stop": "Stop",
    "panel": "Now",
    "newTitle": "Add a project",
    "newLede": "Drop the pages or paste a link, choose the languages, then start. Each page shows as soon as it is lettered.",
    "newLedeFiles": "Add the pages, choose the languages, then start. Each page shows as soon as it is lettered.",
    "close": "Close",
    "pick": "Choose files",
  },
  ja: {
    "pill": "処理中",
    "pillTitle": "処理中のプロジェクトと順番待ちのプロジェクト",
    "idle": "いま処理中のプロジェクトはありません。",
    "running": "処理中",
    "waiting": "待機中（{n}）",
    "ended": "最近終わったプロジェクト",
    "open": "開く",
    "stop": "停止",
    "panel": "処理中",
    "newTitle": "プロジェクトを追加",
    "newLede": "ページをドロップするかリンクを貼り、言語を選んで開始します。写植が終わったページから順に表示されます。",
    "newLedeFiles": "ページを追加し、言語を選んで開始します。写植が終わったページから順に表示されます。",
    "close": "閉じる",
    "pick": "ファイルを選ぶ",
  },
  ko: {
    "pill": "진행 중",
    "pillTitle": "지금 처리 중인 프로젝트와 대기 중인 프로젝트",
    "idle": "지금 처리 중인 프로젝트가 없어요.",
    "running": "처리 중",
    "waiting": "대기 중 ({n})",
    "ended": "최근 끝난 프로젝트",
    "open": "열기",
    "stop": "중지",
    "panel": "진행 중",
    "newTitle": "프로젝트 추가",
    "newLede": "페이지를 끌어다 놓거나 링크를 붙여 넣고, 언어를 고른 뒤 시작하세요. 식자가 끝난 페이지부터 바로 보여요.",
    "newLedeFiles": "페이지를 추가하고 언어를 고른 뒤 시작하세요. 식자가 끝난 페이지부터 바로 보여요.",
    "close": "닫기",
    "pick": "파일 선택",
  },
};
/** The language of the Now words: the page's (web/i18n.js uiLang), else <html lang>, else English; packs included. */
function nowLang() {
  if (typeof i18nTableLang === "function") return i18nTableLang("NOW_I18N", NOW_I18N);
  const l = typeof uiLang === "function" ? uiLang() : document.documentElement.lang;
  return NOW_I18N[l] ? l : "en";
}
// a word of this file in the page's language (else English), {name} filled from vars
function nowT(key, vars) {
  const lang = nowLang();
  const s = (typeof i18nTableWord === "function" ? i18nTableWord("NOW_I18N", NOW_I18N, lang, key) : undefined)
    ?? (NOW_I18N[lang] || NOW_I18N.en)[key] ?? NOW_I18N.en[key] ?? key;
  return String(s).replace(/\{(\w+)\}/g, (m, k) => (vars && k in vars ? String(vars[k]) : m));
}
