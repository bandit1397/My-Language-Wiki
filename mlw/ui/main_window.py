from __future__ import annotations

import contextlib
import sqlite3

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QFontMetrics, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel, QLayout, QLineEdit, QListWidget,
                               QMainWindow, QSplitter, QStackedWidget, QTextBrowser, QVBoxLayout, QWidget)

from ..core import backup, hardware, ollama, vault
from ..db import engine
from . import icons, rows, theme
from .ai import AiRunner
from .common import button, language_combo
from .finder import Finder
from .library import Library
from .manual import ManualDialog
from .lock import UnlockDialog, offer_new_password
from .speech import Speaker
from .pages.dictionary import DictionaryPage
from .pages.documents import DocumentsPage
from .pages.grammar import GrammarPage
from .pages.graph import GraphPage
from .pages.hanja import HanjaPage
from .pages.home import HomePage
from .pages.listening import ListeningPage
from .pages.reading import ReadingPage
from .pages.sentence import SentencePage
from .pages.review import ReviewPage
from .pages.security import SecurityPage
from .pages.settings import SettingsPage
from .pages.speaking import SpeakingPage
from .pages.stats import StatsPage
from .pages.teacher import TeacherPage
from .pages.vocabulary import VocabularyPage
from .pages.wiki import WikiPage
from .pages.writing import WritingPage

MENU = [
    "홈",
    "통합사전",
    "문장 분석",
    "문법 백과사전",
    "한자사전",
    "독해 학습",
    "듣기 학습",
    "말하기 학습",
    "작문 첨삭",
    "개인 단어장",
    "복습 및 시험",
    "AI 개인 선생님",
    "나의 지식 Wiki",
    "자료 등록",
    "지식 그래프",
    "학습 통계",
    "환경설정",
    "보안 및 백업",
]

TICK, AWAY = 15, 120  # 초. 공부 시간을 재는 간격, 이만큼 입력이 없으면 자리를 비운 것으로 본다
GROUPS = {1: "찾아보기", 5: "학습", 12: "내 지식", 15: "관리"}  # 메뉴에서 이 줄 위에 묶음 이름을 쓴다
NOT_STUDY = ("홈", "환경설정", "학습 통계", "보안 및 백업")


class _StatusSignals(QObject):
    done = Signal(object)


class _StatusTask(QRunnable):
    def __init__(self, port: int, signals: _StatusSignals):
        super().__init__()
        self.port, self.signals = port, signals

    def run(self) -> None:
        self.signals.done.emit(ollama.check_status(self.port))


