"""문장 분석 화면. 규칙·사전 분석은 바로 보여 주고, 해석은 사용자가 요청할 때만 로컬 AI 로 만든다."""

from __future__ import annotations

from html import escape
from urllib.parse import quote, unquote

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QUrl, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QListWidget, QListWidgetItem,
                               QPlainTextEdit, QSplitter, QTextBrowser, QVBoxLayout, QWidget)

from ...core import applog, explain, ollama, textutil
from ...db.database import LANGUAGES
from ...nlp import hangul
from ...nlp.analyzer import analyze
from ...nlp.base import ROLES, Analysis
from ...study import grammar
from ..speech import Item
from ..common import button, confirm, label, language_combo
from ..theme import FONTS, Display, clamp, span

NAMES = {**LANGUAGES, "ko": "한국어"}
# 성분별 바탕색 (밝은 모드, 다크 모드). 색만으로 구분하지 않도록 이름도 함께 적는다
ROLE_COLORS = {"S": ("#d6e6fb", "#24405f"), "T": ("#d6e6fb", "#24405f"), "V": ("#fbdcd8", "#5c302c"),
               "O": ("#d8efdc", "#264a31"), "C": ("#efe0f7", "#48305a"), "A": ("#fdf0cd", "#524519"),
               "M": ("#e6e8ec", "#383e48"), "D": ("#e6e8ec", "#383e48"), "K": ("#fbe3cc", "#573c22"),
               "I": ("#e6e8ec", "#383e48")}


class AnalyzeSignals(QObject):
    analyzed = Signal(object, object, object)  # 열쇠, Analysis 또는 None, 예문
    explained = Signal(object, object, str)  # 열쇠, Explanation 또는 None, 안내


class AnalyzeTask(QRunnable):
    def __init__(self, key, words, signals):
        super().__init__()
        self.key, self.words, self.signals = key, words, signals

    def run(self) -> None:
        language, sentence = self.key
        try:
            result = analyze(sentence, language, self.words)
            content = sorted((t for t in result.tokens if t.entry_id and t.pos not in ("조사", "조동사", "한정사", "전치사")),
                             key=lambda t: -len(t.surface))
            examples = [e for e in self.words.examples([t.entry_id for t in content]) if e["text"] != sentence]
        except Exception as exc:  # 한 문장의 실패가 나머지를 막지 않게 한다
            applog.log_exception(exc)
            result, examples = None, []
        self.signals.analyzed.emit(self.key, result, examples)


class _ExplainTask(QRunnable):
    def __init__(self, key, job, signals):
        super().__init__()
        self.key, self.job, self.signals = key, job, signals

    def run(self) -> None:
        try:
            self.signals.explained.emit(self.key, self.job.run(), "")
        except explain.ExplainError as exc:
            self.signals.explained.emit(self.key, None, str(exc))
        except Exception as exc:
            applog.log_exception(exc)
            self.signals.explained.emit(self.key, None, "AI 해석 중 오류가 났습니다.")


def _link(url: str, text: str, lang: str, color: str) -> str:
    return f'<a href="{escape(url)}" style="text-decoration:none;">{span(text, lang, color=color)}</a>'


