"""글을 음성 모델(Kokoro)이 읽는 발음 기호로 바꾼다.

영어 사전과 규칙, 가나·병음의 기호 표는 misaki (Apache-2.0) 를, 병음 표는 pinyin-to-ipa (MIT) 를 바탕으로 했다.
"""

from __future__ import annotations

import json
import re
import unicodedata

from ..core.textutil import kata_to_hira
from . import numbers, voice

_HAN = re.compile(r"[\u3400-\u9fff]")
_PUNCTUATION = str.maketrans({"。": ".", "．": ".", "、": ",", "，": ",", "！": "!", "？": "?", "：": ":", "；": ";", "（": "(", "）": ")",
                              "「": "“", "」": "”", "『": "“", "』": "”", "《": "“", "》": "”", "【": "“", "】": "”", "〜": "—", "～": "—",
                              "・": " ", "–": "—", "‘": "'", "’": "'"})


def phonemes(text: str, language: str, reading: str = "", words=None) -> tuple[str, list[str]]:
    """(발음 기호, 사전에 없어 추측한 단어들). reading 은 사전에 있는 읽기(가나, 병음)."""
    text = unicodedata.normalize("NFKC", text).translate(_PUNCTUATION) if language != "zh" else text.translate(_PUNCTUATION)
    if language == "en":
        return english(text)
    if language == "ja":
        return japanese(text, reading), []
    return chinese(text, reading, words), []


# ---- 영어 ---------------------------------------------------------------
_VOWELS = "AIOQWYaiuæɑɒɔəɛɜɪʊʌᵻ"
_LETTERS = [("tion", "ʃən"), ("sion", "ʒən"), ("ough", "O"), ("igh", "I"), ("tch", "ʧ"), ("dge", "ʤ"), ("sch", "sk"), ("ch", "ʧ"),
            ("sh", "ʃ"), ("th", "θ"), ("ph", "f"), ("wh", "w"), ("ck", "k"), ("ng", "ŋ"), ("qu", "kw"), ("ee", "i"), ("ea", "i"),
            ("oo", "u"), ("ou", "W"), ("ow", "O"), ("oa", "O"), ("ai", "A"), ("ay", "A"), ("ey", "i"), ("oi", "Y"), ("oy", "Y"),
            ("au", "ɔ"), ("aw", "ɔ"), ("er", "əɹ"), ("ir", "ɜɹ"), ("ur", "ɜɹ"), ("ar", "ɑɹ"), ("or", "ɔɹ"), ("a", "æ"), ("b", "b"),
            ("c", "k"), ("d", "d"), ("e", "ɛ"), ("f", "f"), ("g", "ɡ"), ("h", "h"), ("i", "ɪ"), ("j", "ʤ"), ("k", "k"), ("l", "l"),
            ("m", "m"), ("n", "n"), ("o", "ɑ"), ("p", "p"), ("q", "k"), ("r", "ɹ"), ("s", "s"), ("t", "t"), ("u", "ʌ"), ("v", "v"),
            ("w", "w"), ("x", "ks"), ("y", "i"), ("z", "z")]
_lexicon: dict | None = None


def _load() -> dict:
    global _lexicon
    if _lexicon is None:
        _lexicon = json.loads((voice.folder() / "english.json").read_text(encoding="utf-8"))
    return _lexicon


def _find(word: str, tag: str) -> str | None:
    lexicon = _load()
    found = next((lexicon[w] for w in (word, word.lower(), word.capitalize()) if w in lexicon), None)
    if isinstance(found, dict):
        parent = "VERB" if tag.startswith("VB") else "NOUN" if tag.startswith("NN") else "ADV" if tag.startswith("RB") \
            else "ADJ" if tag.startswith("JJ") else tag
        found = found.get(tag) or found.get(parent) or found["DEFAULT"]
    return found


def _spell(word: str) -> str:
    sounds = [(_find(c.upper(), "") or "").replace("ˈ", "ˌ") for c in word]
    head, mark, tail = "".join(sounds).rpartition("ˌ")
    return head + ("ˈ" if mark else "") + tail


