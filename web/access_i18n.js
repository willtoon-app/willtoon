// SPDX-License-Identifier: AGPL-3.0-only
// The words of the access key box (a server of this app with an access key, web/access.js) in English, Japanese and
// Korean: the same keys in all three. They join the page's dictionary (web/i18n.js I18N) once the page's scripts have
// loaded (this file is loaded in <head>, before i18n.js), so data-i18n attributes and t() find them like any other word.
"use strict";
const ACCESS_I18N = {
  en: {
    "access.h2": "Access key",
    "access.label": "Access key",
    "access.remember": "Remember on this device",
    "access.note": "The key stays in this browser and is sent only to this server. Not ticked: this tab keeps it until you close it. Ticked: this browser keeps it until you forget it in Settings.",
    "access.ok": "Continue",
    "access.cancel": "Cancel",
    "access.setH": "Access key",
    "access.setHelp": "This browser keeps the access key of this server. On a shared device, forget it when you are done.",
    "access.forget": "Forget the access key on this device",
    "access.dlFail": "The download did not start: {msg}",
  },
  ja: {
    "access.h2": "アクセスキー",
    "access.label": "アクセスキー",
    "access.remember": "この端末に保存する",
    "access.note": "キーはこのブラウザ内に残り、このサーバーにだけ送られます。チェックなし：このタブを閉じるまで保持します。チェックあり：設定で消すまで、このブラウザが保持します。",
    "access.ok": "続ける",
    "access.cancel": "キャンセル",
    "access.setH": "アクセスキー",
    "access.setHelp": "このブラウザは、このサーバーのアクセスキーを保持しています。共用の端末では、使い終わったら消してください。",
    "access.forget": "この端末のアクセスキーを消す",
    "access.dlFail": "ダウンロードを開始できませんでした：{msg}",
  },
  ko: {
    "access.h2": "접속 키",
    "access.label": "접속 키",
    "access.remember": "이 기기에 저장",
    "access.note": "키는 이 브라우저 안에만 저장되며 이 서버로만 전송돼요. 체크하지 않으면 이 탭을 닫을 때까지만, 체크하면 설정에서 지울 때까지 이 브라우저에 보관돼요.",
    "access.ok": "계속",
    "access.cancel": "취소",
    "access.setH": "접속 키",
    "access.setHelp": "이 브라우저가 이 서버의 접속 키를 보관하고 있어요. 함께 쓰는 기기라면 다 쓴 뒤 지우세요.",
    "access.forget": "이 기기의 접속 키 지우기",
    "access.dlFail": "내려받기를 시작하지 못했어요: {msg}",
  },
};
// into the page's dictionary: at once when web/i18n.js is already loaded, else when the document has loaded (before
// i18n.js and app.js run their own start, whose listeners come later); without i18n.js the page keeps its English texts
function accessI18nJoin() {
  if (typeof I18N !== "undefined") for (const l of Object.keys(ACCESS_I18N)) if (I18N[l]) Object.assign(I18N[l], ACCESS_I18N[l]);
}
if (typeof I18N !== "undefined") accessI18nJoin(); else document.addEventListener("DOMContentLoaded", accessI18nJoin);
