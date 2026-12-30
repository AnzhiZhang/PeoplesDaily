# Changelog

## [3.3.5](https://github.com/AnzhiZhang/PeoplesDaily/compare/v3.3.4...v3.3.5) (2026-12-30)


### Bug Fixes

* bound cleanup database waits and release worker lock first ([13558b3](https://github.com/AnzhiZhang/PeoplesDaily/commit/13558b3ed4918e710e3c50fe955b66000d8b4dd0))

## [3.3.4](https://github.com/AnzhiZhang/PeoplesDaily/compare/v3.3.3...v3.3.4) (2026-12-28)


### Bug Fixes

* retry failed scheduled task creation with backoff ([ca97e5f](https://github.com/AnzhiZhang/PeoplesDaily/commit/ca97e5f76f2eb987e1a48404c82b6e89771693f8))

## [3.3.3](https://github.com/AnzhiZhang/PeoplesDaily/compare/v3.3.2...v3.3.3) (2026-12-27)


### Bug Fixes

* let idle archive workers release database compute ([3abb074](https://github.com/AnzhiZhang/PeoplesDaily/commit/3abb07468f2798ff3af185a4d2fa0f226f313dcf))
* remove complete expired date directories ([7b020ec](https://github.com/AnzhiZhang/PeoplesDaily/commit/7b020ec9eb9cb36f11f0b44a9dc324757419f673))

## [3.3.2](https://github.com/AnzhiZhang/PeoplesDaily/compare/v3.3.1...v3.3.2) (2026-12-27)


### Bug Fixes

* identify files in access log details ([c66bfc3](https://github.com/AnzhiZhang/PeoplesDaily/commit/c66bfc3d5a6bcf1fd7d415e6fe9eb65a4bd26118))
* preserve analytics while applying cost parameters ([1a882be](https://github.com/AnzhiZhang/PeoplesDaily/commit/1a882be2056d0bda57430d500ba13ca6d4b6031e))

## [3.3.1](https://github.com/AnzhiZhang/PeoplesDaily/compare/v3.3.0...v3.3.1) (2026-12-27)


### Bug Fixes

* keep archive detail tabs in a stable order ([0f12d47](https://github.com/AnzhiZhang/PeoplesDaily/commit/0f12d4734f762ad0b35ff1b64fee21e6adb7b8cf))

## [3.3.0](https://github.com/AnzhiZhang/PeoplesDaily/compare/v3.2.0...v3.3.0) (2026-12-27)


### Features

* add authenticated email unsubscribe page ([b6bee0a](https://github.com/AnzhiZhang/PeoplesDaily/commit/b6bee0a41e4d9ec9ed9f0d2a061cefe38f07a159))
* add shared signed access to private archive files ([fb55604](https://github.com/AnzhiZhang/PeoplesDaily/commit/fb55604777507b65a799f592c503c22cfd91935d))
* browse archived issues in a monthly calendar ([ef76393](https://github.com/AnzhiZhang/PeoplesDaily/commit/ef763939a12c7dbfb73bd7205b2bb038c036df91))
* cache frontend API data with TanStack Query ([d18035a](https://github.com/AnzhiZhang/PeoplesDaily/commit/d18035a97cb1e8ef4814ddf2a52bab784ddbb08b))
* expand dashboard and archive analytics ([6f289bc](https://github.com/AnzhiZhang/PeoplesDaily/commit/6f289bc7f65aea58a0e92a2bb32a07c639a721ab))


### Bug Fixes

* align page widths across the site ([25a575c](https://github.com/AnzhiZhang/PeoplesDaily/commit/25a575ca145d8c241c8e71c57017804f5470e71d))
* handle PostgreSQL numeric sums in analytics ([fb1e636](https://github.com/AnzhiZhang/PeoplesDaily/commit/fb1e636e1f8e61c7795c97d50f19cbd4e932b23d))
* link daily emails to archive detail pages ([ae56402](https://github.com/AnzhiZhang/PeoplesDaily/commit/ae564020ce0b31e667f63576ffc99244c1a72aab))
* use permanent PDF reading links in daily emails ([f641d8a](https://github.com/AnzhiZhang/PeoplesDaily/commit/f641d8ad13eb313b808725c00fcb92a25d681023))

## [3.2.0](https://github.com/AnzhiZhang/PeoplesDaily/compare/v3.1.1...v3.2.0) (2026-12-27)


### Features

* improve issue navigation and filter execution history ([29ded3b](https://github.com/AnzhiZhang/PeoplesDaily/commit/29ded3b3bf7bb7214b067056fdc6ad4c60a91edd))


### Bug Fixes

* recover worker after database lock connection loss ([f21ef79](https://github.com/AnzhiZhang/PeoplesDaily/commit/f21ef793dc5cbb21875989af6e264497866d7655))
* save Telegram delivery once per attempt ([3c6ecb0](https://github.com/AnzhiZhang/PeoplesDaily/commit/3c6ecb08cf30dd42a8cce255782710f74ac91789))
* show a fallback for untitled articles ([e91bfe7](https://github.com/AnzhiZhang/PeoplesDaily/commit/e91bfe73cd994953e00e41418cd238dc15e2021c))
* skip completed email publications on rerun ([9dc1cdc](https://github.com/AnzhiZhang/PeoplesDaily/commit/9dc1cdc7f1af2183898456c9a184cfdc07fe2743))

## [3.1.1](https://github.com/AnzhiZhang/PeoplesDaily/compare/v3.1.0...v3.1.1) (2026-12-26)


### Bug Fixes

* confirm task actions and restrict retries to unsuccessful runs ([fee03a2](https://github.com/AnzhiZhang/PeoplesDaily/commit/fee03a207c2e859bfde9f85eb891cb6792f36002))
* fall back to source PDF when legacy page HTML is missing ([9a0bf72](https://github.com/AnzhiZhang/PeoplesDaily/commit/9a0bf728424e997a4accba176d690a88bcf3fda5))
* require confirmation before creating any task ([193d58d](https://github.com/AnzhiZhang/PeoplesDaily/commit/193d58dbb997487a56a02f77a9159e65474baabb))

## [3.1.0](https://github.com/AnzhiZhang/PeoplesDaily/compare/v3.0.0...v3.1.0) (2026-12-25)


### Features

* allow selecting steps for manual archive tasks ([2690219](https://github.com/AnzhiZhang/PeoplesDaily/commit/269021919cc018f532ebd123dfa0cca09459eac8))


### Bug Fixes

* avoid duplicate page numbers in issue headings ([6614a1d](https://github.com/AnzhiZhang/PeoplesDaily/commit/6614a1d33a1d4e6aeb1384644e0e27f6227716e0))
* restore default OSS upload behavior ([456900c](https://github.com/AnzhiZhang/PeoplesDaily/commit/456900cb7cd478fd53c42f2f7e7538f12d778f63))
* use recipient nicknames in email headers ([001c77a](https://github.com/AnzhiZhang/PeoplesDaily/commit/001c77a07404e277f96230d47197501f906caa30))

## [3.0.0](https://github.com/AnzhiZhang/PeoplesDaily/compare/v2.7.3...v3.0.0) (2026-12-25)


### ⚠ BREAKING CHANGES

* Remove the main.py entry point, YAML configuration, and data.json/status.json persistence. Existing deployments must initialize the database, migrate historical content, recipient subscriptions and delivery state, and adopt the new environment configuration and application entry point.

### Features

* rebuild as a web-based newspaper archive ([10b18cb](https://github.com/AnzhiZhang/PeoplesDaily/commit/10b18cb11a0243685b8d1ab44ebd66c17bf4165b))


### Bug Fixes

* center commentary label text within its background ([1fce7ea](https://github.com/AnzhiZhang/PeoplesDaily/commit/1fce7ea8a6009115f1db91026a34c7a8662f3524))
* wrap image text without broken punctuation or clipped words ([fa0e004](https://github.com/AnzhiZhang/PeoplesDaily/commit/fa0e004dd6e48c678a811698b17ff299f75a2ca7))

## [2.7.3](https://github.com/AnzhiZhang/PeoplesDaily/compare/v2.7.2...v2.7.3) (2026-12-12)


### Bug Fixes

* isolate delivery failures and prevent duplicate Telegram sends ([56d761e](https://github.com/AnzhiZhang/PeoplesDaily/commit/56d761e37a5d3bf8534376ba2ea474ccba02336f))
* select Simplified Chinese glyphs for image fonts ([1b38605](https://github.com/AnzhiZhang/PeoplesDaily/commit/1b386058a7b75e72dc30e7f3dc42a96f313164e4))

## [2.7.2](https://github.com/AnzhiZhang/PeoplesDaily/compare/v2.7.1...v2.7.2) (2026-11-11)


### Bug Fixes

* show page numbers in Telegram digest source links ([a5bb107](https://github.com/AnzhiZhang/PeoplesDaily/commit/a5bb107fcdb92463ac6271604d9ba1cbd9058931))

## [2.7.1](https://github.com/AnzhiZhang/PeoplesDaily/compare/v2.7.0...v2.7.1) (2026-11-10)


### Bug Fixes

* clarify image digest response constraints ([b6b1a63](https://github.com/AnzhiZhang/PeoplesDaily/commit/b6b1a63f8b86c51403f9d73e38cfa6f1a3b36e8a))
* preserve all digest items in generated images ([96cf494](https://github.com/AnzhiZhang/PeoplesDaily/commit/96cf4949656da93bee4bbd27de7dac72558cad40))
* relax image commentary length validation ([6efe91b](https://github.com/AnzhiZhang/PeoplesDaily/commit/6efe91bc9007349a706e9cb00a78405d7f2ce41e))

## [2.7.0](https://github.com/AnzhiZhang/PeoplesDaily/compare/v2.6.0...v2.7.0) (2026-11-10)


### Features

* upload generated images to OSS ([e6d9bd4](https://github.com/AnzhiZhang/PeoplesDaily/commit/e6d9bd49b98021c276e3eadb16beff427fcd3c65))

## [2.6.0](https://github.com/AnzhiZhang/PeoplesDaily/compare/v2.5.1...v2.6.0) (2026-11-10)


### Features

* publish generated images in Telegram albums ([47aca4f](https://github.com/AnzhiZhang/PeoplesDaily/commit/47aca4f17e94239047be57d693d57ec86710dbea))


### Bug Fixes

* save missing config defaults before validation ([df0a3ae](https://github.com/AnzhiZhang/PeoplesDaily/commit/df0a3aeea0fe35ddbd1aa83dbd742e54070f797a))

## [2.5.1](https://github.com/AnzhiZhang/PeoplesDaily/compare/v2.5.0...v2.5.1) (2026-11-08)


### Bug Fixes

* unify date formatting across daily posts and cards ([9e0b8f8](https://github.com/AnzhiZhang/PeoplesDaily/commit/9e0b8f8c3fe83a23f0c96be34ac76dddb1138359))

## [2.5.0](https://github.com/AnzhiZhang/PeoplesDaily/compare/v2.4.0...v2.5.0) (2026-11-08)


### Features

* attach Telegram contents to digest discussion thread ([e598f60](https://github.com/AnzhiZhang/PeoplesDaily/commit/e598f604a96f2c7622f8b2cb35b5e009dfa79467))
* publish daily reading cards to X ([9dda290](https://github.com/AnzhiZhang/PeoplesDaily/commit/9dda2908b4183cc2fcf71b069516bb0f784bff76))

## [2.4.0](https://github.com/AnzhiZhang/PeoplesDaily/compare/v2.3.1...v2.4.0) (2026-10-06)


### Features

* run digest generation and telegram digest asynchronously ([ef9b37c](https://github.com/AnzhiZhang/PeoplesDaily/commit/ef9b37c39ac733ae66c2868fefd687dd94713e0b))

## [2.3.1](https://github.com/AnzhiZhang/PeoplesDaily/compare/v2.3.0...v2.3.1) (2026-09-25)


### Bug Fixes

* use pipe separator in digest header ([402a74d](https://github.com/AnzhiZhang/PeoplesDaily/commit/402a74dcd99f0775f2a0db2baf31d9da5bc7bc01))

## [2.3.0](https://github.com/AnzhiZhang/PeoplesDaily/compare/v2.2.0...v2.3.0) (2026-09-25)


### Features

* add AI daily digest ([ff847f4](https://github.com/AnzhiZhang/PeoplesDaily/commit/ff847f4818a0133b4de1ea52ce61dfcb8f4cc34e))
* add debug logging option ([6045b81](https://github.com/AnzhiZhang/PeoplesDaily/commit/6045b8184747d5b9702b490c15b009d298b46dc6))

## [2.2.0](https://github.com/AnzhiZhang/PeoplesDaily/compare/v2.1.1...v2.2.0) (2026-05-11)


### Features

* idempotent retries via per-day status.json ([8391c8f](https://github.com/AnzhiZhang/PeoplesDaily/commit/8391c8fb091bfd4ddf4f4fd6317e772fea4722eb))

## [2.1.1](https://github.com/AnzhiZhang/PeoplesDaily/compare/v2.1.0...v2.1.1) (2026-02-11)


### Bug Fixes

* comment out telegram PDF sending ([2a7971e](https://github.com/AnzhiZhang/PeoplesDaily/commit/2a7971ed9552f404b43a1262a0235382f1d11adc))

## [2.1.0](https://github.com/AnzhiZhang/PeoplesDaily/compare/v2.0.1...v2.1.0) (2026-02-10)


### Features

* add Telegram channel integration ([ffbaa42](https://github.com/AnzhiZhang/PeoplesDaily/commit/ffbaa424b4496474bb64707faa6030fa2b1b6c36))

## [2.0.1](https://github.com/AnzhiZhang/PeoplesDaily/compare/v2.0.0...v2.0.1) (2025-11-08)


### Bug Fixes

* update config file path ([0b81341](https://github.com/AnzhiZhang/PeoplesDaily/commit/0b813410be213a5594419ce515d5cacf20c577e6))

## [2.0.0](https://github.com/AnzhiZhang/PeoplesDaily/compare/v1.7.0...v2.0.0) (2025-11-08)


### ⚠ BREAKING CHANGES

* move config to yaml

### Features

* add unsubscribe link functionality to email configuration ([26498ad](https://github.com/AnzhiZhang/PeoplesDaily/commit/26498ad9f3b4569eb81a41a68133626037d1b66e))
* move config to yaml ([1529113](https://github.com/AnzhiZhang/PeoplesDaily/commit/15291138bb502a81233e83eea817e0734e405c50))

## [1.7.0](https://github.com/AnzhiZhang/PeoplesDaily/compare/v1.6.1...v1.7.0) (2025-10-20)


### Features

* 🔒 add TLS for secure email connection ([fbd9f4a](https://github.com/AnzhiZhang/PeoplesDaily/commit/fbd9f4a5d677bd13aa1fee26b58c044bfcf1dc7e))

## [1.6.1](https://github.com/AnzhiZhang/PeoplesDaily/compare/v1.6.0...v1.6.1) (2025-08-11)


### Build System

* ⬆️ upgrade Python to 3.13 ([8bb3e53](https://github.com/AnzhiZhang/PeoplesDaily/commit/8bb3e53920323e6be3a05573389245ab3ffff2e3))

## [1.6.0](https://github.com/AnzhiZhang/PeoplesDaily/compare/v1.5.0...v1.6.0) (2025-01-16)


### Features

* 🚸 update argument help ([5588849](https://github.com/AnzhiZhang/PeoplesDaily/commit/5588849879b84bb0dfb1d4611553eef9b73c00e6))


### Bug Fixes

* 🥅 catch send email error ([3406990](https://github.com/AnzhiZhang/PeoplesDaily/commit/3406990fcf3fd5d9ead9cc5ec8643ab9505bdd39))

## [1.5.0](https://github.com/AnzhiZhang/PeoplesDaily/compare/v1.4.0...v1.5.0) (2024-12-19)


### Features

* ✨ add threads command ([c27c61d](https://github.com/AnzhiZhang/PeoplesDaily/commit/c27c61d8b4448ada0f46d05edaa1bf8b56aaee21))
* ✨ set maximum 10 mins timeout ([da7c697](https://github.com/AnzhiZhang/PeoplesDaily/commit/da7c697320d76fb8edfbeec9c3d3326c1ddca596))
* 🚸 update help messages ([a4cfe0b](https://github.com/AnzhiZhang/PeoplesDaily/commit/a4cfe0b8ef9ea41c84639d504db18f513c96d84d))


### Bug Fixes

* 🩹 set retry timer thread name ([df22616](https://github.com/AnzhiZhang/PeoplesDaily/commit/df226162176ab84296d08e4fd3be537912e2f51b))

## [1.4.0](https://github.com/AnzhiZhang/PeoplesDaily/compare/v1.3.0...v1.4.0) (2024-12-04)


### Features

* ✨ add oss pretty endpoint ([4cf2533](https://github.com/AnzhiZhang/PeoplesDaily/commit/4cf2533b39beae2baed441e07544849c385de55a))
* ✨ delay download pdf to add pages ([67829d8](https://github.com/AnzhiZhang/PeoplesDaily/commit/67829d8de89f6f012c189ab2a0d10b4e9eb8a3a7))


### Bug Fixes

* 👽️ fix due to external changes ([500fd51](https://github.com/AnzhiZhang/PeoplesDaily/commit/500fd514c69728439a1c4878b4b35002141a4e27))

## [1.3.0](https://github.com/AnzhiZhang/PeoplesDaily/compare/v1.2.0...v1.3.0) (2024-10-02)


### Features

* ✨ add bookmarks in merged PDF ([8bf09ff](https://github.com/AnzhiZhang/PeoplesDaily/commit/8bf09ffc1fc303b3af429b826ae4af35a7ab58d2))


### Bug Fixes

* 🐛 fix multiple `To` headers in email ([054e794](https://github.com/AnzhiZhang/PeoplesDaily/commit/054e7947bf2d16ff04cdff7458b584cac8e1be43))

## [1.2.0](https://github.com/AnzhiZhang/PeoplesDaily/compare/v1.1.0...v1.2.0) (2024-09-23)


### Features

* ✨ acept command line input ([c08db83](https://github.com/AnzhiZhang/PeoplesDaily/commit/c08db83b80821efb39211a1422a63b836991ea1a))
* ✨ check page count and retry ([f64ab87](https://github.com/AnzhiZhang/PeoplesDaily/commit/f64ab879f843349c9f8f55d27c621e3c2c5a15eb))
* ✨ update data path ([5b28ad5](https://github.com/AnzhiZhang/PeoplesDaily/commit/5b28ad54c57b64dc6795ea6ba7514e68173a131d))
* ✨ update oss path ([7efa84e](https://github.com/AnzhiZhang/PeoplesDaily/commit/7efa84e32e3ddca0ec23b962d3a246938168786c))
* 🔊 add log message ([140c998](https://github.com/AnzhiZhang/PeoplesDaily/commit/140c998fc5013462548267c0bd8da78655efa2f4))
* 🔊 add log message ([1b47e9c](https://github.com/AnzhiZhang/PeoplesDaily/commit/1b47e9c390348382bed53a164cc1f826fcd26ab6))
* 🔊 use logging.Logger ([4a5a021](https://github.com/AnzhiZhang/PeoplesDaily/commit/4a5a021ec1fd762b2af809cd4eb7a81a843eb2ad))


### Bug Fixes

* 🐛 fix error handing ([47fa2fb](https://github.com/AnzhiZhang/PeoplesDaily/commit/47fa2fb747b608276a181d98752d18a70a9cec79))
* 🐛 fix read and log config ([f7a1041](https://github.com/AnzhiZhang/PeoplesDaily/commit/f7a104172ef75fc4db2d3c002beabcde7348b142))
* 🔊 check before log page count ([ff6122f](https://github.com/AnzhiZhang/PeoplesDaily/commit/ff6122fe1ac49b49f5e991b689b9666c13282e53))
* 🔊 update log message ([f82ec82](https://github.com/AnzhiZhang/PeoplesDaily/commit/f82ec820a88d989c213959a462b2c3af45161674))
* 🥅 catch more errors ([eb0d78d](https://github.com/AnzhiZhang/PeoplesDaily/commit/eb0d78d9058d80a41e8e1ca9bfb22ecea7e366d6))

## [1.1.0](https://github.com/AnzhiZhang/PeoplesDaily/compare/v1.0.2...v1.1.0) (2024-09-04)


### Features

* ✨ add oss url in email ([e156be4](https://github.com/AnzhiZhang/PeoplesDaily/commit/e156be4ee391a4913a1ac82df91176440e5f9ea0))
* ✨ add upload to oss ([d5f1646](https://github.com/AnzhiZhang/PeoplesDaily/commit/d5f16469937dcc7e755b7d40fd6c2ece3f8d5741))
* ✨ allow set with_attachment in schedule task ([75c5f09](https://github.com/AnzhiZhang/PeoplesDaily/commit/75c5f095a2006399de67c5d8631fe19b061a5ef5))
* ✨ set schedule task run at 22:00 ([325c3b0](https://github.com/AnzhiZhang/PeoplesDaily/commit/325c3b0ea47260ed5047b3dac4620513910b9e7c))
* ✨ set schedule task run at 23:00 ([593e505](https://github.com/AnzhiZhang/PeoplesDaily/commit/593e50528fe114ae104261871e96037294bc315b))
* 🔇 disable pypdf warnings ([408e5ab](https://github.com/AnzhiZhang/PeoplesDaily/commit/408e5ab5ab2f682dce113254f7066526e5f6ba02))
* 🔊 update log ([39b2031](https://github.com/AnzhiZhang/PeoplesDaily/commit/39b20316e6ac13da003bc6576cb029d628cd6e33))
* 🔒️ use AuthV4 for upload to oss ([e7c65db](https://github.com/AnzhiZhang/PeoplesDaily/commit/e7c65dbbae42b54ce5b47c750f78af173ed66bf9))


### Bug Fixes

* 🐛 add with_attachment arg ([fdff31c](https://github.com/AnzhiZhang/PeoplesDaily/commit/fdff31cd1ac497dd1c62e8e32c036e9726b70ac3))
* 🐛 fix data dir ([bd850ac](https://github.com/AnzhiZhang/PeoplesDaily/commit/bd850aca78f2e9d8834be180b83e71d0f46ada97))
* 🐛 fix get oss config from environ ([2793c7b](https://github.com/AnzhiZhang/PeoplesDaily/commit/2793c7bdf1f83f6e4f4cdb78c68b62a593bb2bd0))
* 🐛 fix import path ([d0d52cf](https://github.com/AnzhiZhang/PeoplesDaily/commit/d0d52cf72e0488ffb6acc521290bb891b4304dc7))
* 🔇 log config on start ([6a9aa90](https://github.com/AnzhiZhang/PeoplesDaily/commit/6a9aa90b4b90a3de139a25131d04c34076ccc88a))

## [1.0.2](https://github.com/AnzhiZhang/PeoplesDaily/compare/v1.0.1...v1.0.2) (2024-09-01)


### Bug Fixes

* 🔊 log when email disabled ([67db9a1](https://github.com/AnzhiZhang/PeoplesDaily/commit/67db9a1fd0c7c7dd058f7fc8bfcaacc54d64cdbf))

## [1.0.1](https://github.com/AnzhiZhang/PeoplesDaily/compare/v1.0.0...v1.0.1) (2024-09-01)


### Bug Fixes

* 🐛 fix imports ([ba4a5ea](https://github.com/AnzhiZhang/PeoplesDaily/commit/ba4a5ea018a82e1913844c5f7a07ffc3a74c962f))

## 1.0.0 (2024-09-01)


### Features

* ✨ add data to GitHub outputs ([60c6c16](https://github.com/AnzhiZhang/PeoplesDaily/commit/60c6c16399e196f009240432591ebb06feab40cc))
* ✨ add schedule_task ([cc1fe0e](https://github.com/AnzhiZhang/PeoplesDaily/commit/cc1fe0e85ca68599943efc1d59c20e5b03bb7214))
* ✨ add send_email ([d34b24b](https://github.com/AnzhiZhang/PeoplesDaily/commit/d34b24be85f705c3cd00d40bdb8e9a574e49187c))
* ✨ refactor and clean ([3468c03](https://github.com/AnzhiZhang/PeoplesDaily/commit/3468c0355802ffd3efc161058b84393ff73f8d4c))
* 🔊 add email config log ([66452dc](https://github.com/AnzhiZhang/PeoplesDaily/commit/66452dc2b76698c773b63b71db5379f61bbfe904))
* **release:** add url in release body ([88f73f3](https://github.com/AnzhiZhang/PeoplesDaily/commit/88f73f3eb8cb4c49b7276648e826f60b9ca95056))


### Bug Fixes

* 👽️ update deprecated code ([7d1bb28](https://github.com/AnzhiZhang/PeoplesDaily/commit/7d1bb287f4553f6a2d2a113a07508211de89b3b0))
* 💚 fix github output multiline ([0213608](https://github.com/AnzhiZhang/PeoplesDaily/commit/02136089bb94565999fd2ffc30a33c98f9c3cf3c))
* 🩹 add EmailConfig to __all__ ([8060f1d](https://github.com/AnzhiZhang/PeoplesDaily/commit/8060f1d7187a79a41547ab235df388ece54a52c4))
* 🩹 fix args description ([d8e9f49](https://github.com/AnzhiZhang/PeoplesDaily/commit/d8e9f496454689dbb0ed273883e291da3b938a93))
* 🩹 set --write-github-output default value ([0beb521](https://github.com/AnzhiZhang/PeoplesDaily/commit/0beb521cb9c2a8dd95d6901743f585c48f71c97e))
* **time:** server time is utc time ([a186902](https://github.com/AnzhiZhang/PeoplesDaily/commit/a186902aecc1c593b6065ccdc74e3edd9aaa24ee))