def _stem(word: str, tag: str) -> str | None:
    """활용형: 기본형의 발음에 -s, -ed, -ing 를 붙인다."""
    if len(word) > 2 and word.endswith("s") and not word.endswith("ss"):
        for base in (word[:-1], word[:-2] if word.endswith(("es", "'s")) else "", word[:-3] + "y" if word.endswith("ies") else ""):
            if base and (p := _find(base, tag)):
                return p + ("s" if p[-1] in "ptkfθ" else "ᵻz" if p[-1] in "szʃʒʧʤ" else "z")
    if len(word) > 3 and word.endswith("ed"):
        for base in (word[:-2], word[:-1], word[:-3] if word[-3] == word[-4] else "", word[:-3] + "y" if word.endswith("ied") else ""):
            if base and (p := _find(base, tag)):
                return p + ("t" if p[-1] in "pkfθʃsʧ" else "ᵻd" if p[-1] in "td" else "d")
    if len(word) > 4 and word.endswith("ing"):
        for base in (word[:-3], word[:-3] + "e", word[:-4] if word[-4] == word[-5] else ""):
            if len(base) > 1 and (p := _find(base, tag)):
                return p + "ɪŋ"
    return None


def _guess(word: str) -> str:
    """사전에 없는 단어. 아는 두 단어로 나뉘면 이어 읽고, 아니면 글자 규칙으로 추측한다."""
    word = re.sub(r"[^a-z]", "", unicodedata.normalize("NFD", word.casefold()))
    for i in range(len(word) - 3, 2, -1):
        if (a := _find(word[:i], "")) and (b := _find(word[i:], "") or _stem(word[i:], "")):
            return a + b.replace("ˈ", "ˌ")
    out, i = "", 0
    while i < len(word):
        if word[i] == "e" and i == len(word) - 1 and any(c in _VOWELS for c in out) and word[i - 1] not in _VOWELS:
            break
        if i and word[i] == word[i - 1] and word[i] not in "aeiou":
            i += 1
            continue
        letters, sound = next(x for x in _LETTERS if word.startswith(x[0], i))
        if letters == "c" and word[i + 1:i + 2] in tuple("eiy"):
            sound = "s"
        out += sound
        i += len(letters)
    first = next((i for i, c in enumerate(out) if c in _VOWELS), None)
    return out if first is None else out[:first] + "ˈ" + out[first:]


def _word(word: str, tag: str, following: str | None) -> tuple[str, bool]:
    """(발음, 추측했는지). following 은 바로 뒤에 이어지는 소리."""
    vowel = bool(following) and following.lstrip("ˈˌ")[:1] in tuple(_VOWELS)
    lower = word.lower()
    if lower == "the":
        return "ði" if vowel else "ðə", False
    if lower == "a" and tag != "NNP":
        return "ɐ", False
    if lower == "an":
        return "ɐn", False
    if lower == "to" and following:
        return "tʊ" if vowel else "tə", False
    if word == "I":
        return "ˌI", False
    if word.isupper() and 1 < len(word) <= 5 and word not in _load() and (tag.startswith("NNP") or not _find(word, tag)):
        return _spell(word), False
    if re.fullmatch(r"(?:[A-Za-z]\.)+[A-Za-z]?", word):
        return _spell(word.replace(".", "")), False
    if found := _find(word, tag) or _stem(lower, tag):
        return found, False
    if "'" in word and (found := _find(word.partition("'")[0], tag)):
        return found + {"s": "z", "ll": "əl", "ve": "v", "d": "d", "re": "əɹ"}.get(word.partition("'")[2].lower(), ""), False
    return _guess(word), True


