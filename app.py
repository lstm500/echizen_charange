"""Streamlit app for 大岡越前チャレンジ「赤い電車」."""
import logging
import os
from urllib.parse import urlsplit
from uuid import UUID

import requests
import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError


CASE_ID = "red_train"
LEVELS = {"beginner", "intermediate", "advanced"}
GAME_KEY = "oka_game"
SAVE_KEY = "oka_save_result"
LOGGER = logging.getLogger(__name__)


def setting(name):
    value = os.getenv(name)
    if value is None:
        try:
            value = st.secrets.get(name)
        except StreamlitSecretNotFoundError:
            return ""
    return value.strip() if isinstance(value, str) else ""


def supabase_config():
    url = setting("SUPABASE_URL").rstrip("/")
    key = setting("SUPABASE_SECRET_KEY") or setting("SUPABASE_SERVICE_ROLE_KEY")
    if not url or not key:
        return None
    parsed = urlsplit(url)
    local_http = parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    if not (parsed.scheme == "https" or local_http) or not parsed.hostname:
        return None
    if parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment:
        return None
    return url, key


def save_completion(config, event):
    if not config or not isinstance(event, dict):
        return None
    raw_id, level = event.get("attempt_id"), event.get("level")
    if not isinstance(raw_id, str) or len(raw_id) != 36:
        return None
    if not isinstance(level, str) or level not in LEVELS:
        return None
    try:
        attempt_id = str(UUID(raw_id))
    except ValueError:
        return None
    url, key = config
    headers = {"apikey": key, "Prefer": "resolution=ignore-duplicates,return=minimal"}
    # Legacy service_role keys are JWTs. Modern secret keys go only in apikey.
    if not key.startswith("sb_secret_"):
        headers["Authorization"] = f"Bearer {key}"
    try:
        response = requests.post(
            f"{url}/rest/v1/oka_challenge_attempts",
            params={"on_conflict": "attempt_id"},
            headers=headers,
            json={"attempt_id": attempt_id, "case_id": CASE_ID, "level": level},
            timeout=(3, 6),
            allow_redirects=False,
        )
        status = "saved" if 200 <= response.status_code < 300 else "failed"
        if status == "failed":
            LOGGER.warning("Supabase completion save returned HTTP %s", response.status_code)
    except requests.RequestException as error:
        status = "failed"
        LOGGER.warning("Supabase completion save failed (%s)", type(error).__name__)
    return {"attempt_id": attempt_id, "status": status}


def main():
    st.set_page_config(page_title="大岡越前チャレンジ｜赤い電車", page_icon="🚂", layout="wide")
    st.html("""
        <style>
        [data-testid="stHeader"] { visibility: hidden; }
        [data-testid="stMainBlockContainer"] { padding: 0; max-width: none; }
        </style>
    """)
    config = supabase_config()

    def on_completion():
        component_state = st.session_state.get(GAME_KEY)
        event = component_state.get("completion") if component_state else None
        previous = st.session_state.get(SAVE_KEY)
        if previous and previous["status"] == "saved" and isinstance(event, dict):
            if previous["attempt_id"] == event.get("attempt_id"):
                return
        result = save_completion(config, event)
        if result:
            st.session_state[SAVE_KEY] = result

    game = st.components.v2.component(
        "oka_challenge", html=GAME_HTML, css=GAME_CSS, js=GAME_JS,
    )
    game(
        key=GAME_KEY,
        data={"saveEnabled": config is not None, "result": st.session_state.get(SAVE_KEY)},
        on_completion_change=on_completion,
    )


GAME_HTML = r'''<div class="oka-game" lang="ja">
<header><div class="bar"><span class="brand">大岡越前チャレンジ</span><label><input id="voice" type="checkbox" checked> 読み上げ</label></div></header>
<main>
<section class="case" aria-labelledby="case-title">
  <div><small>第1話</small><h1 id="case-title">赤い電車は、どっちが先？</h1><p>赤い電車のおもちゃが一つ。はるも、そうたも「ぼくが先に使いたい」と言っています。二人に話を聞いて、どうするか決めてください。</p></div>
  <div class="art" aria-hidden="true"><div class="rail"></div><div class="toy"><i></i><i></i><i></i></div></div>
</section>
<div class="mode-row">
  <label for="level">むずかしさ</label>
  <select id="level" aria-describedby="level-description">
    <option value="beginner">しょきゅう</option><option value="intermediate">ちゅうきゅう</option><option value="advanced">じょうきゅう</option>
  </select>
  <p id="level-description"></p>
</div>
<section class="procedure" aria-label="仲裁の手順">
  <nav class="steps" aria-label="仲裁の手順">
    <button type="button" data-step="1"><span class="step-index">1</span>聞く</button>
    <button type="button" data-step="2"><span class="step-index">2</span>考える</button>
  </nav>
  <div id="step-content">
    <h2 id="step-title" tabindex="-1"></h2>
    <p class="step-lead" id="step-lead"></p>
    <div class="step-help" id="step-help" hidden>
      <button type="button" id="step-hint-button" aria-controls="step-hint" aria-expanded="false">考え方のヒント</button>
      <p class="hint" id="step-hint" hidden></p>
    </div>
    <div class="person-grid" aria-label="聞き取りメモ">
      <section class="person-card person-a" aria-labelledby="name-a">
        <h3 id="name-a"><span><span class="person-token">A</span>はる</span><span class="memo-label">聞き取りメモ</span></h3>
        <ul id="notes-a"></ul>
        <form class="compose" id="quick-form-a">
          <label for="quick-field-a">はるへの質問</label>
          <textarea id="quick-field-a" placeholder="ここにかく" rows="1" maxlength="400" required></textarea>
          <div class="controls">
            <button type="button" id="quick-mic-a">🎙 声で聞く</button>
            <button type="submit" class="primary">質問する</button>
            <button type="button" data-question-hint="a" aria-controls="question-hint-a" aria-expanded="false">質問のヒント</button>
          </div>
          <p class="hint" id="question-hint-a" hidden></p>
          <p class="status" id="quick-status-a" role="status"></p>
          <p class="reply" id="quick-reply-a" role="status"></p>
          <div class="controls" id="follow-up-a" hidden></div>
        </form>
      </section>
      <section class="person-card person-b" aria-labelledby="name-b">
        <h3 id="name-b"><span><span class="person-token">B</span>そうた</span><span class="memo-label">聞き取りメモ</span></h3>
        <ul id="notes-b"></ul>
        <form class="compose" id="quick-form-b">
          <label for="quick-field-b">そうたへの質問</label>
          <textarea id="quick-field-b" placeholder="ここにかく" rows="1" maxlength="400" required></textarea>
          <div class="controls">
            <button type="button" id="quick-mic-b">🎙 声で聞く</button>
            <button type="submit" class="primary">質問する</button>
            <button type="button" data-question-hint="b" aria-controls="question-hint-b" aria-expanded="false">質問のヒント</button>
          </div>
          <p class="hint" id="question-hint-b" hidden></p>
          <p class="status" id="quick-status-b" role="status"></p>
          <p class="reply" id="quick-reply-b" role="status"></p>
          <div class="controls" id="follow-up-b" hidden></div>
        </form>
      </section>
    </div>
    <section class="conditions" id="conditions" hidden>
      <h3>まだ分からないこと</h3>
      <ul id="condition-list"></ul>
    </section>
    <p id="note-guide" hidden>案を決めるときに使ったメモを選べるよ。</p>
    <form id="verdict-form" hidden>
      <label for="verdict">どうする？ なぜそうする？</label>
      <textarea id="verdict" maxlength="600" rows="3" required></textarea>
      <div class="controls">
        <button type="button" id="verdict-mic">🎙 声で入れる</button>
        <button type="button" id="check-verdict">案と理由をたしかめる</button>
        <button class="decide" type="submit">二人に案を伝える</button>
      </div>
      <p class="status" id="verdict-status" role="status"></p>
      <div class="hint" id="verdict-check" role="status" hidden></div>
    </form>
    <div id="outcome" hidden>
      <p class="verdict-line" id="verdict-line" tabindex="-1"></p>
      <div class="reactions" id="reactions" aria-label="二人の返事"></div>
      <h3>案と理由のふりかえり</h3>
      <p id="verdict-review"></p>
    </div>
    <div class="stage-actions">
      <div class="controls">
        <button type="button" id="listen-again" data-go="1" hidden>二人に聞く</button>
        <button type="button" id="revise" hidden>案を考え直す</button>
        <button type="button" class="primary" id="settle" hidden>この案で決める</button>
        <button type="button" class="primary" id="next-step">考えるへ</button>
        <button type="button" id="restart" hidden>最初から遊ぶ</button>
      </div>
      <p id="settled" role="status" hidden>この案に決めました。</p>
      <p id="save-status" class="status" role="status" hidden></p>
      <button type="button" id="retry-save" hidden>保存をもう一度ためす</button>
    </div>
    <details class="history" id="history" hidden>
      <summary>これまでの質問と返事</summary>
      <div class="conversation" id="conversation" aria-label="会話" tabindex="0"></div>
    </details>
  </div>
</section>
</main>
</div>
'''

