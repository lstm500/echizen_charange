"""Streamlit app for 大岡越前チャレンジ「赤い電車」."""
import base64
import io
import json
import logging
import re
import os
from time import monotonic
import wave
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


ROOM_TOPICS = {
    "train": "赤い電車で、何をして遊ぶ？",
    "box": "大きな箱で、何をして遊ぶ？",
    "walk": "散歩で友達を案内するなら、どこ？",
    "crayons": "クレヨンが散らばって、友達が困ってる。見かけたらどうする？",
    "join": "遊びに入れず、困っている子がいる。見かけたらどうする？",
    "tower": "自分の積み木の塔が何度も倒れる。どうする？",
    "role": "やりたかったお店の役、友達もやりたいんだって。どうする？"
}
ROOM_TURN_GUIDE = "話したくなったら「自分が話す」を押してね。聞いていてもいいよ。"
ROOM_START_GUIDE = "自分の考えが決まったら、開始ボタンを押してね。"


ROOM_LINES = {
    "train": [
        "この線路、あっちまで伸ばそうよ！",
        "私、駅を作る。ここがいい。",
        "僕は運転手！　出発しまーす。",
        "カーブだと脱線しちゃうんだよね。",
        "トンネルも欲しいな。",
        "あ、まだお客さん乗ってないよ。"
    ],
    "box": [
        "これ、バスにしようよ！",
        "えー、私のおうちがいい。",
        "ちょっと中に入ってみよ。",
        "丸い窓にしたい。",
        "ここ、屋根にぴったり。",
        "中、けっこう暗いよ。"
    ],
    "walk": [
        "橋の上！　電車が見えるんだよ。",
        "私は落ち葉の道。踏むとパリパリいうよ。",
        "僕、パン屋の前がいい。いい匂いするもん。",
        "次の電車、いつ来るかな。",
        "あの坂、走りたくなる。",
        "木の実、まだあるかな。"
    ],
    "crayons": [
        "あ、赤いの、こっち来た。",
        "机の下にもあるよ。",
        "僕、今この絵を描いてるとこ。",
        "これ、そっちの箱？",
        "私だったら拾っちゃう。",
        "あ、青がまだ転がってる。"
    ],
    "join": [
        "僕、今の鬼ごっこ続けたい。",
        "一緒に走ればいいじゃん。",
        "僕は声かけるの、ちょっと苦手。",
        "次、鬼やりたい子いるかな。",
        "私なら手を振るかな。",
        "僕、もうちょっと見てる。"
    ],
    "tower": [
        "あー、また倒れた！　下にでっかいの置こう。",
        "私、もう横に長くする。",
        "僕はもっと高くしたい。",
        "これ、ぐらぐらする。",
        "二つ並べたら立つかも。",
        "いちばん上、軽いのにしよ。"
    ],
    "role": [
        "えー、僕もレジやりたい！",
        "私、お金をピッてやるのが好き。",
        "じゃあ僕、アイス買いに行く。",
        "僕、次の番がいい。",
        "レジ、もう一個作っちゃお。",
        "僕は品物並べよっと。"
    ]
}
ROOM_REPLIES = {
    "train": [
        "速っ！　駅、通り過ぎちゃうよ。",
        "僕なら直線にする。ずっと走れるもん。",
        "私、駅に止めたいな。"
    ],
    "box": [
        "窓はここ！　顔が出るくらい。",
        "暗かったらライト持ってく。"
    ],
    "tower": [
        "下、ぐらぐらしてるよ。"
    ],
    "crayons": [
        "あれ、黄色もあった。"
    ],
    "role": [
        "私は同じ役でもいいよ。"
    ],
    "join": [
        "僕はまだ遊んでたい。"
    ],
    "walk": [
        "あそこ、電車が二つ見えるよ。"
    ]
}


ROOM_THREADS = {
    "train": [
        [
            "発車しまーす。",
            "あれ。まだドア開いてた。",
            "今度こそ、しゅっぱーつ！"
        ],
        [
            "ここ、僕の秘密の駅。",
            "切符はどんぐり一個ね。",
            "あ、僕の分の切符がない。"
        ],
        [
            "その赤いの、ずーっと僕が使う。",
            "次の番？　まだ一周の途中だもん。"
        ],
        [
            "ねえ、この車輪くるくる回る。",
            "ひっくり返しても回ってる！"
        ],
        [
            "おなかすいた。",
            "駅にアイス屋作ろっと。"
        ],
        [
            "トンネル真っ暗だ。",
            "あれ、出口どっちだっけ。"
        ]
    ],
    "box": [
        [
            "ここ、僕だけの部屋。",
            "今日はもうドア開けませーん。"
        ],
        [
            "あ、この穴から見える！",
            "目だけ出してるの、わかる？"
        ],
        [
            "バスじゃないよ。ワニの口！",
            "ぱくっ。箱が靴下食べた。"
        ],
        [
            "ごろーん。",
            "ここで寝たふりしよ。"
        ],
        [
            "このふた、なんか船みたい。",
            "僕、そっちに乗る。"
        ],
        [
            "テープ、手にくっついた。",
            "うわ、今度はこっち。"
        ]
    ],
    "walk": [
        [
            "今日はパン屋だけでいい。",
            "僕が先に決めたんだから。"
        ],
        [
            "ねえ、影が長い。",
            "歩いてもついてくる。"
        ],
        [
            "僕、白い線だけ歩く。",
            "あ、はみ出した。最初から！"
        ],
        [
            "どんぐりポケットに入れよ。",
            "あれ、穴あいてる。"
        ],
        [
            "電車来た音した！",
            "もう一回聞こえるまでここにいる。"
        ],
        [
            "あの雲、パンみたい。",
            "今、耳が生えた。"
        ]
    ],
    "crayons": [
        [
            "赤は僕が使う。",
            "まだまだぬるとこあるもん。"
        ],
        [
            "コロコロコロ……。",
            "あ、机の足で止まった。"
        ],
        [
            "僕の絵、まだ見ちゃだめ。",
            "このぐるぐるは台風。"
        ],
        [
            "青が二つある。",
            "こっちはちっちゃい。"
        ],
        [
            "わ、手が紫！",
            "さっき赤と青さわったからかな。"
        ],
        [
            "その箱、ふた逆さまだよ。",
            "あ、こっちにも一本。"
        ]
    ],
    "join": [
        [
            "鬼はずっと僕。",
            "交代は僕が決める！"
        ],
        [
            "僕はここで休む。",
            "靴の中になんかある。"
        ],
        [
            "あの子、こっち見てる。",
            "手だけ振っとこ。"
        ],
        [
            "ここ、バリアね。",
            "僕が今作った。"
        ],
        [
            "あっ、ちょうちょ。",
            "あっちに行っちゃった。"
        ],
        [
            "僕は走るより隠れたい。",
            "ここから足、見えてるかな。"
        ]
    ],
    "tower": [
        [
            "大きい積み木、全部僕の塔に使う。",
            "まだ足りないもん。"
        ],
        [
            "ゆらゆらしてる。",
            "今、息止めてた。"
        ],
        [
            "もう横にする。",
            "ほら、寝てる塔。"
        ],
        [
            "こことここ、すきまがある。",
            "指一本入る。"
        ],
        [
            "僕の背より高くしたい！",
            "あ、つま先立ちしちゃった。"
        ],
        [
            "これケーキに見えてきた。",
            "てっぺんにいちご置こ。"
        ]
    ],
    "role": [
        [
            "レジはずっと僕ね。",
            "閉まるまでずっと！"
        ],
        [
            "ピッ。ピッ。",
            "これもピッ。"
        ],
        [
            "お店、もうお休みでーす。",
            "だってアイス食べに行くもん。"
        ],
        [
            "僕、買い物かごだけ作りたい。",
            "取っ手はこっち。"
        ],
        [
            "お金は葉っぱにしよう。",
            "うわ、ポケットで粉々だ。"
        ],
        [
            "このアイス、百段だよ。",
            "上までなめられない。"
        ]
    ]
}
ROOM_WANTS = {
    "train": [
        "えー、まだ貸したくない。もう一周する。",
        "待って、この線路は僕が使うの。"
    ],
    "box": [
        "えー、ここ僕の部屋。まだ入らないで。",
        "窓はこっちがいい。僕が決めたい。"
    ],
    "walk": [
        "えー、僕はパン屋。さっきから行きたかったもん。",
        "橋もいいけど、僕の行きたいとこが先！"
    ],
    "crayons": [
        "えー、僕は今ぬってるとこ。拾うのはあと。",
        "僕の赤は貸さないよ。今使いたいもん。"
    ],
    "join": [
        "えー、今は僕が鬼なの。まだ交代したくない。",
        "僕、今のままがいい。もう一回走りたい。"
    ],
    "tower": [
        "待って、その長いのは僕が使う。",
        "えー、僕の塔のほうを先に作ろうよ。"
    ],
    "role": [
        "えー、レジは僕。まだ代わりたくない。",
        "僕が先！　だってずっとやりたかったもん。"
    ]
}
ROOM_CLIP_LINES = {line for lines in (*ROOM_LINES.values(), *ROOM_REPLIES.values(), *ROOM_WANTS.values()) for line in lines}
ROOM_NAMES = "はる みお そうた ゆい りく すず あお まい れん ゆな けい さき なお ひな たく えま かい りお しゅん みな いつき さな そら のの こう みつ るい うた まこ とわ".split()
ROOM_CLIP_LINES.update(["これ、使っていいよ。", "僕、手伝うよ。", "ちょっと持っててあげる。"])
ROOM_CLIP_LINES.update(name + tail for name in [*ROOM_NAMES, "きみ"]
                       for tail in ("と同じ組がいい！", "、こっちで二人でやろ。", "がやるなら僕もやる。"))