def english(text: str) -> tuple[str, list[str]]:
    from ..nlp import english as tagger
    text = numbers.english_text(text)
    tags: dict[int, str] = {}
    try:
        tags = {t.idx: t.tag_ for t in tagger._load()(text)}
    except Exception:  # 품사를 몰라도 읽을 수는 있다
        pass
    pieces = list(re.finditer(r"(?:[A-Za-z]\.){2,}|[^\W\d_]+(?:'[^\W\d_]+)*|\s+|[^\w\s]", text))
    out, guessed, following = [], [], None
    for m in reversed(pieces):  # the, to 의 발음은 뒤의 소리에 따라 달라진다
        piece = m[0]
        if piece.isspace():
            out.append(" ")
        elif piece[0].isalpha():
            sound, unknown = _word(piece, tags.get(m.start(), ""), following)
            if unknown:
                guessed.append(piece)
            out.append(sound)
            following = sound or following
        elif piece == "-":
            out.append(" ")
        elif piece in ";:,.!?—…\"()“”":
            out.append(piece)
            following = None
    result = re.sub(r" {2,}", " ", "".join(reversed(out))).strip()
    return result.replace("ɾ", "T").replace("ʔ", "t"), list(dict.fromkeys(reversed(guessed)))


# ---- 일본어 --------------------------------------------------------------
_MORA = {}
for _row, _sounds in {
    "あいうえお": "a i ɯ e o", "かきくけこ": "ka kʲi kɯ ke ko", "がぎぐげご": "ɡa ɡʲi ɡɯ ɡe ɡo", "さしすせそ": "sa ɕi sɨ se so",
    "ざじずぜぞ": "ʣa ʥi zɨ ʣe ʣo", "たちつてと": "ta ʨi ʦɨ te to", "だぢづでど": "da ʥi zɨ de do", "なにぬねの": "na ɲi nɯ ne no",
    "はひふへほ": "ha çi ɸɯ he ho", "ばびぶべぼ": "ba bʲi bɯ be bo", "ぱぴぷぺぽ": "pa pʲi pɯ pe po", "まみむめも": "ma mʲi mɯ me mo",
    "やゆよわをゔ": "ja jɯ jo βa o vɯ", "らりるれろ": "ɾa ɾʲi ɾɯ ɾe ɾo", "ぁぃぅぇぉ": "a i ɯ e o", "ゃゅょゎ": "ja jɯ jo βa",
}.items():
    _MORA.update(zip(_row, _sounds.split()))
for _kana, _sound in zip("きぎしじちぢにひびぴみり", "kʲ ɡʲ ɕ ʥ ʨ ʥ ɲ ç bʲ pʲ mʲ ɾʲ".split()):
    _MORA.update({_kana + "ゃ": _sound + "a", _kana + "ゅ": _sound + "ɨ", _kana + "ょ": _sound + "o", _kana + "ぇ": _sound + "e"})
_MORA.update({"うぃ": "βi", "うぇ": "βe", "うぉ": "βo", "くぁ": "kᵝa", "くぃ": "kᵝi", "くぇ": "kᵝe", "くぉ": "kᵝo", "ぐぁ": "ɡᵝa",
              "つぁ": "ʦa", "つぃ": "ʦʲi", "つぇ": "ʦe", "つぉ": "ʦo", "てぃ": "tʲi", "てゅ": "tʲɨ", "でぃ": "dʲi", "でゅ": "dʲɨ",
              "とぅ": "tɯ", "どぅ": "dɯ", "ふぁ": "ɸa", "ふぃ": "ɸʲi", "ふぇ": "ɸe", "ふぉ": "ɸo", "ふゅ": "ɸʲɨ",
              "ゔぁ": "va", "ゔぃ": "vʲi", "ゔぇ": "ve", "ゔぉ": "vo", "いぇ": "je"})
_O_ROW = "おこごそぞとどのほぼぽもよろょ"
_E_ROW = "えけげせぜてでねへべぺめれ"


def lengthen(kana: str, keep_last: bool = False) -> str:
    """がっこう → がっこー, せんせい → せんせー. 동사 끝의 う(思う)는 길게 읽지 않는다."""
    out = ""
    for i, c in enumerate(kana):
        long = out and (c == "う" and out[-1] in _O_ROW or c == "い" and out[-1] in _E_ROW)
        out += "ー" if long and not (keep_last and i == len(kana) - 1) else c
    return out


