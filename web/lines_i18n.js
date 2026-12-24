// SPDX-License-Identifier: AGPL-3.0-only
// The words of the lines table and its drawer (web/lines.js) in English, Japanese and Korean: the same keys in all three
// (tests/ui_i18n.js checks it). The page's language comes from web/i18n.js (uiLang), else <html lang>, else English.
"use strict";
const LINES_I18N = {
  en: {
    title: "Lines",
    count: "{n} lines on this page",
    "count.one": "{n} line on this page",
    stDone: "Done",
    stEdited: "Changed",
    stCheck: "Check",
    stKept: "Kept",
    stWaiting: "Waiting",
    stSent: "Lettering",
    pages: "Unsaved changes on {n} pages",
    "pages.one": "Unsaved changes on {n} page",
    moved: "Pages that changed in the meantime: {pages}. Your changes there were not applied yet: look at them, then press Apply again.",
    gone: "Pages that changed in the meantime: {pages}. Some lines you had changed there no longer exist, so your changes to them are lost.",
    hid: "Pages hidden in the meantime: {pages}. Your changes there are not applied. They are kept and come back when you show the page again.",
    del: "Pages no longer in the project: {pages}. Your changes there were not applied.",
    hidDraw: "Page {page} was hidden in the meantime: the drawing you had not saved there is lost.",
    part: "Pages applied now: {now}. Pages that stay for the next Apply: {rest}.",
    next: "Next to check ({n})",
    noCheck: "No line needs a check",
    aSize: "Letter size of line {id}",
    aFont: "Font of line {id}",
    aDir: "Direction of line {id}",
    aSrc: "Corrected source of line {id}",
  },
  ja: {
    title: "セリフ",
    count: "このページのセリフ {n} 件",
    "count.one": "このページのセリフ {n} 件",
    stDone: "完了",
    stEdited: "変更あり",
    stCheck: "要確認",
    stKept: "原画のまま",
    stWaiting: "待機中",
    stSent: "写植中",
    pages: "未保存の変更があるページ：{n}",
    "pages.one": "未保存の変更があるページ：{n}",
    moved: "その間に変わったページ：{pages}。そこでの変更はまだ反映されていません。確認して、もう一度反映を押してください。",
    gone: "その間に変わったページ：{pages}。変更したセリフの一部がなくなったため、その変更は失われました。",
    hid: "その間に非表示になったページ：{pages}。そこでの変更は反映されていません。変更は残っていて、ページを再表示すると戻ります。",
    del: "プロジェクトからなくなったページ：{pages}。そこでの変更は反映されませんでした。",
    hidDraw: "ページ{page}がその間に非表示になったため、保存していなかった描画は失われました。",
    part: "今回反映するページ：{now}。次の反映に残るページ：{rest}。",
    next: "次の要確認（{n}）",
    noCheck: "確認が必要なセリフはありません",
    aSize: "セリフ {id} の文字サイズ",
    aFont: "セリフ {id} のフォント",
    aDir: "セリフ {id} の向き",
    aSrc: "セリフ {id} の原文の修正",
  },
  ko: {
    title: "대사",
    count: "이 페이지의 대사 {n}개",
    "count.one": "이 페이지의 대사 {n}개",
    stDone: "완료",
    stEdited: "변경됨",
    stCheck: "확인 필요",
    stKept: "원본 유지",
    stWaiting: "대기 중",
    stSent: "식자 중",
    pages: "저장하지 않은 변경이 있는 페이지: {n}",
    "pages.one": "저장하지 않은 변경이 있는 페이지: {n}",
    moved: "그사이 바뀐 페이지: {pages}. 그 페이지의 변경은 아직 적용되지 않았어요. 확인하고 적용을 다시 눌러 주세요.",
    gone: "그사이 바뀐 페이지: {pages}. 거기서 고친 대사 일부가 없어져서 그 변경도 사라졌어요.",
    hid: "그사이 숨겨진 페이지: {pages}. 그 페이지의 변경은 적용되지 않았어요. 변경은 남아 있고, 페이지를 다시 보이게 하면 돌아와요.",
    del: "프로젝트에서 없어진 페이지: {pages}. 그 페이지의 변경은 적용되지 않았어요.",
    hidDraw: "그사이 {page}페이지가 숨겨져서, 거기서 저장하지 않은 그림은 사라졌어요.",
    part: "지금 적용하는 페이지: {now}. 다음 적용으로 남는 페이지: {rest}.",
    next: "다음 확인할 대사 ({n})",
    noCheck: "확인이 필요한 대사가 없어요",
    aSize: "대사 {id}의 글자 크기",
    aFont: "대사 {id}의 글꼴",
    aDir: "대사 {id}의 방향",
    aSrc: "대사 {id}의 원문 수정",
  },
};
/** The language of the lines words: the page's (web/i18n.js uiLang), else <html lang>, else English. */
function lnLang() {
  if (typeof i18nTableLang === "function") return i18nTableLang("LINES_I18N", LINES_I18N);   // web/i18n.js: uiLang, <html lang>
  const h = String(document.documentElement.lang || "");
  return LINES_I18N[h] ? h : "en";
}
/** ltn("count", 1) = "1 line on this page": lt() with the form for n ("count.one" when the language counts n as one). */
function ltn(key, n, vars) {
  const l = lnLang();
  let one = false;
  try { one = new Intl.PluralRules(l).select(Number(n)) === "one" && Number(n) !== 0; } catch (e) { one = l === "en" && Number(n) === 1; }
  const twinned = typeof i18nTableHas === "function" ? i18nTableHas("LINES_I18N", LINES_I18N, l, key + ".one") : (key + ".one") in LINES_I18N[l];
  return lt(one && twinned ? key + ".one" : key, { n, ...vars });
}
/** lt("count", {n}) in the language now; English, then the key itself, when a word is missing. */
function lt(key, vars) {
  let s = (typeof i18nTableWord === "function" ? i18nTableWord("LINES_I18N", LINES_I18N, lnLang(), key) : undefined) ?? LINES_I18N.en[key] ?? key;
  if (vars) s = s.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? String(vars[k]) : m));
  return s;
}