ROOM_CLIP_LINES.update(line for pairs in ROOM_THREADS.values() for pair in pairs for line in pair)


# Pattern, direction for neural voices, rate multiplier, pitch offset for device voices.
ROOM_DELIVERY = [
    ("えー|貸したくない|僕が先|代わりたくない", "少し口をとがらせて不満を漏らす。言いたいところだけ強める。", 0.97, -0.03),
    ("かな|かも|ちょっと苦手", "考えながら柔らかく、語尾に迷いを残す。", 0.96, -0.02),
    ("^あ[、ー]|速っ|見つけた", "目の前で気づいた驚きが最初の一声ににじむ。そのあと自然に話す。", 1.04, 0.06),
    ("[！!]|出発|やった", "楽しくて声が弾む。叫ばず、語のまとまりを滑らかにつなぐ。", 1.05, 0.05),
]
ROOM_SPEECH_DIRECTION = (
    "日本語を母語とする人が、目の前の相手に話す普段の日本語。助詞は前の言葉につなげ、"
    "自然な日本語の高低アクセントで、意味のまとまりごとに一息で話す。"
    "句読点で必要なだけ間を置く。単語ごとに区切らず、語尾を機械的に上げ下げしない。"
)


def synthesize_room_speech(words, voice, instructions, api_key):
    from websockets.exceptions import WebSocketException
    from websockets.sync.client import connect

    model = "gpt-realtime-2.1-mini"
    deadline = monotonic() + 12
    try:
        with connect(
            f"wss://api.openai.com/v1/realtime?model={model}",
            additional_headers={"Authorization": f"Bearer {api_key}"},
            open_timeout=4,
            close_timeout=1,
        ) as connection:
            connection.send(json.dumps({
                "type": "session.update",
                "session": {
                    "type": "realtime",
                    "instructions": instructions,
                    "output_modalities": ["audio"],
                    "audio": {"output": {"voice": voice, "format": {"type": "audio/pcm", "rate": 24000}}},
                },
            }))
            pcm = bytearray()
            while (remaining := deadline - monotonic()) > 0:
                event = json.loads(connection.recv(timeout=remaining))
                kind = event.get("type")
                if kind == "session.updated":
                    connection.send(json.dumps({
                        "type": "conversation.item.create",
                        "item": {"type": "message", "role": "user",
                                 "content": [{"type": "input_text", "text": words}]},
                    }))
                    connection.send(json.dumps({"type": "response.create", "response": {"output_modalities": ["audio"]}}))
                elif kind == "response.output_audio.delta":
                    pcm.extend(base64.b64decode(event["delta"], validate=True))
                    if len(pcm) > 24000 * 2 * 30:
                        raise ValueError("Speech exceeded 30 seconds")
                elif kind == "response.done":
                    if event.get("response", {}).get("status") != "completed" or not pcm or len(pcm) % 2:
                        raise ValueError("Missing audio")
                    return pcm
                elif kind == "error":
                    raise ValueError("Speech generation failed")
    except WebSocketException as error:
        raise OSError("Speech connection failed") from error
    raise TimeoutError("Speech generation timed out")


@st.cache_data(max_entries=160, ttl=86400, show_spinner=False)
def room_clip(words, speaker, guide, _api_key):
    voices = ("marin", "cedar", "coral")
    styles = ("思いつくと声が弾む。", "小声でも言いたいことは言い切る。", "気楽に短くしゃべる。")
    instructions = "受け取った日本語の原文を一字一句そのまま読む。返答、言い換え、前置き、名前の追加はしない。"
    if guide:
        instructions += "子どもの隣でやさしく語りかける大人の声。問いの後と、開始の案内の前で一拍置く。"
    else:
        feeling = next((item[1] for item in ROOM_DELIVERY if re.search(item[0], words)), "気楽な普段の話し声。")
        instructions += "遊んでいる友達に話しかける一言。芝居がかった子どもの物まねは避ける。" + styles[speaker] + feeling

    audio = io.BytesIO()
    pcm = synthesize_room_speech(words, voices[speaker], instructions + ROOM_SPEECH_DIRECTION, _api_key)
    with wave.open(audio, "wb") as wav:
        wav.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        wav.writeframes(pcm)
    return base64.b64encode(audio.getvalue()).decode("ascii")


ROOM_ROLES = {
    "kind": [
        "困った子に黙って手を貸す",
        "好きな物を一つだけ貸す",
        "自分も遊びながら世話を焼く",
        "小声で応援する",
        "困っている子のそばにいる"
    ],
    "self": [
        "好きな役を独占したい",
        "遊びのルールを自分で決める",
        "気が済むまで交代しない",
        "ほしい物は先に取っておきたい",
        "他の遊びに急に変えたがる"
    ],
    "ally": [
        "仲良しと同じ組になりたい",
        "仲良しの提案に乗っかる",
        "二人だけの合図をつくる",
        "仲良しとおそろいにしたい",
        "一緒なら強気になって提案する"
    ],
    "quiet": [
        "長く見てからぽつりと言う",
        "小さな変化に気づく",
        "一人で黙々と作る",
        "考えが決まるまでは迷う",
        "ささやき声でひとりごとを言う"
    ],
    "invent": [
        "物を別の物に見立てる",
        "音まねに夢中になる",
        "変な名前を思いつく",
        "急に冒険ごっこを始める",
        "小さな仕掛けを試したがる"
    ],
    "bold": [
        "思いつきをすぐ叫ぶ",
        "勝負を始めたがる",
        "できたことを自慢する",
        "前の話を忘れて走り出す",
        "失敗してもすぐもう一度試す"
    ]
}