def _kana_sound(kana: str) -> str:
    out, i = "", 0
    while i < len(kana):
        size = 2 if kana[i:i + 2] in _MORA else 1
        c, after = kana[i:i + size], _MORA.get(kana[i + size:i + size + 2]) or _MORA.get(kana[i + size:i + size + 1], "")
        if c == "ー":
            out += "ː"
        elif c == "っ":
            out += "ʔ" if after else ""
        elif c == "ん":
            out += ("m" if after[:1] in tuple("mpb") else "ŋ" if after[:1] in tuple("kɡ") else "ɲ" if after[:1] in tuple("ɲʨʥ")
                    else "n" if after[:1] in tuple("ntdɾz") else "ɴ")
        else:
            out += _MORA.get(c, "")
        i += size
    return out


def japanese_kana(text: str) -> list[tuple[str, str]]:
    """[(글자, 소리 나는 대로 쓴 히라가나)]. 문장부호의 소리는 빈 글자."""
    from sudachipy import SplitMode

    from ..nlp import japanese as analyzer
    out: list[tuple[str, str]] = []
    tokens = list(analyzer._load().tokenize(numbers.japanese_text(text), SplitMode.C))
    changed = None
    for i, m in enumerate(tokens):
        surface, pos, kana = m.surface(), m.part_of_speech(), m.reading_form()
        if pos[0] in ("補助記号", "空白", "記号") and not re.search(r"\w", surface):
            out.append((surface, ""))
            continue
        name = re.fullmatch("([一二三四五六七八九十百千]+)(.)", surface) if pos[1] == "固有名詞" else None
        if name and (pair := numbers.counter(numbers.kana(name[1]), name[2])):  # 三本 을 성씨(みもと)로 보지 않는다
            out += [(name[i + 1], lengthen(kata_to_hira(pair[i]), False)) for i in (0, 1)]
            changed = None
            continue
        if changed is not None:
            kana, changed = changed, None
        elif surface in ("は", "へ") and pos[0] == "助詞":
            kana = "ワ" if surface == "は" else "エ"
        elif surface in ("こんにちは", "こんばんは", "今日は", "今晩は") and kana.endswith("ハ"):
            kana = kana[:-1] + "ワ"
        elif pos[1] == "数詞" and re.fullmatch("[零一二三四五六七八九十百千万億兆]+", surface):
            unit = tokens[i + 1].surface() if i + 1 < len(tokens) else ""
            if unit not in ("日", "つ"):
                kana = numbers.kana(surface)
                if pair := numbers.counter(kana, unit):
                    kana, changed = pair
        hira = kata_to_hira(kana)
        if not re.fullmatch("[ぁ-ゖー]*", hira):
            hira = kata_to_hira(surface) if re.fullmatch("[ぁ-ゖァ-ヶー]+", surface) else ""
        out.append((surface, lengthen(hira, pos[0] == "動詞" and surface.endswith("う") and surface == m.dictionary_form())))
    return out


def japanese(text: str, reading: str = "") -> str:
    if reading and (hira := kata_to_hira(reading.split(",")[0].split("、")[0].strip())) and re.fullmatch("[ぁ-ゖー]+", hira):
        return _kana_sound(lengthen(hira, text.endswith("う")))
    out = ""
    for surface, kana in japanese_kana(text):
        if kana:
            out += _kana_sound(kana) + " "
        elif re.fullmatch("[A-Za-z][A-Za-z']*", surface):
            out += english(surface)[0] + " "
        elif surface in ".,!?:;—…”)":
            out = out.rstrip() + surface + " "
        elif surface in "“(":
            out += surface
    return out.strip()


# ---- 중국어 --------------------------------------------------------------
_INITIAL = {"b": "p", "c": "ʦʰ", "ch": "ꭧʰ", "d": "t", "f": "f", "g": "k", "h": "x", "j": "ʨ", "k": "kʰ", "l": "l", "m": "m", "n": "n",
            "p": "pʰ", "q": "ʨʰ", "r": "ɻ", "s": "s", "sh": "ʂ", "t": "tʰ", "x": "ɕ", "z": "ʦ", "zh": "ꭧ", "": ""}
