// SPDX-License-Identifier: AGPL-3.0-only
// The words of the page's frame (the top bar's menu and light / dark toggle, the project screen's page size) in English,
// Japanese and Korean: the same keys in all three. They join the page's dictionary (web/i18n.js I18N) once the page's
// scripts have loaded (this file is loaded in <head>, before i18n.js), so data-i18n attributes and t() find them like any
// other word.
"use strict";
const LAYOUT_I18N = {
  en: {
    "lay.more": "More",
    "lay.moreTitle": "More: the translator model, its memory and the other page tools",
    "lay.fit": "Page size",
    "lay.fitPage": "Fit to screen",
    "lay.fitPageTitle": "The whole page in the window, without scrolling",
    "lay.fitWidth": "Fit to width",
    "lay.fitWidthTitle": "The page as wide as the column (scroll down to read it)",
    "lay.dark": "Dark mode",
    "lay.toDark": "Switch to dark mode",
    "lay.toLight": "Switch to light mode",
  },
  ja: {
    "lay.more": "その他",
    "lay.moreTitle": "その他：翻訳モデル、メモリ、その他のページツール",
    "lay.fit": "ページの大きさ",
    "lay.fitPage": "全体を表示",
    "lay.fitPageTitle": "スクロールせずにページ全体をウィンドウに収めます",
    "lay.fitWidth": "幅に合わせる",
    "lay.fitWidthTitle": "ページを表示幅に合わせます（下へスクロールして読みます）",
    "lay.dark": "ダークモード",
    "lay.toDark": "ダークモードに切り替えます",
    "lay.toLight": "ライトモードに切り替えます",
  },
  ko: {
    "lay.more": "더 보기",
    "lay.moreTitle": "더 보기: 번역 모델, 모델 메모리, 다른 페이지 도구",
    "lay.fit": "페이지 크기",
    "lay.fitPage": "화면에 맞춤",
    "lay.fitPageTitle": "스크롤 없이 페이지 전체를 창 안에 보여 줘요",
    "lay.fitWidth": "너비에 맞춤",
    "lay.fitWidthTitle": "페이지를 영역 너비에 맞춰요 (아래로 스크롤해서 읽기)",
    "lay.dark": "다크 모드",
    "lay.toDark": "다크 모드로 전환",
    "lay.toLight": "라이트 모드로 전환",
  },
};
// into the page's dictionary: at once when web/i18n.js is already loaded, else when the document has loaded (before
// i18n.js and app.js run their own start, whose listeners come later); without i18n.js the page keeps its English texts
function layoutI18nJoin() {
  if (typeof I18N !== "undefined") for (const l of Object.keys(LAYOUT_I18N)) if (I18N[l]) Object.assign(I18N[l], LAYOUT_I18N[l]);
}
if (typeof I18N !== "undefined") layoutI18nJoin(); else document.addEventListener("DOMContentLoaded", layoutI18nJoin);
