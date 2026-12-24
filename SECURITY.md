# Security policy

**English** · Found a weakness? Write to **contact@willtoon.com**. Please do not open a public issue for it.
**日本語** · 脆弱性を見つけた場合は **contact@willtoon.com** までご連絡ください。公開の issue には書かないでください。
**한국어** · 취약점을 발견하셨다면 **contact@willtoon.com**(으)로 알려 주세요. 공개 이슈에는 올리지 말아 주세요.


## How to report
- E-mail **contact@willtoon.com** with: what you found, the steps or a small proof that shows it, the release or commit you
  tested, and how you want to be named in the thanks list (or that you want no name).
- Use made-up pages only. Do not send us anyone else's pages or data.
- We confirm that we got your report within 7 days, tell you what we think of it, and keep you told until
  it is fixed. We are a very small team; we say so when something takes longer.

## What is in scope
Everything in this repository:
- the page (`web/`), the local agent bridge (`mcp/`), and the local app (`transapp/`).

We most want to hear about:
- a way for a site you visit, or a computer your settings do not let in, to read, make, change or delete
  projects through the app's local API (`transapp/server.py`, the Host and Origin checks of `_guard_middleware`);
- a picture, archive (`.zip`, `.cbz`, `.rar`, `.7z`, `.epub`), PDF or link that makes the app run code, read or
  write a file outside its data folder, or get past its size and page limits (`transapp/download.py`,
  `transapp/pageimport.py`);
- a way for the local agent bridge (`mcp/`) to do more than the tools it lists (`mcp/tools.json`);
- text in a page, a project or a file name that makes the page run script, or a way around its Subresource
  Integrity (`web/index.html`);
- pages, lines or names that leave the computer, other than to a translator endpoint you set yourself
  (`[llm] mode = "external"`, see the README's privacy part).

## What is out of scope
- Load or flood tests, spam, social engineering of people, physical attacks, attacks on a user's own device.
- Reports from automated scanners without a shown effect; missing headers or settings without a way to misuse them.

## Safe harbor
If you look for weaknesses in good faith and within this policy, **we will not take legal action against you and will not
ask anyone else to**, and we treat your research as authorised. In good faith means: you use only
made-up data; you stop and tell us as soon as you reach anyone else's data, and you keep none of it;
you give us a fair time to fix the problem before you speak about it publicly. If someone else takes
action against you for research that followed this policy, we will make it known that it was authorised.

## Disclosure
We fix first, then publish: what was wrong, which releases were affected, what changed, and (with your consent) who found
it. We ask for up to 90 days from your report before you publish; if we need longer we say why, and if the issue is
already public or being misused we move faster. Fixes are ordinary public commits; a serious one also gets a note in the
release and in this repository.

## Thanks
We cannot pay rewards for now. Everyone who reports a real weakness is thanked here, by the name they choose:

_(nobody yet)_

## Supported versions
| Version | Supported |
|---|---|
| The latest commit of the default branch (also for the local app) | ✅ |
| Older tags and releases | ❌ (update to the latest) |