class MainWindow(QMainWindow):
    closed = Signal()

    def __init__(self, db, dictionary, notice: str = ""):
        super().__init__()
        self.db, self.words, self.notice = db, dictionary, notice
        self.after: tuple[str, object] | None = None  # 창과 DB 를 닫은 뒤에 할 일 (app.py 가 한다)
        self.lock_dialog: UnlockDialog | None = None
        self.manual: ManualDialog | None = None
        self.display = theme.Display.from_settings(db.settings())
        self.setWindowTitle("My Language Wiki")
        self._restore_size()
        self._build()
        self._shortcuts()
        self._dress()

        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(1)
        self.ai_signals = _StatusSignals(self)
        self.ai_signals.done.connect(self._ai_status)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.check_ai)
        self.timer.start(30_000)
        self.clock = QTimer(self)
        self.clock.timeout.connect(self._count_time)
        self.clock.start(TICK * 1000)
        self.guard = QTimer(self)
        self.guard.timeout.connect(self._auto_lock)
        self.guard.start(5000)
        self.check_ai()
        self.go("홈")
        self.library.resume_later()
        self.finder.update_later(6000)
        QTimer.singleShot(4000, self.reading, self.reading.prepare_today)

    # ---- 화면 구성 ----------------------------------------------------
    def _build(self) -> None:
        self.search_box = QLineEdit()
        self.search_box.setObjectName("search")
        self.search_action = self.search_box.addAction(icons.icon("search", "#7886a0"), QLineEdit.ActionPosition.LeadingPosition)
        self.search_box.setPlaceholderText("단어, 뜻, 초성, 병음, 일본어 발음으로 검색 (Ctrl+F)")
        self.search_box.setClearButtonEnabled(True)
        self.search_box.setMaxLength(200)
        self.search_box.returnPressed.connect(self.run_search)
        self.language = language_combo()
        self.language.setCurrentIndex(max(0, self.language.findData(self.db.settings().get("language", ""))))
        self.language.currentIndexChanged.connect(
            lambda: self.db.set_setting("language", self.language.currentData()))
        self.ai_button = button("로컬 AI: 확인 중", lambda: self.go("환경설정"), "flat")
        self.theme_button = button("", self.toggle_theme, "flat")
        self.side_button = button("", self.toggle_side, "flat")
        self.help_button = button("", self.open_manual, "flat")
        self.smaller, self.bigger = button("가-", lambda: self._zoom(-1), "flat"), button("가+", lambda: self._zoom(1), "flat")
        for b, name, keys in ((self.side_button, "정보 패널", "Ctrl+I"), (self.help_button, "사용 설명서", "F1"),
                              (self.smaller, "글자 작게", "Ctrl+-"), (self.bigger, "글자 크게", "Ctrl++")):
            b.setToolTip(f"{name} ({keys})")
            b.setAccessibleName(name)

        top = QWidget()
        top.setObjectName("topbar")
        top.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        bar = QHBoxLayout(top)
        bar.setContentsMargins(16, 10, 12, 10)
        bar.setSpacing(8)
        logo, self.brand = QLabel(), QLabel("My Language Wiki")
        logo.setPixmap(icons.app_icon().pixmap(28, 28))
        self.brand.setObjectName("brand")
        bar.addWidget(logo)
        bar.addWidget(self.brand)
        bar.addSpacing(18)
        bar.addWidget(self.language)
        bar.addWidget(self.search_box, 1)
        bar.addWidget(button("검색", self.run_search, "primary"))
        for b in (self.ai_button, self.smaller, self.bigger, self.side_button, self.theme_button, self.help_button):
            bar.addWidget(b)

        self.menu = QListWidget()
        self.menu.setObjectName("sidebar")
        self.menu.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.menu.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.menu.setMouseTracking(True)
        self.menu.addItems(MENU)
        self.menu.setItemDelegate(rows.MenuDelegate(self.display, GROUPS, self.menu))
        self.menu.currentRowChanged.connect(self._page_changed)

        self.home = HomePage(self.db, self.words, self.notice, self.display)
        self.dictionary = DictionaryPage(self.db, self.words, self.display)
        self.hanja = HanjaPage(self.words, self.display)
        self.sentence = SentencePage(self.db, self.words, self.display)
        self.library = Library(self.db, self.words, self)
        self.speaker = Speaker(self.db, self.words, self)
        self.documents = DocumentsPage(self.db, self.library, self.speaker, self.display)
        self.listening = ListeningPage(self.db, self.words, self.speaker, self.display)
        self.speaking = SpeakingPage(self.db, self.words, self.speaker, self.display)
        self.finder = Finder(self.db, self)
        self.wiki = WikiPage(self.db, self.words, self.finder, self.display)
        self.graph = GraphPage(self.db, self.display)
        self.ai = AiRunner(self.db, self.finder, self)
        self.grammar = GrammarPage(self.db, self.display)
        self.reading = ReadingPage(self.db, self.words, self.ai, self.display)
        self.teacher = TeacherPage(self.db, self.words, self.finder, self.ai, self.display)
        self.writing = WritingPage(self.db, self.ai, self.display)
        self.vocabulary = VocabularyPage(self.db, self.display)
        self.review = ReviewPage(self.db, self.words, self.display)
        self.stats = StatsPage(self.db, self.ai, self.display)
        self.settings = SettingsPage(self.db, self.words, self.display)
        self.security = SecurityPage(self.db, self.display)
        ready = {"홈": self.home, "통합사전": self.dictionary, "한자사전": self.hanja, "문장 분석": self.sentence,
                 "자료 등록": self.documents, "나의 지식 Wiki": self.wiki, "지식 그래프": self.graph,
                 "문법 백과사전": self.grammar, "독해 학습": self.reading, "듣기 학습": self.listening, "말하기 학습": self.speaking,
                 "AI 개인 선생님": self.teacher, "작문 첨삭": self.writing,
                 "개인 단어장": self.vocabulary, "복습 및 시험": self.review, "학습 통계": self.stats, "환경설정": self.settings, "보안 및 백업": self.security}
        self.stack = QStackedWidget()
        for name in MENU:
            self.stack.addWidget(ready[name])

        self.side = QTextBrowser()
        self.side.setObjectName("side")
        self.side.setOpenLinks(False)
        self.side.setMinimumWidth(200)
        self.side.anchorClicked.connect(self.dictionary.handle_link)
        self.side_wanted = self.db.settings().get("side_panel", "1") == "1"

        self.home.search_requested.connect(self.search_for)
        self.home.word_requested.connect(self.open_word)
        self.hanja.entry_requested.connect(self.open_entry)
        self.sentence.entry_requested.connect(self.open_entry)
        self.dictionary.entry_requested.connect(self.open_entry)
        self.dictionary.hanja_requested.connect(self.open_hanja)
        self.dictionary.search_requested.connect(self.search_for)
        self.dictionary.side_changed.connect(self.side.setHtml)
        self.vocabulary.word_requested.connect(self.open_word)
        self.documents.word_requested.connect(self.open_word)
        self.documents.analyze_requested.connect(self.analyze_text)
        self.library.changed.connect(self._library_changed)
        self.wiki.document_requested.connect(self.open_document)
        self.wiki.graph_requested.connect(self.open_graph)
        self.graph.page_requested.connect(self.open_wiki)
        self.grammar.wiki_requested.connect(self.open_wiki)
        self.reading.grammar_requested.connect(self.open_grammar)
        self.sentence.grammar_requested.connect(self.open_grammar)
        self.reading.entry_requested.connect(self.open_entry)
        self.writing.analyze_requested.connect(self.analyze_text)
        self.teacher.link_requested.connect(self.open_link)
        for page in (self.dictionary, self.hanja, self.sentence, self.reading, self.grammar, self.vocabulary, self.review):
            page.speak.connect(self.speaker.play)
        self.home.menu_requested.connect(self.go)
        self.home.review_requested.connect(lambda: self.go("복습 및 시험"))
        for page in (self.review, self.stats):
            page.word_requested.connect(self.open_word)
            page.grammar_requested.connect(self.open_grammar)
        self.stats.menu_requested.connect(self.go)
        self.reading.listen_requested.connect(self.open_listening)
        self.speaker.message.connect(lambda text: self.statusBar().showMessage(text, 8000))
        self.settings.changed.connect(self.change_setting)
        self.settings.check_ai.connect(self.check_ai)
        self.settings.manual_requested.connect(self.open_manual)
        self.security.lock_requested.connect(self.lock)
        self.security.close_requested.connect(self.close_for)
        for page in (self.dictionary, self.sentence, self.documents, self.wiki, self.grammar, self.reading, self.teacher,
                     self.writing, self.vocabulary, self.settings, self.listening, self.speaking, self.review, self.stats, self.security):
            page.message.connect(lambda text: self.statusBar().showMessage(text, 5000))

        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setHandleWidth(1)
        self.split.setChildrenCollapsible(False)
        for w in (self.menu, self.stack, self.side):
            self.split.addWidget(w)
        self.split.setSizes([208, 850, 262])
        self.split.setStretchFactor(0, 0)
        self.split.setStretchFactor(1, 1)
        self.split.setStretchFactor(2, 0)

        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(top)
        layout.addWidget(self.split, 1)
        self.setCentralWidget(root)
        self.statusBar().setContentsMargins(12, 0, 0, 0)
        self.search_box.setFocus()
        rows.dress(self, self.display, self.menu)

    def _dress(self) -> None:
        """색과 글자 크기를 모든 화면에 적용한다."""
        d, c = self.display, self.display.colors
        theme.apply(QApplication.instance(), d)
        theme.style_documents(self, d)
        name = "밝은 모드" if d.dark else "다크 모드"
        self.theme_button.setToolTip(f"{name} (Ctrl+D)")
        self.theme_button.setAccessibleName(name)
        for b, picture in ((self.theme_button, "sun" if d.dark else "moon"), (self.side_button, "panel"), (self.help_button, "help")):
            b.setIcon(icons.icon(picture, c.muted))
            b.setIconSize(QSize(20, 20))
        self.search_action.setIcon(icons.icon("search", c.muted))
        for w in self.findChildren(QListWidget):
            w.scheduleDelayedItemsLayout()  # 글자 크기가 바뀌면 줄 높이도 다시 잰다
        if self.isVisible():
            self._fit()

    def _fit(self) -> None:
        """글자 크기에 맞춰 메뉴 폭과 창의 최소 크기를 정한다. 버튼의 글자가 잘리지 않게 한다."""
        font = self.menu.font()
        font.setBold(True)
        self.menu.setMinimumWidth(max(QFontMetrics(font).horizontalAdvance(m) for m in MENU) + 100)
        for w in self.findChildren(QWidget):
            w.ensurePolished()
        for layout in self.findChildren(QLayout):
            layout.invalidate()  # 예전 글자 크기로 잰 값을 버린다
        need, screen = self.centralWidget().minimumSizeHint(), self.screen().availableGeometry()
        self.setMinimumSize(min(max(900, need.width()), screen.width() - 20), min(max(600, need.height() + 30), screen.height() - 50))

    def _narrow(self) -> bool:
        return self.width() < 70 * QFontMetrics(self.menu.font()).averageCharWidth() + 520

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not event.spontaneous():
            self._fit()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.brand.setVisible(not self._narrow())
        self._update_side()

    def _restore_size(self) -> None:
        """지난번 창 크기로 연다. 화면보다 크면 화면에 맞춘다."""
        available = QApplication.primaryScreen().availableGeometry()
        width, _, height = self.db.settings().get("window_size", "").partition("x")
        self.resize(theme.clamp(width, min(900, available.width() - 40), available.width(), min(1360, available.width() - 40)),
                    theme.clamp(height, min(600, available.height() - 60), available.height(), min(860, available.height() - 60)))
        if self.db.settings().get("window_max") == "1":
            self.setWindowState(Qt.WindowState.WindowMaximized)

    def _shortcuts(self) -> None:
        for keys, action in (
            ("Ctrl+F", self.focus_search), ("Ctrl+D", self.toggle_theme), ("Ctrl+I", self.toggle_side),
            ("Ctrl+S", self._save), ("Ctrl+Return", self._analyze), ("Ctrl+Enter", self._analyze), ("Ctrl+1", lambda: self.go("홈")), ("Ctrl+2", lambda: self.go("통합사전")),
            ("Ctrl+3", lambda: self.go("문장 분석")), ("Ctrl+4", lambda: self.go("개인 단어장")), ("Ctrl+5", lambda: self.go("한자사전")),
            ("Ctrl+6", lambda: self.go("자료 등록")), ("Ctrl+7", lambda: self.go("나의 지식 Wiki")), ("Ctrl+8", lambda: self.go("지식 그래프")),
            ("F1", self.open_manual), ("Ctrl+L", self.lock), ("Ctrl+,", lambda: self.go("환경설정")), ("F11", self._fullscreen),
            ("Ctrl+=", lambda: self._zoom(1)), ("Ctrl++", lambda: self._zoom(1)), ("Ctrl+-", lambda: self._zoom(-1)),
        ):
            QShortcut(QKeySequence(keys), self, action)

    # ---- 동작 ---------------------------------------------------------
    def go(self, name: str) -> None:
        self.menu.setCurrentRow(next(i for i, m in enumerate(MENU) if m == name))

    def _page_changed(self, row: int) -> None:
        self.speaker.stop()
        if self.speaking.recording:
            self.speaking.finish()
        self.stack.setCurrentIndex(row)
        self.stack.currentWidget().refresh()
        self._count_due()
        self._update_side()

    def _count_due(self) -> None:
        due = len(self.db.reviews.due())
        self.menu.item(MENU.index("복습 및 시험")).setData(rows.BADGE, "99+" if due > 99 else str(due or ""))

    def _update_side(self) -> None:
        on_dictionary = self.stack.currentWidget() is self.dictionary
        room = not self._narrow()  # 창이 좁으면 뜻을 보는 칸이 먼저다
        self.side.setVisible(self.side_wanted and on_dictionary and room)
        self.side_button.setEnabled(on_dictionary and room)
        self.side_button.setToolTip("정보 패널 (Ctrl+I)" if room else "창을 넓히면 정보 패널을 볼 수 있습니다")

    def focus_search(self) -> None:
        self.search_box.setFocus()
        self.search_box.selectAll()

    def search_for(self, text: str) -> None:
        self.search_box.setText(text)
        self.run_search()

    def run_search(self) -> None:
        query = self.search_box.text().strip()
        if not query:
            return
        language = self.language.currentData()
        self.db.record_search(query, language)
        self.dictionary.run_search(query, language)
        self._count_lookup()
        self.go("통합사전")

    def open_word(self, word: dict) -> None:
        """단어장 항목을 사전에서 연다."""
        entry_id = self.words.find(word["entry_key"], word["language"], word["headword"], word["reading"])
        if entry_id is None:
            self.statusBar().showMessage("지금 쓰는 사전에는 없는 단어입니다. 단어장의 내용은 그대로 있습니다.", 8000)
        else:
            self.open_entry(entry_id)

    def open_hanja(self, char: str) -> None:
        self.hanja.box.setText(char)
        self.hanja.run_search()
        self.go("한자사전")

    def open_entry(self, entry_id: int) -> None:
        self.dictionary.results.clear()
        self.dictionary.status.setText("선택한 단어")
        self.dictionary.show_entry(entry_id)
        self._count_lookup()
        self.go("통합사전")

    def _count_lookup(self) -> None:
        if self.dictionary.current and (e := self.words.entry(self.dictionary.current)):
            self.db.count_lookup(e)

    def _save(self) -> None:
        if self.stack.currentWidget() is self.sentence:
            self.sentence.save()
        elif self.stack.currentWidget() is self.wiki:
            self.wiki.save()

    def open_document(self, document_id: int, position: int) -> None:
        self.go("자료 등록")
        self.documents.open(document_id, position)

    def open_grammar(self, key: str) -> None:
        self.go("문법 백과사전")
        self.grammar.open(key)

    def open_listening(self, key: str) -> None:
        self.go("듣기 학습")
        self.listening.sources.open(key)
        self.listening.sources.refresh()

    def open_link(self, kind: str, value: str) -> None:
        """AI 선생님이 보여 준 근거 자료를 연다."""
        if kind == "entry":
            self.open_entry(int(value))
        elif kind == "grammar":
            self.open_grammar(value)
        elif kind == "page":
            self.open_wiki(int(value))
        elif kind == "document":
            document, _, position = value.partition("/")
            self.open_document(int(document), int(position))

    def open_graph(self, page_id: int) -> None:
        self.go("지식 그래프")
        self.graph.focus_on(page_id)

    def open_wiki(self, page_id: int) -> None:
        self.go("나의 지식 Wiki")
        self.wiki.open(page_id)

    def _library_changed(self) -> None:
        """자료 처리가 모두 끝나면 Wiki 와 의미 검색을 갱신한다."""
        if self.library.current is None and not self.db.documents.remaining():
            self.wiki.collect()

    def analyze_text(self, text: str) -> None:
        self.go("문장 분석")
        self.sentence.open_text(text)

    def _analyze(self) -> None:
        if self.stack.currentWidget() is self.sentence:
            self.sentence.start()

    def open_manual(self) -> None:
        if self.manual is None:
            self.manual = ManualDialog(self)
        self.manual.show()
        self.manual.raise_()
        self.manual.activateWindow()

    def _fullscreen(self) -> None:
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def toggle_side(self) -> None:
        self.side_wanted = not self.side_wanted
        self.db.set_setting("side_panel", "1" if self.side_wanted else "0")
        self._update_side()

    def toggle_theme(self) -> None:
        self.change_setting("theme", "light" if self.display.dark else "dark")

    def _zoom(self, step: int) -> None:
        self.change_setting("font_size", str(theme.clamp(str(self.display.font_size + step), 9, 20, 11)))

    def change_setting(self, key: str, value: str) -> None:
        self.db.set_setting(key, value)
        if key == "ollama_port":
            self.check_ai()
        if key in ("ollama_port", "ai_model"):
            return
        # 화면들이 같은 Display 객체를 공유하므로 내용만 바꾼다
        self.display.__dict__.update(theme.Display.from_settings(self.db.settings()).__dict__)
        self._dress()
        self.settings.sync()
        self.stack.currentWidget().refresh()

    def _count_time(self) -> None:
        """공부한 시간을 센다. 자리를 비운 시간은 넣지 않는다."""
        name = MENU[self.stack.currentIndex()]
        listening = self.speaker.active or self.speaker.recorder.stream is not None
        if name not in NOT_STUDY and (listening or self.isActiveWindow() and hardware.idle_seconds() < AWAY):
            self.db.reviews.add_time(name, TICK)

    # ---- 잠금 ---------------------------------------------------------
    def _auto_lock(self) -> None:
        minutes = theme.clamp(self.db.settings().get("lock_minutes"), 0, 240, 10)
        listening = self.speaker.active and not self.speaker.loop
        if minutes and vault.current and not listening and hardware.idle_seconds() >= minutes * 60:
            self.lock()

    def lock(self) -> None:
        """화면을 가리고 암호를 묻는다. 자료 처리와 녹음은 계속된다. 열쇠는 메모리에 남는다. (SECURITY.md)"""
        if self.lock_dialog:
            return
        if vault.current is None:
            self.statusBar().showMessage("먼저 [보안 및 백업]에서 암호를 거세요.", 8000)
            return
        self.speaker.stop()
        if self.speaking.recording:
            self.speaking.finish()
        for w in QApplication.topLevelWidgets():
            if isinstance(w, QDialog) and w.isVisible():
                w.reject()  # 열려 있던 물음은 취소한 것으로 한다
        self.lock_dialog = UnlockDialog(lambda text: vault.Vault.unlock(vault.current.data(), text), locked=True)
        self.lock_dialog.accepted.connect(self._unlocked)
        self.hide()
        self.lock_dialog.show()
        self.db.log("lock")

    def _unlocked(self) -> None:
        dialog, self.lock_dialog = self.lock_dialog, None
        self.show()
        self.activateWindow()
        self.db.log("unlock")
        if dialog.failures:
            self.db.log("failed", f"{dialog.failures}번")
        vault.current.used = dialog.value.used
        dialog.deleteLater()
        if offer_new_password(self):
            self.db.log("password")
        self.stack.currentWidget().refresh()

    def close_for(self, name: str, value) -> None:
        """자료 전체를 바꾸는 일은 창과 DB 를 닫고 한다."""
        self.after = (name, value)
        if not self.close():
            self.after = None
            backup.discard()
            self.statusBar().showMessage("하지 않았습니다. 자료는 그대로입니다.", 8000)

    # ---- 로컬 AI 상태 (화면이 멈추지 않도록 별도 스레드에서 확인) ----
    def check_ai(self) -> None:
        if self.pool.activeThreadCount() == 0:
            port = theme.clamp(self.db.settings().get("ollama_port"), 1024, 65535, ollama.DEFAULT_PORT)
            self.pool.start(_StatusTask(port, self.ai_signals))

    def _ai_status(self, status: ollama.OllamaStatus) -> None:
        self.ai_button.setText(status.text)
        self.settings.set_ai_status(status)
        self.sentence.set_ai_status(status)
        self.ai.set_status(status)

    def closeEvent(self, event) -> None:
        if self.wiki.dirty() and not self.wiki.can_leave():
            event.ignore()
            return
        full = self.isMaximized() or self.isFullScreen()
        with contextlib.suppress(sqlite3.ProgrammingError, engine.cipher.ProgrammingError):  # 창보다 DB 가 먼저 닫혔으면 크기를 기억하지 않는다
            self.db.set_setting("window_max", "1" if full else "0")
            if not full:
                self.db.set_setting("window_size", f"{self.width()}x{self.height()}")
        self.timer.stop()
        self.clock.stop()
        self.guard.stop()
        self.security.shutdown()
        self.review.shutdown()
        self.pool.waitForDone(3000)
        self.documents.shutdown()
        self.speaker.shutdown()
        self.library.shutdown()
        self.reading.shutdown()
        self.ai.shutdown()
        self.finder.shutdown()
        self.sentence.shutdown()
        super().closeEvent(event)
        self.closed.emit()