GAME_CSS = r'''
.oka-game{color-scheme:light;--ink:#163934;--paper:#f8f4e9;--white:#fffdf7;--line:#dcd8c9;--red:#a63831;--soft:#52655e;--gold:#f4ce7f}
*{box-sizing:border-box}.oka-game{margin:0;background:var(--paper);color:var(--ink);font:16px/1.65 system-ui,"Hiragino Sans",Meiryo,sans-serif}
button,input,textarea{font:inherit}button{cursor:pointer;border:1px solid var(--line);background:var(--white);color:var(--ink);border-radius:8px;min-height:44px;padding:8px 14px;font-weight:700}button:disabled{opacity:.55;cursor:default}button:hover:not(:disabled){border-color:var(--ink)}:focus-visible{outline:3px solid #ad5631;outline-offset:3px}[hidden]{display:none!important}
header{background:#12302c;color:#fff8e9}.bar,main{width:min(1060px,calc(100% - 36px));margin:auto}.bar{display:flex;justify-content:space-between;align-items:center;gap:10px;padding:12px 0}.brand{font-weight:850;letter-spacing:.07em}.bar label{font-size:.88rem;white-space:nowrap}.bar input{accent-color:var(--gold)}
main{padding:24px 0 32px}.case{position:relative;overflow:hidden;isolation:isolate;border-radius:18px;background:#1d4640;color:#fff8e9;padding:clamp(20px,5vw,42px);display:grid;grid-template-columns:1.65fr 1fr;align-items:center;gap:20px}.case:before{content:"";position:absolute;z-index:-1;inset:0;background:repeating-linear-gradient(150deg,transparent 0 22px,#ffffff06 23px 24px)}.case small{color:var(--gold);font-weight:800;letter-spacing:.12em}.case h1{margin:5px 0 12px;font-family:"Yu Mincho",YuMincho,"Hiragino Mincho ProN",serif;font-size:clamp(1.65rem,4vw,2.7rem);line-height:1.35}.case p{margin:0;max-width:31em}
.art{width:min(100%,290px);justify-self:center;height:126px;position:relative}.rail{position:absolute;bottom:18px;width:100%;height:14px;border-block:3px solid #e8b962;background:repeating-linear-gradient(90deg,transparent 0 16px,#dca654 17px 25px,transparent 26px 31px);transform:skew(-16deg)}.toy{position:absolute;bottom:28px;left:8%;width:84%;height:68px;border-radius:14px 30px 9px 9px;background:#bd4233;border:4px solid #5c251d;box-shadow:inset 0 6px #e76f54,inset 0 -13px #8c3228;display:flex;justify-content:space-evenly;align-items:center;padding-bottom:9px;transform:rotate(-4deg)}.toy i{display:block;width:19%;height:27px;border:3px solid #6b3528;border-radius:6px;background:#fbe6ad}.toy:before,.toy:after{content:"";position:absolute;width:22px;height:22px;bottom:-15px;border:4px solid #dea765;border-radius:50%;background:#213935}.toy:before{left:13%}.toy:after{right:14%}
h2{font-size:1.3rem;margin:0 0 5px}h3{font-size:1rem;margin:0}
.mode-row{display:flex;flex-wrap:wrap;align-items:center;gap:6px 14px;margin:12px 0}
.mode-row label{font-weight:800}.mode-row select{font:inherit;min-height:44px;padding:6px 10px;border:1px solid var(--line);border-radius:8px;background:var(--white);color:var(--ink)}
.mode-row p{margin:0;color:var(--soft)}
.procedure{border:1px solid var(--line);border-radius:14px;background:var(--white);padding:clamp(12px,3vw,24px)}
.steps{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px;margin-bottom:16px}
.steps button{display:flex;align-items:center;justify-content:center;gap:5px;padding:8px 3px;font-size:clamp(.75rem,2.6vw,.97rem)}
.steps button[aria-current=step]{background:var(--ink);color:white;border-color:var(--ink)}
.step-index{opacity:.82}
#step-content{scroll-margin-top:12px}
.step-lead{margin:0 0 10px}
.person-grid,.reactions{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.person-grid{margin-top:12px}
.person-card,.reaction{min-width:0;border:1px solid var(--line);border-radius:10px;padding:clamp(10px,2vw,16px)}
.person-card h3{display:flex;align-items:center;justify-content:space-between;gap:6px}
.memo-label{color:var(--soft);font-size:.82rem;font-weight:650}
.person-token{display:inline-grid;place-items:center;width:26px;height:26px;border-radius:50%;margin-right:6px;background:#f2ddd0;color:#783125;font-size:.86rem}
.person-b .person-token{background:#dcece5;color:#185c48}
.person-card ul{margin:6px 0 0;padding-inline-start:1.25em}
.person-card li+li{margin-top:4px}
.person-card ul:empty{min-height:1.5em}
.compose{border-top:1px solid var(--line);margin-top:12px;padding-top:8px}
.compose label,#verdict-form label{display:block;font-weight:750;margin-bottom:4px}
textarea{width:100%;display:block;min-height:48px;resize:vertical;padding:8px 10px;border:1px solid #aaa99c;border-radius:8px;background:white;color:var(--ink)}
.controls{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}
.primary{background:var(--ink);color:#fff;border-color:var(--ink)}
.decide{background:var(--red);color:#fff;border-color:var(--red)}
.status{font-size:.875rem;color:var(--soft);margin:6px 0 0}
.status:empty,.reply:empty{display:none}
.status a{display:inline-block;color:var(--ink);font-weight:750;padding-block:5px}
.hint,.reply{margin:6px 0 0;padding:6px 9px;border-radius:5px;overflow-wrap:anywhere}
.hint{background:#fff0cf;border-left:3px solid #bc7929}
.reply{background:var(--paper)}
.step-help,.stage-actions,.conditions{margin-top:12px}
.note-choice{display:flex;align-items:flex-start;gap:6px;cursor:pointer}.note-choice input{margin-top:.5em;accent-color:var(--ink)}
.conditions li+li{margin-top:5px}.conditions button{margin-left:6px}
#outcome{margin-top:12px}
.stage-actions>.controls{margin-top:0}
#verdict-form{margin-top:12px}
.reaction p{margin:4px 0 0}
.verdict-line{overflow-wrap:anywhere}
.reflection{margin:10px 0;color:var(--soft)}
.history{margin-top:14px;border-top:1px solid var(--line);padding-top:6px}
.history summary{cursor:pointer;width:fit-content;padding:5px 0}
.conversation{max-height:300px;overflow:auto;border:1px solid var(--line);background:#faf7ee;border-radius:8px;padding:8px 12px}
.turn{padding:4px 0;border-bottom:1px solid var(--line);overflow-wrap:anywhere}
.turn:last-child{border:0}.turn p{margin:1px 0 4px}.turn small{color:var(--soft);font-weight:700}.turn .reply-name{color:var(--red);font-weight:800}
rt{font-size:.62em;line-height:1}
@media(max-width:690px){
  .bar,main{width:calc(100% - 24px)}main{padding-top:12px}
  .case{grid-template-columns:1fr minmax(65px,27%);gap:4px;padding:14px}.case h1{margin-bottom:6px}
  .art{transform:scale(.78);height:80px;transform-origin:right center}.toy{height:42px;left:0;width:100%;border-width:3px;bottom:23px}.toy i{height:16px;border-width:2px}.toy:before,.toy:after{width:15px;height:15px;bottom:-11px;border-width:2px}.rail{bottom:13px}
  .controls button{padding-inline:9px}
}
@media(max-width:500px){.person-grid{grid-template-columns:1fr}.steps button{flex-direction:column;gap:0;line-height:1.5}}
@media(max-width:340px){.steps{gap:3px}.steps button{font-size:.69rem}.bar .brand{font-size:.85rem}}

#save-status{margin-bottom:0}
'''