def analysis_html(a: Analysis | None, sentence: str, language: str, notes: dict, examples: list[dict], words,
                  d: Display, busy: str = "", korean_sound: bool = False) -> str:
    c, big = d.colors, d.font_size + 6

    def title(text: str) -> str:
        return f"<h4>{span(text)}</h4>"

    def muted(text: str) -> str:
        return span(text, color=c.muted)

    out = []
    if a and language == "ja" and d.show_reading:
        out.append("<p>" + "".join(
            span(text, "ja", big) + (span(f"({ruby})", "ja", max(8, big - 6), c.accent) if ruby else "")
            for t in a.tokens for text, ruby in t.ruby) + "</p>")
    else:
        out.append(f"<p>{span(sentence, language, big)}</p>")
    if a and d.show_reading:
        lines = []
        if language == "ja":
            kana = "".join(t.reading or t.surface for t in a.tokens)
            lines.append(("읽기", span(kana, "ja")))
            if korean_sound:
                # 조사 は·へ 는 wa·e 로 읽는다
                lines.append(("한글 발음(참고)", span(" ".join(filter(None, (
                    hangul.kana({"は": "わ", "へ": "え"}.get(t.surface, t.reading) if t.pos == "조사" else t.reading or t.surface)
                    for t in a.tokens))))))
        elif language == "zh":
            lines.append(("병음", span(" ".join(t.reading if t.is_word else t.surface for t in a.tokens), "zh")))
            if korean_sound:
                lines.append(("한글 발음(참고)", span(" ".join(hangul.pinyin(t.reading) if t.is_word else t.surface for t in a.tokens))))
            lines += [("간체", span(a.simplified, "zh")), ("번체", span(a.traditional, "zh"))]
        else:
            lines.append(("발음기호", span(" ".join(t.reading.strip("/[]") or t.surface for t in a.tokens if t.is_word), "en")))
        out.append("<p>" + "<br>".join(f"{muted(k + '  ')}{v}" for k, v in lines) + "</p>")

    user, ai = notes.get("user"), notes.get("ai")
    if user:
        out.append(title("내 해석"))
        for name, value in (("해석", user["translation"]), ("직역", user["literal"]), ("메모", user["note"])):
            if value:
                out.append(f"<p>{muted(name + '  ')}{span(value)}</p>")
    if d.show_translation or not ai:
        out.append(title("해석과 해설"))
    if busy:
        out.append(f"<p>{span(busy, color=c.accent)}</p>")
    if ai and d.show_translation:
        out.append(f"<p>{span('AI 생성 · ' + ai['model'] + ' · 틀릴 수 있으니 확인하세요', color=c.accent, bold=True)}</p>")
        out.append(f"<p>{muted('해석  ')}{span(ai['translation'])}</p>")
        if ai["literal"]:
            out.append(f"<p>{muted('직역  ')}{span(ai['literal'])}</p>")
        for part, explanation in ai["details"].get("points", []):
            out.append(f"<p>{span(part, language, bold=True)}<br>{span(explanation)}</p>")
        for text, korean in ai["details"].get("examples", []):
            out.append(f"<p>{muted('AI 예문  ')}{span(text, language)}<br>{span(korean, color=c.muted)}</p>")
    elif not ai and not busy:
        out.append(f"<p>{muted('아직 없습니다. 아래의 [AI 해석]을 누르거나 [내 해석 쓰기]로 직접 적으세요.')}</p>")
    if a is None:
        return "".join(out) + f"<p>{muted('이 문장의 단어·문법은 분석하지 못했습니다.')}</p>"

    if any(role for _, role in a.chunks):
        cells = []
        for text, role in a.chunks:
            shown = span(text, language, d.font_size + 2)
            if role:
                back = ROLE_COLORS[role][1 if d.dark else 0]
                cells.append(f'<span style="background-color:{back};">&nbsp;{shown}&nbsp;</span>'
                             + span(f" {ROLES[role]}", size=max(8, d.font_size - 2), color=c.muted))
            else:
                cells.append(shown)
        out.append(title("끊어 읽기와 문장 성분") + "<p>" + "&nbsp; ".join(cells) + "</p>")
    if a.clauses:
        out.append(title("절과 구") + "<p>" + "<br>".join(
            f"{muted(kind + '  ')}{span(text, language)}" for kind, text in a.clauses) + "</p>")

    head = ["단어", *(["발음"] if d.show_reading else []), "품사", "뜻", "수준", ""]
    rows = ["<tr>" + "".join(f'<td style="padding:4px 8px;">{muted(h)}</td>' for h in head) + "</tr>"]
    for number, t in enumerate(a.tokens):
        if not t.is_word:
            continue
        shown = _link(f"entry:{t.entry_id}", t.surface, language, c.accent) if t.entry_id else span(t.surface, language)
        if t.lemma and t.lemma.lower() != t.surface.lower():
            shown += "<br>" + span(f"기본형 {t.lemma}", language, max(8, d.font_size - 2), c.muted)
        hun = ""
        if language == "zh":
            found = [(ch, h["hun"]) for ch in t.surface if (h := words.hanja(ch)) and h["hun"]]
            hun = " ".join(f"{ch} {_first(value)}" for ch, value in found)
        meaning = span(t.meaning or "사전에 없음", color="" if t.meaning else c.muted)
        if hun:
            meaning += "<br>" + span(hun, "zh", max(8, d.font_size - 2), c.muted)
        cells = [shown, *([span(t.reading, language)] if d.show_reading else []),
                 span(t.pos) + (("<br>" + span(t.note, size=max(8, d.font_size - 2), color=c.muted)) if t.note else ""),
                 meaning, muted(t.level), _link(f"say:{number}", "듣기", "ko", c.accent)
                 + ("<br>" + _link(f"save:{t.entry_id}", "+단어장", "ko", c.accent) if t.entry_id else "")]
        rows.append("<tr>" + "".join(f'<td style="padding:4px 8px;">{x}</td>' for x in cells) + "</tr>")
    out.append(title("단어") + '<table cellspacing="0" width="100%">' + "".join(rows) + "</table>")
    if a.compounds:
        out.append(title("합쳐서 보면") + "<p>" + "<br>".join(
            span(x.word, language, bold=True) + (span(f"  {x.reading}", language, color=c.muted) if d.show_reading else "")
            + span(f"  {x.meaning}") for x in a.compounds)
            + "<br>" + muted("사전에 없는 말이라 두 단어의 뜻을 합쳐 보인 것입니다. 실제로 쓰는 이름과 다를 수 있습니다.") + "</p>")
    if a.expressions:
        out.append(title("숙어·표현") + "<p>" + "<br>".join(
            f"{_link(f'entry:{i}', w, language, c.accent)}{span('  ' + m)}" for w, i, m in a.expressions) + "</p>")
    if a.grammar:
        out.append(title("문법") + "".join(
            f"<p>{_grammar_name(p, language, c)}  {span(p.text, language, color=c.muted)}<br>{span(p.explanation)}</p>"
            for p in a.grammar))
    if examples:
        out.append(title("같은 단어가 들어간 문장") + "".join(
            f"<p>{span(e['text'], language)}"
            + (f"<br>{span(e['ko'] or e['en'], color=c.muted)}" if d.show_translation and (e["ko"] or e["en"]) else "")
            + "<br>" + span(e["credit"], size=max(8, d.font_size - 2), color=c.muted) + "</p>" for e in examples))
    return "".join(out) + f"<p>{muted(a.limits)}</p>"


