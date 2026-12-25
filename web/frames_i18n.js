// SPDX-License-Identifier: AGPL-3.0-only
// The words of the ▭ frame editor (web/frames.js) in English, Japanese and Korean: the same keys in all three
// (tests/ui_frames.js checks it). The page's language comes from web/i18n.js (uiLang), else <html lang>, else English
// (as web/agent_i18n.js does). Wording rule: Willtoon translates comics; nothing here says it makes pictures.
"use strict";
const FRAMES_I18N = {
  en: {
    "move.btn": "Move the text",
    "move.btnTitle": "Show this line on the page and drag its text to a better place",
    "move.btnLine": "Move the text of line {n}",
    "move.box": "Line {n}: drag to move, click to edit",
    "move.sent": "Line {n}: being lettered",
    "move.wait": "Not on the page yet. Press {apply} to letter it here.",
    "size.full": "The text already fills its place. Make the box larger or the text shorter.",
    "nudge.left": "Move left",
    "nudge.up": "Move up",
    "nudge.down": "Move down",
    "nudge.right": "Move right",
    "line.auto": "Text box: automatic",
    "line.autoTitle": "Give this line's text box back to the automatic lettering (with Apply)",
    "box.autoTitle": "Text box of line {n}: automatic",
  },
  ja: {
    "move.btn": "文字を動かす",
    "move.btnTitle": "このセリフをページの上に表示します。文字を見やすい場所へドラッグできます",
    "move.btnLine": "セリフ {n} の文字を動かす",
    "move.box": "セリフ {n}: ドラッグで移動、クリックで編集",
    "move.sent": "セリフ {n}: 写植中",
    "move.wait": "まだページに反映されていません。ここに文字入れするには{apply}を押してください。",
    "size.full": "文字はすでにスペースいっぱいです。テキスト枠を広げるか、セリフを短くしてください。",
    "nudge.left": "左へ動かす",
    "nudge.up": "上へ動かす",
    "nudge.down": "下へ動かす",
    "nudge.right": "右へ動かす",
    "line.auto": "テキスト枠を自動に",
    "line.autoTitle": "「反映」で、このセリフのテキスト枠を自動の写植に戻します",
    "box.autoTitle": "セリフ {n} のテキスト枠を自動に",
  },
  ko: {
    "move.btn": "글자 옮기기",
    "move.btnTitle": "이 대사를 페이지에서 보여 줘요. 글자를 더 알맞은 자리로 끌어 옮길 수 있어요.",
    "move.btnLine": "{n}번 대사 글자 옮기기",
    "move.box": "{n}번 대사: 끌면 이동, 누르면 편집",
    "move.sent": "{n}번 대사: 식자 중",
    "move.wait": "아직 페이지에 반영되지 않았어요. 여기에 식자하려면 {apply}을 누르세요.",
    "size.full": "글자가 이미 칸을 꽉 채웠어요. 텍스트 상자를 키우거나 대사를 줄여 보세요.",
    "nudge.left": "왼쪽으로 옮기기",
    "nudge.up": "위로 옮기기",
    "nudge.down": "아래로 옮기기",
    "nudge.right": "오른쪽으로 옮기기",
    "line.auto": "텍스트 상자 자동으로",
    "line.autoTitle": "이 대사의 텍스트 상자를 자동 식자로 되돌려요 (적용 시)",
    "box.autoTitle": "{n}번 대사의 텍스트 상자를 자동으로",
  },
};
const FRAMES_LANGS = ["en", "ja", "ko"];
/** The language now: the page's (web/i18n.js uiLang), else <html lang>, else English. */
function frLang() {
  if (typeof i18nTableLang === "function") return i18nTableLang("FRAMES_I18N", FRAMES_I18N);   // web/i18n.js: uiLang, <html lang>
  const h = String(document.documentElement.lang || "");
  return FRAMES_I18N[h] ? h : "en";
}
/** ft("box.line", {n}) in the language now; English, then the key itself, when a word is missing. */
function ft(key, vars) {
  let s = (typeof i18nTableWord === "function" ? i18nTableWord("FRAMES_I18N", FRAMES_I18N, frLang(), key) : undefined) ?? FRAMES_I18N.en[key] ?? key;
  if (vars) s = s.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? String(vars[k]) : m));
  return s;
}