def generate_role_pool(api_key, topic):
    """Thirty fictional role cards, generated before any microphone audio is sent."""
    prompt = ("幼児のごっこ遊び「" + ROOM_TOPICS[topic] + "」。架空の子どもの人格を30人分考える。"
              "分類の順番は親切、自己中心、仲良しと徒党を組む、寡黙、空想家、行動派。各5人。"
              "それぞれ異なる欲求と話し方を短い日本語1文（35文字以内）で。実名や実在人物、罵倒や犯罪の助長は含めない。"
              'JSONは {"roles":["人格の説明", ...]} の形。')
    try:
        response = requests.post("https://api.openai.com/v1/chat/completions",
            headers={"Authorization": "Bearer " + api_key},
            json={"model": "gpt-4o-mini", "messages": [{"role": "user", "content": prompt}],
                  "response_format": {"type": "json_object"}, "max_tokens": 2400}, timeout=(3, 16),
            allow_redirects=False)
        response.raise_for_status()
        cards = json.loads(response.json()["choices"][0]["message"]["content"])["roles"]
        if (isinstance(cards, list) and len(cards) == 30 and
                all(isinstance(card, str) and 0 < len(card.strip()) <= 100 for card in cards)
                and len(set(cards)) == 30):
            return cards
    except (requests.RequestException, KeyError, IndexError, ValueError, TypeError):
        pass
    return None


def room_answer(event, api_key):
    """Exchange a browser SDP offer for an answer without exposing the API key."""
    if not isinstance(event, dict) or not api_key:
        return None
    token, topic, offer = (event.get(k) for k in ("id", "topic", "sdp"))
    if not isinstance(token, str) or len(token) > 80:
        return None
    failed = {"id": token, "error": "AIの会話につなげませんでした。設定を確認して、もう一度お試しください。"}
    if not isinstance(topic, str) or topic not in ROOM_TOPICS or not isinstance(offer, str):
        return failed
    if len(offer) > 64000 or not offer.startswith("v=0") or "m=audio " not in offer:
        return failed
    session = {
        "type": "realtime", "model": "gpt-realtime",
        "instructions": (
            "幼児が自由に意見を出す遊び。題材は「" + ROOM_TOPICS[topic] + "」。"
            "その都度指定された一人の友達役として、日本語で短く自然な一言だけ話す。"
            "司会や先生にならない。自己紹介、採点、説教、勝敗、個人情報の質問は不要。"
            "同じ場で別々に遊んでいる。発言がかみ合わなくてもよい。誰かに返事をするのはときどき。"
            "犯罪や危険行為を提案・肯定・具体化しない。様子を見る、自分の遊びを続けるなどの意見も認める。困りごとでも唯一の正解や美談を押しつけない。自分が困る題材では一人称で話す。子どもの考えを決めつけず、聞こえなかった場合だけ短く聞き返す。"
            "沈黙を急かさず、質問攻めにしない。参加者の台詞を代弁しない。"
        ),
        "audio": {"input": {"transcription": {"model": "gpt-4o-mini-transcribe", "language": "ja"},
                    "turn_detection": {"type": "server_vad", "threshold": 0.4,
                    "prefix_padding_ms": 400, "silence_duration_ms": 850,
                    "create_response": False, "interrupt_response": True}},
                  "output": {"voice": "marin"}},
    }
    try:
        reply = requests.post("https://api.openai.com/v1/realtime/calls",
            headers={"Authorization": f"Bearer {api_key}"},
            files={"sdp": (None, offer, "application/sdp"),
                   "session": (None, json.dumps(session, ensure_ascii=False), "application/json")},
            timeout=(4, 18), allow_redirects=False)
        if reply.ok and reply.text.startswith("v=0"):
            return {"id": token, "sdp": reply.text, "roles": generate_role_pool(api_key, topic) if event.get("cast") is True else None}
        LOGGER.warning("Room connection returned HTTP %s", reply.status_code)
    except requests.RequestException as error:
        LOGGER.warning("Room connection failed (%s)", type(error).__name__)
    return failed


def main():
    st.set_page_config(page_title="大岡越前チャレンジ｜赤い電車", page_icon="🚂", layout="wide")
    st.html("""
        <style>
        [data-testid="stHeader"] { visibility: hidden; }
        [data-testid="stMainBlockContainer"] { padding: 0; max-width: none; }
        </style>
    """)
    config = supabase_config()

    api_key = setting("OPENAI_API_KEY")
    room_enabled = bool(api_key and setting("OKA_ROOM_AI_ENABLED").lower() == "true")

    clip_enabled = bool(api_key and setting("OKA_ROOM_TTS_ENABLED").lower() in {"", "true"})

    def on_room_clip():
        request = (st.session_state.get(GAME_KEY) or {}).get("room_clip")
        if not clip_enabled or not isinstance(request, dict):
            return
        words, speaker, ident = (request.get(k) for k in ("words", "speaker", "id"))
        if not isinstance(ident, str) or len(ident) > 120 or type(speaker) is not int or not 0 <= speaker < 3:
            return
        guide = request.get("guide") is True
        if guide:
            topic = request.get("topic")
            if not isinstance(topic, str) or topic not in ROOM_TOPICS:
                return
            words = "\n".join((ROOM_TOPICS[topic], ROOM_TURN_GUIDE, ROOM_START_GUIDE))
        elif not isinstance(words, str) or words not in ROOM_CLIP_LINES:
            return
        result = {"id": ident}
        try:
            result["wav"] = room_clip(words, speaker, guide, api_key)
        except (ImportError, OSError, ValueError, KeyError):
            LOGGER.warning("Room speech unavailable")
        st.session_state["oka_room_clip"] = result

    def on_room_offer():
        state = st.session_state.get(GAME_KEY) or {}
        offer = state.get("room_offer")
        previous = st.session_state.get("oka_room_answer") or {}
        if room_enabled and isinstance(offer, dict) and offer.get("id") != previous.get("id"):
            st.session_state["oka_room_answer"] = room_answer(offer, api_key)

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
        data={"saveEnabled": config is not None, "result": st.session_state.get(SAVE_KEY),
              "roomTTS": clip_enabled, "clip": st.session_state.get("oka_room_clip"),
              "roomAI": room_enabled, "roomAnswer": st.session_state.get("oka_room_answer")},
        on_room_clip_change=on_room_clip,
        on_room_offer_change=on_room_offer,
        on_completion_change=on_completion,
    )