def _grammar_name(p, language: str, c) -> str:
    item = grammar.for_point(language, p.name, p.text)
    if item is None:
        return span(p.name, language, bold=True)
    return (f'<a href="grammar:{quote(item.key, safe="")}" style="text-decoration:none;">'
            f'{span(p.name + " (자세히)", language, color=c.accent, bold=True)}</a>')


def _first(hun: str) -> str:
    return hun.replace("/", ",").split(",")[0].strip()


class NoteDialog(QDialog):
    """해석 고치기. AI 가 만든 원래 답은 따로 남는다."""

    def __init__(self, parent, translation: str, literal: str, note: str):
        super().__init__(parent)
        self.setWindowTitle("내 해석")
        self.setMinimumWidth(520)
        self.translation, self.literal, self.note = (QPlainTextEdit(x) for x in (translation, literal, note))
        form = QFormLayout(self)
        for name, box in (("해석", self.translation), ("직역", self.literal), ("메모", self.note)):
            box.setMaximumHeight(100)
            box.setTabChangesFocus(True)
            form.addRow(name, box)
        form.addRow("", label("세 칸을 모두 비우고 저장하면 내 해석이 지워집니다.", "muted"))
        buttons = QDialogButtonBox()
        buttons.addButton("저장", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton("취소", QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def values(self) -> tuple[str, str, str]:
        return tuple(b.toPlainText().strip() for b in (self.translation, self.literal, self.note))


class SentencePage(QWidget):
    message = Signal(str)
    entry_requested = Signal(int)
    grammar_requested = Signal(str)
    speak = Signal(object)

    def __init__(self, db, words, display: Display):
        super().__init__()
        self.db, self.words, self.display = db, words, display
        self.results: dict[tuple[str, str], tuple] = {}  # (언어, 문장) → (Analysis, 예문)
        self.waiting: set[tuple[str, str]] = set()
        self.jobs: dict[tuple[str, str], explain.Job] = {}
        self.errors: dict[tuple[str, str], str] = {}
        self.status = ollama.OllamaStatus(False)
        self.background = None  # 작업 스레드용 사전 연결
        self.closed = False
        self.signals = AnalyzeSignals(self)
        self.signals.analyzed.connect(self._analyzed)
        self.signals.explained.connect(self._explained)
        self.pool, self.ai_pool = QThreadPool(self), QThreadPool(self)
        for pool in (self.pool, self.ai_pool):
            pool.setMaxThreadCount(1)

        self.input = QPlainTextEdit()
        self.input.setPlaceholderText("영어·일본어·중국어 문장을 입력하거나 붙여 넣으세요. 여러 문장도 됩니다.")
        self.input.setTabChangesFocus(True)
        self.input.textChanged.connect(self._changed)
        self.language = language_combo("언어 자동 감지", korean=True)
        self.language.currentIndexChanged.connect(self._changed)
        self.info = label("", "muted")
        self.sentences = QListWidget()
        self.sentences.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.sentences.currentRowChanged.connect(lambda _: self._show())
        self.detail = QTextBrowser()
        self.detail.setOpenLinks(False)
        self.detail.anchorClicked.connect(self._clicked)
        self.saved = QListWidget()
        self.saved.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.saved.currentItemChanged.connect(lambda *_: self._update_buttons())
        self.saved.itemDoubleClicked.connect(lambda _: self.load())
        self.analyze_button = button("분석", self.start, "primary")
        self.analyze_button.setToolTip("Ctrl+Enter")
        self.save_button = button("글 저장", self.save)
        self.save_button.setToolTip("Ctrl+S")
        self.load_button = button("불러오기", self.load)
        self.delete_button = button("삭제", self.delete)
        self.listen_button = button("듣기", lambda: self.speak.emit([Item(self.key()[1], self.key()[0])]))
        self.ai_button = button("AI 해석", self.explain_current)
        self.ai_all_button = button("모든 문장 AI 해석", self.explain_all)
        self.stop_button = button("AI 중지", self.stop_ai)
        self.edit_button = button("내 해석 쓰기", self.edit_note)
        self.remove_ai_button = button("AI 해석 지우기", self.remove_ai)

        def column(*items) -> QWidget:
            w = QWidget()
            box = QVBoxLayout(w)
            box.setContentsMargins(0, 0, 0, 0)
            for item, stretch in items:
                box.addLayout(item, stretch) if isinstance(item, QHBoxLayout) else box.addWidget(item, stretch)
            return w

        def bar(*widgets) -> QHBoxLayout:
            row = QHBoxLayout()
            for w in widgets:
                row.addWidget(w)
            return row

        left = column((self.input, 3), (bar(self.language, self.analyze_button), 0), (self.info, 0), (self.sentences, 3),
                      (bar(label("저장한 글", "section"), self.save_button), 0), (self.saved, 2),
                      (bar(self.load_button, self.delete_button), 0))
        actions = bar(self.listen_button, self.ai_button, self.ai_all_button, self.stop_button, self.edit_button, self.remove_ai_button)
        actions.addStretch(1)
        right = column((self.detail, 1), (actions, 0))
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setHandleWidth(12)
        split.addWidget(left)
        split.addWidget(right)
        split.setSizes([300, 640])
        split.setStretchFactor(1, 1)
        split.setChildrenCollapsible(False)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 20, 26, 20)
        layout.addWidget(label("문장 분석", "title"))
        layout.addWidget(split, 1)
        self._changed()

    # ---- 입력 ---------------------------------------------------------
    def current_language(self) -> str | None:
        return self.language.currentData() or textutil.detect_language(self.input.toPlainText())

    def _changed(self) -> None:
        text, lang = self.input.toPlainText(), self.current_language()
        families = FONTS[lang or "ko"]
        if self.input.font().families() != families:
            font = QFont(self.input.font())
            font.setFamilies(families)
            self.input.setFont(font)
        sentences = textutil.split_sentences(text)
        self.info.setText(f"언어: {NAMES.get(lang, '알 수 없음')} · {len(sentences)}문장" if sentences else "")
        ready = bool(sentences) and lang in LANGUAGES
        if sentences and not ready:
            self.info.setText(self.info.text() + "\n영어·일본어·중국어 문장만 분석할 수 있습니다.")
        self.save_button.setEnabled(bool(text.strip()))
        self.analyze_button.setEnabled(ready)

    def start(self) -> None:
        """모든 문장을 순서대로 분석한다."""
        lang = self.current_language()
        sentences = textutil.split_sentences(self.input.toPlainText())
        if not sentences or lang not in LANGUAGES:
            return
        self.stop_ai()
        self.pool.clear()
        self.waiting.clear()
        self.errors.clear()
        self.results = {}
        self.sentences.blockSignals(True)
        self.sentences.clear()
        for i, s in enumerate(sentences, 1):
            item = QListWidgetItem(f"{i}. {s}")
            item.setData(Qt.ItemDataRole.UserRole, (lang, s))
            self.sentences.addItem(item)
        self.sentences.setCurrentRow(0)
        self.sentences.blockSignals(False)
        if self.background is None:
            self.background = self.words.clone()
        for s in dict.fromkeys(sentences):
            self.waiting.add((lang, s))
            self.pool.start(AnalyzeTask((lang, s), self.background, self.signals))
        self._show()

    def _analyzed(self, key, result, examples) -> None:
        if key not in self.waiting:
            return
        self.waiting.discard(key)
        self.results[key] = (result, examples)
        if key == self.key():
            self._show()

    # ---- 결과 ---------------------------------------------------------
    def key(self) -> tuple[str, str] | None:
        item = self.sentences.currentItem()
        return tuple(item.data(Qt.ItemDataRole.UserRole)) if item else None

    def _show(self) -> None:
        key = self.key()
        self._update_buttons()
        if key is None:
            self.detail.setHtml(f"<p>{span('왼쪽에 문장을 넣고 [분석]을 누르세요.', color=self.display.colors.muted)}</p>")
            return
        if key not in self.results:
            self.detail.setHtml(f"<p>{span('분석하는 중입니다. 처음 한 번은 몇 초 걸립니다.', color=self.display.colors.muted)}</p>")
            return
        result, examples = self.results[key]
        busy = self.errors.get(key, "")
        if key in self.jobs:
            busy = "AI가 해석하는 중입니다. 컴퓨터에 따라 몇 분 걸릴 수 있습니다. 그동안 다른 화면을 써도 됩니다."
        position = self.detail.verticalScrollBar().value() if getattr(self, "_shown", None) == key else 0
        self.detail.setHtml(analysis_html(result, key[1], key[0], self.db.sentence_notes(*key), examples, self.words,
                                          self.display, busy, self.db.settings().get("korean_sound") == "1"))
        self.detail.verticalScrollBar().setValue(position)
        self._shown = key

    def _update_buttons(self) -> None:
        for b in (self.load_button, self.delete_button):
            b.setEnabled(self.saved.currentItem() is not None)
        key, usable = self.key(), self.status.running and bool(self.status.models)
        ready = key is not None and key in self.results
        self.ai_button.setEnabled(ready and usable and key not in self.jobs)
        self.ai_all_button.setEnabled(ready and usable and not self.waiting and self.sentences.count() > 1)
        self.stop_button.setEnabled(bool(self.jobs))
        self.edit_button.setEnabled(ready)
        self.listen_button.setEnabled(key is not None)
        self.remove_ai_button.setEnabled(ready and "ai" in self.db.sentence_notes(*key))
        tip = "이 컴퓨터 안의 AI로 해석합니다." if usable else "Ollama가 꺼져 있거나 모델이 없습니다. 나머지 분석은 AI 없이 됩니다."
        for b in (self.ai_button, self.ai_all_button):
            b.setToolTip(tip)

    def set_ai_status(self, status: ollama.OllamaStatus) -> None:
        self.status = status
        self._update_buttons()

    def _clicked(self, url: QUrl) -> None:
        kind, _, value = url.toString(QUrl.ComponentFormattingOption.FullyEncoded).partition(":")
        if kind == "grammar":
            self.grammar_requested.emit(unquote(value))
        if not value.isdigit():
            return
        if kind == "entry":
            self.entry_requested.emit(int(value))
        elif kind == "say" and self.key() in self.results and (a := self.results[self.key()][0]) and int(value) < len(a.tokens):
            t, language = a.tokens[int(value)], self.key()[0]
            self.speak.emit([Item(t.surface, language, t.reading if language != "en" else "")])
        elif kind == "save" and (e := self.words.entry(int(value))):
            added = not self.db.saved_word(e) and self.db.add_vocabulary(e, self.words.meaning(e["id"]), self.key()[1])
            self.message.emit(f"{e['headword']}: " + ("단어장에 추가했습니다." if added else "이미 단어장에 있습니다."))

    # ---- AI -----------------------------------------------------------
    def explain_current(self) -> None:
        if key := self.key():
            self._explain(key)

    def explain_all(self) -> None:
        """아직 해석이 없는 문장을 차례로."""
        for i in range(self.sentences.count()):
            key = tuple(self.sentences.item(i).data(Qt.ItemDataRole.UserRole))
            if "ai" not in self.db.sentence_notes(*key):
                self._explain(key)

    def _explain(self, key) -> None:
        if key in self.jobs or key not in self.results:
            return
        settings = self.db.settings()
        model = explain.choose_model(self.status.models, settings.get("ai_model", ""))
        if not model:
            return
        result = self.results[key][0]
        hints = [(t.lemma or t.surface, t.meaning) for t in result.tokens if t.entry_id and t.meaning] if result else []
        port = clamp(settings.get("ollama_port"), 1024, 65535, ollama.DEFAULT_PORT)
        self.errors.pop(key, None)
        self.jobs[key] = job = explain.Job(port, model, key[1], key[0], list(dict.fromkeys(hints)))
        self.ai_pool.start(_ExplainTask(key, job, self.signals))
        self._show()

    def _explained(self, key, result, error: str) -> None:
        self.jobs.pop(key, None)
        if self.closed:
            return
        if result:
            self.db.save_sentence_note(key[0], key[1], "ai", result.translation, result.literal, model=result.model,
                                       details={"points": result.points, "examples": result.examples})
        else:
            self.errors[key] = error
        self._show()

    def stop_ai(self) -> None:
        for job in list(self.jobs.values()):
            job.cancel()

    def edit_note(self) -> None:
        key = self.key()
        if key is None:
            return
        notes = self.db.sentence_notes(*key)
        base = notes.get("user") or notes.get("ai") or {}
        dialog = NoteDialog(self, base.get("translation", ""), base.get("literal", ""), base.get("note", ""))
        if dialog.exec():
            self.store_note(key, *dialog.values())
        dialog.deleteLater()

    def store_note(self, key, translation: str, literal: str, note: str) -> None:
        if translation or literal or note:
            self.db.save_sentence_note(key[0], key[1], "user", translation, literal, note)
            self.message.emit("내 해석을 저장했습니다.")
        else:
            self.db.delete_sentence_note(key[0], key[1], "user")
            self.message.emit("내 해석을 지웠습니다.")
        self._show()

    def remove_ai(self) -> None:
        if (key := self.key()) and confirm(self, "AI 해석 지우기", "이 문장의 AI 해석을 지울까요?\n내 해석은 그대로 남습니다.", "지우기"):
            self.db.delete_sentence_note(key[0], key[1], "ai")
            self._show()

    # ---- 저장한 글 ----------------------------------------------------
    def refresh(self) -> None:
        self.saved.clear()
        for t in self.db.saved_texts():
            first = " ".join(t["original"].split())
            item = QListWidgetItem(f"{first[:40]}{'…' if len(first) > 40 else ''}\n"
                                   f"{NAMES.get(t['language'], '알 수 없음')} · {t['created_at'][:10]}")
            item.setData(Qt.ItemDataRole.UserRole, t)
            self.saved.addItem(item)
        self._show()

    def save(self) -> None:
        text = self.input.toPlainText()
        if text.strip():
            self.db.save_text(text, self.current_language())
            self.refresh()
            self.message.emit("글을 저장했습니다.")

    def open_text(self, text: str, language: str = "") -> None:
        """다른 화면에서 보낸 글이나 저장한 글을 넣고 분석한다."""
        current = self.input.toPlainText()
        stored = {x["original"] for x in self.db.saved_texts()}
        if current.strip() and current not in stored and not confirm(
                self, "불러오기", "입력 중인 글이 저장되지 않았습니다.\n버리고 불러올까요?", "버리고 불러오기"):
            return
        self.input.setPlainText(text)
        self.language.setCurrentIndex(max(0, self.language.findData(language)))
        self.start()

    def load(self) -> None:
        if item := self.saved.currentItem():
            t = item.data(Qt.ItemDataRole.UserRole)
            self.open_text(t["original"], t["language"] or "")

    def delete(self) -> None:
        item = self.saved.currentItem()
        if item and confirm(self, "저장한 글 삭제", "선택한 글을 삭제할까요?\n삭제하면 되돌릴 수 없습니다.", "삭제"):
            self.db.delete_text(item.data(Qt.ItemDataRole.UserRole)["id"])
            self.refresh()
            self.message.emit("글을 삭제했습니다.")

    def shutdown(self) -> None:
        self.closed = True
        self.stop_ai()
        self.pool.clear()
        self.pool.waitForDone(10_000)
        self.ai_pool.waitForDone(5_000)
        if self.background is not None:
            self.background.close()
            self.background = None