_FINAL = {"a": "a0", "ai": "ai0", "an": "a0n", "ang": "a0ŋ", "ao": "au0", "e": "ɤ0", "ei": "ei0", "en": "ə0n", "eng": "ə0ŋ", "i": "i0",
          "ia": "ja0", "ian": "jɛ0n", "iang": "ja0ŋ", "iao": "jau0", "ie": "je0", "in": "i0n", "iou": "jou0", "ing": "i0ŋ",
          "iong": "jʊ0ŋ", "ong": "ʊ0ŋ", "ou": "ou0", "u": "u0", "uei": "wei0", "ua": "wa0", "uai": "wai0", "uan": "wa0n", "uen": "wə0n",
          "uang": "wa0ŋ", "ueng": "wə0ŋ", "uo": "wo0", "o": "wo0", "ü": "y0", "üe": "ɥe0", "üan": "ɥɛ0n", "ün": "y0n", "er": "ɚ0", "ê": "ɛ0"}
_TONE = {1: "→", 2: "↗", 3: "↓", 4: "↘", 5: ""}


def syllable(pinyin: str) -> str:
    """성조가 붙은 병음 하나 (xué, xue2) → 발음 기호. 병음이 아니면 빈 글자."""
    from pypinyin.contrib.tone_convert import to_finals, to_initials, to_normal, to_tone3
    marked = to_tone3(pinyin.lower().replace("u:", "ü").replace("v", "ü"), neutral_tone_with_five=True, v_to_u=True)
    if not marked or not marked[-1].isdigit():
        return ""
    normal, tone = to_normal(marked[:-1], v_to_u=True), _TONE.get(int(marked[-1]), "")
    if normal == "r":  # 哪儿 nǎr 처럼 앞 음절에 붙는 儿
        return "ɻ"
    if normal in ("er", "ê", "o"):
        return {"er": "ɚ", "ê": "ɛ", "o": "ɔ"}[normal] + tone
    initial, final = to_initials(normal, strict=True), to_finals(normal, strict=True, v_to_u=True)
    if initial not in _INITIAL or final not in _FINAL:
        return ""
    sound = "ɨ0" if final == "i" and initial in ("z", "c", "s", "zh", "ch", "sh", "r") else _FINAL[final]
    return _INITIAL[initial] + sound.replace("0", tone)


def _tone_of(p: str) -> int:
    from ..nlp.chinese import _tone
    return _tone(p)


def chinese_pinyin(text: str, words) -> list[tuple[str, list[str]]]:
    """[(단어, 음절들)]. 一·不 의 성조 변화를 적용한다."""
    from ..nlp import chinese as analyzer
    parts = analyzer.segment(text, words) if words is not None else re.findall(r"[\u3400-\u9fff]+|[A-Za-z']+|\s+|.", text)
    out = [(w, s.split()) for w, s in zip(parts, analyzer.readings(parts, words))]
    flat = [(i, j, w[j], s[j]) for i, (w, s) in enumerate(out) if len(s) == len(w) for j in range(len(s))]
    for (i, j, char, sound), following in zip(flat, flat[1:]):
        after = _tone_of(following[3])
        if char == "不" and after == 4:
            out[i][1][j] = "bú"
        elif char == "一" and sound == "yī" and following[2] not in "一二三四五六七八九十月号零" and (out[i][0][j - 1] if j else out[i - 1][0][-1:] if i else "") not in tuple("第十"):
            out[i][1][j] = "yí" if after in (4, 5) else "yì"
    return out


def chinese(text: str, reading: str = "", words=None) -> str:
    if reading and (sounds := [syllable(p) for p in reading.split()]) and all(sounds):
        return "".join(sounds)
    out = ""
    for word, sounds in chinese_pinyin(numbers.chinese_text(text), words):
        if sounds:
            out += "".join(map(syllable, sounds)) + " "
        elif re.search("[A-Za-z]", word):
            out += english(word)[0] + " "
        elif word in ".,!?:;—…”)":
            out = out.rstrip() + word + " "
        elif word in "“(":
            out += word
    return out.strip()