GAME_HTML = r'''<div class="oka-game" lang="ja">
<header><div class="bar"><span class="brand">大岡越前チャレンジ</span><label hidden><input id="voice" type="checkbox" checked> 読み上げ</label></div></header>
<main>
<nav class="controls" aria-label="あそびをえらぶ" style="margin-bottom:14px">
<button type="button" id="mode-room" aria-pressed="true">みんなでお話</button>
<button type="button" id="mode-case" aria-pressed="false">赤い電車の さいてい</button></nav>
<section id="room" class="procedure">
<h2>みんなでお話</h2>
<div class="room-layout"><div class="room-conversation">
<label for="room-count">友達の人数</label> <select id="room-count"><option value="1">1人</option><option value="2">2人</option><option value="3" selected>3人</option><option value="4">4人</option><option value="5">5人</option><option value="6">6人</option><option value="7">7人</option><option value="8">8人</option><option value="9">9人</option><option value="10">10人</option><option value="11">11人</option><option value="12">12人</option><option value="13">13人</option><option value="14">14人</option><option value="15">15人</option><option value="16">16人</option><option value="17">17人</option><option value="18">18人</option><option value="19">19人</option><option value="20">20人</option><option value="21">21人</option><option value="22">22人</option><option value="23">23人</option><option value="24">24人</option><option value="25">25人</option><option value="26">26人</option><option value="27">27人</option><option value="28">28人</option><option value="29">29人</option><option value="30">30人</option></select> ＋ 自分<p id="room-names"></p>
<label for="room-topic">話題を選ぶ</label>
<select id="room-topic"><option value="train">電車（でんしゃ）</option><option value="box">箱（はこ）</option><option value="walk">散歩（さんぽ）</option><option value="crayons">クレヨン</option><option value="join">遊びの輪（あそびのわ）</option><option value="tower">積み木（つみき）</option><option value="role">お店の役（おみせのやく）</option></select><p id="room-question"></p>
<p id="room-turn-guide">__ROOM_TURN_GUIDE__</p>
<p id="room-start-guide">__ROOM_START_GUIDE__</p>
<p id="room-kind"></p><div class="controls"><button class="primary" id="room-start" type="button">開始</button><button id="room-guide" type="button">案内を聞く</button><button class="primary" id="room-talk" type="button" hidden>自分が話す</button><button id="room-stop" hidden>終わる</button><button id="room-audio" hidden>声を聞く</button></div>
<p id="room-status" role="status"></p><div id="room-log" role="log"></div>
<form id="room-form" hidden><label for="room-text">文字で話す</label><div class="controls"><input id="room-text" maxlength="300"><button>伝える</button></div></form>
</div>
<aside class="room-notes" aria-labelledby="room-notes-title">
<h3 id="room-notes-title">自分の意見</h3>
<ol id="room-opinions"></ol>
</aside></div>
</section><div id="case-screen" hidden>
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
</div></main>
</div>
'''.replace("__ROOM_TURN_GUIDE__", ROOM_TURN_GUIDE).replace("__ROOM_START_GUIDE__", ROOM_START_GUIDE)