GAME_JS = r'''
function mountGame(gameRoot,bridge) {
'use strict';
const $ = id => gameRoot.querySelector('#'+id);
const people = {a:'はる',b:'そうた'};
const readings = {
  大岡越前:'おおおかえちぜん', 読:'よ', 上:'あ', 第:'だい', 話:'はなし', '第1話':'だいいちわ',
  赤:'あか', 電車:'でんしゃ', 先:'さき', 一:'ひと', 使:'つか', 言:'い', 二人:'ふたり', 一人:'ひとり', 聞:'き',
  決:'き', 質問:'しつもん', 声:'こえ', 裁定:'さいてい', 伝:'つた', 取:'と', 少:'すこ',
  案:'あん', 考:'かんが', 直:'なお', 最初:'さいしょ', 遊:'あそ', 仲裁:'ちゅうさい', 手順:'てじゅん',
  何:'なに', 分:'わ', 方:'かた', 見直:'みなお', 困:'こま', 変:'か', 帰:'かえ', 友:'とも',
  通:'とお', 見:'み', 作:'つく', 一緒:'いっしょ', '5分':'ごふん', '1分':'いっぷん', '10分':'じゅっぷん', 一回:'いっかい',
  十分:'じゅうぶん', 前:'まえ', 駅:'えき', 着:'つ', 動画:'どうが', 撮:'と', 急:'いそ',
  途中:'とちゅう', 大丈夫:'だいじょうぶ', 場面:'ばめん', 撮影:'さつえい', 走:'はし', 線路:'せんろ',
  事情:'じじょう', 手:'て', 組:'く', 長:'なが', 合:'あ', 条件:'じょうけん', 比:'くら', 今:'いま', 順番:'じゅんばん',
  一度:'いちど', 教:'おし', 時間:'じかん', 以上:'いじょう', 意味:'いみ', 必要:'ひつよう',
  文字:'もじ', 入力:'にゅうりょく', 確認:'かくにん', 送:'おく', 試:'ため',
  探:'さが', 箱:'はこ', 青:'あお', 色:'いろ', 別々:'べつべつ', 加:'くわ', 選:'えら', 向:'む', 確:'たし',
  同:'おな', 入:'い', 思:'おも', 出:'だ', 戻:'もど', 一台:'いちだい', 浮:'う', 書:'か', 台:'だい', 白紙:'はくし', 内容:'ないよう', 両方:'りょうほう', 役立:'やくだ',
  足:'た', 自分:'じぶん', 順:'じゅん', 理由:'りゆう',
  画面:'がめん', 準備:'じゅんび', 設定:'せってい', 許可:'きょか', 別:'べつ', 開:'ひら', 音声認識:'おんせいにんしき', 接続:'せつぞく',
  開始:'かいし', 役:'やく', 待:'ま', 何分:'なんぷん', 交代:'こうたい', 返事:'へんじ',
};
const rubyPattern = /第1話|10分|5分|1分|一回|一度|一台|[\p{Script=Han}々]+/gu;
function withReadings(text) {
  const fragment = document.createDocumentFragment();
  let offset = 0;
  for (const word of text.matchAll(rubyPattern)) {
    fragment.append(text.slice(offset, word.index));
    const following = text.slice(word.index + word[0].length);
    const reading = word[0] === '話' && /^[しすせさ]/.test(following) ? 'はな'
      : Object.hasOwn(readings,word[0]) ? readings[word[0]] : '';
    if (reading) {
      const ruby = document.createElement('ruby');
      const rt = document.createElement('rt');
      rt.textContent = reading;
      ruby.append(word[0],rt);
      fragment.append(ruby);
    } else {
      fragment.append(word[0]);
    }
    offset = word.index + word[0].length;
  }
  fragment.append(text.slice(offset));
  return fragment;
}
function setAppText(element, text) {
  element.replaceChildren(withReadings(text));
}
function addStaticReadings() {
  const walker = document.createTreeWalker(gameRoot,NodeFilter.SHOW_TEXT);
  const textNodes = [];
  while (walker.nextNode()) {
    const node = walker.currentNode;
    if (!node.parentElement.closest('script') && /[\p{Script=Han}々]/u.test(node.data)) textNodes.push(node);
  }
  for (const node of textNodes) node.replaceWith(withReadings(node.data));
}
const facts = {
  a:{
    reason:['もうすぐ帰る友だちに、電車がトンネルを通るところを見せたいんだ。','帰る友だちに、電車がトンネルを通るところを見せたい。'],
    friend:['けんたくんだよ。いっしょにトンネルを作った友だちだよ。','帰る友だちは、一緒にトンネルを作ったけんたくん。'],
    tunnel:['トンネルは、けんたくんともう作ったよ。あとは電車を通してみたいんだ。','トンネルはもうできていて、あとは電車を通すだけ。'],
    time:['友だちは、あと5分くらいで帰るよ。','友だちはあと5分くらいで帰る。'],
    amount:['トンネルを一回通せば、ぼくはもういいよ。','トンネルを一回通せば十分。'],
    order:['友だちが帰る前に見せられるなら、そうたが先でもいいよ。','友だちが帰る前に見せられれば、そうたが先でもいい。'],
    color:['赤じゃなくてもいいよ。トンネルを通るところを見せたいんだ。','赤い電車でなくてもよい。'],
    together:['いっしょに使っても、友だちにトンネルを見せられるならいいよ。','友だちに見せられるなら、一緒に使ってもいい。'],
  },
  b:{
    reason:['電車が駅に着くところを、動画に撮りたいんだ。','電車が駅に着くところを動画に撮りたい。'],
    color:['赤じゃなくてもいいよ。駅に着くところを撮れればいいんだ。','赤い電車でなくてもよい。'],
    video:['動画はまだ撮ってないよ。赤い電車が駅に着いたら、そこを撮りたいんだ。','動画はまだ撮っていない。'],
    time:['動画はこのあとでも撮れるよ。急いでないんだ。','動画はあとでも撮れる。'],
    amount:['駅に着くところを一回撮れたら、ぼくはそれでいいよ。','駅に着くところを一回撮れれば十分。'],
    scene:['駅に着くところだけ撮れればいいよ。途中は撮らなくても大丈夫。','撮りたいのは駅に着く場面だけ。'],
    order:['はるのあとでも、駅に着くところを撮れるならいいよ。','撮影できれば、はるのあとでもいい。'],
    together:['電車を走らせるのは、はるでもいいよ。ぼくは動画を撮りたい。','電車を走らせるのは、はるでもいい。'],
    track:['トンネルと駅の線路は、まだつながってないよ。','トンネルと駅の線路はまだつながっていない。'],
    connect:['つなぐレールはあるけど、つなぐのに10分くらいかかりそう。','線路をつなぐには10分くらいかかりそう。'],
  },
};
const levels = {
  beginner:{
    description:'二人の事情を聞いて、何を手がかりに決めるか考える。',
    question:'どちらが先だとよさそう？ 何を手がかりに決める？',
  },
  intermediate:{
    description:'二人に話を聞いて、二人がしたいことを組み合わせる。',
    question:'二人がしたいことを聞いて、どんなやり方ができそう？',
  },
  advanced:{
    description:'二人の事情や条件を聞いて、いくつかの案を比べる。',
    question:'いくつか案を考えて、今の二人にいちばん合う案はどれ？ どうして？',
  },
};
const linkedTrack = {
  track:['トンネルと駅の線路は、もうつながってるよ。','トンネルと駅の線路はつながっている。'],
  connect:['もうつながってるから、今すぐ駅まで走らせられるよ。','線路はつながっていて、今すぐ駅まで走らせられる。'],
};
const brief = '二人とも先に使いたくて、順番が決まらないんだ。';
const conversation = {a:{topic:null, pending:null},b:{topic:null, pending:null}};
let step = 1, level = 'beginner', listening = null, suggestion = '', settled = false;
const heard = {a:new Set(),b:new Set()};
const selectedNotes = new Set();
const conditions = new Set();
const checkedPlaces = new Set();
let revising = true;
let attemptId = null, pendingSave = false;
function updateSaveStatus(data) {
  const status = $('save-status'), retry = $('retry-save');
  const result = data.result?.attempt_id === attemptId ? data.result : null;
  const message = !settled || !data.saveEnabled ? '' : pendingSave && !result
    ? '記録を保存しています…' : result?.status === 'saved'
    ? '記録を保存しました。' : result?.status === 'failed'
    ? '記録を保存できませんでした。' : '';
  if (status.dataset.message !== message) {
    setAppText(status,message);
    status.dataset.message = message;
  }
  status.hidden = !message;
  retry.hidden = !settled || !data.saveEnabled || result?.status !== 'failed';
  $('restart').disabled = settled && pendingSave && !result;
  if (result) pendingSave = false;
}
function saveCompletion() {
  if (!bridge.data.saveEnabled) return;
  if (!attemptId) {
    if (crypto.randomUUID) {
      attemptId = crypto.randomUUID();
    } else {
      const bytes = crypto.getRandomValues(new Uint8Array(16));
      bytes[6] = (bytes[6] & 15) | 64;
      bytes[8] = (bytes[8] & 63) | 128;
      const hex = Array.from(bytes, value => value.toString(16).padStart(2,'0')).join('');
      attemptId = [hex.slice(0,8),hex.slice(8,12),hex.slice(12,16),hex.slice(16,20),hex.slice(20)].join('-');
    }
  }
  bridge.data = {...bridge.data, result:null};
  pendingSave = true;
  updateSaveStatus(bridge.data);
  bridge.send('completion',{attempt_id:attemptId, level});
}
const checkLabels = {spare:'おもちゃ箱を見る',run:'ためしに一回走らせる'};
const sparePattern = /(?:ほか|他|別々|べつべつ|別|べつ)(?:の|に|な)?(?:[色いろの]*)(?:電車|でんしゃ|列車)|(?:青|あお)(?:い|の)?(?:電車|でんしゃ)|2台|二台|もう一台|もう1台|もういちだい/;
const spareExists = () => level !== 'advanced';
function compact(text) {
  return text.normalize('NFKC').replace(/\s/g,'');
}

function speak(text) {
  if (!$('voice').checked || !('speechSynthesis' in window)) return;
  window.speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = 'ja-JP';
  utterance.rate = .92;
  const japanese = speechSynthesis.getVoices().find(voice => voice.lang.startsWith('ja'));
  if (japanese) utterance.voice = japanese;
  window.speechSynthesis.speak(utterance);
}
function caseFact(owner, key) {
  if (key === 'run') return ['ためしに走らせたら、トンネルを一回通るのに1分くらいだったよ。','トンネルを一回通るのに1分くらいかかる。'];
  if (key === 'spare') return spareExists()
    ? ['おもちゃ箱に青い電車があったよ。これも使えるよ。','青い電車も使える。']
    : ['おもちゃ箱を見たけど、ほかに使える電車はなかったよ。','ほかに使える電車はなかった。'];
  if (level !== 'advanced' && owner === 'b' && Object.hasOwn(linkedTrack,key)) return linkedTrack[key];
  return facts[owner][key];
}
function answerQuestion(text, recipient) {
  const state = conversation[recipient];
  const q = compact(text)
    .replace(/友だち|友達/g,'ともだち').replace(/列車|電車/g,'でんしゃ')
    .replace(/動画/g,'どうが').replace(/帰/g,'かえ').replace(/作る|作り|作っ|つくる|つくり|つくっ/g,'つく');
  const answer = (...keys) => {
    state.pending = null;
    state.topic = keys.at(-1);
    return {keys, reply:keys.map(key=>caseFact(recipient,key)[0]).join('')};
  };
  const prompt = (reply, pending = null) => {
    state.pending = pending;
    return {keys:[],reply};
  };
  const who = /だれ|誰|どの(?:子|こ|人|ひと)|名前|なまえ/.test(q);
  const time = /いつ|何時|なんじ|何分|なんぷん|何秒|なんびょう|どれくらい|どのくらい/.test(q);
  const reason = /どうして|なんで|なぜ|何で|理由|りゆう/.test(q);
  const train = /でんしゃ/.test(q);
  const friend = /ともだち|けんた/.test(q);
  const returning = /かえ(?:る|り|っ)/.test(q);
  const tunnel = /トンネル|とんねる/.test(q);
  const video = /どうが|撮影|さつえい/.test(q);
  const track = /線路|せんろ|レール|れーる/.test(q);
  const connect = /つな|繋/.test(q);
  const making = /つく|作成|完成|かんせい|でき(?:る|た|て|そう)/.test(q);
  const together = /一緒|いっしょ|一しょ|二人で|ふたりで/.test(q);
  const use = /使|つか|走らせ|はしらせ|遊|あそ/.test(q);
  const scene = /どこ|どの(?:場面|ばめん)|何を撮|なにをと|どんな(?:どうが|場面|ばめん)/.test(q);
  const done = (key) => heard[recipient].has(key);
  const yes = /^(?:はい|うん|そう(?:です|だよ)?)(?:[。！!]|$)/.test(q);
  const no = /^(?:いいえ|ううん|ちがう|違う)(?:[。！!]|$)/.test(q);

  const preference = /(?:赤|あか|色|いろ).*(?:じゃないと|でないと|じゃなきゃ|でなきゃ|でなく|じゃなく|でいい|でもいい|こだわ|ひつよう|必要|きまって)|(?:ほか|他|別|べつ).*(?:でもいい|でもだいじょうぶ|でも大丈夫|でもかまわ|でもでき|でもよ|でも撮|でもと|でも見)/.test(q);
  if (preference) return answer('color');
  if (sparePattern.test(q) || /おもちゃ箱|おもちゃばこ|ほかに使える|ほかにつかえる/.test(q)) {
    if (checkedPlaces.has('spare')) return answer('spare');
    state.pending = null;
    return {keys:[],reply:'おもちゃ箱を見て、ほかに使える電車があるかたしかめよう。',check:'spare'};
  }

  if (tunnel && (time || /何秒|なんびょう|何分|なんぷん|かかる/.test(q)) && /通|とお|走|はし/.test(q)) {
    if (checkedPlaces.has('run')) return answer('run');
    state.pending = null;
    return {keys:[],reply:'ためしに走らせて、電車がトンネルを通るのにどのくらいかかるか見てみよう。',check:'run'};
  }

  if (state.pending) {
    const {choices,reply} = state.pending;
    const shortAnswer = !who && !time && !reason && !scene && !/[?？]|ですか|なのか/.test(q);
    const named = shortAnswer ? choices.filter(([pattern])=>pattern.test(q)) : [];
    if (named.length===1) return answer(named[0][1]);
    if (yes && choices.length===1) return answer(choices[0][1]);
    if (no) return prompt('そっか。何について聞きたかったか、もう一度言ってくれる？');
    if (yes) return prompt(reply,state.pending);
  }
  if (/^(?:何があった|なにがあった|どうしたの|何が起き|なにがおき)/.test(q)) return prompt(brief);

  // A question about a person is distinct from a question about who operates the train.
  if (recipient==='a' && who && (friend || (!use && /^(?:だれ|誰|名前|なまえ)/.test(q)
      && ['reason','time','friend','tunnel'].includes(state.topic)))) return answer('friend');
  if (recipient==='a' && returning && (time || /もうすぐ|すぐ|帰っ|帰るの/.test(q))) return answer('time');
  if (recipient==='a' && tunnel && making) return answer('tunnel');
  if (recipient==='b' && video && making && !scene) return answer('video');

  if (making && !track && !connect && !tunnel && !video) {
    if (train) return prompt('赤い電車は、もうあるおもちゃだよ。');
    if (!done('reason') && !done('tunnel') && !done('video') && !done('track')) {
      return prompt('何を作ることか、もう少し教えてくれる？');
    }
    const choices = recipient==='a'
      ? [[/トンネル|とんねる/,'tunnel'],[/ともだち|けんた|かえ/,'time']]
      : [[/どうが|撮|とる/,'time'],[/線路|せんろ|レール|つな|繋/,'connect']];
    const reply = recipient==='a'
      ? 'トンネルがいつできるか？ それとも、友だちがいつ帰るかを聞いてる？'
      : '動画を撮る時間のこと？ それとも、線路をつなぐ時間のこと？';
    if (recipient==='b' && !done('track')) {
      const shortReply = '動画をいつ撮りたいか、聞いてる？';
      return prompt(shortReply,{choices:choices.slice(0,1),reply:shortReply});
    }
    return prompt(reply,{choices,reply});
  }
  if (recipient==='b' && (track || tunnel || connect) && /つな|繋|通|とお|レール.*ある|線路.*ある/.test(q)) {
    if (!/つながって|繋がって/.test(q) && (time || /かか|掛か|レール.*ある/.test(q))) return answer('connect');
    return answer('track');
  }
  if (recipient==='b' && together && /駅|えき|撮|とる|どうが/.test(q)) return answer('together','track');
  if ((together && (use || train || /撮|とる|見せ|みせ/.test(q))) || (who && use) || /かわりに|代わりに|自分で(?:走|はし)|じぶんで(?:走|はし)/.test(q)) return answer('together');
  if (/あとでも|後でも|あとでいい|後でいい|待て|まて|ゆず|譲|交代|こうたい|相手が先|(?:はる|そうた)(?:くん)?が(?:先|さき)/.test(q) && !reason) return answer('order');
  if (recipient==='b' && (scene || (video && reason && !use))) return answer('scene');
  if (/何回|なんかい|何度|なんど|(?:[一二三123]|いっ|に|さん)(?:回|かい|度|ど)/.test(q)) return answer('amount');
  if (time) {
    if (recipient==='b' && /かか|掛か/.test(q) && ['track','connect'].includes(state.topic) && !video && !use) return answer('connect');
    if (recipient==='b' && (video || /撮|とる/.test(q))) return answer('time');
    if (use && /どれくらい|どのくらい|何分|なんぷん/.test(q)) return answer('amount');
    if (use || /^(?:いつまで|あと何分|あとなんぷん)[?？。]*$/.test(q) && done('reason')) return answer('time');
    const choices = recipient==='a'
      ? [[/ともだち|けんた|かえ/,'time'],[/でんしゃ|使|つか|走|はし/,'amount']]
      : [[/どうが|撮|とる/,'time'],[/線路|せんろ|レール|つな|繋/,'connect']];
    const reply = recipient==='a' ? '友だちが帰る時間と、電車を使う長さ、どっちのこと？'
      : '動画を撮る時間と、線路をつなぐ時間、どっちのこと？';
    if (!done('reason') && !done('friend') && !done('time') && !done('video') && !done('track')) {
      return prompt('何の時間を聞いているのか、教えてくれる？');
    }
    const visibleChoices = recipient==='b' && !done('track') ? choices.slice(0,1) : choices;
    const visibleReply = visibleChoices.length===1 ? '動画をいつ撮りたいか、聞いてる？' : reply;
    return prompt(visibleReply,{choices:visibleChoices,reply:visibleReply});
  }
  if (!friend && !tunnel && !track && ((reason && (use || /^(?:どうして|なんで|なぜ|何で)[?？。！!]*$/.test(q))) || /(?:何|なに)(?:を|が|に)したい|どうしたい|何に使|なににつか|(?:大事|だいじ|大切|たいせつ)|目的/.test(q))) return answer('reason');
  if (/^(?:うん|はい|わかった|分かった|ありがとう)[。！!]*$/.test(q)) return prompt('うん。ほかに聞きたいことがあったら聞いてね。');
  state.pending = null;
  return {
    keys:[],condition:text,
    reply:'まだたしかめていないことだね。案に必要なら、できるときと、できないときのやり方を考えてみよう。',
  };
}
function addNote(owner, key) {
  if (heard[owner].has(key)) return;
  heard[owner].add(key);
  const item = document.createElement('li');
  const label = document.createElement('label');
  label.className = 'note-choice';
  const checkbox = document.createElement('input');
  checkbox.type = 'checkbox';
  checkbox.value = owner+':'+key;
  checkbox.hidden = step !== 2;
  checkbox.addEventListener('change',()=>{
    if (checkbox.checked) selectedNotes.add(checkbox.value);
    else selectedNotes.delete(checkbox.value);
    $('verdict-check').hidden = true;
  });
  const note = document.createElement('span');
  setAppText(note,caseFact(owner,key)[1]);
  label.append(checkbox,note);
  item.append(label);
  $('notes-'+owner).append(item);
}
function askQuestion(event, recipient, field, status) {
  event.preventDefault();
  const question = field.value.trim();
  if (!question) return;
  stopListening();
  const result = answerQuestion(question,recipient);
  recordReply(recipient,question,result);
  field.value = '';
  status.replaceChildren();
  setHint(gameRoot.querySelector('[data-question-hint="'+recipient+'"]'),false);
}
function recordReply(recipient, question, {keys,reply,check,condition}) {
  $('history').hidden = false;
  const entry = document.createElement('article');
  entry.className = 'turn';
  const query = document.createElement('small');
  query.append(withReadings(people[recipient]+'への質問　'), question);
  const answer = document.createElement('p');
  const name = document.createElement('span');
  name.className = 'reply-name';
  name.textContent = people[recipient]+'　';
  answer.append(name,withReadings(reply));
  entry.append(query,answer);
  $('conversation').append(entry);
  if ($('history').open) scrollHistory();
  for (const key of keys) addNote(recipient,key);
  setAppText($('quick-reply-'+recipient),reply);
  const followUp = $('follow-up-'+recipient);
  followUp.replaceChildren();
  followUp.hidden = !(check || condition);
  if (check) followUp.append(actionButton(checkLabels[check],()=>{
    stopListening();
    checkedPlaces.add(check);
    for (const owner of Object.keys(people)) {
      const pending = $('follow-up-'+owner).querySelector('[data-check="'+check+'"]');
      if (pending) $('follow-up-'+owner).hidden = true;
    }
    recordReply(recipient,checkLabels[check],{keys:[check],reply:caseFact(recipient,check)[0]});
  },check));
  if (condition) followUp.append(actionButton('案の条件にする',()=>{
    conditions.add(condition);
    renderConditions();
    followUp.hidden = true;
  }));
  speak(reply);
}
function actionButton(text,action,check = '') {
  const button = document.createElement('button');
  button.type = 'button';
  if (check) button.dataset.check = check;
  setAppText(button,text);
  button.addEventListener('click',action);
  return button;
}
function renderConditions() {
  $('conditions').hidden = conditions.size === 0;
  $('condition-list').replaceChildren(...[...conditions].map(question=>{
    const item = document.createElement('li');
    item.append(question);
    if (step === 2 && revising) item.append(actionButton('条件つきの案に入れる',()=>{
      const field = $('verdict');
      const line = '「'+question+'」をたしかめて、できるなら＿＿。むりなら＿＿。';
      if (!field.value.includes(line)) field.value = [field.value,line].filter(Boolean).join('\n').slice(0,field.maxLength);
      $('verdict-check').hidden = true;
      field.focus();
    }));
    return item;
  }));
}
const stageHints = {
  beginner:'だれが先に使う？ 二人の話で、そう決めた理由に使えそうなことはあるかな？',
  intermediate:'二人がしたいことを思い出そう。順に使う案や、一緒にできる案を考えよう。',
  advanced:'案ごとに、うまくいくための条件を考えよう。まだ分からないなら、できるときと、できないときのやり方を伝えよう。',
};
function scrollHistory() {
  const log = $('conversation');
  log.scrollTop = log.scrollHeight;
}
function questionHint(owner) {
  if (!heard[owner].has('reason')) return 'たとえば「電車で何をしたい？」';
  if (!heard[owner].has('time')) {
    return owner === 'a' ? 'たとえば「友だちはいつ帰る？」' : 'たとえば「動画はいつ撮りたい？」';
  }
  return owner === 'a' ? '案に合わせて「一回通せばいい？」「ほかの電車は使える？」と聞けるよ。' : '案に合わせて「線路はつながっている？」「赤じゃなくてもいい？」と聞けるよ。';
}
function setHint(button, open, message = '') {
  const panel = $(button.getAttribute('aria-controls'));
  if (open) setAppText(panel,message);
  panel.hidden = !open;
  button.setAttribute('aria-expanded',String(open));
}
const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
const standaloneSite = window.location.href;
const embedded = window.self !== window.top;
const micButtonIds = ['quick-mic-a','quick-mic-b','verdict-mic'];

function showMicrophoneIssue(status, button, error) {
  if (embedded && ['embedded','not-allowed','service-not-allowed','unsupported','insecure'].includes(error)) {
    const link = document.createElement('a');
    const destination = new URL(standaloneSite);
    destination.hash = new URLSearchParams({mic:button.id,level,step}).toString();
    link.href = destination.href;
    link.target = '_blank';
    link.rel = 'noopener';
    setAppText(link,'別のタブで開く');
    setAppText(status,'この画面でマイクを使えません。');
    status.append(' ',link);
    return;
  }
  const messages = {
    'not-allowed':'ブラウザのサイト設定でマイクを許可して、もう一度試してください。',
    'service-not-allowed':'このブラウザで音声認識を使えません。Chromeなどで試してください。',
    'unsupported':'このブラウザで音声認識を使えません。Chromeなどで試してください。',
    'insecure':'マイクを使うには、HTTPSのサイトを開いてください。',
    'audio-capture':'マイクの接続とパソコンやスマホの設定を確認してください。',
    'network':'音声認識に接続できませんでした。もう一度試してください。',
  };
  setAppText(status,messages[error] || '聞き取れませんでした。もう一度試してください。');
}
function stopListening() {
  if (!listening) return;
  const {mic,finish} = listening;
  finish();
  mic.abort();
}
function setupMicrophone(buttonId, fieldId, statusId) {
  const button = $(buttonId), field = $(fieldId), status = $(statusId);
  button.setAttribute('aria-pressed','false');
  button.setAttribute('aria-describedby',statusId);
  button.addEventListener('click', () => {
    const policy = document.permissionsPolicy || document.featurePolicy;
    if (embedded && policy?.allowsFeature('microphone') === false) {
      showMicrophoneIssue(status,button,'embedded');
      return;
    }
    if (!window.isSecureContext || !Recognition) {
      showMicrophoneIssue(status,button,!window.isSecureContext ? 'insecure' : 'unsupported');
      return;
    }
    if (listening) {
      if (button.getAttribute('aria-pressed')==='true') { listening.mic.stop(); return; }
      stopListening();
    }
    if ('speechSynthesis' in window) speechSynthesis.cancel();
    const mic = new Recognition();
    mic.lang = 'ja-JP';
    mic.interimResults = false;
    setAppText(status,'マイクを準備しています…');
    button.setAttribute('aria-pressed','true');
    const finish = (message = '', error = '') => {
      if (listening?.mic !== mic) return;
      listening = null;
      button.setAttribute('aria-pressed','false');
      if (error) showMicrophoneIssue(status,button,error);
      else setAppText(status,message);
    };
    listening = {mic,finish};
    mic.onstart = () => {
      if (listening?.mic === mic) setAppText(status,'聞いています…');
    };
    mic.onresult = event => {
      if (listening?.mic !== mic) return;
      field.value = event.results[0][0].transcript.slice(0,field.maxLength);
      if (fieldId === 'verdict') $('verdict-check').hidden = true;
      finish('聞き取った内容を確認して送ってください。');
    };
    mic.onerror = event => finish('',event.error);
    mic.onend = () => finish('聞き取れませんでした。もう一度試してください。');
    try {
      mic.start();
    } catch (error) {
      if (error.name === 'NotAllowedError' || error.name === 'SecurityError') finish('','not-allowed');
      else finish('マイクを開始できませんでした。もう一度試してください。');
    }
  });
}
function planDetails(text) {
  const q = compact(text);
  const first = q.match(/(はる|そうた)(?:くん)?(?:は|が)?(?:まず|先|さき|最初)|(?:まず|先に|さきに|最初に)[、,]?(はる|そうた)/);
  return {
    q, firstPerson:first?.[1] || first?.[2],
    spare:sparePattern.test(q) && !/(?:青い?電車|ほかの電車|別の電車)(?:は|が)?(?:ない|なかった|を使わない)/.test(q),
    shared:/いっしょ|一緒|二人で|ふたりで|共同/.test(q),
    linked:/つな[ぐげぎ]|繋[ぐげぎ]|つない/.test(q),
    relay:/交代|こうたい|わた(?:し|す)|渡(?:し|す)|そのあと|その後|別々|べつべつ/.test(q),
    describesBoth:/トンネル|とんねる/.test(q) && /駅|えき/.test(q),
  };
}
const evidenceTerms = {
  'a:reason':/トンネル|とんねる|(?:友だち|友達|ともだち).*(?:見せ|みせ)/,
  'a:time':/5分|ごふん|帰|かえ|間に合|まにあ/,
  'a:amount':/一回|1回|いっかい/,
  'a:order':/帰|かえ|間に合|まにあ/,
  'a:together':/トンネル|とんねる|友だち|ともだち/,
  'a:color':/色|いろ|赤|あか|青|あお/,
  'b:reason':/駅|えき|撮|とる|どうが|動画/,
  'b:time':/急|いそ|待|まて|あとでも|後でも/,
  'b:order':/待|まて|あとでも|後でも/,
  'b:amount':/一回|1回|いっかい/,
  'b:scene':/駅|えき/,
  'b:together':/撮|とる|走らせ|はしらせ/,
  'b:track':/線路|せんろ|つなが/,
  'b:connect':/10分|じゅっぷん|つな/,
  'b:color':/色|いろ|赤|あか|青|あお/,
};
function verdictFeedback(text) {
  const plan = planDetails(text);
  const {q,spare,shared,relay,firstPerson} = plan;
  const conditional = /もし|なら|たら|とき|なければ/.test(q);
  const otherCondition = [...conditions].some(question=>q.includes(compact(question)));
  const keys = Object.keys(people).flatMap(owner=>[...heard[owner]].map(key=>owner+':'+key));
  if (spare && !checkedPlaces.has('spare')) return conditional
    ? '別の電車が使えるかは、まだたしかめていないね。使えないときの案も考えて伝えよう。'
    : '別の電車が使えるかは、まだたしかめていないね。「聞く」に戻るか、使えないときの案も考えよう。';
  if (spare && !spareExists() && !conditional) return 'ほかに使える電車はなかったね。聞き取りメモをもとに、別のやり方を考えよう。';
  if (shared && !relay && level === 'advanced' && (heard.b.has('track') || heard.b.has('connect'))) {
    return '線路がつながっていないことを、案にどう入れたかな？ トンネルと駅でどう走らせるか考えよう。';
  }
  if (otherCondition) return 'まだ分からないことを条件にしたね。できるときと、できないときの両方のやり方を伝えよう。';
  if (!keys.length) return '聞き取りメモはまだ白紙だね。どうしてその案にしたか、自分の考えを伝えよう。二人に聞いてから考え直してもいいよ。';
  const relevant = key => {
    if (key.endsWith(':spare') || key.endsWith(':color')) return spare;
    if (key.endsWith(':run')) return !!firstPerson || relay || shared;
    if (key.endsWith(':friend')) return /けんた/.test(q);
    if (key.endsWith(':video')) return /まだ.*(?:撮|とって)|撮り直|とりなお/.test(q);
    if (key.endsWith(':tunnel')) return /トンネル|とんねる/.test(q);
    if (/:(track|connect|together)$/.test(key)) return shared || plan.linked;
    if (/:(time|order|amount)$/.test(key)) return !!firstPerson || relay || shared || spare;
    return true;
  };
  const mentioned = keys.filter(key=>relevant(key) && (key.endsWith(':spare') ? spare : key.endsWith(':run') ? /1分|いっぷん/.test(q) : evidenceTerms[key]?.test(q)));
  const selected = keys.filter(key=>selectedNotes.has(key) && relevant(key));
  if (mentioned.length && (!heard.a.size || !heard.b.size)) {
    return '聞いたことが、案や理由に入っているね。もう一人にも、この案でやりたいことができるか考えてみよう。';
  }
  if (mentioned.length) {
    return '聞き取りメモと同じことにふれているね。そのことが、どうしてこの案を選ぶ理由になるのかも話そう。';
  }
  if (selected.length) return '選んだメモが、案にどうつながるかも伝えよう。「この話を聞いたから、こうする」と言ってみよう。';
  return '聞いたことのうち、案を決めるのに役立ったことはあるかな？ メモを見ながら理由に入れてみよう。';
}

function reactions(text) {
  const {q,shared,linked,relay,describesBoth,firstPerson,spare} = planDetails(text);
  const trackReady = level !== 'advanced';
  const bothNamed = /はる/.test(q) && /そうた/.test(q);
  if (spare) {
    const fallback = q.split(/(?:だめ|むり|無理|使えなかった|使えなけれ|なかった)なら|(?:使えない|見つからない|みつからない)とき|(?:使えなければ|見つからなければ|みつからなければ|なかったら|なければ)/).at(-1);
    if (!checkedPlaces.has('spare')) return [
      '別の電車が使えるか、おもちゃ箱を見てたしかめよう。ぼくは、友だちが帰る前に見せたいな。',
      '使える電車が見つかったら、駅に着くところを撮れそうだよ。',
    ];
    if (!spareExists()) {
      if (fallback !== q && !sparePattern.test(fallback)) return reactions(fallback);
      return ['ほかに使える電車はなかったね。赤い電車をどう使おうか？','ぼくはあとでも撮れるよ。順番を決めようか？'];
    }
    if (/(?:別々|べつべつ|一台ずつ|1台ずつ|それぞれ)/.test(q) || bothNamed) return [
      '電車を一台ずつ使うなら、友だちが帰る前に見せられそうだね。',
      'ぼくはどちらの電車でも、駅に着くところを撮れそうだよ。',
    ];
    return ['青い電車も使えるね。ぼくはどっちを使うの？','ぼくはどっちでもいいよ。駅に着くところを撮りたいな。'];
  }
  if (conditions.size && [...conditions].some(question=>q.includes(compact(question)))) return [
    'まだ分からないことがあるね。友だちが帰る前にできるやり方だといいな。',
    'その条件をたしかめよう。できなかったときは、どうするかも聞きたいな。',
  ];
  if (shared && relay && describesBoth) return [
    'トンネルを通るところを先に見せられるなら、やってみたいな。',
    'そのあと駅で撮れるね。ぼくは撮る役をやりたいな。',
  ];
  if (shared && trackReady) return [
    '一緒に走らせて、友だちにトンネルを通るところを見せられるね。',
    'トンネルと駅の線路はつながってるよ。ぼくは駅に着くところを撮るね。',
  ];
  if (shared && linked) return [
    '線路をつなぐのに10分かかるなら、友だちが帰る前に見せられるかな？',
    'つなげば駅まで撮れるね。急ぐなら、トンネルと駅で別々に走らせてもいいよ。',
  ];
  if (shared) return [
    '一緒に使っていいよ。友だちが帰る前にトンネルを通せるかな？',
    'ぼくは撮る役でもいいよ。トンネルと駅がつながっていないから、どう走らせようか？',
  ];
  if (firstPerson === 'はる') return [
    '先にトンネルを一回通せるね。それなら友だちに見せられるよ。',
    bothNamed || /渡|わた|交代|こうたい/.test(q)
      ? 'そのあと駅に着くところを撮れるなら、待てるよ。'
      : 'はるのあと、ぼくは駅に着くところを撮ってもいいのかな？',
  ];
  if (firstPerson === 'そうた') return [
    '友だちがあと5分くらいで帰るんだ。何分でぼくに交代できるかな？',
    '駅に着くところを一回撮れればいいよ。撮れたら交代できるよ。',
  ];
  return [
    'ぼくは友だちが帰る前に、トンネルを通るところを見せたいな。ぼくはいつ使える？',
    'ぼくは駅に着くところを撮りたいな。その案では、いつ撮れそう？',
  ];
}
const stepButtons = [...gameRoot.querySelectorAll('[data-step]')];
const questionHintButtons = [...gameRoot.querySelectorAll('[data-question-hint]')];
function showStep(next, focus = true) {
  stopListening();
  if (next === 1 && !settled) revising = true;
  step = next;
  const thinking = step === 2;
  const review = thinking && !revising && !!suggestion;
  setAppText($('step-title'),thinking ? '2．考える' : '1．聞く');
  setAppText($('step-lead'),thinking ? levels[level].question : '二人の話を聞こう。案が浮かんだら、できそうか聞いてもいいよ。');
  for (const button of stepButtons) {
    if (Number(button.dataset.step) === step) button.setAttribute('aria-current','step');
    else button.removeAttribute('aria-current');
  }
  for (const owner of Object.keys(people)) $('quick-form-'+owner).hidden = thinking;
  for (const checkbox of gameRoot.querySelectorAll('.note-choice input')) checkbox.hidden = !thinking || review;
  for (const button of questionHintButtons) setHint(button,false);
  setHint($('step-hint-button'),false);
  $('step-help').hidden = !thinking || review;
  $('next-step').hidden = thinking;
  $('note-guide').hidden = !thinking || review || !Object.values(heard).some(set=>set.size);
  $('verdict-check').hidden = true;
  $('verdict-form').hidden = !thinking || review;
  $('outcome').hidden = !review;
  $('listen-again').hidden = !thinking || settled;
  for (const id of ['settle','revise']) $(id).hidden = !review || settled;
  $('restart').hidden = !review || !settled;
  $('settled').hidden = !review || !settled;
  renderConditions();
  if (focus) $('step-title').focus();
}
function showOutcome(event) {
  event.preventDefault();
  const verdict = $('verdict').value.trim();
  if (!verdict) return;
  suggestion = verdict;
  revising = false;
  settled = false;
  $('verdict-line').replaceChildren(withReadings('あなたの案　'),verdict);
  const responses = reactions(verdict);
  $('reactions').replaceChildren(...Object.values(people).map((name,index)=>{
    const card = document.createElement('div');
    card.className = 'reaction';
    const heading = document.createElement('h3'), reply = document.createElement('p');
    heading.textContent = name;
    setAppText(reply,responses[index]);
    card.append(heading,reply);
    return card;
  }));
  setAppText($('verdict-review'),verdictFeedback(verdict));
  showStep(2,false);
  $('verdict-line').focus();
  speak(Object.values(people).map((name,index)=>name+'。'+responses[index]).join(' '));
}
function startChallenge(next) {
  stopListening();
  if ('speechSynthesis' in window) speechSynthesis.cancel();
  level = next;
  $('level').value = level;
  setAppText($('level-description'),levels[level].description);
  for (const owner of Object.keys(people)) {
    heard[owner].clear();
    conversation[owner].topic = conversation[owner].pending = null;
    $('notes-'+owner).replaceChildren();
    $('quick-field-'+owner).value = '';
    $('quick-reply-'+owner).replaceChildren();
    $('quick-status-'+owner).replaceChildren();
    $('follow-up-'+owner).replaceChildren();
    $('follow-up-'+owner).hidden = true;
  }
  $('conversation').replaceChildren();
  $('history').open = false;
  $('history').hidden = true;
  $('verdict').value = '';
  $('verdict-status').replaceChildren();
  $('verdict-line').replaceChildren();
  $('reactions').replaceChildren();
  suggestion = '';
  checkedPlaces.clear();
  revising = true;
  selectedNotes.clear();
  conditions.clear();
  settled = false;
  attemptId = null;
  pendingSave = false;
  updateSaveStatus(bridge.data);
  showStep(1,false);
}
$('level').addEventListener('change',()=>{
  const next = $('level').value;
  const hasDraft = ['quick-field-a','quick-field-b','verdict'].some(id=>$(id).value.trim());
  const hasWork = $('conversation').childElementCount || hasDraft || conditions.size;
  if (hasWork && !window.confirm('むずかしさをかえて、はじめからあそびますか？')) {
    $('level').value = level;
    return;
  }
  startChallenge(next);
});
addStaticReadings();
for (const owner of Object.keys(people)) {
  const field = 'quick-field-'+owner, status = 'quick-status-'+owner;
  $('quick-form-'+owner).addEventListener('submit',event=>{
    askQuestion(event,owner,$(field),$(status));
  });
  setupMicrophone('quick-mic-'+owner,field,status);
}
for (const button of questionHintButtons) {
  button.addEventListener('click',()=>setHint(button,button.getAttribute('aria-expanded')==='false',questionHint(button.dataset.questionHint)));
}
$('step-hint-button').addEventListener('click',event=>{
  const button = event.currentTarget;
  setHint(button,button.getAttribute('aria-expanded')==='false',stageHints[level]);
});
$('history').addEventListener('toggle',()=>{if ($('history').open) scrollHistory();});
for (const button of stepButtons) button.addEventListener('click',()=>showStep(Number(button.dataset.step)));
for (const button of gameRoot.querySelectorAll('[data-go]')) button.addEventListener('click',()=>showStep(Number(button.dataset.go)));
$('next-step').addEventListener('click',()=>showStep(2));
$('revise').addEventListener('click',()=>{
  revising = true;
  showStep(2,false);
  $('verdict').focus();
});
$('verdict').addEventListener('input',()=>$('verdict-check').hidden = true);
$('check-verdict').addEventListener('click',()=>{
  const text = $('verdict').value.trim();
  setAppText($('verdict-check'),text ? verdictFeedback(text) : 'まず案を書いてみよう。どうするかと、その理由を考えよう。');
  $('verdict-check').hidden = false;
});
$('verdict-form').addEventListener('submit',showOutcome);
$('settle').addEventListener('click',()=>{
  settled = true;
  showStep(2,false);
  $('settled').setAttribute('tabindex','-1');
  $('settled').focus();
  saveCompletion();
});
$('retry-save').addEventListener('click',saveCompletion);
$('restart').addEventListener('click',()=>{
  startChallenge(level);
  $('step-title').focus();
});
$('voice').addEventListener('change',()=>{if (!$('voice').checked && 'speechSynthesis' in window) speechSynthesis.cancel();});
setupMicrophone('verdict-mic','verdict','verdict-status');
const entryParams = new URLSearchParams(location.hash.slice(1));
const entryMic = entryParams.get('mic');
const entryLevel = entryParams.get('level');
const hasMicEntry = micButtonIds.includes(entryMic) || entryMic === 'ask-mic';
startChallenge(hasMicEntry && Object.hasOwn(levels,entryLevel) ? entryLevel : level);
if (hasMicEntry) {
  const destination = entryMic === 'ask-mic' ? 'quick-mic-a' : entryMic;
  showStep(destination === 'verdict-mic' ? 2 : 1,false);
  $(destination).focus();
}

return updateSaveStatus;
}
const games = new WeakMap();
export default function ({parentElement,data,setTriggerValue}) {
  const root = parentElement.querySelector('.oka-game');
  let game = games.get(root);
  if (!game) {
    const bridge = {data,send:setTriggerValue};
    game = {bridge,render:mountGame(root,bridge)};
    games.set(root,game);
  }
  game.bridge.data = data;
  game.bridge.send = setTriggerValue;
  game.render(data);
}
'''


if __name__ == "__main__":
    main()