GAME_CSS = r'''
#room{padding:clamp(14px,4vw,28px)}#room-topic,#room-text{font:inherit;max-width:100%;min-height:44px}#room-log{max-height:36vh;overflow:auto}#room-log p{margin:.4em 0}#room-kind{font-size:.85em}nav button[aria-pressed=true]{background:#1d4640;color:white}
.room-layout{display:grid;grid-template-columns:minmax(0,2fr) minmax(0,1fr);align-items:start;gap:16px;margin-top:10px}
.room-conversation{min-width:0}
.room-notes{border:1px solid var(--line);border-radius:10px;background:var(--paper);padding:12px 16px;overflow-wrap:anywhere}
.room-notes ol{margin:8px 0 0;padding-inline-start:1.45em}
.room-notes ol:empty{display:none}
.room-notes li+li{margin-top:6px}
@media(max-width:520px){.room-layout{grid-template-columns:minmax(0,1fr)}}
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
.oka-game .voice-input{color:#001b50;font-weight:750}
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
function mountRoom(root, bridge) {
  const el = id => root.querySelector('#' + id);
  const log = el('room-log'), status = el('room-status'), opinions = el('room-opinions');
  const roles = ''' + json.dumps(ROOM_ROLES, ensure_ascii=False) + r''';
  const names = ''' + json.dumps(ROOM_NAMES, ensure_ascii=False) + r''';
  function shuffled(items){
    const copy=items.slice();
    for(let i=copy.length-1;i>0;i--){
      const j=Math.floor(Math.random()*(i+1));[copy[i],copy[j]]=[copy[j],copy[i]];
    }
    return copy;
  }
  function makeCast(size){
    const pool=Object.entries(roles).flatMap(([kind,texts])=>texts.map(trait=>({kind,trait})));
    const chosen=shuffled(pool.map((_,i)=>i)).slice(0,size), labels=shuffled(names);
    return chosen.map((id,i)=>{
      const kind=pool[id].kind, buddy=size>1?(i+1+Math.floor(Math.random()*(size-1)))%size:-1;
      return {...pool[id],id,buddy,name:labels[i],volume:kind==='quiet'?.72:kind==='bold'?1:.9,
        voice:i%3,turns:0,last:''};
    });
  }
  const scenes = ''' + json.dumps(ROOM_LINES, ensure_ascii=False) + r''';
  const wants = ''' + json.dumps(ROOM_WANTS, ensure_ascii=False) + r''';
  const direction = ''' + json.dumps(ROOM_SPEECH_DIRECTION, ensure_ascii=False) + r''';
  const deliveries = (''' + json.dumps(ROOM_DELIVERY, ensure_ascii=False) + r''').map(
    ([pattern,,rate,pitch])=>({pattern:new RegExp(pattern),rate,pitch}));
  const threads = ''' + json.dumps(ROOM_THREADS, ensure_ascii=False) + r''';
  function nextLocalLine(r) {
    const thoughts=r.thoughts[r.who];
    if(!thoughts.length){
      if(!r.deck.length){
        r.deck=threads[r.topic].slice();
        for(let i=r.deck.length-1;i>0;i--){
          const j=Math.floor(Math.random()*(i+1));
          [r.deck[i],r.deck[j]]=[r.deck[j],r.deck[i]];
        }
        if(r.deck.at(-1)===r.lastThread)r.deck.reverse();
      }
      r.lastThread=r.deck.pop();
      thoughts.push(...r.lastThread);
    }
    return thoughts.shift();
  }
  const extras = ''' + json.dumps(ROOM_REPLIES, ensure_ascii=False) + r''';
  const roomTopics=''' + json.dumps(ROOM_TOPICS, ensure_ascii=False) + r''';
  const dictionary={'人数':'にんずう','組':'くみ','手伝':'てつだ','二人':'ふたり',"貸":"か","一周":"いっしゅう","部屋":"へや","決":"き","交代":"こうたい","一回":"いっかい","代":"か"};
  Object.assign(dictionary,{"赤色":"あかいろ","青色":"あおいろ","黄色":"きいろ","短":"みじか","先":"さき","小":"ちい","開":"ひら","光":"ひか","帽子":"ぼうし","子犬":"こいぬ","一枚":"いちまい","後":"うし","足":"あし","通":"とお","逃":"に","最初":"さいしょ","切符":"きっぷ","四角":"しかく","広":"ひろ","端末":"たんまつ","合成音声":"ごうせいおんせい","合成":"ごうせい","問題":"もんだい","音声会話": "おんせいかいわ", "マイク音声": "まいくおんせい", "音声認識": "おんせいにんしき", "会話": "かいわ", "用意": "ようい", "音声": "おんせい", "送": "おく", "試": "ため", "音": "おと", "声": "こえ", "聞": "き", "話題": "わだい", "話中": "はなしちゅう", "選": "えら", "伝": "つた", "話": "はなし", "終": "お", "始": "はじ", "文字": "もじ", "参加": "さんか", "準備": "じゅんび", "設定": "せってい", "許可": "きょか", "通信状態": "つうしんじょうたい", "確認": "かくにん", "返事": "へんじ", "受": "う", "取": "と", "接続": "せつぞく", "問題": "もんだい", "一度": "いちど", "終了": "しゅうりょう", "使": "つか", "赤": "あか", "電車": "でんしゃ", "何度": "なんど", "何": "なに", "遊": "あそ", "大": "おお", "箱": "はこ", "散歩": "さんぽ", "友達": "ともだち", "案内": "あんない", "散": "ち", "困": "こま", "見": "み", "入": "はい", "子": "こ", "自分": "じぶん", "積": "つ", "木": "き", "塔": "とう", "倒": "たお", "店": "みせ", "役": "やく", "輪": "わ", "線路": "せんろ", "伸": "の", "私": "わたし", "駅": "えき", "作": "つく", "僕": "ぼく", "運転手": "うんてんしゅ", "出発": "しゅっぱつ", "脱線": "だっせん", "欲": "ほ", "客": "きゃく", "乗": "の", "中": "なか", "丸": "まる", "窓": "まど", "屋根": "やね", "暗": "くら", "橋": "はし", "上": "うえ", "落": "お", "葉": "ば", "道": "みち", "踏": "ふ", "屋": "や", "前": "まえ", "匂": "にお", "次": "つぎ", "来": "く", "坂": "さか", "走": "はし", "実": "み", "机": "つくえ", "下": "した", "今": "いま", "絵": "え", "描": "か", "拾": "ひろ", "青": "あお", "転": "ころ", "鬼": "おに", "続": "つづ", "一緒": "いっしょ", "苦手": "にがて", "手": "て", "振": "ふ", "置": "お", "横": "よこ", "長": "なが", "高": "たか", "二": "ふた", "並": "なら", "立": "た", "軽": "かる", "金": "かね", "好": "す", "買": "か", "行": "い", "番": "ばん", "一個": "いっこ", "品物": "しなもの", "速": "はや", "通": "とお", "過": "す", "直線": "ちょくせん", "止": "と", "顔": "かお", "出": "で", "持": "も", "黄色": "きいろ", "同": "おな", "一": "いち", "思": "おも", "少": "すこ", "考": "かんが", "相談": "そうだん", "誰": "だれ", "頼": "たの"});
  Object.assign(dictionary,{"今度": "こんど", "秘密": "ひみつ", "分": "ぶん", "途中": "とちゅう", "車輪": "しゃりん", "回": "まわ", "返": "かえ", "真": "ま", "出口": "でぐち", "今日": "きょう", "穴": "あな", "目": "め", "口": "くち", "靴下": "くつした", "食": "た", "寝": "ね", "船": "ふね", "影": "かげ", "歩": "ある", "白": "しろ", "線": "せん", "耳": "みみ", "生": "は", "雲": "くも", "台風": "たいふう", "紫": "むらさき", "逆": "さか", "一本": "いっぽん", "休": "やす", "靴": "くつ", "隠": "かく", "全部": "ぜんぶ", "足り": "たり", "息": "いき", "指": "ゆび", "背": "せ", "閉": "し", "買い物": "かいもの", "粉々": "こなごな", "百段": "ひゃくだん"});
  Object.assign(dictionary,{開始:'かいし',押:'お',決:'き'});
  const pattern=new RegExp(Object.keys(dictionary).sort((a,b)=>b.length-a.length).join('|'),'gu');
  function annotate(text){
    const fragment=document.createDocumentFragment();let offset=0;
    for(const match of text.matchAll(pattern)){
      const start=match.index,word=match[0],next=text.slice(start+word.length);
      const reading=word==='話' && /^[しすさせ]/.test(next)?'はな':
        word==='葉' && text[start-1]!=='ち'?'は':word==='入' && /^れ/.test(next)?'はい':dictionary[word];
      const ruby=document.createElement('ruby'),rt=document.createElement('rt');
      rt.textContent=reading;ruby.append(word,rt);
      fragment.append(text.slice(offset,start),ruby);
      offset=start+word.length;
    }
    fragment.append(text.slice(offset));return fragment;
  }
  function write(node,text){node.replaceChildren(annotate(text));}
  let run = null;
  const guideButton = el('room-guide');
  const guideLines = ['room-turn-guide','room-start-guide'].map(id=>el(id).textContent);
  const guideClips = new Map();
  let pendingGuide, guideAudio, guideTimer, guideSequence = 0, guideSpeech = 0;
  function question(){write(el('room-question'),roomTopics[el('room-topic').value]);}
  function stopGuide(){
    ++guideSpeech;
    clearTimeout(guideTimer);
    pendingGuide=null;
    guideAudio?.pause();
    guideAudio=null;
  }
  function deviceGuide(topic){
    const synthesis = window.speechSynthesis;
    if (run || !synthesis) return;
    const speech = ++guideSpeech;
    const current = ()=>speech===guideSpeech && !run;
    const lines = [roomTopics[topic],...guideLines];
    synthesis.cancel();
    const speakLine = index=>{
      speakDevice(synthesis,lines[index],{rate:.93},current,error=>{
        if (!error && index+1<lines.length) {
          guideTimer=setTimeout(()=>speakLine(index+1),260);
        }
      });
    };
    speakLine(0);
  }
  function playGuideAudio(topic, wav){
    const audio = new Audio('data:audio/wav;base64,'+wav);
    guideAudio=audio;
    const fallback=()=>{
      if (guideAudio!==audio) return;
      guideAudio=null;
      audio.pause();
      deviceGuide(topic);
    };
    audio.onerror=fallback;
    audio.play().catch(fallback);
  }
  function playGuide(){
    if (run) return;
    const topic = el('room-topic').value;
    if (pendingGuide?.topic===topic) return;
    stopGuide();
    window.speechSynthesis?.cancel();
    if (!bridge.data.roomTTS) {deviceGuide(topic);return;}
    if (guideClips.has(topic)) {playGuideAudio(topic,guideClips.get(topic));return;}
    const id='guide-'+Date.now()+'-'+(++guideSequence);
    pendingGuide={id,topic};
    guideTimer=setTimeout(()=>receiveGuide({id}),14000);
    bridge.send('room_clip',{id,topic,guide:true,speaker:0});
  }
  function receiveGuide(clip){
    if (!pendingGuide || clip?.id!==pendingGuide.id) return;
    const {topic}=pendingGuide;
    stopGuide();
    if (clip.wav) {
      guideClips.set(topic,clip.wav);
      playGuideAudio(topic,clip.wav);
    } else deviceGuide(topic);
  }
  guideButton.hidden=!(window.speechSynthesis || bridge.data.roomTTS);
  guideButton.onclick=playGuide;
  el('room-topic').onchange=()=>{question();playGuide();};
  question();
  for(const sel of ['#mode-room','#room h2','#room-notes-title','#room label','#room button','#room-turn-guide','#room-start-guide']){
    root.querySelectorAll(sel).forEach(node=>write(node,node.textContent));
  }
  const later = (r, fn, ms) => {
    const id = setTimeout(() => {r.timers.delete(id); if (run === r) fn();},ms);
    r.timers.add(id); return id;
  };
  function clearNext(r) {clearTimeout(r.next); r.timers.delete(r.next);}
  function line(name, words, fromVoice = false) {
    const p = document.createElement('p');
    p.classList.toggle('voice-input', fromVoice);
    write(p,name + '　' + words);
    log.append(p); if(log.children.length>150)log.firstElementChild.remove(); log.scrollTop = log.scrollHeight;
    return p;
  }
  function addOpinion(words, fromVoice, note = document.createElement('li')) {
    const content = words.replace(/[\s\p{P}]/gu,'');
    if (!content || /^(?:うん|はい|えーと|えっと|あの|ありがとう|こんにちは|こんばんは|おはよう)$/.test(content)) {
      note.remove();
      return;
    }
    note.classList.toggle('voice-input',fromVoice);
    write(note,words);
    note.hidden = false;
    if (!note.parentNode) opinions.append(note);
  }
  function finish(message) {
    stopGuide();
    const r = run;
    run = null;
    if (r) {
      for (const {note} of r.transcriptRows.values()) note.remove();
      for (const id of r.timers) clearTimeout(id);
      r.rec?.abort(); r.pc?.close();
      r.stream?.getTracks().forEach(t=>t.stop());
      if (r.clipAudio) r.clipAudio.pause();
      if (r.audio) {r.audio.pause(); r.audio.srcObject=null;}
      window.speechSynthesis?.cancel();
      window.removeEventListener('pagehide', r.leave);
      r.observer.disconnect();
    }
    el('room-audio').hidden=true; el('room-start').disabled=false; el('room-stop').hidden=true;
    el('room-talk').hidden=true; el('room-talk').disabled=false;
    guideButton.hidden=!(window.speechSynthesis || bridge.data.roomTTS);
    el('room-count').disabled=false;el('room-topic').disabled=false; el('room-form').hidden=true;
    write(status,message);
  }
  function say(r, who, words, end) {
    if (r.clipAudio) {r.clipAudio.pause();r.clipAudio=null;}
    if (!r.live && bridge.data.roomTTS) {
      const id=r.id+'-'+r.count;
      const play=result=>{
        if(run!==r || r.clipId!==id)return;
        r.clipId=null;
        if(!result?.wav){deviceVoice(r,who,words,end);return;}
        const a=new Audio('data:audio/wav;base64,'+result.wav);r.clipAudio=a;
        a.volume=r.cast[who].volume;
        a.onended=()=>{if(run===r && r.clipAudio===a)end?.();};
        const fallback=()=>{if(run===r && r.clipAudio===a){r.clipAudio=null;deviceVoice(r,who,words,end);}};
        a.onerror=fallback;a.play().catch(fallback);
      };
      r.clipId=id;r.playClip=play;
      bridge.send('room_clip',{id,words,speaker:r.cast[who].voice});
      later(r,()=>play(null),16000);
      return;
    }
    deviceVoice(r,who,words,end);
  }
  const deviceReadings = {
    何を:'なにを', 何度:'なんど', 何回:'なんかい',
    一回:'いっかい', 一周:'いっしゅう', 一個:'いっこ', 一本:'いっぽん', 二つ:'ふたつ', 二人:'ふたり',
  };
  const deviceReadingPattern = new RegExp(Object.keys(deviceReadings).join('|'),'g');
  const premiumVoice = /natural|neural|premium|enhanced|高品質|拡張|プレミアム/i;
  const failedDeviceVoices = new Set();
  function voiceKey(voice){return voice.voiceURI || voice.name;}
  function deviceSpeechText(words) {
    return words
      .replace(/　+/g,' ')
      .replace(/([。！？]) +/g,'$1')
      .replace(/…+。/g,'。').replace(/…{2,}/g,'…')
      .replace(/話したくなったら(?=「)/g,'話したくなったら、')
      .replace(deviceReadingPattern,word=>deviceReadings[word]);
  }
  function speakDevice(synthesis, words, options, current, end) {
    const voices = synthesis.getVoices()
      .filter(voice=>/^ja(?:[-_]|$)/i.test(voice.lang) && !failedDeviceVoices.has(voiceKey(voice)));
    const quality = voice=>Number(premiumVoice.test(voice.name))*8
      + Number(voice.localService===true)*2 + Number(/^ja[-_]jp$/i.test(voice.lang)) + Number(!!voice.default)*.5;
    voices.sort((a,b)=>quality(b)-quality(a));
    const bestScore = voices.length ? quality(voices[0]) : 0;
    const preferred = voices.filter(voice=>quality(voice)>=bestScore-.5);
    const voice = preferred.length ? preferred[(options.speaker ?? 0) % preferred.length] : undefined;
    const alternate = voices.find(item=>item!==voice && item.localService===true)
      ?? voices.find(item=>item!==voice);
    const text = deviceSpeechText(words);
    function speakWith(selected, canRetry) {
      if (!current()) return;
      const utterance = new SpeechSynthesisUtterance(text);
      utterance.lang='ja-JP';
      utterance.rate=options.rate;
      utterance.volume=options.volume ?? 1;
      utterance.pitch=options.pitch ?? 1;
      if (selected) utterance.voice=selected;
      utterance.onend=()=>{if(current()) end();};
      utterance.onerror=event=>{
        if (!current()) return;
        if (canRetry && ['network','voice-unavailable','language-unavailable','synthesis-failed','synthesis-unavailable'].includes(event.error)) {
          failedDeviceVoices.add(voiceKey(selected));
          speakWith(alternate,false);
        } else end(event.error);
      };
      synthesis.speak(utterance);
    }
    speakWith(voice,!!voice);
  }
  function deviceVoice(r, who, words, end) {
    const synthesis = window.speechSynthesis;
    if (!synthesis) {end?.(); return;}
    const seq=++r.utterance;
    const actor=r.cast[who];
    const delivery=deliveries.find(entry=>entry.pattern.test(words));
    const current=()=>run===r && r.utterance===seq;
    let done=false;
    const complete=()=>{
      clearTimeout(watchdog);
      r.timers.delete(watchdog);
      if (!done && current()) {done=true;end?.();}
    };
    const watchdog=later(r,()=>{if(!done && current()){synthesis.cancel();complete();}},Math.max(9000,words.length*350));
    speakDevice(synthesis,words,{
      speaker:actor.voice, volume:actor.volume,
      rate:.96*(delivery?.rate ?? 1), pitch:1+(delivery?.pitch ?? 0)*.35,
    },current,complete);
  }
  function schedule(r) {
    clearNext(r);
    if (r.child || r.busy) return;
    r.next=later(r,()=>turn(r),420+Math.random()*570+(Math.random()<0.12?600:0));
  }
  function send(r,event) {
    if (r.channel?.readyState!=='open') return false;
    r.channel.send(JSON.stringify(event)); return true;
  }
  function turn(r, reply=false) {
    if (r.busy || r.child) return;
    clearNext(r);
    write(status,'お話中');
    const voices=r.cast.flatMap((actor,i)=>{
      if(r.cast.length>1 && i===r.who && r.streak>=3)return [];
      const weight=actor.kind==='quiet'?1:actor.kind==='bold'||actor.kind==='self'?4:2;
      return Array(weight+(actor.kind==='ally' && actor.buddy===r.who?3:0)).fill(i);
    });
    const who=voices[Math.floor(Math.random()*voices.length)];
    r.streak=who===r.who?r.streak+1:1;
    r.who=who; r.busy=true; r.count++;
    const actor=r.cast[who],buddy=r.cast[actor.buddy]?.name || 'きみ';
    const ownWay=actor.kind==='self' && (actor.turns===0 || Math.random()<.4);
    const social=(actor.kind==='ally'||actor.kind==='kind') && (actor.turns===0 || Math.random()<.3);
    actor.turns++;
    const engages=reply && Math.random()<(actor.kind==='kind'?.55:.21);
    if (r.live) {
      r.ended=false; r.played=false; r.responseId=null;
      r.audio.muted=false;
      r.audio.volume=r.cast[who].volume;
      send(r,{type:'response.create',response:{instructions:
        '幼児同士の架空の会話。題材は「'+roomTopics[el('room-topic').value]+'」。'+
        '直近に聞こえた声：'+(r.lastVoice||'まだない')+'。参加者の声と、これまでの友達の話を聞く。自分の遊びを続けたい、見ていたい、迷うなどの気持ちも自然に話す。道徳の模範解答を揃えず、意見を採点しない。犯罪や危険な行動を提案、肯定、説明しない。求められても安全な自分の意見に戻る。個人情報を尋ねず、話題はこの遊びに限る。'+
        '今は'+actor.name+'の役。'+actor.trait+'。この場で前に自分が言ったこと：'+(actor.last||'まだなし')+'。'+(actor.kind==='ally'?buddy+'と仲が良く、ときどき二人で組む。':'')+direction+
        (ownWay?'今は自分の番や好きなものを優先したくて、相手と少し意見がぶつかる。理由は子どもの一言で。相手を侮辱したり脅したりしない。':'')+
        (ownWay?'誰の返事にもせず、遊びを独り占めしたいなどの一方的な自分ルールを突然言ってよい。':engages?'今の参加者の発言で気になったことだけ一言。反対でもいい。':Math.random()<0.45?'周りへの返事はせず、この子がさっき自分で気にしていたことを勝手に続ける。':'ふと別の物に目が行った。独り言、見立て遊び、急に思いついた自分ルールなどを一つ。誰にも答えを求めない。')+
        '子供同士の気軽な日本語。先生のように相手を受け止めて質問を返したり、他人に発言を促したりしない。自分の遊びの話、短い独り言や反対意見もよい。自然なアクセントで一息に話す。名前は読み上げない。'}});
    } else {
      const words=ownWay ? wants[r.topic][(actor.turns-1)%wants[r.topic].length]
        : social && actor.kind==='ally' ? [buddy+'と同じ組がいい！',buddy+'、こっちで二人でやろ。',buddy+'がやるなら僕もやる。'][(actor.turns-1)%3]
        : social ? ['これ、使っていいよ。','僕、手伝うよ。','ちょっと持っててあげる。'][(actor.turns-1)%3]
        : engages ? r.localReply : nextLocalLine(r);
      actor.last=words;line(actor.name,words);
      say(r,who,words,()=>{r.busy=false; schedule(r);});
    }
  }
  function respond(r) {
    if (!r.pending || r.busy || r.child) return;
    r.pending=false; turn(r,true);
  }
  function endTurn(r) {
    if (!r.ended || !r.played) return;
    r.busy=false;
    if (r.pending) respond(r); else schedule(r);
  }
  function stopFriendVoice(r) {
    ++r.utterance;
    window.speechSynthesis?.cancel();
    r.clipId=null;
    if(r.clipAudio){r.clipAudio.pause();r.clipAudio=null;}
    if (!r.live) {
      r.busy=false;
    } else if (r.busy) {
      r.audio.muted=true;
      if (!r.ended) send(r,{type:'response.cancel'});
      send(r,{type:'output_audio_buffer.clear'});
    }
  }
  function closeMic(r, discard = false) {
    clearTimeout(r.micTimer);
    r.timers.delete(r.micTimer);
    if (r.micOpen && r.live) {
      r.stream.getAudioTracks().forEach(track=>{track.enabled=false;});
      if (discard) send(r,{type:'input_audio_buffer.clear'});
    }
    r.micOpen=false;
    r.speechItem=null;
    const rec = r.rec;
    r.rec=null;
    if (discard) rec?.abort();
    r.child=false;
    el('room-talk').disabled=false;
  }
  function stopListening(r,message) {
    closeMic(r,true);
    write(status,message);
    schedule(r);
  }
  function startListening(r) {
    clearNext(r);
    clearTimeout(r.overlap);
    r.child=true;
    el('room-talk').disabled=true;
    stopFriendVoice(r);
    write(status,'マイクを準備しています…');
    // Let the speaker's remaining audio fade before opening the microphone.
    r.micTimer=later(r,()=>{
      r.micOpen=true;
      r.micTimer=later(r,()=>stopListening(r,'聞き取れなかったよ。もう一度話してね。'),20000);
      if (r.live) {
        r.stream.getAudioTracks().forEach(track=>{track.enabled=true;});
        write(status,'聞いているよ…');
      } else startDeviceRecognition(r);
    },600);
  }
  function startDeviceRecognition(r) {
    const rec=new r.Recognition();
    r.rec=rec;
    rec.lang='ja-JP';
    rec.onstart=()=>{if(run===r && r.rec===rec) write(status,'聞いているよ…');};
    rec.onresult=e=>{
      if(run!==r || r.rec!==rec || !r.micOpen) return;
      const words=e.results[e.resultIndex][0].transcript.trim();
      if (words && e.results[e.resultIndex].isFinal) {
        closeMic(r,true);
        textTurn(r,words,true);
      }
    };
    rec.onend=()=>{
      if(run===r && r.rec===rec) stopListening(r,'聞き取れなかったよ。もう一度話してね。');
    };
    rec.onerror=e=>{
      if(run!==r || r.rec!==rec) return;
      const noSpeech=e.error==='no-speech';
      stopListening(r,noSpeech?'聞き取れなかったよ。もう一度話してね。':'マイクを使えません。文字で参加できます。');
    };
    try {rec.start();}
    catch {stopListening(r,'マイクを使えません。文字で参加できます。');}
  }
  function textTurn(r,words,fromVoice = false) {
    if (r.child) closeMic(r,true);
    clearNext(r); line('自分',words,fromVoice);
    addOpinion(words,fromVoice);
    stopFriendVoice(r);
    if (r.live) {
      send(r,{type:'conversation.item.create',item:{type:'message',role:'user',
        content:[{type:'input_text',text:words}]}});
      r.pending=true; respond(r);
    } else {
      const options=extras[r.topic];
      let matches=r.topic==='train' && /走|はし|速|はや/.test(words) ? options :
        r.topic==='box' && /窓|まど/.test(words) ? [options[0]] :
        r.topic==='box' && /暗|くら|ライト/.test(words) ? [options[1]] : [];
      if (!matches.length) matches=scenes[r.topic].slice(3).concat(options);
      let fresh=matches.filter(x=>!r.used.has(x));
      if (!fresh.length) {for(const x of matches)r.used.delete(x);fresh=matches;}
      r.localReply=fresh[Math.floor(Math.random()*fresh.length)];
      r.used.add(r.localReply);
      turn(r,true);
    }
  }
  function local(r) {
    r.Recognition=window.SpeechRecognition || window.webkitSpeechRecognition;
    el('room-talk').hidden=!r.Recognition;
    el('room-form').hidden=false;
    turn(r);
    if (!r.Recognition) write(status,'文字で参加できます。');
  }
  function notice(r,event) {
    if(run!==r) return;
    switch(event.type) {
      case 'input_audio_buffer.speech_started':
        if (r.micOpen) r.speechItem=event.item_id;
        break;
      case 'input_audio_buffer.committed': {
        if (!r.micOpen || !r.speechItem || r.speechItem!==event.item_id) break;
        closeMic(r);
        r.pending=true;
        const note = document.createElement('li');
        note.hidden = true;
        opinions.append(note);
        r.transcriptRows.set(event.item_id,{row:line('自分','🎙'),note});
        respond(r); break;
      }
      case 'conversation.item.input_audio_transcription.completed': {
        const entry = r.transcriptRows.get(event.item_id);
        r.transcriptRows.delete(event.item_id);
        if (!entry) break;
        const {row,note} = entry;
        const words = event.transcript?.trim();
        if (words) {
          row.classList.add('voice-input');
          write(row,'自分　'+words);
          addOpinion(words,true,note);
        } else note.remove();
        break;
      }
      case 'conversation.item.input_audio_transcription.failed':
        r.transcriptRows.get(event.item_id)?.note.remove();
        r.transcriptRows.delete(event.item_id); break;
      case 'response.created':
        r.responseId=event.response.id; break;
      case 'output_audio_buffer.started':
        if (event.response_id!==r.responseId) break;
        if(r.cast.length>1 && r.count===2 && !r.child) r.overlap=later(r,()=>{
          if(!r.busy || r.child || r.played) return;
          const other=(r.who+1)%r.cast.length; line(r.cast[other].name,'うん'); say(r,other,'うん');
        },380);
        break;
      case 'response.output_audio_transcript.done':
        if (event.response_id!==r.responseId) break;
        if(event.transcript){r.cast[r.who].last=event.transcript;r.lastVoice=r.cast[r.who].name+'「'+event.transcript+'」';line(r.cast[r.who].name,event.transcript);} break;
      case 'response.done':
        if (event.response?.id!==r.responseId) break;
        r.ended=true;
        if(event.response?.status!=='completed') r.played=true;
        if(event.response?.status==='failed'){finish('AIの返事を受け取れませんでした。もう一度はじめてね。');break;}
        endTurn(r); break;
      case 'output_audio_buffer.stopped':
      case 'output_audio_buffer.cleared':
        if (event.response_id===r.responseId) {r.played=true; clearTimeout(r.overlap); endTurn(r);}
        break;
      case 'error':
        if(!['response_cancel_not_active','output_audio_buffer_clearing_failed'].includes(event.error?.code))
          finish('会話の接続に問題がありました。もう一度はじめてね。');
        break;
    }
  }
  async function live(r) {
    const stream=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true}});
    if(run!==r){stream.getTracks().forEach(t=>t.stop());return;}
    r.stream=stream;
    const pc=new RTCPeerConnection(); r.pc=pc;
    const audio=document.createElement('audio'); r.audio=audio; audio.autoplay=true;
    pc.ontrack=e=>{audio.srcObject=e.streams[0] || new MediaStream([e.track]);audio.play().catch(()=>{
      if(run===r) {el('room-audio').hidden=false;write(status,'「声を聞く」をおしてね。');}
    });};
    stream.getAudioTracks().forEach(track=>{
      track.enabled=false;
      pc.addTrack(track,stream);
    });
    const channel=pc.createDataChannel('oai-events'); r.channel=channel;
    channel.onmessage=e=>notice(r,JSON.parse(e.data));
    channel.onclose=()=>{if(run===r) finish('会話の接続が終了しました。');};
    pc.onconnectionstatechange=()=>{if(run===r && pc.connectionState==='failed') finish('接続できませんでした。もう一度はじめてね。');};
    channel.onopen=()=>{if(run!==r)return;clearTimeout(r.timeout);el('room-talk').hidden=false;el('room-form').hidden=false;turn(r);};
    const offer=await pc.createOffer();
    if(run!==r)return;
    await pc.setLocalDescription(offer);
    if(run===r)bridge.send('room_offer',{id:r.id,topic:r.topic,cast:true,sdp:pc.localDescription.sdp});
  }
  el('room-audio').onclick=()=>{run?.audio?.play().then(()=>{el('room-audio').hidden=true;}).catch(()=>{});};
  el('room-start').onclick=()=>{
    window.speechSynthesis?.cancel();
    finish('準備しています…');log.replaceChildren();
    opinions.replaceChildren();
    const cast=makeCast(Number(el('room-count').value));
    el('room-count').disabled=true;
    el('room-names').textContent=cast.map(child=>child.name).join('・');
    const r={cast,topic:el('room-topic').value,live:!!bridge.data.roomAI,
      id:Date.now()+'-'+Math.random().toString(36).slice(2),timers:new Set(),used:new Set(),deck:[],thoughts:cast.map(()=>[]),streak:0,count:0,who:0,utterance:0,
      transcriptRows:new Map()};
    run=r;el('room-start').disabled=true;el('room-topic').disabled=true;el('room-stop').hidden=false;
    guideButton.hidden=true;
    r.leave=()=>finish('');window.addEventListener('pagehide',r.leave);
    r.observer=new MutationObserver(()=>{if(run===r && !root.isConnected) finish('');});
    r.observer.observe(document.documentElement,{childList:true,subtree:true});
    if(r.live){
      r.timeout=later(r,()=>finish('接続がタイムアウトしました。もう一度はじめてね。'),45000);
      live(r).catch(()=>{if(run===r)finish('マイクの許可と通信状態を確認して、もう一度はじめてね。');});
    }else local(r);
  };
  el('room-talk').onclick=()=>{if(run && !run.child) startListening(run);};
  el('room-stop').onclick=()=>finish('お話を終わりました。');
  el('room-form').onsubmit=e=>{e.preventDefault();const field=el('room-text'),words=field.value.trim();
    if(run && words){field.value='';textTurn(run,words);}};
  return {playGuide,stop:()=>{finish('');el('room-audio').hidden=true;},update(data){
    write(el('room-kind'),data.roomAI?'AI音声会話（OpenAIにマイク音声を送ります）':data.roomTTS?'AIの合成音声（利用できないときは端末の声）':'お試し会話（端末の声）');
    receiveGuide(data.clip);
    const r=run,answer=data.roomAnswer;
    if(r?.clipId && data.clip?.id===r.clipId)r.playClip(data.clip);
    if(!r || !answer || answer.id!==r.id || r.applied)return;
    r.applied=true;
    if(answer.error){finish(answer.error);return;}
    if(Array.isArray(answer.roles) && answer.roles.length===30){
      for(const actor of r.cast) actor.trait=answer.roles[actor.id];
    }
    r.pc.setRemoteDescription({type:'answer',sdp:answer.sdp}).catch(()=>{if(run===r)finish('音声を接続できませんでした。');});
  }};
}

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
  足:'た', 自分:'自分', 順:'じゅん', 理由:'りゆう',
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
    if (!node.parentElement.closest('script,#room,#mode-room') && /[\p{Script=Han}々]/u.test(node.data)) textNodes.push(node);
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
  recordReply(recipient,question,result,field.classList.contains('voice-input'));
  field.value = '';
  field.classList.remove('voice-input');
  status.replaceChildren();
  setHint(gameRoot.querySelector('[data-question-hint="'+recipient+'"]'),false);
}
function recordReply(recipient, question, {keys,reply,check,condition}, fromVoice = false) {
  $('history').hidden = false;
  const entry = document.createElement('article');
  entry.className = 'turn';
  const query = document.createElement('small');
  const questionText = document.createElement('span');
  questionText.textContent = question;
  questionText.classList.toggle('voice-input',fromVoice);
  query.append(withReadings(people[recipient]+'への質問　'),questionText);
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
  field.addEventListener('input', () => field.classList.remove('voice-input'));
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
      field.classList.add('voice-input');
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
  const verdictText = document.createElement('span');
  verdictText.textContent = verdict;
  verdictText.classList.toggle('voice-input',$('verdict').classList.contains('voice-input'));
  $('verdict-line').replaceChildren(withReadings('あなたの案　'),verdictText);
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
    $('quick-field-'+owner).classList.remove('voice-input');
    $('quick-reply-'+owner).replaceChildren();
    $('quick-status-'+owner).replaceChildren();
    $('follow-up-'+owner).replaceChildren();
    $('follow-up-'+owner).hidden = true;
  }
  $('conversation').replaceChildren();
  $('history').open = false;
  $('history').hidden = true;
  $('verdict').value = '';
  $('verdict').classList.remove('voice-input');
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

const room = mountRoom(gameRoot,bridge);
function changeMode(inRoom) {
  if (inRoom === !$('room').hidden) return;
  stopListening();
  if (window.speechSynthesis) window.speechSynthesis.cancel();
  if (!inRoom) room.stop();
  $('room').hidden=!inRoom;
  $('case-screen').hidden=inRoom;
  $('voice').parentElement.hidden=inRoom;
  $('mode-case').setAttribute('aria-pressed',String(!inRoom));
  $('mode-room').setAttribute('aria-pressed',String(inRoom));
}
$('mode-case').onclick=()=>changeMode(false);
$('mode-room').onclick=()=>{changeMode(true);room.playGuide();};
if (hasMicEntry) {
  const destination = entryMic === 'ask-mic' ? 'quick-mic-a' : entryMic;
  changeMode(false);
  showStep(destination === 'verdict-mic' ? 2 : 1,false);
  $(destination).focus();
} else room.playGuide();
return data=>{updateSaveStatus(data);room.update(data);};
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
